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


def test_startup_prompts_install_when_ollama_missing(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    prompted = {"install": False}

    monkeypatch.setattr(
        main_module.ollama_service,
        "inspect_service_state",
        lambda: {"installed": False, "running": False},
    )
    monkeypatch.setattr(
        app,
        "_prompt_to_install_ollama",
        lambda: prompted.__setitem__("install", True),
    )

    monkeypatch.setattr(app, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr(main_module.Clock, "schedule_once", lambda fn, _dt: fn(0))
    app._run_startup_ollama_flow()

    assert prompted["install"] is True


def test_startup_auto_starts_ollama_when_enabled(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    started = {"value": False}
    prompted = {"value": False}

    monkeypatch.setattr(
        main_module.config,
        "get",
        lambda section, key: True if (section, key) == ("ui", "auto_start_ollama") else None,
    )
    monkeypatch.setattr(
        app,
        "_start_ollama_in_background",
        lambda: started.__setitem__("value", True),
    )
    monkeypatch.setattr(
        app,
        "_prompt_to_start_ollama",
        lambda _model="": prompted.__setitem__("value", True),
    )

    app._handle_startup_ollama_state(
        {"installed": True, "running": False, "startup_model": "mistral-small:latest"}
    )

    assert started["value"] is True
    assert prompted["value"] is False


def test_startup_prompts_start_when_auto_start_disabled(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    started = {"value": False}
    prompted = {"value": False}

    monkeypatch.setattr(
        main_module.config,
        "get",
        lambda section, key: False if (section, key) == ("ui", "auto_start_ollama") else None,
    )
    monkeypatch.setattr(
        app,
        "_start_ollama_in_background",
        lambda: started.__setitem__("value", True),
    )
    monkeypatch.setattr(
        app,
        "_prompt_to_start_ollama",
        lambda _model="": prompted.__setitem__("value", True),
    )

    app._handle_startup_ollama_state(
        {"installed": True, "running": False, "startup_model": "mistral-small:latest"}
    )

    assert started["value"] is False
    assert prompted["value"] is True


def test_prompt_to_start_includes_startup_model(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    captured = {}

    monkeypatch.setattr(
        main_module,
        "show_confirmation_dialog",
        lambda title, message, on_confirm, on_cancel=None: captured.update(
            {"title": title, "message": message}
        ),
    )

    app._prompt_to_start_ollama("mistral-small:latest")

    assert captured["title"] == "Start Ollama"
    assert "BatLLM will warm: mistral-small:latest" in captured["message"]


def test_install_background_flow_rechecks_startup_when_install_completes(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    handled = []
    refreshed = {"value": False}
    alerts = []

    monkeypatch.setattr(app, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr(main_module.Clock, "schedule_once", lambda callback, _dt=0: callback(0))
    monkeypatch.setattr(main_module.ollama_service, "install_service", lambda: (0, "installed"))
    monkeypatch.setattr(
        main_module.ollama_service,
        "inspect_service_state",
        lambda: {"installed": True, "running": False, "startup_model": "mistral-small:latest"},
    )
    monkeypatch.setattr(app, "_refresh_ollama_screen", lambda: refreshed.__setitem__("value", True))
    monkeypatch.setattr(app, "_handle_startup_ollama_state", lambda state: handled.append(state))
    monkeypatch.setattr(
        main_module,
        "show_fading_alert",
        lambda title, message, **_kwargs: alerts.append((title, message)),
    )

    app._install_ollama_in_background()

    assert refreshed["value"] is True
    assert handled == [{"installed": True, "running": False, "startup_model": "mistral-small:latest"}]
    assert alerts == [("Install Ollama", "installed")]


def test_on_stop_stops_ollama_when_enabled(monkeypatch) -> None:
    main_module = _load_main_module(monkeypatch)
    app = main_module.BatLLM()
    stopped = []

    monkeypatch.setattr(
        main_module.config,
        "get",
        lambda section, key: True if (section, key) == ("ui", "stop_ollama_on_exit") else None,
    )
    monkeypatch.setattr(
        main_module.ollama_service,
        "stop_service",
        lambda verbose=False: stopped.append(verbose) or 0,
    )

    app.on_stop()

    assert stopped == [False]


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
    monkeypatch.setattr(app, "_install_ollama_in_background", lambda: legacy.append("legacy"))
    monkeypatch.setattr(app, "_lifecycle_alert", lambda *args: alerts.append(args))
    return app, endpoint, root, screen, confirmations, setups, legacy, alerts


def test_startup_installation_selection_opens_existing_setup_once(monkeypatch):
    app, endpoint, root, screen, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    app._prompt_to_install_ollama()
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
    app._prompt_to_install_ollama()
    endpoint["value"] = "http://localhost:11435"
    confirmations[0][2]()
    assert not setups and not legacy


def test_startup_installation_consent_rejects_changed_selector(monkeypatch):
    app, _, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
    app._prompt_to_install_ollama()
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "modelito")
    confirmations[0][2]()
    assert not setups and not legacy


def test_candidate_lifecycle_missing_cli_uses_independent_setup_selection(monkeypatch):
    app, _, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    current = {"value": True}
    monkeypatch.setattr(app, "_candidate_lifecycle_current", lambda *args: current["value"])
    monkeypatch.setattr(app, "_install_candidate_ollama_in_background",
                        lambda request: legacy.append(request))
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
    app._prompt_to_install_ollama()
    assert alerts and not confirmations and not setups and not legacy


def test_reachable_remote_without_local_cli_never_prompts(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, alerts = _startup_setup_fixture(monkeypatch)
    endpoint["value"] = "http://remote.example:11434"
    app._handle_startup_ollama_state({"running": True, "installed": False})
    assert not confirmations and not setups and not legacy and not alerts


def test_unreachable_remote_never_offers_local_install_or_start(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, alerts = _startup_setup_fixture(monkeypatch)
    endpoint["value"] = "http://remote.example:11434"
    started = []
    monkeypatch.setattr(app, "_start_ollama_in_background", lambda: started.append(True))
    for selector in ("legacy", "modelito"):
        monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", selector)
        for installed in (False, True):
            app._handle_startup_ollama_state({"running": False, "installed": installed})
        app._prompt_to_install_ollama()
        app._prompt_to_start_ollama()
    assert len(alerts) == 8
    assert not confirmations and not setups and not legacy and not started


def test_legacy_install_consent_is_endpoint_bound_and_single_use(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
    app._prompt_to_install_ollama()
    endpoint["value"] = "http://localhost:11435"
    confirmations[-1][2]()
    assert not legacy
    app._prompt_to_install_ollama()
    confirmations[-1][2]()
    confirmations[-1][2]()
    assert legacy == ["legacy"] and not setups


def test_start_consent_rejects_endpoint_selection_and_exit_changes(monkeypatch):
    app, endpoint, _, _, confirmations, _, _, _ = _startup_setup_fixture(monkeypatch)
    started = []
    monkeypatch.setattr(app, "_start_ollama_in_background", lambda: started.append(True))
    app._prompt_to_start_ollama()
    endpoint["value"] = "http://localhost:11435"
    confirmations[-1][2]()
    app._prompt_to_start_ollama()
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
    confirmations[-1][2]()
    app._prompt_to_start_ollama()
    app._lifecycle_closing = True
    confirmations[-1][2]()
    assert not started


def test_start_consent_is_single_use(monkeypatch):
    app, _, _, _, confirmations, _, _, _ = _startup_setup_fixture(monkeypatch)
    started = []
    monkeypatch.setattr(app, "_start_ollama_in_background", lambda: started.append(True))
    app._prompt_to_start_ollama()
    confirmations[-1][2]()
    confirmations[-1][2]()
    assert started == [True]


def test_legacy_startup_discards_observation_after_endpoint_change(monkeypatch):
    app, endpoint, _, _, confirmations, setups, legacy, _ = _startup_setup_fixture(monkeypatch)
    module = sys.modules["main"]
    monkeypatch.setenv("BATLLM_LIFECYCLE_BACKEND", "legacy")
    callbacks = []
    monkeypatch.setattr(app, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr(module.Clock, "schedule_once", lambda fn, _dt: callbacks.append(fn))
    monkeypatch.setattr(module.ollama_service, "inspect_service_state",
                        lambda: {"installed": False, "running": False})
    app._run_startup_ollama_flow()
    assert len(callbacks) == 1
    endpoint["value"] = "http://localhost:11435"
    callbacks[0](0)
    assert not confirmations and not setups and not legacy


def test_queued_legacy_start_and_install_retire_before_side_effect(monkeypatch):
    app, endpoint, _, _, _, _, _, _ = _startup_setup_fixture(monkeypatch)
    module = sys.modules["main"]
    monkeypatch.setenv("BATLLM_LIFECYCLE_BACKEND", "legacy")
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
    workers, side_effects = [], []
    monkeypatch.setattr(app, "_run_in_thread", workers.append)
    monkeypatch.setattr(module.ollama_service, "start_service",
                        lambda: side_effects.append("start"))
    monkeypatch.setattr(module.ollama_service, "install_service",
                        lambda: side_effects.append("install"))
    app._start_ollama_in_background()
    type(app)._install_ollama_in_background(app)
    assert len(workers) == 2
    endpoint["value"] = "http://remote.example:11434"
    for work in workers:
        work()
    assert not side_effects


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
