"""OpenAI desktop routing, consent and credential isolation with a fake server."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from modelito import _responses_transport
from modelito.exceptions import ModelitoProviderError

from configs.app_config import AppConfig, config
from game.ollama_connector import LLMRequestError
from llm import desktop_provider, mac_keychain
from llm.chat import Client
from tests.test_gameplay_deterministic import _build_board
from tests.test_hosted_modelito_candidate import KEY, MODEL, wire
from view.provider_panel import ProviderPanel


def _panel(monkeypatch):
    monkeypatch.setattr(desktop_provider.credentials, "api_key", "")
    panel = ProviderPanel()
    panel.ids = {name: SimpleNamespace(text=text) for name, text in (
        ("key", KEY), ("model", MODEL), ("provider", "OpenAI"))}
    return panel


@pytest.mark.parametrize("save", [True, False])
def test_settings_store_only_non_secret_preferences(monkeypatch, save):
    panel = _panel(monkeypatch)
    assert config.get("llm", "provider") == "ollama"
    assert panel.apply(config.set if save else config.set_temporary)
    config.save()
    saved = AppConfig(config._path)
    assert saved.get("llm", "provider") == ("openai" if save else "ollama")
    assert KEY not in config._path.read_text()
    assert KEY not in repr(config.as_dict())
    assert desktop_provider.credentials.api_key == KEY
    panel.ids.provider.text = "Ollama"
    panel.apply(config.set_temporary)
    assert not desktop_provider.credentials.api_key


def test_keychain_actions_are_explicit(monkeypatch):
    panel = _panel(monkeypatch)
    save = MagicMock()
    load = MagicMock(return_value="loaded-key")
    monkeypatch.setattr(mac_keychain, "save_key", save)
    monkeypatch.setattr(mac_keychain, "load_key", load)
    panel.apply(config.set)
    panel.refresh()
    save.assert_not_called()
    load.assert_not_called()
    panel.keychain(save=True)
    save.assert_called_once_with(KEY)
    panel.keychain(save=False)
    assert panel.ids.key.text == "loaded-key"
    assert desktop_provider.credentials.api_key == KEY


def test_test_connection_checks_exact_model_without_generating(monkeypatch):
    session = MagicMock()
    monkeypatch.setattr(desktop_provider.requests, "Session", lambda: session)
    conn = session.__enter__.return_value
    response = conn.get.return_value.__enter__.return_value
    response.status_code = 200
    response.json.return_value = {"id": MODEL}
    assert "Connected" in desktop_provider.check_model_access(MODEL, KEY)
    conn.get.assert_called_once_with("https://api.openai.com/v1/models/" + MODEL,
                                    headers={"Authorization": "Bearer " + KEY}, allow_redirects=False, timeout=10, stream=True)
    assert not conn.trust_env
    conn.post.assert_not_called()
    response.status_code = 401
    response.iter_content.return_value = [b"invalid"]
    assert "Access denied" in desktop_provider.check_model_access(MODEL, KEY)


def test_model_lookup_and_gameplay_share_safe_billing_details(monkeypatch):
    session = MagicMock()
    monkeypatch.setattr(desktop_provider.requests, "Session", lambda: session)
    response = session.__enter__.return_value.get.return_value.__enter__.return_value
    response.status_code = 429
    raw = json.dumps({"error": {"code": "project_spend_limit_exceeded", "message": KEY}}).encode()
    response.iter_content.return_value = [raw[:12], raw[12:]]
    detail = desktop_provider.check_model_access(MODEL, KEY)
    assert "project_spend_limit_exceeded" in detail and "spending limit" in detail and KEY not in detail
    response.iter_content.return_value = [raw, b" " * 8192]
    assert "did not identify" in desktop_provider.check_model_access(MODEL, KEY)


def _start_round(monkeypatch):
    panel = _panel(monkeypatch)
    board, scheduled, _ = _build_board(monkeypatch)
    # The running desktop originally selected Ollama and already has local history.
    board.ollama_connector._history_shared.append({"role": "user", "content": "local-only"})
    panel.apply(config.set_temporary)
    dialogs = []
    monkeypatch.setattr("game.game_board.show_confirmation_dialog",
                        lambda *args, **_: dialogs.append(args))
    monkeypatch.setattr("game.game_board.random.sample", lambda bots, _: list(bots))
    config.set_temporary("game", "independent_contexts", False)
    config.set_temporary("game", "prompt_augmentation", True)
    for bot in (1, 2):
        board.submit_prompt_to_bot(bot, f"move bot {bot}")
    scheduled.pop(0)(0)
    return board, scheduled, dialogs


def test_confirmed_desktop_moves_reach_responses_and_save(monkeypatch, tmp_path):
    with wire(_responses_transport, monkeypatch, answer=" M ") as calls:
        board, scheduled, dialogs = _start_round(monkeypatch)
        bot = board.bots[0]
        position = (bot.x, bot.y)
        assert len(dialogs) == 1 and calls == []
        assert "charge" in dialogs[0][1] and MODEL in dialogs[0][1]
        dialogs[0][2]()
        scheduled.pop(0)(0)
        assert (bot.x, bot.y) != position and bot.last_cmd == "M"
        assert len(calls) == 1 and len(dialogs) == 2
        path, header, payload = calls[0]
        assert path == "/v1/responses" and header == "Bearer " + KEY
        assert payload["model"] == MODEL and payload["store"] is False and payload["max_output_tokens"] == 256
        assert "[GAME_STATE]" in str(payload) and "move bot 1" in str(payload)
        assert "local-only" not in str(payload) and KEY not in str(payload)
        dialogs[1][2]()
        scheduled.pop(0)(0)
        assert len(calls) == 2 and "move bot 1" in str(calls[1][2])
    dest = tmp_path / "game.json"
    board.history_manager.save_session(dest)
    assert KEY not in dest.read_text()
    session = json.loads(dest.read_text())
    assert session["llm_metadata"]["configured_model"] == MODEL
    rd = session["games"][0]["rounds"][0]
    assert rd["inference"] == {"provider": "openai", "model": MODEL}
    assert [play["cmd"] for play in rd["turns"][0]["plays"]] == ["M", "M"]
    assert config.get("llm", "last_served_model") != MODEL


@pytest.mark.parametrize("action", ["cancel", "new_game", "change_model", "clear_key"])
def test_unapproved_and_stale_moves_send_nothing(monkeypatch, action):
    with wire(_responses_transport, monkeypatch) as calls:
        board, _, dialogs = _start_round(monkeypatch)
        with pytest.raises(LLMRequestError, match="Confirm"):
            board.ollama_connector.send_prompt_to_llm_sync(1, user_text="unapproved", game_state={})
        if action == "cancel":
            dialogs[0][3]()
        else:
            if action == "new_game":
                board.start_new_game()
            elif action == "change_model":
                config.set_temporary("llm", "openai_model", "different")
            else:
                desktop_provider.credentials.api_key = ""
            dialogs[0][2]()
        assert calls == []


@pytest.mark.parametrize("status", [401, 404, 429])
def test_hosted_error_is_one_attempt_without_secrets_or_fallback(monkeypatch, status):
    with wire(_responses_transport, monkeypatch, status=status, answer=KEY) as calls:
        board, scheduled, dialogs = _start_round(monkeypatch)
        dialogs[0][2]()
        scheduled.pop(0)(0)
        assert len(calls) == 1 and board.bots[0].last_cmd == "ERR"
        assert f"HTTP {status}" in board.bots[0].last_llm_response
        assert KEY not in board.bots[0].last_llm_response
        assert "move bot 1" not in repr(board.ollama_connector.snapshot_histories())


@pytest.mark.parametrize(("code", "message"), [
    ("rate_limit_exceeded", "Temporary rate limit"),
    ("insufficient_quota", "available credits and spending limits"),
    ("credit_balance_exhausted", "Prepaid credits are exhausted"),
    ("billing_hard_limit_reached", "billing spending limit"),
    ("project_spend_limit_exceeded", "project spending limit"),
    ("api_key_spend_limit_exceeded", "API key spending limit"),
    (KEY, "did not identify"),
])
def test_error_reaches_player_and_saved_play(monkeypatch, tmp_path, code, message):
    with wire(_responses_transport, monkeypatch, status=429, error={"code": code, "message": KEY}) as calls:
        board, scheduled, dialogs = _start_round(monkeypatch)
        visible = []
        monkeypatch.setattr(board, "add_text_to_home_screen_cmd_history",
                            lambda bot, text: visible.append((bot, text)))
        bot = board.bots[0]
        before = (bot.x, bot.y)
        dialogs[0][2]()
        scheduled.pop(0)(0)
        assert len(calls) == 1 and before == (bot.x, bot.y)
        assert any(b == bot.id and "ERR" in text and message in text for b, text in visible)
        assert KEY not in repr(visible)
        # A saved turn contains one play from each bot.
        dialogs[1][2]()
        scheduled.pop(0)(0)
        assert len(calls) == 2
        dest = tmp_path / "failed.json"
        board.history_manager.save_session(dest)
        play = json.loads(dest.read_text())["games"][0]["rounds"][0]["turns"][0]["plays"][0]
        assert play["cmd"] == "ERR" and message in play["llm_response"]
        if code != KEY:
            assert code in play["llm_response"]
        assert KEY not in dest.read_text()


def test_different_returned_model_explains_how_to_fix_settings(monkeypatch):
    with wire(_responses_transport, monkeypatch, response_model="another-model") as calls:
        board, scheduled, dialogs = _start_round(monkeypatch)
        dialogs[0][2]()
        scheduled.pop(0)(0)
        assert len(calls) == 1 and board.bots[0].last_cmd == "ERR"
        assert "exact dated model" in board.bots[0].last_llm_response


def test_reopened_openai_profile_requires_a_key_before_round_start(monkeypatch):
    config.set("llm", "provider", "openai")
    monkeypatch.setattr(desktop_provider.credentials, "api_key", "")
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-key")
    board, scheduled, _ = _build_board(monkeypatch)
    alerts = []
    monkeypatch.setattr("game.game_board.show_fading_alert", lambda title, msg: alerts.append(title))
    assert board.submit_prompt_to_bot(1, "draft") is False
    assert not scheduled and board.current_round == 0
    assert not board.bots[0].ready_for_next_round
    assert alerts == ["OpenAI settings"]

@pytest.mark.parametrize("status", [200, 429])
def test_desktop_approval_is_consumed_even_on_provider_failure(monkeypatch, status):
    selected = desktop_provider.gameplay_client(MODEL, KEY, consent=True)
    options = selected.hosted_invocation["options"]
    messages = [{"role": "user", "content": "M"}]
    with wire(_responses_transport, monkeypatch, status=status) as calls:
        # Rejected settings have not sent a request or used the approval.
        with pytest.raises(ValueError, match="explicitly consented"):
            selected.chat(model="different", messages=messages, options=options)
        assert not calls
        if status == 200:
            assert selected.chat(model=MODEL, messages=messages, options=options).text.strip() == "M"
        else:
            with pytest.raises(ModelitoProviderError):
                selected.chat(model=MODEL, messages=messages, options=options)
        with pytest.raises(RuntimeError, match="approval has already been used"):
            selected.chat(model=MODEL, messages=messages, options=options)
        assert len(calls) == 1
        # Fresh per-move consent creates a separate, usable approval.
        fresh = desktop_provider.gameplay_client(MODEL, KEY, consent=True)
        if status == 200:
            assert fresh.chat(model=MODEL, messages=messages, options=options).text.strip() == "M"
        else:
            with pytest.raises(ModelitoProviderError):
                fresh.chat(model=MODEL, messages=messages, options=options)
        assert len(calls) == 2


def test_concurrent_reuse_of_desktop_approval_sends_one_request(monkeypatch):
    selected = desktop_provider.gameplay_client(MODEL, KEY, consent=True)
    options = selected.hosted_invocation["options"]
    gate = Barrier(2)

    def attempt():
        gate.wait(timeout=5)
        try:
            return selected.chat(model=MODEL, messages=[{"role": "user", "content": "M"}],
                                 options=options).text.strip()
        except RuntimeError as exc:
            return str(exc)

    with wire(_responses_transport, monkeypatch) as calls:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(attempt) for _ in range(2)]
            results = [future.result(timeout=10) for future in futures]
        assert sorted(results) == ["M", "This OpenAI move approval has already been used."]
        assert len(calls) == 1


def test_research_client_retains_explicit_multi_play_consent(monkeypatch):
    selected = Client.for_openai_responses(model=MODEL, api_key=KEY, timeout=3,
                                          max_output_tokens=100, consent=True)
    options = selected.hosted_invocation["options"]
    with wire(_responses_transport, monkeypatch) as calls:
        for _ in range(2):
            assert selected.chat(model=MODEL, messages=[{"role": "user", "content": "M"}],
                                 options=options).text.strip() == "M"
        assert len(calls) == 2
