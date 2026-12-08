"""Explicit hosted research selection; no paid calls or actual credentials."""
import json
import threading
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import modelito
import pytest

from game.research_runtime import InvocationPolicy, MediatedGameRuntime, ScriptedClient
from game.trace_verifier import verify_payload
from llm.chat import Client
from tests.test_trace_contract import initial_state, rules

MODEL = "fixture-2026-12-04"
KEY = "fixture-not-a-real-key"


@pytest.fixture
def hosted(monkeypatch):
    if not hasattr(modelito, "OpenAIResponsesProvider"):
        pytest.skip("Requires the explicit Modelito Responses candidate")
    from modelito import _responses_transport
    # A missing fixture can never reach the real service.
    monkeypatch.setattr(_responses_transport, "_RESPONSES_URL", "http://127.0.0.1:0")
    return _responses_transport


def client(**overrides):
    kwargs = dict(model=MODEL, api_key=KEY, timeout=3,
                  max_output_tokens=100, consent=True)
    kwargs.update(overrides)
    return Client.for_openai_responses(**kwargs)


def runtime(selected, **overrides):
    kwargs = dict(client=selected, initial_state=initial_state(), rules=rules(),
                  policy=InvocationPolicy(**selected.hosted_invocation))
    kwargs.update(overrides)
    return MediatedGameRuntime(**kwargs)


@contextmanager
def wire(hosted, monkeypatch, *, status=200, answer=" M \n", incomplete=False,
         error=None, response_model=MODEL):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers.get("Authorization"), payload))
            body = {
                "object": "response", "id": "resp_fixture", "model": response_model,
                "status": "incomplete" if incomplete else "completed",
                "output": [
                    {"type": "reasoning", "id": "rs_fixture",
                     "summary": [{"type": "summary_text", "text": "B"}]},
                    {"type": "message", "id": "msg_fixture", "role": "assistant",
                     "phase": "final_answer", "status": "incomplete" if incomplete else "completed",
                     "content": [{"type": "output_text", "text": answer}]},
                ],
            }
            if incomplete:
                body["incomplete_details"] = {"reason": "max_output_tokens"}
            if error is not None:
                body = {"error": error}
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                              daemon=True)
    worker.start()
    monkeypatch.setattr(hosted, "_RESPONSES_URL",
                        f"http://127.0.0.1:{server.server_port}/v1/responses")
    try:
        yield calls
    finally:
        server.shutdown()
        server.server_close()
        worker.join(2)


@pytest.mark.parametrize("overrides", [
    {"consent": False}, {"consent": 1}, {"api_key": ""}, {"api_key": "x\ny"},
    {"max_output_tokens": True}, {"max_output_tokens": 0},
    {"timeout": True}, {"timeout": float("inf")}, {"model": ""},
])
def test_invalid_hosted_consent_and_limits_fail_before_client(overrides):
    with pytest.raises(ValueError):
        client(**overrides)


def test_unavailable_hosted_candidate_never_falls_back(monkeypatch):
    monkeypatch.delattr(modelito, "get_provider_capabilities", raising=False)
    with pytest.raises(RuntimeError, match="unavailable"):
        client()


@pytest.mark.parametrize("overrides", [
    {"provider": "ollama"}, {"endpoint": "http://localhost"}, {"model": "different"},
    {"max_attempts": 2}, {"max_attempts": True},
    {"options": {"max_output_tokens": 100, "timeout": 3, "store": True}},
    {"options": {"max_output_tokens": 101, "timeout": 3, "store": False}},
    {"options": {"max_output_tokens": 100, "timeout": 3, "store": False, "api_key": KEY}},
])
def test_policy_must_match_consent(hosted, overrides):
    selected = client()
    policy = replace(InvocationPolicy(**selected.hosted_invocation), **overrides)
    with pytest.raises(ValueError, match="Hosted research policy"):
        runtime(selected, policy=policy)


def test_fake_hosted_provenance_rejected():
    with pytest.raises(ValueError, match="explicitly consented"):
        MediatedGameRuntime(client=ScriptedClient(["M"]), initial_state=initial_state(),
                            rules=rules(), policy=InvocationPolicy(provider="openai-responses"))


@pytest.mark.parametrize("privacy", ["redacted", "hashed"])
def test_privacy_capture_refused(hosted, privacy):
    with pytest.raises(ValueError, match="full privacy"):
        runtime(client(capture_reasoning=True), privacy_mode=privacy)


@pytest.mark.parametrize("independent", [True, False])
@pytest.mark.parametrize("augmented", [True, False])
@pytest.mark.parametrize("answer,expected", [(" M \n", "M"), ("Not a command", "ERR")])
def test_hosted_game_preserves_answer_and_trace(hosted, monkeypatch, independent, augmented,
                                              answer, expected):
    selected = client(capture_reasoning=True, capture_diagnostics=True)
    game = runtime(selected, independent_contexts=independent, prompt_augmentation=augmented)
    with wire(hosted, monkeypatch, answer=answer) as calls:
        play = game.play(bot_id=1, human_prompt="act")
    assert play["normalized_command"] == expected
    assert play["attempts"] == 1
    assert selected.last_response.text == answer
    assert selected.last_response.reasoning_text == "B"
    assert len(calls) == 1
    path, auth, payload = calls[0]
    assert path == "/v1/responses" and auth == "Bearer " + KEY
    assert payload["model"] == MODEL and payload["max_output_tokens"] == 100
    assert payload["store"] is False
    assert payload["input"][-1]["content"].endswith("act")
    assert ("[GAME_STATE]" in payload["input"][-1]["content"]) is augmented
    session = game.session_payload()
    assert verify_payload(session).valid
    assert KEY not in json.dumps(session)
    assert KEY not in repr(selected)


@pytest.mark.parametrize("status,incomplete", [(429, False), (200, True)])
def test_hosted_failure_does_not_retry_or_keep_failed_prompt(hosted, monkeypatch,
                                                      status, incomplete):
    selected = client()
    game = runtime(selected, prompt_augmentation=False, independent_contexts=False)
    with wire(hosted, monkeypatch, status=status, incomplete=incomplete) as calls:
        play = game.play(bot_id=1, human_prompt="failed")
    assert play["status"] == "invocation-error" and play["attempts"] == 1
    assert len(calls) == 1
    assert not game._shared_history
    assert KEY not in json.dumps(game.session_payload())


def test_mutated_policy_fails_before_play(hosted):
    selected = client()
    game = runtime(selected)
    game.policy.options["store"] = True
    with pytest.raises(ValueError, match="Hosted research policy"):
        game.play(bot_id=1, human_prompt="act")
    assert game._sequence == 0


def test_hosted_timeout_provenance_is_frozen(hosted):
    selected = client()
    selected.timeout = 99
    assert selected.hosted_invocation["options"]["timeout"] == 3
    with pytest.raises(ValueError, match="explicitly consented"):
        selected.chat(model=MODEL, messages=[{"role": "user", "content": "M"}],
                      options={"max_output_tokens": 100, "store": False, "timeout": 99})
