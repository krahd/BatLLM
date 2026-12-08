"""Exercise Modelito's updated response contract through BatLLM's real adapter."""

from copy import deepcopy
import json

import pytest

from configs.app_config import config
from game.ollama_connector import LLMRequestError, OllamaConnector
from llm.chat import Client
from modelito.exceptions import ModelitoBadResponseError, ModelitoProviderError
from tests.test_adversarial_audit import wire_server


def _events(*messages):
    return "".join(json.dumps({"model": "test", **event}) + "\n" for event in messages)


@pytest.mark.parametrize("channel", [
    {"thinking": "This reasoning is not a game command."},
    {"tool_calls": [{"function": {"name": "inspect", "arguments": {}}}]},
])
def test_stream_ignores_non_text_channels_before_the_answer(wire_server, channel):
    port, requests, behaviour = wire_server
    behaviour["body"] = _events(
        {"message": {"role": "assistant", **channel}, "done": False},
        {"message": {"role": "assistant", "content": "M"}, "done": False},
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
    )
    messages = [{"role": "system", "content": "Return a game command."},
                {"role": "user", "content": "Advance."}]

    result = list(Client(f"http://127.0.0.1:{port}").stream_events(
        model="test", messages=messages, options={"num_predict": 8}))

    assert [event.text for event in result if event.kind == "answer_delta"] == ["M"]
    assert result[-1].response.status == ("tool_call" if "tool_calls" in channel else "completed")
    assert requests == [("/api/chat", {
        "model": "test", "messages": messages,
        "stream": True, "options": {"num_predict": 8},
    })]


@pytest.mark.parametrize("content", [None, 17])
@pytest.mark.parametrize("done", [False, True])
def test_reasoning_does_not_hide_explicitly_malformed_answer_text(
        wire_server, content, done):
    port, requests, behaviour = wire_server
    behaviour["body"] = _events({
        "message": {"thinking": "Reasoning", "content": content}, "done": done,
    })

    with pytest.raises(ModelitoBadResponseError):
        list(Client(f"http://127.0.0.1:{port}").stream_events(
            model="test", messages=[{"role": "user", "content": "Advance."}]))

    assert len(requests) == 1


@pytest.mark.parametrize("failure,expected_error", [
    ("provider", ModelitoProviderError),
    ("truncated", ModelitoBadResponseError),
])
def test_partial_stream_failure_never_becomes_a_successful_completion(
        wire_server, failure, expected_error):
    port, requests, behaviour = wire_server
    events = [{"message": {"content": "M"}, "done": False}]
    if failure == "provider":
        events.append({"error": "inference failed"})
    behaviour["body"] = _events(*events)
    client = Client(f"http://127.0.0.1:{port}")
    arguments = {"model": "test", "messages": [{"role": "user", "content": "Advance."}]}

    with client.stream_events(**arguments) as stream:
        assert next(stream).text == "M"
        with pytest.raises(expected_error):
            next(stream)
        assert stream.response is None

    # A failure must not trigger a second request or append fallback text.
    assert len(requests) == 1


@pytest.mark.parametrize("body,expected_error", [
    ({"error": "inference failed"}, ModelitoProviderError),
    ({"message": {"content": "M"}, "done": False}, ModelitoBadResponseError),
])
def test_gameplay_rolls_back_failed_real_provider_requests_and_can_recover(
        wire_server, body, expected_error):
    port, requests, behaviour = wire_server
    for key, value in (("url", "http://127.0.0.1"), ("port", port),
                       ("model", "test"), ("last_served_model", "test")):
        config.set("llm", key, value)
    config.set("game", "prompt_augmentation", False)
    config.set("game", "independent_contexts", True)
    connector = OllamaConnector()
    assert connector.send_prompt_to_llm_sync(1, user_text="First prompt", game_state={}) == "M"
    before_failure = deepcopy(connector._get_history_ref(1))

    behaviour["body"] = body
    with pytest.raises(LLMRequestError) as error:
        connector.send_prompt_to_llm_sync(1, user_text="Failed prompt", game_state={})
    assert isinstance(error.value.original_exception, expected_error)
    assert connector._get_history_ref(1) == before_failure

    behaviour["body"] = {"message": {"content": "S"}, "done": True, "done_reason": "stop"}
    assert connector.send_prompt_to_llm_sync(1, user_text="Recovery prompt", game_state={}) == "S"
    assert len(requests) == 3
    assert requests[-1][1]["messages"] == [
        *before_failure, {"role": "user", "content": "Recovery prompt"},
    ]
    assert connector._get_history_ref(1)[-1] == {"role": "assistant", "content": "S"}
