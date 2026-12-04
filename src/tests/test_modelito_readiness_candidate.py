"""Candidate readiness through the actual application boundaries, without a daemon."""

import json
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from types import MethodType, SimpleNamespace

import pytest

from configs.app_config import config
from llm import readiness, service
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture(autouse=True)
def isolated_selection(monkeypatch):
    monkeypatch.delenv("BATLLM_READINESS_BACKEND", raising=False)


@pytest.fixture
def candidate(monkeypatch):
    try:
        api = import_module("modelito.runtime")
    except ImportError:
        pytest.skip("Requires the explicitly installed Modelito readiness candidate")
    if not all(hasattr(api.RuntimeManager, name) for name in ("inspect", "prepare")):
        pytest.skip("Requires the explicitly installed Modelito readiness candidate")
    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    for name in ("_management_client", "preload_model", "server_is_up", "list_local_models",
                 "run_ollama_command", "start_service", "stop_service", "install_service"):
        monkeypatch.setattr(service, name, lambda *a, **kw: pytest.fail("legacy runtime fallback"))
    return api


@pytest.fixture
def fake_runtime(candidate, monkeypatch):
    calls = []
    state = SimpleNamespace(failure=None, remote=False, preparation_error=None, inventory_error=None)

    class Runtime:
        def __init__(self, *, provider, endpoint, application_id):
            assert provider == "ollama" and application_id == "batllm"
            self.endpoint = endpoint

        def inspect(self, model=None, *, timeout, cancellation):
            calls.append(("inspect", self.endpoint, model, timeout, cancellation))
            return candidate.RuntimeInspection(
                provider="ollama", endpoint=self.endpoint, application_id="batllm", model=model,
                reachable=True, verified_runtime=state.failure is None,
                version="fixture" if state.failure is None else None,
                model_present=True if model else None, failure=state.failure,
            )

        def list_models(self, *, timeout, cancellation):
            calls.append(("list", self.endpoint, timeout, cancellation))
            if state.inventory_error:
                raise state.inventory_error
            result = [candidate.InstalledModel("tiny:latest")]
            if state.remote:
                result.append(candidate.InstalledModel("cloud", remote_model="remote:large"))
            return tuple(result)

        def prepare(self, model, *, timeout, cancellation):
            calls.append(("prepare", self.endpoint, model, timeout, cancellation))
            if state.preparation_error:
                raise state.preparation_error
            return candidate.PreparedModel(
                provider="ollama", endpoint=self.endpoint, application_id="batllm", model=model,
                installed_model=candidate.InstalledModel(model), version="fixture",
            )

    monkeypatch.setattr(candidate, "RuntimeManager", Runtime)
    state.calls = calls
    return state


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    return import_module("configs.configurator")


def _screen(monkeypatch, *, url="http://first.example", port=12345):
    config.set("llm", "url", url)
    config.set("llm", "port", port)
    config.set("llm", "model", "previous")
    config.set("llm", "last_served_model", "previous")
    config.set("llm", "model_timeouts", {"tiny": 17})
    config.save()
    screen = OllamaConfigScreen()
    screen.selected_local_model = "tiny"
    monkeypatch.setattr(screen, "_append_log", lambda text: None)
    monkeypatch.setattr(screen, "_set_status", lambda text: setattr(screen, "status_text", text))
    return screen


def _queue_selection(screen, monkeypatch):
    workers, completions = [], []
    monkeypatch.setattr(screen, "_run_in_thread", workers.append)
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: completions.append(fn))
    monkeypatch.setattr(screen, "refresh_local_models", lambda: None)
    monkeypatch.setattr(screen, "refresh_ollama_status", lambda: None)
    return workers, completions


def _inventory_panel(editor, app, surface, updates):
    spinner = SimpleNamespace(values=["obsolete"], text="obsolete")
    if surface == "local":
        panel = SimpleNamespace(prepare_inventory_fn=app._prepare_inventory,
                                spinner=spinner, output=SimpleNamespace(text=""))
        panel._update = lambda names: (updates.append(names), editor.LocalModelsPanel._update(panel, names))
        panel._invalidate_inventory = MethodType(editor.LocalModelsPanel._invalidate_inventory, panel)
        panel.refresh = MethodType(editor.LocalModelsPanel.refresh, panel)
    else:
        panel = SimpleNamespace(app_ref=app, model_spinner=spinner)
        panel._set_models = lambda names: (updates.append(names), editor.ConsolePanel._set_models(panel, names))
        panel._invalidate_inventory = MethodType(editor.ConsolePanel._invalidate_inventory, panel)
        panel.refresh = MethodType(editor.ConsolePanel.refresh_models, panel)
    return panel, spinner


def test_selector_is_independent_and_defaults_do_not_import_candidate(monkeypatch):
    monkeypatch.setenv("BATLLM_DOWNLOAD_BACKEND", "modelito")
    monkeypatch.setattr(readiness, "_candidate_api", lambda: pytest.fail("implicit candidate import"))
    assert service.readiness_backend() == "legacy"
    assert service.new_readiness_cancellation() is None
    with pytest.raises(ValueError, match="explicit Modelito readiness"):
        service.prepare_model("tiny", endpoint="http://example:1234")


@pytest.mark.parametrize("backend", ["", "auto", "MODELITO", True, []])
def test_unknown_readiness_selection_fails_before_work(monkeypatch, backend):
    monkeypatch.setattr(readiness, "_candidate_api", lambda: pytest.fail("candidate imported"))
    with pytest.raises(ValueError, match="READINESS_BACKEND"):
        service.inspect_runtime(endpoint="http://example:1234", backend=backend)


def test_missing_api_has_no_legacy_fallback(monkeypatch):
    def missing(_name):
        raise ImportError("not installed")
    monkeypatch.setattr(readiness.importlib, "import_module", missing)
    monkeypatch.setattr(service, "preload_model", lambda *a, **kw: pytest.fail("legacy fallback"))
    with pytest.raises(readiness.ReadinessCandidateUnavailable, match="No legacy fallback"):
        service.prepare_model("tiny", endpoint="http://example:1234", backend="modelito")


@pytest.mark.parametrize("url,port", [
    ("http://user:secret@localhost", 11434), ("http://localhost/proxy?secret=yes", 11434),
    ("http://localhost/proxy#secret", 11434), ("http://localhost:0", 11434),
    ("http://localhost:", 11434), ("http://localhost", False),
    ("http://localhost", 0), ("http://localhost", "11434"),
])
def test_raw_endpoint_validation_precedes_candidate_calls(monkeypatch, url, port):
    monkeypatch.setattr(readiness, "_candidate_api", lambda: pytest.fail("candidate imported"))
    with pytest.raises(ValueError, match="Readiness requires") as caught:
        service.candidate_readiness_endpoint(url, port)
    assert "secret" not in str(caught.value)


def test_main_selection_freezes_endpoint_model_and_timeout_before_worker(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    workers, completions = _queue_selection(screen, monkeypatch)
    screen.set_model_from_selection()
    assert config.get("llm", "model") == "previous"
    config.set("llm", "url", "http://second.example")
    config.set("llm", "model_timeouts", {"tiny": 99})
    screen.selected_local_model = "different"
    workers[0]()
    assert fake_runtime.calls[0][:4] == ("prepare", "http://first.example:12345", "tiny", 17.0)
    completions[0](0)
    assert config.get("llm", "model") == "previous"
    assert config.get("llm", "last_served_model") == "previous"
    assert "not saved" in screen.status_text


def test_main_candidate_only_latest_verified_selection_persists(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    workers, completions = _queue_selection(screen, monkeypatch)
    screen.set_model_from_selection()
    workers[0]()
    screen.selected_local_model = "newer"
    screen.set_model_from_selection()
    workers[1]()
    completions[1](0)
    completions[0](0)
    assert config.get("llm", "model") == "newer"
    assert config.get("llm", "last_served_model") == "newer"
    assert [call[0] for call in fake_runtime.calls] == ["prepare", "prepare"]


def test_main_failure_preserves_existing_preferences(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    before = config._path.read_bytes()
    fake_runtime.preparation_error = TimeoutError("deadline")
    workers, completions = _queue_selection(screen, monkeypatch)
    screen.set_model_from_selection()
    workers[0]()
    completions[0](0)
    assert config._path.read_bytes() == before
    assert config.get("llm", "model") == "previous"
    assert "Failed" in screen.status_text


def test_read_only_main_inspection_never_claims_loaded_or_owned(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    monkeypatch.setattr(service, "inspect_service_state", lambda: pytest.fail("installation probe"))
    monkeypatch.setattr(screen, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: fn(0))
    before = config._path.read_bytes()
    screen.refresh_ollama_status()
    assert "Ollama protocol: verified" in screen.status_details
    assert "Ownership: unknown" in screen.status_details
    assert "Model readiness: not tested" in screen.status_details
    assert "Installation: not inspected" in screen.status_details
    assert config._path.read_bytes() == before
    assert [call[0] for call in fake_runtime.calls] == ["inspect"]


def test_main_status_callback_is_bound_to_configured_model(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    workers, callbacks = [], []
    monkeypatch.setattr(screen, "_run_in_thread", workers.append)
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: callbacks.append(fn))
    screen.refresh_ollama_status()
    workers[0]()
    config.set("llm", "model", "changed")
    screen.status_details = "Current model"
    callbacks[0](0)
    assert screen.status_details == "Current model"


def test_local_inventory_keeps_remote_aliases_out_of_selection(fake_runtime, monkeypatch):
    fake_runtime.remote = True
    screen = _screen(monkeypatch)
    monkeypatch.setattr(screen, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: fn(0))
    screen.refresh_local_models()
    assert screen.local_models == ["tiny:latest"]
    assert "Excluded 1 remote" in screen.status_text
    assert config.get("llm", "model") == "previous"


def test_failed_inventory_clears_main_selection_and_does_not_open_stale_picker(fake_runtime, monkeypatch):
    screen = _screen(monkeypatch)
    monkeypatch.setattr(screen, "_run_in_thread", lambda fn: fn())
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: fn(0))
    screen.refresh_local_models()
    assert screen.local_models == ["tiny:latest"]
    fake_runtime.inventory_error = TimeoutError("unavailable")
    screen.refresh_local_models(on_complete=lambda: pytest.fail("unverified model picker opened"))
    assert screen.local_models == screen._local_model_entries == []
    assert screen.selected_local_model == ""
    assert "Unable to list" in screen.status_text
    assert config.get("llm", "model") == "previous"


@pytest.mark.parametrize("operation", ["refresh_local_models", "refresh_ollama_status"])
def test_main_read_only_callbacks_retire_after_endpoint_change(fake_runtime, monkeypatch, operation):
    screen = _screen(monkeypatch)
    workers, callbacks = [], []
    monkeypatch.setattr(screen, "_run_in_thread", workers.append)
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once", lambda fn, *a: callbacks.append(fn))
    getattr(screen, operation)()
    workers[0]()
    config.set("llm", "port", 23456)
    screen.status_text = "Current endpoint"
    for callback in callbacks:
        callback(0)
    assert screen.status_text == "Current endpoint"
    assert screen.local_models == []


def test_standalone_only_latest_inventory_callback_updates_display(fake_runtime, editor, monkeypatch):
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345))
    app._prepare_inventory = MethodType(editor.BatLLMConfigApp._prepare_inventory, app)
    updates, workers, callbacks = [], [], []
    panel, _spinner = _inventory_panel(editor, app, "local", updates)
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw:
                        SimpleNamespace(start=lambda: workers.append(target)))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))
    editor.LocalModelsPanel.refresh(panel)
    workers[0]()
    editor.LocalModelsPanel.refresh(panel)
    workers[1]()
    callbacks[1](0)
    callbacks[0](0)
    assert updates == [["tiny:latest"]]


def test_main_invalid_raw_preferences_fail_before_queue_or_api(monkeypatch):
    monkeypatch.setenv("BATLLM_READINESS_BACKEND", "modelito")
    screen = _screen(monkeypatch, url="http://example/proxy?secret=yes", port=False)
    monkeypatch.setattr(readiness, "_candidate_api", lambda: pytest.fail("candidate imported"))
    monkeypatch.setattr(screen, "_run_in_thread", lambda fn: pytest.fail("worker queued"))
    before = config._path.read_bytes()
    screen.set_model_from_selection()
    assert config._path.read_bytes() == before
    assert "Readiness requires" in screen.status_text
    assert "secret" not in screen.status_text


@pytest.mark.parametrize("surface", ["local", "console"])
def test_standalone_inventory_freezes_client_and_retires_old_completion(
        fake_runtime, editor, monkeypatch, surface):
    original = editor.OllamaClient("http://first.example", 12345)
    app = SimpleNamespace(ollama=original)
    app._prepare_inventory = MethodType(editor.BatLLMConfigApp._prepare_inventory, app)
    calls, workers, callbacks = [], [], []
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw:
                        SimpleNamespace(start=lambda: workers.append(target)))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))
    if surface == "local":
        panel, spinner = _inventory_panel(editor, app, surface, calls)
        panel.refresh()
    else:
        panel, spinner = _inventory_panel(editor, app, surface, calls)
        panel.refresh()
    app.ollama = editor.OllamaClient("http://second.example", 23456)
    workers[0]()
    callbacks[0](0)
    assert fake_runtime.calls[0][:2] == ("list", "http://first.example:12345")
    assert calls == []
    assert spinner.values == []


@pytest.mark.parametrize("surface", ["local", "console"])
def test_standalone_failed_inventory_clears_selection(fake_runtime, editor, monkeypatch, surface):
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345))
    app._prepare_inventory = MethodType(editor.BatLLMConfigApp._prepare_inventory, app)
    panel, spinner = _inventory_panel(editor, app, surface, [])
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw: SimpleNamespace(start=target))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: fn(0))
    monkeypatch.setattr(editor, "info_popup", lambda *a: None)
    panel.refresh()
    assert spinner.values == ["tiny:latest"]
    fake_runtime.inventory_error = TimeoutError("unavailable")
    panel.refresh()
    assert spinner.values == [] and spinner.text.startswith("(")


@pytest.mark.parametrize("surface", ["local", "console"])
def test_standalone_invalid_preflight_retires_queued_inventory(fake_runtime, editor, monkeypatch, surface):
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345))
    app._prepare_inventory = MethodType(editor.BatLLMConfigApp._prepare_inventory, app)
    panel, spinner = _inventory_panel(editor, app, surface, [])
    workers, callbacks = [], []
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw:
                        SimpleNamespace(start=lambda: workers.append(target)))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))
    monkeypatch.setattr(editor, "info_popup", lambda *a: None)
    panel.refresh()
    workers[0]()
    app.ollama.port = 0
    panel.refresh()
    callbacks[0](0)
    assert len(workers) == 1
    assert spinner.values == [] and spinner.text.startswith("(")


@pytest.mark.parametrize("change", ["endpoint", "backend"])
def test_standalone_callback_guard_checks_raw_target_and_selector(candidate, editor, monkeypatch, change):
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345))
    operation = editor.BatLLMConfigApp._prepare_inventory(app)
    assert operation.is_current()
    if change == "endpoint":
        app.ollama.port = 23456
    else:
        monkeypatch.setenv("BATLLM_READINESS_BACKEND", "legacy")
    assert not operation.is_current()


def test_standalone_config_change_clears_candidate_inventory(candidate, editor):
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345))
    app._prepare_inventory = MethodType(editor.BatLLMConfigApp._prepare_inventory, app)
    panel, spinner = _inventory_panel(editor, app, "local", [])
    panel._inventory_endpoint = "http://example:12345"
    app.local_panel = panel
    editor.BatLLMConfigApp._update_ollama_from_cfg(app, {"llm": {"url": "http://other", "port": 23456}})
    assert spinner.values == [] and spinner.text.startswith("(")


def test_standalone_connection_uses_failure_snapshot_not_truthiness(
        candidate, fake_runtime, editor, monkeypatch):
    fake_runtime.failure = candidate.RuntimeFailure("protocol", "Protocol not verified.", "Check endpoint.")
    statuses, popups = [], []
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345), _set_status=statuses.append)
    app._test_runtime_connection = MethodType(editor.BatLLMConfigApp._test_runtime_connection, app)
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw: SimpleNamespace(start=target))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: fn(0))
    monkeypatch.setattr(editor, "info_popup", lambda *a: popups.append(a))
    editor.BatLLMConfigApp.test_connection(app)
    assert statuses == ["Ollama unavailable"]
    assert "Check endpoint" in popups[0][1]


def test_standalone_connection_preflight_failure_retires_queued_success(fake_runtime, editor, monkeypatch):
    statuses, workers, callbacks = [], [], []
    app = SimpleNamespace(ollama=editor.OllamaClient("http://example", 12345), _set_status=statuses.append)
    app._test_runtime_connection = MethodType(editor.BatLLMConfigApp._test_runtime_connection, app)
    monkeypatch.setattr(editor.threading, "Thread", lambda *, target, **kw:
                        SimpleNamespace(start=lambda: workers.append(target)))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))
    monkeypatch.setattr(editor, "info_popup", lambda *a: None)
    editor.BatLLMConfigApp.test_connection(app)
    workers[0]()
    app.ollama.port = 0
    editor.BatLLMConfigApp.test_connection(app)
    callbacks[0](0)
    assert statuses == ["Ollama unavailable"]


@pytest.mark.parametrize("raw_port", [False, 0, "11434"])
def test_standalone_preserves_raw_endpoint_for_candidate_preflight(candidate, editor, raw_port):
    app = SimpleNamespace()
    editor.BatLLMConfigApp._update_ollama_from_cfg(app, {"llm": {"url": "http://example", "port": raw_port}})
    with pytest.raises(ValueError, match="Readiness requires"):
        app.ollama.readiness_target()


def test_standalone_setters_and_prompted_run_keep_their_distinct_semantics(
        candidate, editor, monkeypatch):
    state, writes, snapshots, runs = {"llm": {"model": "old"}}, [], [], []
    manager = SimpleNamespace(backup=lambda: None, save_snapshot_html=lambda *a: snapshots.append(a))
    app = SimpleNamespace(
        _read_cfg=lambda: deepcopy(state), _mgr=lambda: manager,
        _write_cfg=lambda cfg: (state.update(cfg), writes.append(deepcopy(cfg))),
        llm_panel=SimpleNamespace(load_from_config=lambda cfg: None),
        raw_panel=SimpleNamespace(load_from_config=lambda cfg: None),
        other_panel=SimpleNamespace(load_from_config=lambda cfg: None),
        snap_panel=SimpleNamespace(refresh=lambda: None), _snapshot_dir=lambda: "unused",
        ollama=SimpleNamespace(run_once=lambda **kw: runs.append(kw) or "answer"),
    )
    app._set_llm_model = MethodType(editor.BatLLMConfigApp._set_llm_model, app)
    monkeypatch.setattr(service, "prepare_model", lambda *a, **kw: pytest.fail("implicit warm-up"))
    editor.BatLLMConfigApp._set_llm_model_and_snapshot(app, "tiny")
    assert state["llm"] == {"model": "tiny"}
    assert len(writes) == len(snapshots) == 1
    assert editor.BatLLMConfigApp._run_model(app, "tiny") == "answer"
    assert runs == [{"model": "tiny", "prompt": "ping", "num_predict": 8}]


@contextmanager
def _wire(mode="success"):
    peer = SimpleNamespace(mode=mode, requests=[], blocked=threading.Event(), disconnected=threading.Event())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, payload):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            peer.requests.append(("GET", self.path, None))
            if self.path.endswith("/api/version"):
                self.reply({"version": "fixture"} if peer.mode != "protocol" else {"ok": True})
            elif self.path.endswith("/api/tags"):
                entries = [] if peer.mode == "missing" else [{"name": "tiny:latest", "digest": "digest"}]
                if peer.mode == "ambiguous":
                    entries.append({"name": "tiny", "digest": "other"})
                if peer.mode == "remote":
                    entries[0].update(remote_model="cloud:large", remote_host="https://remote.example")
                self.reply({"models": entries})
            else:
                self.send_error(404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            peer.requests.append(("POST", self.path, body))
            if peer.mode == "stall":
                self.send_response(200)
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b'{"model":')
                self.wfile.flush()
                peer.blocked.set()
                self.connection.settimeout(2)
                try:
                    if self.connection.recv(1) == b"":
                        peer.disconnected.set()
                except (ConnectionResetError, ConnectionAbortedError):
                    peer.disconnected.set()
                except TimeoutError:
                    pass
                return
            self.reply({"model": "wrong" if peer.mode == "identity" else "tiny:latest",
                        "done": peer.mode != "incomplete", "response": ""})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    worker.start()
    peer.port = server.server_port
    peer.url = "http://127.0.0.1/proxy"
    peer.endpoint = f"http://127.0.0.1:{peer.port}/proxy"
    try:
        yield peer
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
        assert not worker.is_alive()


def _timeout_on_preparation_read(monkeypatch, peer):
    """Fail a real accepted POST read without making delivery race a deadline."""
    api = import_module("modelito.runtime")
    real_urlopen = api.urlopen
    failures = []

    @contextmanager
    def controlled_urlopen(request, *args, **kwargs):
        with real_urlopen(request, *args, **kwargs) as response:
            if request.get_method() == "POST" and request.full_url.endswith("/api/generate"):
                # Headers establish acceptance; the existing fixture barrier
                # also ensures its partial body was sent before client close.
                assert peer.blocked.wait(2), "POST fixture did not enter its stalled response"

                def timeout_read(*_args, **_kwargs):
                    failures.append(request.full_url)
                    raise TimeoutError("Injected timeout while reading the accepted preparation response")

                monkeypatch.setattr(response, "read", timeout_read)
            yield response

    monkeypatch.setattr(api, "urlopen", controlled_urlopen)
    return failures


def test_headless_preparation_is_one_native_no_prompt_attempt(candidate):
    with _wire() as peer:
        result = service.prepare_model("tiny", endpoint=peer.endpoint, timeout=2, backend="modelito")
        assert result.ready is True and result.keep_alive == "30m"
        assert result.model == "tiny" and result.endpoint == peer.endpoint
        assert peer.requests == [
            ("GET", "/proxy/api/version", None), ("GET", "/proxy/api/tags", None),
            ("POST", "/proxy/api/generate", {"model": "tiny", "keep_alive": "30m", "stream": False}),
        ]


@pytest.mark.parametrize("mode", ["missing", "remote", "ambiguous", "identity", "incomplete", "protocol"])
def test_actual_failed_preparation_never_persists_main_selection(candidate, monkeypatch, mode):
    with _wire(mode) as peer:
        screen = _screen(monkeypatch, url=peer.url, port=peer.port)
        before = config._path.read_bytes()
        workers, completions = _queue_selection(screen, monkeypatch)
        screen.set_model_from_selection()
        workers[0]()
        completions[0](0)
        assert config._path.read_bytes() == before
        assert config.get("llm", "model") == "previous"
        expected_posts = 0 if mode in {"missing", "remote", "ambiguous", "protocol"} else 1
        assert sum(request[0] == "POST" for request in peer.requests) == expected_posts


def test_actual_main_preparation_persists_only_after_success(candidate, monkeypatch):
    with _wire() as peer:
        screen = _screen(monkeypatch, url=peer.url, port=peer.port)
        workers, completions = _queue_selection(screen, monkeypatch)
        screen.set_model_from_selection()
        workers[0]()
        assert config.get("llm", "model") == "previous"
        completions[0](0)
        assert config.get("llm", "model") == config.get("llm", "last_served_model") == "tiny"
        assert len(peer.requests) == 3


def test_actual_prepare_rechecks_inventory_after_previous_refresh(candidate, monkeypatch):
    with _wire() as peer:
        inventory = service.inspect_inventory(endpoint=peer.endpoint, backend="modelito")
        assert inventory.models == ("tiny:latest",)
        peer.mode = "missing"
        screen = _screen(monkeypatch, url=peer.url, port=peer.port)
        before = config._path.read_bytes()
        workers, completions = _queue_selection(screen, monkeypatch)
        screen.set_model_from_selection()
        workers[0]()
        completions[0](0)
        assert config._path.read_bytes() == before
        assert [request[1] for request in peer.requests] == [
            "/proxy/api/tags", "/proxy/api/version", "/proxy/api/tags"]


def test_actual_standalone_inventory_and_connection_are_read_only(candidate, editor, monkeypatch):
    with _wire() as peer:
        client = editor.OllamaClient(peer.url, peer.port)
        assert client.list_local_models() == [{"name": "tiny:latest"}]
        statuses = []
        app = SimpleNamespace(ollama=client, _set_status=statuses.append)
        app._test_runtime_connection = MethodType(editor.BatLLMConfigApp._test_runtime_connection, app)
        workers = []
        with monkeypatch.context() as thread_patch:
            thread_patch.setattr(editor.threading, "Thread", lambda *, target, **kw:
                                SimpleNamespace(start=lambda: workers.append(target)))
            editor.BatLLMConfigApp.test_connection(app)
        monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *a: fn(0))
        workers[0]()
        assert "protocol verified" in statuses[0]
        assert [request[1] for request in peer.requests] == ["/proxy/api/tags", "/proxy/api/version"]


def test_actual_stalled_preparation_times_out_without_retry(candidate, monkeypatch):
    with _wire("stall") as peer:
        failures = _timeout_on_preparation_read(monkeypatch, peer)
        with pytest.raises(candidate.RuntimeOperationError) as caught:
            service.prepare_model("tiny", endpoint=peer.endpoint, timeout=5, backend="modelito")
        assert caught.value.code == "timeout"
        assert failures == [peer.endpoint + "/api/generate"]
        assert peer.requests == [
            ("GET", "/proxy/api/version", None), ("GET", "/proxy/api/tags", None),
            ("POST", "/proxy/api/generate", {"model": "tiny", "keep_alive": "30m", "stream": False}),
        ]
        assert peer.disconnected.wait(2)


def test_actual_preparation_honours_its_real_total_deadline(candidate):
    with _wire("stall") as peer:
        started = time.monotonic()
        with pytest.raises(candidate.RuntimeOperationError) as caught:
            service.prepare_model("tiny", endpoint=peer.endpoint, timeout=0.15, backend="modelito")
        assert caught.value.code == "timeout"
        assert time.monotonic() - started < 5.0  # Finite runner watchdog, not a delivery bound.
        # Expiry during version or inventory is valid; POST delivery is not implied.


def test_actual_cancellation_interrupts_blocked_preparation_without_server_claim(candidate):
    with _wire("stall") as peer:
        token = candidate.CancellationToken()
        outcomes = []

        def work():
            try:
                outcomes.append(service.prepare_model(
                    "tiny", endpoint=peer.endpoint, timeout=10, backend="modelito", cancellation=token))
            except readiness.ReadinessCancelled as exc:
                outcomes.append(exc)

        worker = threading.Thread(target=work)
        worker.start()
        assert peer.blocked.wait(1)
        token.cancel()
        worker.join(timeout=1)
        assert not worker.is_alive()
        assert len(outcomes) == 1 and isinstance(outcomes[0], readiness.ReadinessCancelled)
        assert outcomes[0].server_cancellation == "unknown"
        assert peer.disconnected.wait(0.5)
        assert sum(request[0] == "POST" for request in peer.requests) == 1


def test_main_new_selection_cancels_blocked_old_preparation_and_retires_failure(candidate, monkeypatch):
    with _wire("stall") as peer:
        screen = _screen(monkeypatch, url=peer.url, port=peer.port)
        before = config._path.read_bytes()
        workers, callbacks = _queue_selection(screen, monkeypatch)
        screen.set_model_from_selection()
        worker = threading.Thread(target=workers[0])
        worker.start()
        assert peer.blocked.wait(1)
        screen.selected_local_model = "tiny:latest"
        screen.set_model_from_selection()
        worker.join(timeout=1)
        assert not worker.is_alive()
        assert peer.disconnected.wait(0.5)
        for callback in callbacks:
            callback(0)
        assert config._path.read_bytes() == before
        assert screen.status_text.startswith("Loading model: tiny:latest")
        screen._selection_cancellation.cancel()
