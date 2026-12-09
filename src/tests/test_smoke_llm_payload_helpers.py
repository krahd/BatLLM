from __future__ import annotations

import pytest

from tests import smoke_llm_payload


def test_resolve_chat_timeout_uses_positive_configured_value() -> None:
    assert smoke_llm_payload._resolve_chat_timeout({"timeout": 75}) == 75.0
    assert smoke_llm_payload._resolve_chat_timeout({"timeout": "90"}) == 90.0


def test_resolve_chat_timeout_prefers_model_override() -> None:
    assert smoke_llm_payload._resolve_chat_timeout(
        {
            "model": "qwen3:30b",
            "timeout": 60,
            "model_timeouts": {"qwen3:30b": 180},
        }
    ) == 180.0


def test_resolve_chat_timeout_uses_common_model_default() -> None:
    assert smoke_llm_payload._resolve_chat_timeout(
        {
            "model": "llama3.2:latest",
            "timeout": None,
            "model_timeouts": {},
        }
    ) == 75.0


def test_resolve_chat_timeout_falls_back_to_default() -> None:
    assert smoke_llm_payload._resolve_chat_timeout({"timeout": None}) == 120.0
    assert smoke_llm_payload._resolve_chat_timeout({"timeout": 0}) == 120.0
    assert smoke_llm_payload._resolve_chat_timeout({"timeout": "invalid"}) == 120.0


def test_invoke_with_timeout_guard_reports_timeout_with_context(monkeypatch) -> None:
    times = iter((100.0, 161.0))

    def fake_monotonic() -> float:
        return next(times)

    def fake_invoke():
        raise TimeoutError("timed out")

    monkeypatch.setattr(smoke_llm_payload.time, "monotonic", fake_monotonic)

    with pytest.raises(AssertionError) as exc_info:
        smoke_llm_payload._invoke_with_timeout_guard(
            fake_invoke,
            timeout=60.0,
            description="chat request for model 'qwen3:30b'",
        )

    message = str(exc_info.value)
    assert "chat request for model 'qwen3:30b'" in message
    assert "timeout=60.0s" in message


def test_invoke_with_timeout_guard_preserves_non_timeout_errors() -> None:
    def fake_invoke():
        raise RuntimeError("connection refused")

    with pytest.raises(RuntimeError, match="connection refused"):
        smoke_llm_payload._invoke_with_timeout_guard(
            fake_invoke,
            timeout=60.0,
            description="chat request",
        )


def test_ci_mock_obeys_strict_ollama_chat_stream_and_warmup_contract():
    from importlib.util import module_from_spec, spec_from_file_location
    from http.server import ThreadingHTTPServer
    from pathlib import Path
    import threading
    from modelito import AnswerDelta, ChatFinished
    from llm.chat import Client, completed_answer_text
    from llm.readiness import prepare_model

    path = Path(__file__).resolve().parents[2] / "tools" / "ollama_mock_server.py"
    spec = spec_from_file_location("batllm_mock_contract", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.MockHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        llm = {"url": "http://127.0.0.1", "port": server.server_port, "model": "smollm2:latest"}
        assert smoke_llm_payload._summarize_once(llm, "Reply with exactly OK") == "OK"
        endpoint = smoke_llm_payload.runtime_endpoint(llm["url"], llm["port"])
        inspection = smoke_llm_payload.ollama_service.inspect_runtime(endpoint=endpoint)
        assert inspection.verified_runtime is True
        client = Client(endpoint, timeout=2)
        with client.stream_events(model=llm["model"],
                                  messages=[{"role": "user", "content": "Reply with exactly OK"}]) as stream:
            events = list(stream)
        assert "".join(e.text for e in events if isinstance(e, AnswerDelta)) == "OK"
        assert isinstance(events[-1], ChatFinished)
        assert completed_answer_text(events[-1].response) == "OK"
        assert prepare_model(llm["model"], endpoint=endpoint, timeout=2).model == llm["model"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
