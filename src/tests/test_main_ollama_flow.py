from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace


def _load_main_module(monkeypatch):
    fake_window = SimpleNamespace(
        size=(1280, 720),
        bind=lambda *args, **kwargs: None,
        unbind=lambda *args, **kwargs: None,
    )
    monkeypatch.setattr("kivy.lang.Builder.load_file", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("util.paths.register_kivy_resource_paths", lambda: None)
    monkeypatch.setattr("kivy.core.window.Window", fake_window, raising=False)
    monkeypatch.setattr("kivymd.theming.Window", fake_window, raising=False)

    if "main" in sys.modules:
        return importlib.reload(sys.modules["main"])
    return importlib.import_module("main")


def _startup_setup_fixture(monkeypatch):
    module = _load_main_module(monkeypatch)
    app = module.BatLLM()
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "modelito")
    endpoint = {"value": "http://localhost:11434"}
    monkeypatch.setattr(module.installation, "installation_target", lambda _: endpoint["value"])
    confirmations, setups, legacy, alerts = [], [], [], []
    screen = SimpleNamespace(status_text="", _run_in_thread=lambda _: None)
    root = SimpleNamespace(current="home", get_screen=lambda _: screen)
    monkeypatch.setattr(app, "root", root)
    monkeypatch.setattr(module, "show_confirmation_dialog",
                        lambda *args: confirmations.append(args))
    monkeypatch.setattr(module.installation_dialog, "request_setup",
                        lambda owner, **kwargs: setups.append((owner, kwargs)))
    monkeypatch.setattr(app, "_lifecycle_alert", lambda *args: alerts.append(args))
    return app, endpoint, root, screen, confirmations, setups, legacy, alerts


def test_startup_installation_selection_opens_existing_setup_once(monkeypatch):
    app, endpoint, root, screen, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    app._offer_startup_installation()
    assert not setups and not legacy and root.current == "home"
    assert "No install yet." in confirmations[0][1]
    assert 400 + 20 * max(map(len, confirmations[0][1].splitlines())) <= 800
    confirmations[0][2]()
    confirmations[0][2]()
    assert not legacy and len(setups) == 1
    owner, args = setups[0]
    assert owner is screen and root.current == "ollama_config"
    assert args["get_endpoint"]() == endpoint["value"]
    assert args["context_current"]()
    root.current = "settings"
    assert not args["context_current"]()


def test_startup_installation_consent_rejects_changed_endpoint(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    app._offer_startup_installation()
    endpoint["value"] = "http://localhost:11435"
    confirmations[0][2]()
    assert not setups and not legacy


def test_startup_installation_consent_rejects_changed_selector(monkeypatch):
    app, _, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    app._offer_startup_installation()
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
    confirmations[0][2]()
    assert not setups and not legacy


def test_candidate_lifecycle_missing_cli_uses_independent_setup_selection(monkeypatch):
    app, _, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    current = {"value": True}
    monkeypatch.setattr(app, "_candidate_lifecycle_current", lambda *args: current["value"])
    request = SimpleNamespace(target=SimpleNamespace(endpoint="http://localhost:11434"))
    state = SimpleNamespace(
        inspection=SimpleNamespace(verified_runtime=False, reachable=False, failure=None),
        ownership=SimpleNamespace(failure=None), installed=False,
    )
    app._handle_candidate_startup_state(request, state, 1, object())
    assert len(confirmations) == 1 and not setups and not legacy
    confirmations[0][2]()
    assert len(setups) == 1 and not legacy
    assert setups[0][1]["context_current"]()
    current["value"] = False
    assert not setups[0][1]["context_current"]()


def test_startup_installation_invalid_selector_never_falls_back(monkeypatch):
    app, _, _, _, confirmations, setups, legacy, alerts = _startup_setup_fixture(monkeypatch)
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "invalid")
    app._offer_startup_installation()
    assert alerts and not confirmations and not setups and not legacy


def test_candidate_startup_remote_never_offers_local_setup(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, alerts = _startup_setup_fixture(monkeypatch)
    endpoint["value"] = "http://remote.example:11434"
    monkeypatch.setattr(app, "_candidate_lifecycle_current", lambda *args: True)
    request = SimpleNamespace(target=SimpleNamespace(endpoint=endpoint["value"]))
    state = SimpleNamespace(
        inspection=SimpleNamespace(verified_runtime=False, reachable=False, failure=None),
        ownership=SimpleNamespace(failure=None), installed=False,
    )
    app._handle_candidate_startup_state(request, state, 1, object())
    assert alerts and not confirmations and not setups and not legacy
