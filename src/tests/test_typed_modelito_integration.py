"""Candidate typed-inference checks through real local Modelito HTTP calls.

The published dependency remains supported; candidate checks skip only if its
explicit ChatOptions entry point is unavailable. They must all run with the
Modelito candidate installed before selecting typed inference in production.
"""
from copy import deepcopy
import json

import modelito
import pytest

from configs.app_config import config
from game.ollama_connector import LLMRequestError, LLMTimeoutError, OllamaConnector
from game.replay_engine import parse_model_response
from game.research_runtime import (
    InvocationPolicy, MediatedGameRuntime, ModelitoChatClient,
)
from game.session_schema import validate_session_payload
from game.session_v3 import validate_session_v3
from game.trace_contract import PrivacyMode
from game.trace_verifier import verify_payload
from llm.chat import Client
from modelito.exceptions import LLMProviderError, ModelitoTimeoutError
from tests.test_adversarial_audit import wire_server  # noqa: F401
from tests.test_gameplay_deterministic import _build_board, _complete_scheduled_turn
from tests.test_trace_contract import initial_state, rules


@pytest.fixture
def typed_candidate():
    if not hasattr(modelito, "ChatOptions"):
        pytest.skip("Typed inference requires the explicit Modelito candidate")
    assert modelito.OllamaProvider.supports_typed_chat is True


def _completed(answer=" \nm \t", reasoning="B", **extra):
    return {
        "message": {"role": "assistant", "content": answer, "thinking": reasoning},
        "done": True,
        "done_reason": "stop",
        **extra,
    }


def _desktop_config(port, *, independent=True, augmented=False):
    for section, key, value in (
        ("llm", "url", "http://127.0.0.1"),
        ("llm", "port", port),
        ("llm", "model", "test"),
        ("llm", "model_timeouts", {}),
        ("llm", "timeout", 1),
        ("llm", "max_history_messages", 30),
        ("game", "independent_contexts", independent),
        ("game", "prompt_augmentation", augmented),
    ):
        config.set_temporary(section, key, value)


def _research_client(port, **options):
    return ModelitoChatClient(
        host="http://127.0.0.1", port=port, typed_inference=True, **options,
    )


def _runtime(port, **options):
    capture = PrivacyMode(options.get("privacy_mode", PrivacyMode.FULL)) is PrivacyMode.FULL
    return MediatedGameRuntime(
        client=_research_client(port, capture_reasoning=capture, capture_diagnostics=capture),
        initial_state=initial_state(), rules=rules(),
        policy=InvocationPolicy(
            model="test", endpoint=f"http://127.0.0.1:{port}/api/chat",
            options={"seed": 42},
        ),
        **options,
    )


def test_typed_selection_requires_explicit_modelito_capability(monkeypatch):
    monkeypatch.delattr(modelito, "ChatOptions", raising=False)
    with pytest.raises(RuntimeError, match="no legacy fallback"):
        Client("http://localhost", typed_inference=True)
    assert Client("http://localhost").typed_inference is False


def test_desktop_startup_refuses_missing_selected_candidate(monkeypatch):
    monkeypatch.setenv("BATLLM_INFERENCE_BACKEND", "modelito")
    monkeypatch.delattr(modelito, "ChatOptions", raising=False)
    with pytest.raises(RuntimeError, match="no legacy fallback"):
        _build_board(monkeypatch)


@pytest.mark.parametrize("completed", [False, True])
def test_desktop_opt_in_survives_new_game_without_fallback(
    typed_candidate, wire_server, monkeypatch, completed,
):
    port, requests, behaviour = wire_server
    _desktop_config(port)
    monkeypatch.setenv("BATLLM_INFERENCE_BACKEND", "modelito")
    board, _callbacks, _log = _build_board(monkeypatch)
    retired = board.ollama_connector
    assert retired.typed_inference is True
    assert not retired.capture_reasoning and not retired.capture_diagnostics
    behaviour["body"] = _completed("M", done_reason="length")
    with pytest.raises(LLMRequestError, match="status=incomplete"):
        retired.send_prompt_to_llm_sync(1, user_text="old", game_state={})
    monkeypatch.setenv("BATLLM_INFERENCE_BACKEND", "legacy")
    if completed:
        board.end_game()
    board.start_new_game()
    current = board.ollama_connector
    assert current is not retired and current.typed_inference is True
    with pytest.raises(LLMRequestError, match="status=incomplete"):
        current.send_prompt_to_llm_sync(1, user_text="new", game_state={})
    assert len(requests) == 2 and current._get_history_ref(1) == []


@pytest.mark.parametrize("capture_reasoning", [False, True])
@pytest.mark.parametrize("capture_diagnostics", [False, True])
def test_new_game_preserves_explicit_capture_policy_not_retained_data(
    typed_candidate, wire_server, monkeypatch, capture_reasoning, capture_diagnostics,
):
    port, requests, behaviour = wire_server
    _desktop_config(port)
    monkeypatch.delenv("BATLLM_INFERENCE_BACKEND", raising=False)
    board, _callbacks, _log = _build_board(monkeypatch)
    retired = OllamaConnector(
        typed_inference=True, capture_reasoning=capture_reasoning,
        capture_diagnostics=capture_diagnostics,
    )
    board.ollama_connector = retired
    behaviour["body"] = _completed("M", "provider reasoning")
    assert retired.send_prompt_to_llm_sync(1, user_text="old", game_state={}) == "M"
    assert (retired.client.last_response is not None) == capture_diagnostics
    board.start_new_game()
    current = board.ollama_connector
    assert current is not retired and current.client is not retired.client
    assert current.typed_inference is True
    assert current.capture_reasoning is capture_reasoning
    assert current.capture_diagnostics is capture_diagnostics
    assert current.client.last_response is None
    assert current.snapshot_histories() == ({}, [])
    retired._get_history_ref(1).append({"role": "assistant", "content": "late"})
    assert current.snapshot_histories() == ({}, [])
    assert current.send_prompt_to_llm_sync(1, user_text="new", game_state={}) == "M"
    assert len(requests) == 2
    assert requests[1][1]["messages"] == [{"role": "user", "content": "new"}]
    if capture_diagnostics:
        assert current.client.last_response.reasoning_text == (
            "provider reasoning" if capture_reasoning else None
        )


def test_failed_new_game_preflight_preserves_active_game(
    typed_candidate, wire_server, monkeypatch,
):
    port, requests, _behaviour = wire_server
    _desktop_config(port)
    monkeypatch.setenv("BATLLM_INFERENCE_BACKEND", "modelito")
    board, _callbacks, _log = _build_board(monkeypatch)
    active = board.history_manager.current_game
    connector, bots = board.ollama_connector, board.bots
    token = board.current_callback_token()
    config.set_temporary("llm", "port", False)
    with pytest.raises(ValueError, match="endpoint port"):
        board.start_new_game()
    assert board.history_manager.current_game is active
    assert board.ollama_connector is connector and board.bots is bots
    assert board.current_callback_token() == token
    assert board.games_started == 1 and requests == []


@pytest.mark.parametrize("options", [
    {"capture_reasoning": True}, {"capture_diagnostics": True},
])
def test_capture_requires_typed_selection(options):
    with pytest.raises(ValueError, match="require typed inference"):
        Client("http://localhost", **options)


@pytest.mark.parametrize("factory", [
    lambda **options: Client("http://localhost", **options),
    ModelitoChatClient,
    OllamaConnector,
])
@pytest.mark.parametrize("options", [
    {"typed_inference": 1}, {"capture_reasoning": None},
    {"capture_diagnostics": "false"},
])
def test_policy_flags_require_actual_booleans(factory, options):
    with pytest.raises(ValueError, match="must be a boolean"):
        factory(**options)


@pytest.mark.parametrize("capture_reasoning", [False, True])
@pytest.mark.parametrize("capture_diagnostics", [False, True])
def test_typed_answer_and_capture_policies_are_separate(
    typed_candidate, wire_server, capture_reasoning, capture_diagnostics,
):
    port, requests, behaviour = wire_server
    answer, reasoning = " \nm \t", "B\nrazón: 不動"
    behaviour["body"] = _completed(answer, reasoning, prompt_eval_count=12, eval_count=3)
    client = Client(
        f"http://127.0.0.1:{port}", typed_inference=True,
        capture_reasoning=capture_reasoning, capture_diagnostics=capture_diagnostics,
    )
    messages = [{"role": "system", "content": "système"},
                {"role": "user", "content": "actúa"}]
    result = client.chat(
        model="test", messages=messages, options={"seed": 42, "timeout": 1},
    )
    assert isinstance(result, modelito.Response)
    assert result.text == answer
    assert "".join(part.text for part in result.answer_parts) == answer
    assert result.status == "completed"
    assert result.model == result.requested_model == "test"
    assert result.provider == "ollama" and result.api_family == "ollama-chat"
    assert result.tokens_in == 12 and result.tokens_out == 3
    assert result.raw is result.continuation is None
    assert result.reasoning_text == (reasoning if capture_reasoning else None)
    assert result.reasoning_status == ("available" if capture_reasoning else "not_requested")
    assert client.last_response is (result if capture_diagnostics else None)
    assert requests == [("/api/chat", {
        "model": "test", "messages": messages, "stream": False,
        "options": {"seed": 42},
    })]


@pytest.mark.parametrize("message", [
    {"role": "user", "content": "M", "images": ["encoded"]},
    {"role": "assistant", "content": "M", "tool_calls": []},
    {"role": "tool", "content": "M"},
    {"role": "user", "content": [{"type": "text", "text": "M"}]},
])
def test_original_message_fields_reach_strict_validation(
    typed_candidate, wire_server, message,
):
    port, requests, _behaviour = wire_server
    client = Client(f"http://127.0.0.1:{port}", typed_inference=True)
    with pytest.raises(ValueError):
        client.chat(model="test", messages=[message])
    assert requests == []


@pytest.mark.parametrize("timeout", [True, "1"])
@pytest.mark.parametrize("per_call", [False, True])
def test_typed_timeout_reaches_preflight_without_coercion(
    typed_candidate, wire_server, timeout, per_call,
):
    port, requests, _behaviour = wire_server
    client = Client(
        f"http://127.0.0.1:{port}", typed_inference=True,
        timeout=None if per_call else timeout,
    )
    with pytest.raises(ValueError, match="timeout"):
        client.chat(
            model="test", messages=[{"role": "user", "content": "M"}],
            options={"timeout": timeout} if per_call else None,
        )
    assert requests == []


@pytest.mark.parametrize("options", [[], [("seed", 42)], False])
def test_typed_settings_container_is_not_coerced(typed_candidate, wire_server, options):
    port, requests, _behaviour = wire_server
    client = Client(f"http://127.0.0.1:{port}", typed_inference=True)
    with pytest.raises(ValueError, match="dictionary"):
        client.chat(model="test", messages=[{"role": "user", "content": "M"}], options=options)
    assert requests == []


def test_typed_endpoint_path_is_preserved(typed_candidate, wire_server):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M")
    client = Client(f"http://127.0.0.1:{port}/local-models/", typed_inference=True)
    assert client.chat(model="test", messages=[{"role": "user", "content": "M"}]).text == "M"
    assert len(requests) == 1 and requests[0][0] == "/local-models/api/chat"


def test_research_route_preserves_separate_port_and_endpoint_prefix(
    typed_candidate, wire_server,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M")
    runtime = MediatedGameRuntime(
        client=ModelitoChatClient(
            host="http://127.0.0.1/local-models/", port=port, typed_inference=True,
        ),
        initial_state=initial_state(), rules=rules(),
        policy=InvocationPolicy(
            model="test", endpoint=f"http://127.0.0.1:{port}/local-models/api/chat",
        ),
        prompt_augmentation=False,
    )
    assert runtime.play(bot_id=1, human_prompt="act")["normalized_command"] == "M"
    assert len(requests) == 1 and requests[0][0] == "/local-models/api/chat"
    assert verify_payload(runtime.session_payload()).valid


def test_desktop_route_preserves_separate_port_and_endpoint_prefix(
    typed_candidate, wire_server,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M")
    _desktop_config(port)
    config.set_temporary("llm", "url", "http://127.0.0.1/local-models/")
    connector = OllamaConnector(typed_inference=True)
    assert connector.send_prompt_to_llm_sync(1, user_text="act", game_state={}) == "M"
    assert len(requests) == 1 and requests[0][0] == "/local-models/api/chat"


@pytest.mark.parametrize("host", [
    "http://user:private@127.0.0.1/local-models",
    "http://127.0.0.1/local-models?token=private",
    "http://127.0.0.1/local-models#private",
    "http://127.0.0.1:0/local-models",
    "http://127.0.0.1:1/local-models",
    "http://127.0.0.1:/local-models",
    "http://127.0.0.1/local-\nmodels",
])
def test_research_endpoint_validation_sees_original_components(
    typed_candidate, wire_server, host,
):
    port, requests, _behaviour = wire_server
    client = ModelitoChatClient(host=host, port=port, typed_inference=True)
    with pytest.raises(ValueError) as error:
        client.chat(model="test", messages=[{"role": "user", "content": "M"}], options={})
    assert "private" not in str(error.value)
    assert requests == []


@pytest.mark.parametrize("port", [True, "1234", 0, 65536])
def test_typed_separate_port_is_validated_before_inference(typed_candidate, port):
    with pytest.raises(ValueError, match="endpoint port"):
        ModelitoChatClient(host="http://127.0.0.1/local-models", port=port, typed_inference=True)


@pytest.mark.parametrize("template", [
    "http://user:private@127.0.0.1:{port}",
    "http://127.0.0.1:{port}?token=private",
    "http://127.0.0.1:{port}#private",
    "ftp://127.0.0.1:{port}",
    "http://127.0.0.1:0", "http://:1234",
])
def test_typed_endpoint_never_discards_significant_components(
    typed_candidate, wire_server, template,
):
    port, requests, _behaviour = wire_server
    client = Client(template.format(port=port), typed_inference=True)
    with pytest.raises(ValueError) as error:
        client.chat(model="test", messages=[{"role": "user", "content": "M"}])
    assert "private" not in str(error.value)
    assert requests == []


@pytest.mark.parametrize("raw_url", [
    "http://127.0.0.1:/proxy",
    "http://127.0.0.1/pro\nxy",
])
def test_desktop_rejects_original_endpoint_rejected_by_modelito(
    typed_candidate, wire_server, raw_url,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M")
    direct = modelito.Client(provider=modelito.OllamaProvider(
        host=raw_url, port=port, model="test"))
    with pytest.raises(ValueError, match="endpoint"):
        direct.chat([modelito.Message(role="user", content="act")],
                    options=modelito.ChatOptions())
    _desktop_config(port)
    config.set_temporary("llm", "url", raw_url)
    connector = OllamaConnector(typed_inference=True)
    with pytest.raises(LLMRequestError, match="endpoint"):
        connector.send_prompt_to_llm_sync(1, user_text="act", game_state={})
    assert requests == []


def test_typed_ipv6_and_proxy_prefix_preserve_separate_port(typed_candidate, monkeypatch):
    captured = {}
    monkeypatch.setattr("llm.chat.OllamaProvider", lambda **kwargs: captured.update(kwargs))
    client = Client("http://[::1]/proxy/", port=11434, typed_inference=True)
    client._prepare("test", [], None)
    assert captured["host"] == "http://[::1]/proxy"
    assert captured["port"] == 11434


def test_typed_streaming_is_explicitly_deferred(typed_candidate, wire_server):
    port, requests, _behaviour = wire_server
    client = Client(f"http://127.0.0.1:{port}", typed_inference=True)
    with pytest.raises(NotImplementedError, match="streaming"):
        client.chat(model="test", messages=[], stream=True)
    with pytest.raises(NotImplementedError, match="streaming"):
        list(client.stream_text(model="test", messages=[]))
    assert requests == []


@pytest.mark.parametrize("independent", [False, True])
@pytest.mark.parametrize("augmented", [False, True])
@pytest.mark.parametrize("answer,command", [
    (" \nm \t", "M"), ("There are two players. I should consider the situation.\n", "ERR"),
])
def test_desktop_typed_turn_preserves_context_modes_parser_and_v2_export(
    typed_candidate, wire_server, monkeypatch, tmp_path, independent, augmented, answer, command,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed(answer)
    _desktop_config(port, independent=independent, augmented=augmented)
    board, callbacks, _history = _build_board(
        monkeypatch, overrides={("game", "turns_per_round"): 1},
    )
    connector = OllamaConnector(
        typed_inference=True, capture_reasoning=True, capture_diagnostics=True,
    )
    board.ollama_connector = connector
    monkeypatch.setattr("game.game_board.random.sample", lambda seq, _n: list(seq))
    parsed = []

    def record_parse(text):
        parsed.append(text)
        return parse_model_response(text)

    monkeypatch.setattr("game.bot.parse_model_response", record_parse)
    before = deepcopy(board.snapshot())
    board.submit_prompt_to_bot(1, "first")
    board.submit_prompt_to_bot(2, "second")
    _complete_scheduled_turn(callbacks, finalize_round=True)

    assert parsed == [answer.strip(), answer.strip()]
    plays = board.history_manager.games[0]["rounds"][0]["turns"][0]["plays"]
    assert [play["cmd"] for play in plays] == [command, command]
    assert [play["llm_response"] for play in plays] == [answer.strip(), answer.strip()]
    assert connector.client.last_response.text == answer
    assert connector.client.last_response.reasoning_text == "B"
    if command == "ERR":
        assert board.snapshot() == before
    sent = [payload["messages"] for path, payload in requests if path == "/api/chat"]
    assert len(sent) == 2
    assert any(message["role"] == "system" for message in sent[0]) is augmented
    assert ("[GAME_STATE]" in sent[0][-1]["content"]) is augmented
    assert sent[0][-1]["content"].endswith("first")
    assert sent[1][-1]["content"].endswith("second")
    assistants = [message["content"] for message in sent[1] if message["role"] == "assistant"]
    assert assistants == ([] if independent else [answer.strip()])
    path = tmp_path / "typed-session-v2.json"
    board.history_manager.save_session(path)
    payload = json.loads(path.read_text())
    validate_session_payload(payload)
    assert "reasoning" not in json.dumps(payload)


@pytest.mark.parametrize("num_predict", [None, 17, 16])
def test_desktop_configured_token_limit_preserves_native_alias(
    typed_candidate, wire_server, num_predict,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M")
    _desktop_config(port)
    config.set_temporary("llm", "max_tokens", 17)
    config.set_temporary("llm", "num_predict", num_predict)
    connector = OllamaConnector(typed_inference=True)
    if num_predict == 16:
        with pytest.raises(LLMRequestError):
            connector.send_prompt_to_llm_sync(1, user_text="act", game_state={})
        assert requests == []
        assert connector._get_history_ref(1) == []
    else:
        assert connector.send_prompt_to_llm_sync(1, user_text="act", game_state={}) == "M"
        assert len(requests) == 1
        assert requests[0][1]["options"]["num_predict"] == 17
        assert "max_tokens" not in requests[0][1]["options"]


@pytest.mark.parametrize("status,body", [
    ("incomplete", _completed("B", done_reason="length")),
    ("unknown", {"message": {"content": "B"}, "done": True}),
    ("no_answer", _completed("", "B")),
    ("tool_call", {
        "message": {"content": "B", "tool_calls": [{"function": {"name": "move", "arguments": {}}}]},
        "done": True, "done_reason": "stop",
    }),
])
def test_desktop_nonanswers_do_not_execute_retry_or_enter_history(
    typed_candidate, wire_server, status, body,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = body
    _desktop_config(port)
    connector = OllamaConnector(typed_inference=True, capture_diagnostics=True)
    with pytest.raises(LLMRequestError, match=f"status={status}"):
        connector.send_prompt_to_llm_sync(1, user_text="failed", game_state={})
    assert len(requests) == 1
    assert connector._get_history_ref(1) == []
    assert connector.client.last_response.status == status
    behaviour["body"] = _completed("S1")
    assert connector.send_prompt_to_llm_sync(1, user_text="recovered", game_state={}) == "S1"
    assert requests[1][1]["messages"] == [{"role": "user", "content": "recovered"}]


def test_desktop_timeout_retries_exactly_twice_and_rolls_back(
    typed_candidate, wire_server,
):
    port, requests, behaviour = wire_server
    # The total deadline includes connect and scheduling, not just the read.
    # Give the loopback server a realistic dispatch budget before stalling.
    behaviour.update(body=_completed(), delay=3.0)
    _desktop_config(port)
    config.set_temporary("llm", "timeout", 1.0)
    connector = OllamaConnector(typed_inference=True, capture_diagnostics=True)
    with pytest.raises(LLMTimeoutError) as error:
        connector.send_prompt_to_llm_sync(1, user_text="failed", game_state={})
    assert error.value.attempts == 2
    assert len(requests) == 2
    assert requests[0] == requests[1]
    assert connector._get_history_ref(1) == []
    assert connector.client.last_response is None


def test_desktop_presend_timeout_counts_attempts_without_wire_delivery(
    typed_candidate, wire_server, monkeypatch,
):
    port, requests, _behaviour = wire_server
    _desktop_config(port)
    connector = OllamaConnector(typed_inference=True, capture_diagnostics=True)
    attempts = []

    def fail_before_send(_self, **kwargs):
        attempts.append(deepcopy(kwargs))
        raise ModelitoTimeoutError("Connection deadline expired before sending.")

    monkeypatch.setattr(Client, "chat", fail_before_send)
    with pytest.raises(LLMTimeoutError) as error:
        connector.send_prompt_to_llm_sync(1, user_text="failed", game_state={})
    assert error.value.attempts == len(attempts) == 2
    assert attempts[0] == attempts[1]
    assert attempts[0]["messages"] == [{"role": "user", "content": "failed"}]
    assert requests == []
    assert connector._get_history_ref(1) == []
    assert connector.client.last_response is None


def test_typed_cancelled_round_restores_state_and_conversation(
    typed_candidate, wire_server, monkeypatch,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed()
    _desktop_config(port, independent=False)
    board, callbacks, _history = _build_board(
        monkeypatch, overrides={("game", "turns_per_round"): 2},
    )
    connector = OllamaConnector(typed_inference=True)
    board.ollama_connector = connector
    retained = connector.snapshot_histories()
    monkeypatch.setattr("game.game_board.random.sample", lambda seq, _n: list(seq))
    board.submit_prompt_to_bot(1, "first")
    board.submit_prompt_to_bot(2, "second")
    initial = deepcopy(board.snapshot())
    _complete_scheduled_turn(callbacks)
    assert len(requests) == 2
    assert connector.snapshot_histories() != retained

    board.cancel_current_round(board.get_bot_by_id(1), "test cancellation")

    assert connector.snapshot_histories() == retained
    assert board.snapshot() == initial
    assert board.history_manager.current_round is None
    assert board.history_manager.games[0]["rounds"][0]["status"] == "cancelled"


@pytest.mark.parametrize("answer,command", [
    (" \nm \t", "M"), ("<think>B</think>M", "ERR"),
])
def test_missing_reasoning_is_not_reconstructed_from_answer_text(
    typed_candidate, wire_server, answer, command,
):
    port, _requests, behaviour = wire_server
    behaviour["body"] = {
        "message": {"content": answer}, "done": True, "done_reason": "stop",
    }
    runtime = _runtime(port, prompt_augmentation=False)
    play = runtime.play(bot_id=1, human_prompt="act")
    assert play["normalized_command"] == command
    assert runtime.client.last_response.text == answer
    assert runtime.client.last_response.reasoning_text is None
    assert runtime.client.last_response.reasoning_status == "not_returned"
    assert play["response"]["text"] == answer
    assert verify_payload(runtime.session_payload()).valid


@pytest.mark.parametrize("privacy_mode", list(PrivacyMode))
@pytest.mark.parametrize("independent", [False, True])
@pytest.mark.parametrize("augmented", [False, True])
def test_research_preserves_exact_answer_contexts_and_v3_exports(
    typed_candidate, wire_server, privacy_mode, independent, augmented,
):
    port, requests, behaviour = wire_server
    answer, reasoning = " \nm \t", "reasoning-private-sentinel: B"
    behaviour["body"] = _completed(answer, reasoning)
    runtime = _runtime(
        port, independent_contexts=independent, prompt_augmentation=augmented,
        privacy_mode=privacy_mode,
    )
    runtime.start_round({1: "first", 2: "second"})
    plays = runtime.run_turn({1: "first", 2: "second"})
    assert [play["normalized_command"] for play in plays] == ["M", "M"]
    assert [play["attempts"] for play in plays] == [1, 1]
    if privacy_mode is PrivacyMode.FULL:
        assert runtime.client.last_response.text == answer
        assert runtime.client.last_response.reasoning_text == reasoning
    else:
        assert runtime.client.last_response is None
        assert runtime.client.capture_reasoning is False
        assert runtime.client.capture_diagnostics is False
    sent = [payload["messages"] for _path, payload in requests]
    assert len(sent) == 2
    assert all(message["role"] != "system" for message in sent[0])
    assert ("[GAME_STATE]" in sent[0][-1]["content"]) is augmented
    assert sent[0][-1]["content"].endswith("first")
    assistants = [message["content"] for message in sent[1] if message["role"] == "assistant"]
    assert assistants == ([] if independent else [answer])
    assert runtime._history(1)[-1]["content"] == answer
    payload = runtime.session_payload()
    validate_session_v3(payload)
    report = verify_payload(payload)
    assert report.valid
    assert report.state_equivalent_transitions == 2
    assert reasoning not in json.dumps(payload)
    if privacy_mode is PrivacyMode.FULL:
        assert [play["response"]["text"] for play in plays] == [answer, answer]
        assert report.verified_groundings == 2


@pytest.mark.parametrize("privacy_mode", [PrivacyMode.REDACTED, PrivacyMode.HASHED])
@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize("capture", [
    {"capture_reasoning": True}, {"capture_diagnostics": True},
    {"capture_reasoning": True, "capture_diagnostics": True},
])
def test_non_full_profiles_reject_conflicting_capture_before_inference(
    typed_candidate, wire_server, privacy_mode, direct, capture,
):
    port, requests, _behaviour = wire_server
    client = (
        Client(f"http://127.0.0.1:{port}", typed_inference=True, **capture)
        if direct else _research_client(port, **capture)
    )
    with pytest.raises(ValueError, match="require the full privacy profile"):
        MediatedGameRuntime(
            client=client, initial_state=initial_state(),
            rules=rules(), privacy_mode=privacy_mode,
        )
    assert requests == []


def test_capture_policy_is_read_only_and_retained_results_cannot_enter_hashed_runtime(
    typed_candidate, wire_server,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed("M", "private-reasoning")
    client = _research_client(port, capture_reasoning=True, capture_diagnostics=True)
    client.chat(model="test", messages=[{"role": "user", "content": "act"}], options={})
    assert client.last_response.reasoning_text == "private-reasoning"
    for target in (client, client._client):
        for name in ("capture_reasoning", "capture_diagnostics"):
            with pytest.raises(AttributeError):
                setattr(target, name, False)
    with pytest.raises(ValueError, match="require the full privacy profile"):
        MediatedGameRuntime(
            client=client, initial_state=initial_state(), rules=rules(),
            privacy_mode=PrivacyMode.HASHED,
        )
    assert len(requests) == 1


@pytest.mark.parametrize("body,error_type", [
    (_completed("B", done_reason="length"), "ModelResponseNotExecutable"),
    (_completed("B", model="different-model"), "ModelitoBadResponseError"),
    (_completed("B", done=False), "ModelitoBadResponseError"),
])
def test_research_retries_failures_without_committing_answer_or_reasoning(
    typed_candidate, wire_server, body, error_type,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = body
    runtime = _runtime(port, prompt_augmentation=False)
    before = deepcopy(runtime.state)
    play = runtime.play(bot_id=1, human_prompt="failed")
    assert play["status"] == "invocation-error"
    assert play["normalized_command"] == "ERR"
    assert play["attempts"] == len(requests) == 2
    assert requests[0] == requests[1]
    assert play["error"]["type"] == error_type
    assert runtime._history(1) == []
    assert runtime.state == before
    assert verify_payload(runtime.session_payload()).valid


def test_failed_request_clears_previous_opted_in_diagnostic(
    typed_candidate, wire_server,
):
    port, requests, behaviour = wire_server
    behaviour["body"] = _completed()
    client = _research_client(port, capture_reasoning=True, capture_diagnostics=True)
    client.chat(model="test", messages=[{"role": "user", "content": "first"}], options={})
    assert client.last_response is not None
    behaviour["body"] = "not JSON"
    with pytest.raises(LLMProviderError):
        client.chat(model="test", messages=[{"role": "user", "content": "failed"}], options={})
    assert len(requests) == 2
    assert client.last_response is None
