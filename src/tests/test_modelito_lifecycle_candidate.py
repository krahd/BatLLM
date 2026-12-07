"""Candidate lifecycle at application boundaries, without a real Ollama daemon."""

import errno
import logging
import os
import socket
import threading
import time
from dataclasses import replace
from importlib import import_module
from types import SimpleNamespace

import pytest
import yaml

from configs.app_config import config
from llm import lifecycle, service
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture(autouse=True)
def isolated_selection(monkeypatch, tmp_path):
    for name in ("LIFECYCLE", "READINESS", "DOWNLOAD"):
        monkeypatch.delenv(f"BATLLM_{name}_BACKEND", raising=False)
    monkeypatch.setenv("BATLLM_HOME", str(tmp_path / "application-state"))


@pytest.fixture
def candidate(monkeypatch):
    try:
        api = import_module("modelito.runtime")
    except ImportError:
        pytest.skip("Requires the explicitly installed Modelito lifecycle candidate")
    if not all(hasattr(api.RuntimeManager, name) for name in ("inspect_lifecycle", "inspect_ownership", "start", "stop")):
        pytest.skip("Requires the explicitly installed Modelito lifecycle candidate")
    monkeypatch.setenv("BATLLM_LIFECYCLE_BACKEND", "modelito")
    for name in ("start_detached_ollama_serve", "wait_until_ready", "run_ollama_command",
                 "_record_owned_server", "_ownership_path", "_management_client"):
        monkeypatch.setattr(service, name, lambda *a, **kw: pytest.fail("legacy lifecycle fallback"))
    return api


@pytest.fixture
def fake_runtime(candidate, monkeypatch):
    state = SimpleNamespace(calls=[], start="attached", stop="external_left_running",
                            cleanup="not_needed", failure=None, prepare_error=None,
                            reachable=True, protocol=True, ownership_failure=None,
                            receipt_status="absent", process_running=None, after_start=None,
                            after_prepare=None)

    class Runtime:
        def __init__(self, *, provider, endpoint, application_id, state_dir=None):
            assert provider == "ollama" and application_id == "batllm"
            self.endpoint = endpoint
            self.state_dir = state_dir
            state.calls.append(("construct", endpoint, state_dir))

        def inspect(self, model=None, *, timeout, cancellation):
            state.calls.append(("inspect", self.endpoint, timeout, cancellation))
            failure = None if state.protocol else candidate.RuntimeFailure(
                "connection", "Connection failed.", "Check the endpoint.")
            return candidate.RuntimeInspection(
                "ollama", self.endpoint, "batllm", model=model, reachable=state.reachable,
                verified_runtime=state.protocol, version="fixture" if state.protocol else None,
                failure=failure,
            )

        def inspect_ownership(self, *, timeout, cancellation):
            state.calls.append(("ownership", self.endpoint, timeout, cancellation))
            return candidate.RuntimeOwnership(
                "ollama", self.endpoint, "batllm", receipt_status=state.receipt_status,
                process_running=state.process_running, failure=state.ownership_failure,
            )

        def inspect_lifecycle(self, *, timeout, cancellation):
            return candidate.RuntimeLifecycleInspection(
                "ollama", self.endpoint, "batllm",
                self.inspect(timeout=timeout, cancellation=cancellation),
                self.inspect_ownership(timeout=timeout, cancellation=cancellation),
            )

        def start(self, *, timeout, cancellation, cleanup_timeout):
            state.calls.append(("start", self.endpoint, timeout, cleanup_timeout, cancellation))
            if state.after_start is not None:
                state.after_start()
            return candidate.RuntimeStartResult(
                "ollama", self.endpoint, "batllm", "operation", state.start,
                cleanup=state.cleanup, failure=state.failure,
            )

        def stop(self, *, timeout, cancellation):
            state.calls.append(("stop", self.endpoint, timeout, cancellation))
            return candidate.RuntimeStopResult(
                "ollama", self.endpoint, "batllm", state.stop,
                inspection=candidate.RuntimeInspection(
                    "ollama", self.endpoint, "batllm", reachable=state.reachable,
                    verified_runtime=state.protocol), failure=state.failure,
            )

        def prepare(self, model, *, timeout, cancellation):
            state.calls.append(("prepare", self.endpoint, model, timeout, cancellation))
            if state.after_prepare is not None:
                state.after_prepare()
            if state.prepare_error is not None:
                raise state.prepare_error
            return candidate.PreparedModel(
                "ollama", self.endpoint, "batllm", model,
                candidate.InstalledModel(model), "fixture",
            )

        def list_models(self, **_kwargs):
            pytest.fail("Lifecycle does not request an independent inventory")

    monkeypatch.setattr(candidate, "RuntimeManager", Runtime)
    monkeypatch.setattr(service, "ollama_installed", lambda: True)
    state.runtime = Runtime
    return state


def _llm(**changes):
    return {"url": "http://localhost", "port": 11434, "model": "configured",
            "last_served_model": "served", "warmup_timeout": 13.0, "timeout": 29.0,
            "model_timeouts": {"served": 41.0}, **changes}


def _request(tmp_path, **changes):
    return service.lifecycle_start_request(tmp_path / "config.yaml", llm=_llm(**changes))


def test_default_selection_is_independent_and_never_imports_candidate(monkeypatch):
    monkeypatch.setenv("BATLLM_DOWNLOAD_BACKEND", "modelito")
    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    monkeypatch.setattr(lifecycle, "_candidate_api", lambda: pytest.fail("candidate import"))
    assert service.lifecycle_backend() == "legacy"
    assert service.new_lifecycle_cancellation() is None
    with pytest.raises(ValueError, match="explicit Modelito lifecycle"):
        service.lifecycle_target(llm={})


@pytest.mark.parametrize("selected", ["", "auto", "MODELITO", True, []])
def test_invalid_selection_precedes_config_network_or_process_work(monkeypatch, selected):
    monkeypatch.setattr(service, "load_config_data", lambda *a: pytest.fail("configuration read"))
    monkeypatch.setattr(lifecycle, "_candidate_api", lambda: pytest.fail("candidate import"))
    with pytest.raises(ValueError, match="LIFECYCLE_BACKEND"):
        service.start_service(backend=selected)
    with pytest.raises(ValueError, match="LIFECYCLE_BACKEND"):
        service.stop_service(backend=selected)


def test_missing_api_is_explicit_without_fallback(monkeypatch):
    monkeypatch.setattr(lifecycle.importlib, "import_module",
                        lambda _name: (_ for _ in ()).throw(ImportError("missing")))
    monkeypatch.setattr(service, "start_detached_ollama_serve", lambda *a: pytest.fail("legacy fallback"))
    with pytest.raises(lifecycle.LifecycleCandidateUnavailable, match="No legacy fallback"):
        service.lifecycle_target(llm=_llm(), backend="modelito")


@pytest.mark.parametrize("url,port", [
    ("http://user:private@localhost", 11434), ("http://localhost/proxy?secret=yes", 11434),
    ("http://localhost#private", 11434), ("http://localhost:0", 11434),
    ("http://localhost:", 11434), ("http://localhost", False),
    ("http://localhost", 0), ("http://localhost", "11434"),
])
def test_raw_endpoint_preflight_cannot_erase_invalid_configuration(monkeypatch, url, port):
    monkeypatch.setattr(lifecycle, "_candidate_api", lambda: pytest.fail("candidate import"))
    with pytest.raises(ValueError, match="Lifecycle requires") as caught:
        service.lifecycle_target(llm=_llm(url=url, port=port), backend="modelito")
    assert "private" not in str(caught.value) and "secret" not in str(caught.value)


def test_request_captures_policy_and_private_child_without_creating_it(fake_runtime, tmp_path):
    settings = _llm()
    request = service.lifecycle_start_request(tmp_path / "custom.yaml", llm=settings)
    settings.update(model="changed", last_served_model="changed", port=22555)
    settings["model_timeouts"]["served"] = 99
    assert request.model == "served"
    assert request.configured_model == "configured"
    assert request.startup_timeout == 13.0 and request.model_timeout == 41.0
    assert request.target.endpoint == "http://localhost:11434"
    assert request.target.config_path == tmp_path / "custom.yaml"
    assert request.target.state_dir == tmp_path / "application-state" / "modelito-runtime"
    assert request.target.state_dir.is_absolute() and not request.target.state_dir.exists()
    assert fake_runtime.calls == []


@pytest.mark.parametrize("invalid", [True, "13", 0, -1, float("inf"), 10**1000])
def test_explicit_startup_timeout_is_strict(fake_runtime, tmp_path, invalid):
    with pytest.raises(ValueError, match="finite positive"):
        service.lifecycle_start_request(tmp_path / "config.yaml", llm=_llm(), warmup_timeout=invalid)
    assert fake_runtime.calls == []


@pytest.mark.parametrize("readiness_backend", ["legacy", "modelito"])
def test_start_preserves_independent_warmup_and_timeout_policy(fake_runtime, monkeypatch, tmp_path,
                                                             readiness_backend):
    monkeypatch.setenv("BATLLM_READINESS_BACKEND", readiness_backend)
    legacy = []
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: legacy.append((a, k)))
    request = _request(tmp_path)
    token = service.new_lifecycle_cancellation()
    result = service.start_candidate_service(request, cancellation=token)
    assert result.ok and result.preparation == "ready"
    start = next(call for call in fake_runtime.calls if call[0] == "start")
    assert start == ("start", request.target.endpoint, 13.0, 3.0, token)
    if readiness_backend == "legacy":
        assert legacy == [(("http://localhost", 11434, "served"), {"timeout": 41.0})]
        assert not any(call[0] == "prepare" for call in fake_runtime.calls)
    else:
        assert legacy == []
        assert ("prepare", request.target.endpoint, "served", 41.0, token) in fake_runtime.calls
    assert not request.target.config_path.exists()


def test_start_without_a_model_does_not_warm_or_change_preferences(fake_runtime, monkeypatch, tmp_path):
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: pytest.fail("warm-up"))
    result = service.start_candidate_service(_request(tmp_path, model="", last_served_model=""))
    assert result.ok and result.preparation == "not_requested"
    assert "no model was requested" in result.message
    assert [call[0] for call in fake_runtime.calls] == ["construct", "start"]


@pytest.mark.parametrize("disposition,cleanup", [("failed", "unknown"), ("cancelled", "stopped")])
def test_failed_start_preserves_cleanup_evidence_and_never_warms(fake_runtime, candidate, monkeypatch,
                                                              tmp_path, disposition, cleanup):
    fake_runtime.start, fake_runtime.cleanup = disposition, cleanup
    fake_runtime.failure = candidate.RuntimeFailure("launch", "Start failed.", "Inspect the endpoint.")
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: pytest.fail("warm-up"))
    result = service.start_candidate_service(_request(tmp_path))
    assert not result.ok and result.runtime.cleanup == cleanup
    assert ("unverified" if cleanup == "unknown" else "stopped during cleanup") in result.message


def test_preparation_failure_does_not_stop_the_established_service_or_save(fake_runtime, candidate,
                                                                        monkeypatch, tmp_path):
    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    fake_runtime.prepare_error = candidate.RuntimeOperationError("secret provider detail", code="timeout")
    result = service.start_candidate_service(_request(tmp_path))
    assert not result.ok and result.preparation == "failed"
    assert "secret" not in result.message
    assert "running" in result.message and "not saved" in result.message
    assert not any(call[0] == "stop" for call in fake_runtime.calls)


def test_cancellation_between_start_and_warmup_does_not_claim_server_shutdown(fake_runtime, tmp_path):
    token = service.new_lifecycle_cancellation()
    fake_runtime.after_start = token.cancel
    result = service.start_candidate_service(_request(tmp_path), cancellation=token)
    assert not result.ok and result.preparation == "cancelled"
    assert "left running" in result.message
    assert [call[0] for call in fake_runtime.calls] == ["construct", "start"]


def test_cancellation_during_legacy_preparation_retires_result_after_existing_deadline(fake_runtime,
                                                                                   monkeypatch, tmp_path):
    token = service.new_lifecycle_cancellation()
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: token.cancel())
    result = service.start_candidate_service(_request(tmp_path), cancellation=token)
    assert not result.ok and result.preparation == "cancelled"
    assert "server preparation status is unknown" in result.message


def test_inspection_does_not_treat_unknown_installation_as_missing(fake_runtime, candidate, monkeypatch, tmp_path):
    fake_runtime.reachable, fake_runtime.protocol = False, False
    fake_runtime.ownership_failure = candidate.RuntimeFailure(
        "unsupported_permissions", "Private state unsupported.", "Manage the service externally.")
    monkeypatch.setattr(service, "ollama_installed", lambda: pytest.fail("installation probe"))
    result = service.inspect_lifecycle(_request(tmp_path).target)
    assert result.installed is None
    assert result.ownership.failure.code == "unsupported_permissions"


def test_unreachable_supported_target_retains_separate_installation_probe(fake_runtime, monkeypatch, tmp_path):
    fake_runtime.reachable, fake_runtime.protocol = False, False
    monkeypatch.setattr(service, "ollama_installed", lambda: False)
    result = service.inspect_lifecycle(_request(tmp_path).target)
    assert result.installed is False
    assert [call[0] for call in fake_runtime.calls] == ["construct", "inspect", "ownership"]


@pytest.mark.parametrize("disposition,expected_code,phrase", [
    ("already_stopped", 0, "already stopped"),
    ("external_left_running", 2, "remains running"),
    ("ownership_unknown", 2, "Exclusive shutdown authority is unknown"),
    ("failed", 1, "was not stopped"),
    ("cancelled", 130, "was not stopped"),
])
def test_stop_dispositions_keep_truthful_messages_and_exit_codes(fake_runtime, tmp_path, disposition,
                                                               expected_code, phrase):
    fake_runtime.stop = disposition
    result = service.stop_candidate_service(_request(tmp_path).target)
    assert service.lifecycle_stop_code(result) == expected_code
    assert phrase in service.lifecycle_stop_message(result)
    if disposition != "already_stopped":
        assert "Ollama stopped" not in service.lifecycle_stop_message(result)


def test_unknown_stop_does_not_claim_an_unobserved_running_state(fake_runtime, tmp_path):
    fake_runtime.stop, fake_runtime.protocol = "ownership_unknown", None
    result = service.stop_candidate_service(_request(tmp_path).target)
    assert "its state is unknown" in service.lifecycle_stop_message(result)
    assert "remains running" not in service.lifecycle_stop_message(result)


def test_headless_start_uses_explicit_candidate_and_persists_only_success(fake_runtime, monkeypatch, tmp_path):
    monkeypatch.delenv("BATLLM_LIFECYCLE_BACKEND")
    path = tmp_path / "custom.yaml"
    settings = _llm(last_served_model="")
    path.write_text(yaml.safe_dump({"llm": settings}))
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: None)
    assert service.start_service(path, backend="modelito") == 0
    assert yaml.safe_load(path.read_text())["llm"]["last_served_model"] == "configured"


def test_headless_start_cannot_save_over_changed_target(fake_runtime, monkeypatch, tmp_path):
    path = tmp_path / "custom.yaml"
    path.write_text(yaml.safe_dump({"llm": _llm()}))
    changed = yaml.safe_dump({"llm": _llm(port=22444, last_served_model="newer")})
    monkeypatch.setattr(service, "preload_model", lambda *a, **k: path.write_text(changed))
    assert service.start_service(path) == 1
    assert path.read_text() == changed


def test_cli_stop_cannot_report_preserved_service_as_success(fake_runtime, tmp_path, capsys):
    path = tmp_path / "custom.yaml"
    path.write_text(yaml.safe_dump({"llm": _llm()}))
    assert service.main(["stop", "--config", str(path), "--lifecycle-backend", "modelito"]) == 2
    output = capsys.readouterr()
    assert "remains running" in output.err and output.out == ""


def test_cli_missing_candidate_reports_recoverable_error(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(lifecycle, "_candidate_api", lambda: (_ for _ in ()).throw(
        lifecycle.LifecycleCandidateUnavailable("Lifecycle API unavailable. No legacy fallback was used.")))
    assert service.main(["start", "--config", str(tmp_path / "config.yaml"),
                         "--lifecycle-backend", "modelito"]) == 1
    assert "No legacy fallback" in capsys.readouterr().err


def test_result_identity_mismatch_is_rejected_before_preparation(fake_runtime, candidate, tmp_path):
    original = fake_runtime.runtime.start

    def mismatched(self, **kwargs):
        return replace(original(self, **kwargs), endpoint="http://different:22444")

    fake_runtime.runtime.start = mismatched
    with pytest.raises(RuntimeError, match="incompatible lifecycle evidence"):
        service.start_candidate_service(_request(tmp_path))
    assert not any(call[0] == "prepare" for call in fake_runtime.calls)


def _configure(**changes):
    for key, value in _llm(**changes).items():
        config.set("llm", key, value)
    config.save()


def _screen(monkeypatch):
    screen = OllamaConfigScreen()
    workers, callbacks = [], []
    monkeypatch.setattr(screen, "_run_in_thread", workers.append)
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: callbacks.append(fn))
    monkeypatch.setattr(screen, "_append_log", lambda _message: None)
    monkeypatch.setattr(screen, "_set_status", lambda message: setattr(screen, "status_text", message))
    monkeypatch.setattr(screen, "_set_status_details", lambda message: setattr(screen, "status_details", message))
    monkeypatch.setattr(screen, "refresh_ollama_status", lambda: None)
    monkeypatch.setattr(screen, "refresh_local_models", lambda: None)
    monkeypatch.setattr(screen, "_run_ollama_helper", lambda *a: pytest.fail("legacy helper"))
    return screen, workers, callbacks


def _app(monkeypatch):
    from tests.test_main_ollama_flow import _load_main_module

    module = _load_main_module(monkeypatch)
    app = module.BatLLM()
    workers, callbacks, confirmations, alerts = [], [], [], []
    monkeypatch.setattr(app, "_run_in_thread", workers.append)
    monkeypatch.setattr(module.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))
    monkeypatch.setattr(module, "show_confirmation_dialog", lambda *a: confirmations.append(a))
    monkeypatch.setattr(module, "show_fading_alert", lambda *a, **k: alerts.append(a))
    monkeypatch.setattr(app, "_refresh_ollama_screen", lambda: None)
    monkeypatch.setattr(service, "inspect_service_state", lambda *a: pytest.fail("legacy inspection"))
    monkeypatch.setattr(service, "start_service", lambda *a, **k: pytest.fail("legacy startup"))
    monkeypatch.setattr(service, "stop_service", lambda *a, **k: pytest.fail("legacy shutdown"))
    return app, workers, callbacks, confirmations, alerts


def test_screen_start_freezes_target_model_timeout_and_config_destination(fake_runtime, monkeypatch):
    _configure()
    before = config._path.read_bytes()
    screen, workers, callbacks = _screen(monkeypatch)
    warmed = []
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: warmed.append((a, kw)))
    screen.start_ollama()
    config.set("llm", "port", 22555)
    config.set("llm", "last_served_model", "newer")
    config.set("llm", "model_timeouts", {"served": 99})
    workers[0]()
    assert warmed == [(("http://localhost", 11434, "served"), {"timeout": 41.0})]
    callbacks[0](0)
    assert config._path.read_bytes() == before
    assert config.get("llm", "last_served_model") == "newer"
    assert "configuration changed" in screen.status_text


def test_screen_start_saves_captured_model_only_after_successful_callback(fake_runtime, monkeypatch):
    _configure(last_served_model="")
    screen, workers, callbacks = _screen(monkeypatch)
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: None)
    screen.start_ollama()
    workers[0]()
    assert config.get("llm", "last_served_model") == ""
    callbacks[0](0)
    assert config.get("llm", "last_served_model") == "configured"
    assert yaml.safe_load(config._path.read_text())["llm"]["last_served_model"] == "configured"
    assert "warmed model 'configured'" in screen.status_text
    assert screen._managed_model_name is None


def test_screen_superseded_start_cancels_old_token_and_cannot_persist(fake_runtime, monkeypatch):
    _configure(last_served_model="")
    screen, workers, callbacks = _screen(monkeypatch)
    warmed = []
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: warmed.append(a[2]))
    screen.start_ollama()
    previous_token = screen._lifecycle_cancellation
    config.set("llm", "model", "newer")
    screen.start_ollama()
    assert previous_token.cancelled
    workers[0]()
    workers[1]()
    callbacks[1](0)
    callbacks[0](0)
    assert warmed == ["newer"]
    assert config.get("llm", "last_served_model") == "newer"


def test_screen_failed_preflight_retires_pending_start(fake_runtime, monkeypatch):
    _configure()
    screen, workers, callbacks = _screen(monkeypatch)
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: pytest.fail("cancelled warm-up"))
    screen.start_ollama()
    token = screen._lifecycle_cancellation
    config.set("llm", "url", "http://localhost?secret=value")
    screen.start_ollama()
    assert token.cancelled and len(workers) == 1
    workers[0]()
    callbacks[0](0)
    assert "Unable to start" in screen.status_text and "secret" not in screen.status_text


@pytest.mark.parametrize("disposition,phrase", [
    ("external_left_running", "remains running"),
    ("ownership_unknown", "Exclusive shutdown authority is unknown"),
    ("already_stopped", "already stopped"),
])
def test_screen_stop_uses_typed_disposition_not_helper_exit(fake_runtime, monkeypatch, disposition, phrase):
    _configure()
    screen, workers, callbacks = _screen(monkeypatch)
    fake_runtime.stop = disposition
    screen.stop_ollama()
    workers[0]()
    callbacks[0](0)
    assert phrase in screen.status_text
    assert phrase in screen.status_details


def test_stop_retires_pending_start_without_claiming_its_child_was_stopped(fake_runtime, monkeypatch):
    _configure()
    screen, workers, callbacks = _screen(monkeypatch)
    screen.start_ollama()
    token = screen._lifecycle_cancellation
    screen.stop_ollama()
    assert token.cancelled
    workers[0]()
    workers[1]()
    callbacks[0](0)
    callbacks[1](0)
    assert "remains running" in screen.status_text
    assert not any(call[0] == "prepare" for call in fake_runtime.calls)


def test_app_startup_does_not_warm_an_already_running_service(fake_runtime, monkeypatch):
    _configure()
    app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
    monkeypatch.setattr(service, "ollama_installed", lambda: pytest.fail("local CLI not needed"))
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: pytest.fail("implicit warm-up"))
    before = config._path.read_bytes()
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    assert confirmations == alerts == []
    assert [call[0] for call in fake_runtime.calls] == ["construct", "inspect", "ownership"]
    assert config._path.read_bytes() == before


def test_app_confirmation_is_bound_to_inspected_target_and_model(fake_runtime, monkeypatch):
    _configure()
    config.set("ui", "auto_start_ollama", False)
    fake_runtime.reachable, fake_runtime.protocol = False, False
    app, workers, callbacks, confirmations, _alerts = _app(monkeypatch)
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    assert len(confirmations) == 1 and len(workers) == 1
    assert "http://localhost:11434" in confirmations[0][1]
    assert "BatLLM will warm: served" in confirmations[0][1]
    config.set("llm", "port", 22666)
    confirmations[0][2]()
    assert len(workers) == 1  # A stale confirmation cannot start another target.


def test_app_auto_start_preserves_preferred_model_and_separate_warmup(fake_runtime, monkeypatch):
    _configure(last_served_model="")
    config.set("ui", "auto_start_ollama", True)
    fake_runtime.reachable, fake_runtime.protocol, fake_runtime.start = False, False, "started"
    app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
    warmed = []
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: warmed.append((a, kw)))
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    assert confirmations == [] and len(workers) == 2
    workers[1]()
    assert config.get("llm", "last_served_model") == ""
    callbacks[1](0)
    assert warmed == [(("http://localhost", 11434, "configured"), {"timeout": 29.0})]
    assert config.get("llm", "last_served_model") == "configured"
    assert alerts == []


def test_app_installation_remains_explicit_and_does_not_auto_launch_browser(fake_runtime, monkeypatch):
    _configure()
    fake_runtime.reachable, fake_runtime.protocol = False, False
    monkeypatch.setattr(service, "ollama_installed", lambda: False)
    app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
    installations = []
    monkeypatch.setattr(service, "install_service", lambda: installations.append(True) or (0, "Complete the installer."))
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    assert installations == [] and confirmations[0][0] == "Install Ollama"
    confirmations[0][2]()
    assert installations == []
    workers[1]()
    callbacks[1](0)
    assert installations == [True]
    assert "Complete the installer" in alerts[0][1]
    assert not any(call[0] == "start" for call in fake_runtime.calls)


def test_app_completed_installation_rechecks_then_preserves_start_confirmation(fake_runtime, monkeypatch):
    _configure()
    config.set("ui", "auto_start_ollama", False)
    fake_runtime.reachable, fake_runtime.protocol = False, False
    installed = []
    monkeypatch.setattr(service, "ollama_installed", lambda: bool(installed))
    monkeypatch.setattr(service, "install_service", lambda: installed.append(True) or (0, "Installed."))
    app, workers, callbacks, confirmations, _alerts = _app(monkeypatch)
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    confirmations[0][2]()
    workers[1]()
    callbacks[1](0)
    assert [item[0] for item in confirmations] == ["Install Ollama", "Start Ollama"]
    assert not any(call[0] == "start" for call in fake_runtime.calls)


def test_app_unsupported_platform_reports_recovery_without_install_or_start(fake_runtime, candidate, monkeypatch):
    _configure()
    config.set("ui", "auto_start_ollama", True)
    fake_runtime.reachable, fake_runtime.protocol = False, False
    fake_runtime.ownership_failure = candidate.RuntimeFailure(
        "unsupported_permissions", "Private lifecycle state cannot be verified.", "Manage the service externally.")
    app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
    app._run_startup_ollama_flow()
    workers[0]()
    callbacks[0](0)
    assert confirmations == [] and len(workers) == 1
    assert "Manage the service externally" in alerts[0][1]


def test_app_changed_model_retires_startup_inspection(fake_runtime, monkeypatch):
    _configure()
    fake_runtime.reachable, fake_runtime.protocol = False, False
    app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
    app._run_startup_ollama_flow()
    workers[0]()
    config.set("llm", "model", "changed")
    callbacks[0](0)
    assert confirmations == alerts == []


def test_app_unexpected_empty_start_error_remains_a_failure_message(fake_runtime, monkeypatch):
    _configure()
    before = config._path.read_bytes()
    app, workers, callbacks, _confirmations, alerts = _app(monkeypatch)
    monkeypatch.setattr(service, "start_candidate_service", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError()))
    app._start_ollama_in_background()
    workers[0]()
    callbacks[0](0)
    assert alerts == [("Start Ollama", "Ollama startup failed.")]
    assert config._path.read_bytes() == before


@pytest.mark.parametrize("should_stop", [False, True])
def test_app_quit_cancels_pending_start_and_reports_preserved_service(fake_runtime, monkeypatch, caplog, should_stop):
    _configure()
    config.set("ui", "stop_ollama_on_exit", should_stop)
    config.set("ui", "auto_stop_ollama", False)
    app, workers, callbacks, _confirmations, _alerts = _app(monkeypatch)
    app._start_ollama_in_background()
    token = app._lifecycle_cancellation
    with caplog.at_level(logging.INFO):
        app.on_stop()
    assert token.cancelled
    workers[0]()
    callbacks[0](0)
    assert not any(call[0] == "prepare" for call in fake_runtime.calls)
    assert any(call[0] == "stop" for call in fake_runtime.calls) is should_stop
    if should_stop:
        assert "remains running" in caplog.text


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    return import_module("configs.configurator")


def test_standalone_service_stop_reports_preservation_as_non_success(fake_runtime, editor):
    client = editor.OllamaClient("http://127.0.0.1", 22555)
    result = client.stop()
    assert result["ok"] is False and result["disposition"] == "external_left_running"
    assert result["endpoint"] == "http://127.0.0.1:22555"
    assert "remains running" in result["message"]


def test_standalone_visible_stop_remains_confirmed_model_unload(fake_runtime, editor, monkeypatch):
    actions, confirmations = [], []
    client = editor.OllamaClient("http://127.0.0.1", 22555)
    monkeypatch.setattr(service, "stop_model", lambda name, **kw: actions.append((name, kw)))
    monkeypatch.setattr(editor, "show_confirmation_dialog", lambda *a: confirmations.append(a))
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw: SimpleNamespace(start=target))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: fn(0))
    panel = SimpleNamespace(spinner=SimpleNamespace(text="shared"), output=SimpleNamespace(text=""), stop_fn=client.stop)
    editor.LocalModelsPanel.stop(panel)
    assert actions == [] and confirmations[0][0] == "Unload Model"
    confirmations[0][2]()
    assert actions == [("shared", {"url": "http://127.0.0.1", "port": 22555})]
    assert fake_runtime.calls == []


@pytest.mark.parametrize("raw_port", [False, 0, "11434"])
def test_standalone_candidate_stop_preserves_raw_config_preflight(fake_runtime, editor, raw_port):
    app = SimpleNamespace()
    editor.BatLLMConfigApp._update_ollama_from_cfg(app, {"llm": {"url": "http://localhost", "port": raw_port}})
    with pytest.raises(ValueError, match="Lifecycle requires"):
        app.ollama.stop()
    assert fake_runtime.calls == []


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
def test_actual_headless_attach_warmup_and_stop_preserve_external_server(candidate, monkeypatch, tmp_path):
    from tests.test_modelito_readiness_candidate import _wire

    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    monkeypatch.setattr("modelito.ollama_service._spawn_ollama_serve", lambda *a: pytest.fail("process launch"))
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: pytest.fail("legacy warm-up"))
    with _wire() as peer:
        path = tmp_path / "preferences.yaml"
        path.write_text(yaml.safe_dump({"llm": _llm(url="http://127.0.0.1", port=peer.port,
                                                   model="tiny", last_served_model="")}))
        assert service.start_service(path) == 0
        assert yaml.safe_load(path.read_text())["llm"]["last_served_model"] == "tiny"
        posts = [(path, body) for method, path, body in peer.requests if method == "POST"]
        assert posts == [("/api/generate", {"model": "tiny", "keep_alive": "30m", "stream": False})]
        assert service.stop_service(path) == 2
        assert candidate.RuntimeManager(provider="ollama", endpoint=f"http://127.0.0.1:{peer.port}",
                                        application_id="batllm").inspect().verified_runtime is True
        assert len([row for row in peer.requests if row[0] == "POST"]) == 1


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
@pytest.mark.parametrize("mode", ["missing", "remote", "ambiguous", "identity"])
def test_actual_start_preparation_failures_never_persist_or_download(candidate, monkeypatch, tmp_path, mode):
    from tests.test_modelito_readiness_candidate import _wire

    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    with _wire(mode) as peer:
        path = tmp_path / "preferences.yaml"
        path.write_text(yaml.safe_dump({"llm": _llm(url="http://127.0.0.1", port=peer.port,
                                                   model="tiny", last_served_model="")}))
        before = path.read_bytes()
        assert service.start_service(path) == 1
        assert path.read_bytes() == before
        posts = [row for row in peer.requests if row[0] == "POST"]
        assert len(posts) == (1 if mode == "identity" else 0)
        assert not any(row[1] in {"/api/pull", "/api/delete"} for row in peer.requests)


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
def test_actual_stalled_start_preparation_read_timeout_closes_without_retry(candidate, monkeypatch, tmp_path):
    from tests.test_modelito_readiness_candidate import (
        _timeout_on_preparation_read,
        _wire,
    )

    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    with _wire("stall") as peer:
        failures = _timeout_on_preparation_read(monkeypatch, peer)
        request = _request(tmp_path, url="http://127.0.0.1", port=peer.port,
                           model="tiny", last_served_model="", timeout=5, model_timeouts={})
        result = service.start_candidate_service(request)
        assert not result.ok and result.runtime.disposition == "attached"
        assert result.preparation == "failed"
        assert failures == [f"http://127.0.0.1:{peer.port}/api/generate"]
        assert peer.requests == [
            ("GET", "/api/version", None), ("GET", "/api/version", None),
            ("GET", "/api/tags", None),
            ("POST", "/api/generate", {"model": "tiny", "keep_alive": "30m", "stream": False}),
        ]
        assert peer.disconnected.wait(2)
        assert not request.target.config_path.exists()


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
def test_actual_stalled_start_preparation_honours_model_deadline(candidate, monkeypatch, tmp_path):
    from tests.test_modelito_readiness_candidate import _wire

    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    real_prepare = lifecycle.readiness.prepare_model
    failures = []

    def record_preparation_failure(*args, **kwargs):
        try:
            return real_prepare(*args, **kwargs)
        except candidate.RuntimeOperationError as exc:
            failures.append((kwargs["timeout"], exc.code))
            raise

    monkeypatch.setattr(lifecycle.readiness, "prepare_model", record_preparation_failure)
    with _wire("stall") as peer:
        request = _request(tmp_path, url="http://127.0.0.1", port=peer.port,
                           model="tiny", last_served_model="", timeout=0.08, model_timeouts={})
        began = time.monotonic()
        result = service.start_candidate_service(request)
        assert time.monotonic() - began < 5.0  # Finite runner watchdog, not a delivery bound.
        assert failures == [(0.08, "timeout")]
        assert not result.ok and result.runtime.disposition == "attached"
        assert result.preparation == "failed"
        # The model budget also covers version and inventory, before any POST.
        assert not request.target.config_path.exists()


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
def test_actual_start_preparation_cancellation_leaves_service_running(candidate, monkeypatch, tmp_path):
    from tests.test_modelito_readiness_candidate import _wire

    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    with _wire("stall") as peer:
        request = _request(tmp_path, url="http://127.0.0.1", port=peer.port,
                           model="tiny", last_served_model="", timeout=10, model_timeouts={})
        token = service.new_lifecycle_cancellation()
        results = []
        worker = threading.Thread(target=lambda: results.append(
            service.start_candidate_service(request, cancellation=token)))
        worker.start()
        assert peer.blocked.wait(2)
        token.cancel()
        worker.join(timeout=1)
        assert not worker.is_alive() and peer.disconnected.wait(1)
        assert not results[0].ok and results[0].preparation == "cancelled"
        assert "remains running" in results[0].message
        assert not request.target.config_path.exists()


def test_actual_unsupported_private_state_is_recoverable_without_fallback(candidate, monkeypatch, tmp_path):
    native = import_module("modelito._runtime_lifecycle")
    refusals = []

    if os.name == "nt":
        # Windows has its own native guarded root, not the POSIX capability check.
        def refuse_root(path, *, initialize):
            assert initialize is True
            refusals.append(path)
            raise native.WindowsPrivateStateError("unverified_volume_root")

        monkeypatch.setattr(native, "open_windows_private_root", refuse_root)
        expected_code = "private_state"
        expected_action = "Choose a private directory"
    else:
        def refuse_permissions():
            refusals.append("permissions")
            return False

        monkeypatch.setattr(native, "_supports_private_state", refuse_permissions)
        expected_code = "unsupported_permissions"
        expected_action = "Manage the service externally"

    monkeypatch.setattr(candidate.RuntimeManager, "_inspect",
                        lambda *a, **kw: pytest.fail("runtime inspection after private-state refusal"))
    request = _request(tmp_path)
    result = service.start_candidate_service(request)
    assert not result.ok and result.runtime.failure.code == expected_code
    assert expected_action in result.message
    assert refusals == ([str(request.target.state_dir)] if os.name == "nt" else ["permissions"])
    assert result.runtime.cleanup == "not_needed"
    assert result.preparation == "not_started"
    assert not request.target.config_path.exists()


@pytest.mark.skipif(os.name != "posix", reason="Candidate private lifecycle state requires POSIX capability")
def test_startup_cannot_skip_local_start_because_an_ambient_proxy_reports_success(candidate, monkeypatch):
    from tests.test_modelito_readiness_candidate import _wire

    with socket.socket() as unavailable, _wire() as proxy:
        unavailable.bind(("127.0.0.1", 0))  # Reserve the target without relying on OS refusal timing.
        port = unavailable.getsockname()[1]
        target = ("127.0.0.1", port)
        connect_ex = socket.socket.connect_ex
        attempts = []

        def refuse_target(sock, address):
            if address == target:
                attempts.append(address)
                return errno.ECONNREFUSED
            return connect_ex(sock, address)

        monkeypatch.setattr(socket.socket, "connect_ex", refuse_target)
        monkeypatch.setattr("modelito._http_deadline._PROXIES", {"http": f"http://127.0.0.1:{proxy.port}"})
        monkeypatch.setattr("urllib.request.proxy_bypass", lambda _host: False)
        _configure(url="http://127.0.0.1", port=port)
        app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
        monkeypatch.setattr(service, "ollama_installed", lambda: False)
        app._run_startup_ollama_flow()
        workers[0]()
        callbacks[0](0)
        assert attempts == [target]
        assert proxy.requests == []
        assert alerts == [] and confirmations[0][0] == "Install Ollama"


def test_direct_running_startup_remains_distinct_from_ownership_capability(candidate, monkeypatch):
    from tests.test_modelito_readiness_candidate import _wire

    monkeypatch.setattr("modelito._runtime_lifecycle._supports_private_state", lambda: False)
    monkeypatch.setattr(service, "ollama_installed", lambda: pytest.fail("installation probe"))
    with _wire() as peer:
        _configure(url="http://127.0.0.1", port=peer.port)
        app, workers, callbacks, confirmations, alerts = _app(monkeypatch)
        app._run_startup_ollama_flow()
        workers[0]()
        callbacks[0](0)
        assert confirmations == alerts == []
        assert peer.requests == [("GET", "/api/version", None)]


@pytest.mark.parametrize("surface", ["main", "screen"])
def test_quit_waits_for_pending_candidate_child_cleanup_before_returning(fake_runtime, candidate,
                                                                      monkeypatch, surface):
    _configure()
    config.set("ui", "stop_ollama_on_exit", False)
    config.set("ui", "auto_stop_ollama", False)
    entered, release, cleaned = threading.Event(), threading.Event(), threading.Event()

    def controlled_start(runtime, *, timeout, cancellation, cleanup_timeout):
        del timeout, cleanup_timeout
        entered.set()
        deadline = time.monotonic() + 2
        while not cancellation.cancelled and time.monotonic() < deadline:
            time.sleep(0.005)
        assert cancellation.cancelled
        assert release.wait(2)
        cleaned.set()
        return candidate.RuntimeStartResult(
            "ollama", runtime.endpoint, "batllm", "operation", "cancelled", cleanup="stopped",
            failure=candidate.RuntimeFailure("cancelled", "Startup cancelled.", "Inspect the cleanup outcome."),
        )

    monkeypatch.setattr(fake_runtime.runtime, "start", controlled_start)
    app, _workers, _callbacks, _confirmations, _alerts = _app(monkeypatch)
    if surface == "main":
        monkeypatch.setattr(app, "_run_in_thread", app.__class__._run_in_thread.__get__(app))
        app._start_ollama_in_background()
        pending = app._lifecycle_workers
    else:
        screen, _workers, _callbacks = _screen(monkeypatch)
        monkeypatch.setattr(screen, "_run_in_thread", OllamaConfigScreen._run_in_thread.__get__(screen))
        app.root = SimpleNamespace(get_screen=lambda _name: screen)
        screen.start_ollama()
        pending = screen._lifecycle_workers
    assert entered.wait(1) and pending
    timer = threading.Timer(0.05, release.set)
    timer.start()
    try:
        app.on_stop()
        assert cleaned.is_set()
        assert all(not worker.is_alive() for worker in pending)
    finally:
        release.set()
        timer.join(timeout=1)
        for worker in pending:
            worker.join(timeout=1)


def test_quit_reports_unfinished_cleanup_after_one_bounded_wait(monkeypatch, caplog):
    _configure()
    config.set("ui", "stop_ollama_on_exit", False)
    config.set("ui", "auto_stop_ollama", False)
    app, _workers, _callbacks, _confirmations, _alerts = _app(monkeypatch)
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    app._lifecycle_workers = [worker]
    monkeypatch.setattr(service, "wait_for_lifecycle_workers",
                        lambda pending: lifecycle.wait_for_lifecycle_workers(pending, timeout=0.03))
    began = time.monotonic()
    try:
        with caplog.at_level(logging.WARNING):
            app.on_stop()
        assert time.monotonic() - began < 0.3
        assert "cleanup did not finish" in caplog.text
        assert "state remain unverified" in caplog.text
        assert worker.is_alive()
    finally:
        release.set()
        worker.join(timeout=1)
