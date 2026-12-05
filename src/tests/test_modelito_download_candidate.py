"""Explicit candidate downloads through both real management consumer paths."""

import json
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from types import MethodType, SimpleNamespace

import pytest
import yaml

from configs.app_config import config
from llm import downloads, service
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture(autouse=True)
def explicit_backend(monkeypatch):
    monkeypatch.delenv("BATLLM_DOWNLOAD_BACKEND", raising=False)


@pytest.fixture
def candidate(monkeypatch):
    try:
        api = import_module("modelito.runtime")
    except ImportError:
        pytest.skip("Requires the explicitly installed Modelito runtime candidate")
    monkeypatch.setenv("BATLLM_DOWNLOAD_BACKEND", "modelito")
    monkeypatch.setattr(service, "_management_client", lambda **kw: pytest.fail("legacy SDK fallback"))
    return api


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    return import_module("configs.configurator")


@contextmanager
def _wire(mode="success"):
    peer = SimpleNamespace(requests=[], blocked=threading.Event(), disconnected=threading.Event())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            peer.requests.append(("POST", self.path, data))
            self.send_response(200)
            progress = b'{"status":"pulling layer","digest":"layer-a","completed":4}\n'
            terminal = b'{"status":"success"}\n'
            if mode == "short":
                self.send_header("Content-Length", str(len(progress) + len(terminal) + 100))
            self.end_headers()
            self.wfile.write(progress)
            self.wfile.flush()
            if mode == "stall":
                self.wfile.write(b'{"status":"pull')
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
            else:
                self.wfile.write(terminal)
                if mode == "trailing-error":
                    self.wfile.write(b'{"error":"private-framing-sentinel"}\n')

        def do_GET(self):
            peer.requests.append(("GET", self.path, None))
            payload = {"models": [] if mode == "unverified" else [{"name": "tiny:latest", "digest": "manifest"}]}
            if mode == "remote":
                payload["models"][0].update(remote_model="upstream:large", remote_host="https://remote.example")
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    worker.start()
    peer.url = "http://127.0.0.1"
    peer.port = server.server_port
    try:
        yield peer
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
        assert not worker.is_alive()


def _screen(peer, monkeypatch):
    config.set("llm", "url", peer.url)
    config.set("llm", "port", peer.port)
    screen = OllamaConfigScreen()
    screen.selected_remote_model = "tiny"
    screen.refreshes = []
    monkeypatch.setattr(screen, "refresh_local_models", lambda: screen.refreshes.append(True))
    return screen


def _panel(editor, peer):
    client = editor.OllamaClient(peer.url, peer.port)
    panel = SimpleNamespace(
        model_name=SimpleNamespace(text="tiny"), spinner=SimpleNamespace(text="(refresh)"),
        output=SimpleNamespace(text=""), pull_button=SimpleNamespace(text="Pull"),
        pull_fn=client.pull_model, _download_generation=0, _download_cancellation=None,
        prepare_download_fn=client.prepare_download,
    )
    for name in (
        "pull", "_pull_candidate", "_post_download_update", "_finish_candidate_download",
        "cancel_active_download", "_append",
    ):
        setattr(panel, name, MethodType(getattr(editor.RemoteModelsPanel, name), panel))
    return panel


def _confirm_now(monkeypatch, editor):
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog", lambda *a, **kw: kw["on_confirm"]())
    monkeypatch.setattr(editor, "show_confirmation_dialog", lambda *a, **kw: a[2]())


def _clock_now(monkeypatch, editor):
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda callback, *a: callback(0))


def test_default_is_named_legacy_and_keeps_published_event_shape(monkeypatch):
    calls = []
    monkeypatch.setattr(downloads, "_candidate_api", lambda: pytest.fail("implicit candidate selection"))
    events = [SimpleNamespace(status="pulling", completed=1, total=2)]

    def client(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(pull=lambda name, stream: iter(events))

    monkeypatch.setattr(service, "_management_client", client)
    states = list(service.download_model_progress("tiny", timeout=12, url="http://explicit", port=2345))
    assert service.download_backend() == "legacy"
    assert service.new_download_cancellation() is None
    assert service.download_state_event(states[0]) == {
        "model": "tiny", "phase": "pulling", "message": "pulling", "progress": 0.5, "error": None,
    }
    assert calls == [{"timeout": 12, "url": "http://explicit", "port": 2345}]


@pytest.mark.parametrize("backend", ["auto", "", "MODELITO", True, []])
def test_unknown_backend_fails_before_any_work(monkeypatch, backend):
    monkeypatch.setattr(service, "_management_client", lambda **kw: pytest.fail("SDK called"))
    monkeypatch.setattr(downloads, "_candidate_api", lambda: pytest.fail("candidate imported"))
    with pytest.raises(ValueError, match="BACKEND"):
        list(service.download_model_progress("tiny", backend=backend))


def test_explicit_candidate_missing_api_has_no_fallback(monkeypatch):
    original = downloads.importlib.import_module

    def missing(name):
        if name == "modelito.runtime":
            raise ImportError("not installed")
        return original(name)

    monkeypatch.setattr(downloads.importlib, "import_module", missing)
    monkeypatch.setattr(service, "_management_client", lambda **kw: pytest.fail("SDK fallback"))
    with pytest.raises(downloads.DownloadCandidateUnavailable, match="No legacy fallback"):
        list(service.download_model_progress("tiny", backend="modelito", url="http://explicit", port=2345))


@pytest.mark.parametrize("url,port", [
    ("http://user:private@localhost", 11434),
    ("http://localhost/proxy?route=private", 11434),
    ("http://localhost/proxy#private", 11434),
    ("http://localhost/\nproxy", 11434),
    ("http://localhost:0/proxy", 11434),
    ("http://localhost:/proxy", 11434),
    ("http://localhost", True),
    ("http://localhost", 1.5),
    ("http://localhost", "11434"),
    ("http://localhost", 0),
    ("http://localhost", 65536),
])
def test_candidate_rejects_lossy_endpoint_configuration_before_work(monkeypatch, url, port):
    monkeypatch.setattr(downloads, "_candidate_api", lambda: pytest.fail("runtime created before preflight"))
    monkeypatch.setattr(service, "_management_client", lambda **kw: pytest.fail("SDK fallback"))
    with pytest.raises(ValueError) as failure:
        list(service.download_model_progress("tiny", backend="modelito", url=url, port=port))
    assert "private" not in str(failure.value)


@pytest.mark.parametrize("preferences", [
    {"url": "http://localhost", "port": True},
    {"url": "http://localhost", "port": 1.5},
    {"url": "http://localhost", "port": "11434"},
    {"url": "http://localhost", "port": 0},
    {"url": False, "port": 11434},
    {"url": "", "port": 11434},
])
def test_headless_candidate_does_not_coerce_saved_endpoint_values(monkeypatch, preferences):
    monkeypatch.setattr(service, "load_config_data", lambda: {"llm": preferences})
    monkeypatch.setattr(service, "load_llm_config", lambda: pytest.fail("legacy preference coercion"))
    monkeypatch.setattr(downloads, "_candidate_api", lambda: pytest.fail("runtime created before validation"))
    with pytest.raises(ValueError):
        list(service.download_model_progress("tiny", backend="modelito"))


@pytest.mark.parametrize("consumer", ["screen", "editor"])
def test_candidate_confirmation_rejects_unsupported_url_components(candidate, editor, monkeypatch, consumer):
    _clock_now(monkeypatch, editor)
    errors = []
    monkeypatch.setattr(editor, "info_popup", lambda *args: errors.append(args))
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog", lambda *a, **kw: pytest.fail("invalid target confirmed"))
    monkeypatch.setattr(editor, "show_confirmation_dialog", lambda *a, **kw: pytest.fail("invalid target confirmed"))
    with _wire() as peer:
        peer.url += "/proxy?route=private"
        if consumer == "screen":
            screen = _screen(peer, monkeypatch)
            screen.request_pull_selected_model()
            assert screen.status_text.startswith("Download failed:")
            assert "private" not in screen.status_text
        else:
            panel = _panel(editor, peer)
            panel.pull()
            assert errors and "private" not in errors[0][1]
        assert peer.requests == []


@pytest.mark.parametrize("invalid_port", ["fractional", False, 0, "11434"])
def test_editor_loaded_invalid_port_rejected_before_confirmation(
    candidate, editor, monkeypatch, tmp_path, invalid_port,
):
    """Exercise real config loading and both standalone download entry points."""
    errors = []
    _clock_now(monkeypatch, editor)
    monkeypatch.setattr(editor, "info_popup", lambda *args: errors.append(args))
    monkeypatch.setattr(editor, "show_confirmation_dialog",
                        lambda *args, **kwargs: pytest.fail("invalid target confirmed"))
    monkeypatch.setattr(editor, "threading", SimpleNamespace(
        Thread=lambda **kwargs: pytest.fail("worker scheduled before preflight")))

    def panel_stub():
        return SimpleNamespace(load_from_config=lambda cfg: None)

    with _wire() as peer:
        raw_port = peer.port + 0.5 if invalid_port == "fractional" else invalid_port
        path = tmp_path / "invalid-config.yaml"
        path.write_text(yaml.safe_dump({"llm": {"url": peer.url, "port": raw_port}}),
                        encoding="utf-8")
        before = path.read_bytes()
        app = SimpleNamespace(
            cfg_path=SimpleNamespace(text=str(path)), llm_panel=panel_stub(),
            raw_panel=panel_stub(), other_panel=panel_stub(),
            snap_panel=SimpleNamespace(refresh=lambda: None),
            status=SimpleNamespace(text=""),
        )
        for name in ("_ensure_config_file", "_read_cfg", "_mgr",
                     "_update_ollama_from_cfg", "load_config"):
            setattr(app, name, MethodType(getattr(editor.BatLLMConfigApp, name), app))
        app.load_config()
        assert app.status.text.startswith("Loaded ")
        with pytest.raises(ValueError):
            app.ollama.readiness_target()
        panel = _panel(editor, peer)
        panel.pull_fn = MethodType(editor.BatLLMConfigApp._pull_model, app)
        panel.prepare_download_fn = MethodType(editor.BatLLMConfigApp._prepare_download, app)
        panel.pull()
        assert len(errors) == 1 and "port" in errors[0][1].lower()
        with pytest.raises(ValueError):
            app.ollama.pull_model("tiny", backend="modelito")
        assert peer.requests == []
        assert path.read_bytes() == before


def test_candidate_preserves_valid_url_prefix_and_separate_port(candidate):
    with _wire() as peer:
        states = list(service.download_model_progress(
            "tiny", backend="modelito", url=peer.url + "/proxy", port=peer.port))
        assert states[-1].verified is True
        assert [request[1] for request in peer.requests] == ["/proxy/api/pull", "/proxy/api/tags"]


def test_headless_candidate_uses_raw_configured_endpoint(candidate, monkeypatch):
    with _wire() as peer:
        monkeypatch.setattr(service, "load_config_data", lambda: {"llm": {"url": peer.url, "port": peer.port}})
        states = list(service.download_model_progress("tiny", backend="modelito"))
        assert states[-1].verified
        assert len(peer.requests) == 2


def test_candidate_preserves_layer_counts_without_global_percentage(candidate):
    with _wire() as peer:
        events = list(service.download_model_progress("tiny", url=peer.url, port=peer.port, backend="modelito"))
        assert events[0].completed_bytes == 4 and events[0].total_bytes is None
        assert events[0].layer_digest == "layer-a" and events[0].progress is None
        assert events[0].verified is False
        assert events[-1].verified and events[-1].progress == 1.0
        assert events[0].operation_id == events[-1].operation_id
        assert len(peer.requests) == 2


@pytest.mark.parametrize("consumer", ["screen", "editor"])
@pytest.mark.parametrize("mode", ["success", "unverified", "stall"])
def test_both_management_consumers_use_native_verified_bounded_downloads(candidate, editor, monkeypatch, consumer, mode):
    _clock_now(monkeypatch, editor)
    with _wire(mode) as peer:
        screen = _screen(peer, monkeypatch)
        before = deepcopy(config._config)
        if consumer == "screen":
            call = lambda: screen._pull_model("tiny", backend="modelito", timeout=0.15)
        else:
            client = editor.OllamaClient(peer.url, peer.port)
            call = lambda: client.pull_model("tiny", backend="modelito", timeout=0.15)
        started = time.monotonic()
        if mode == "success":
            assert call()["verified"] is True
        else:
            with pytest.raises(candidate.RuntimeDownloadError) as failure:
                call()
            assert failure.value.code == ("timeout" if mode == "stall" else "unverified")
        assert time.monotonic() - started < 1
        assert [request[0] for request in peer.requests].count("POST") == 1
        assert peer.requests[0] == ("POST", "/api/pull", {"model": "tiny", "stream": True})
        if mode == "stall":
            assert peer.disconnected.wait(0.5)
        else:
            assert peer.requests[1] == ("GET", "/api/tags", None)
        assert config._config == before


@pytest.mark.parametrize("consumer", ["screen", "editor"])
@pytest.mark.parametrize("mode", ["success", "unverified", "remote", "short", "trailing-error"])
def test_both_confirmation_workers_report_only_verified_success(candidate, editor, monkeypatch, consumer, mode):
    _clock_now(monkeypatch, editor)
    _confirm_now(monkeypatch, editor)
    failures = []
    monkeypatch.setattr(editor, "info_popup", lambda title, text: failures.append((title, text)))
    monkeypatch.setattr(editor, "threading", SimpleNamespace(Thread=lambda *, target, **kw: SimpleNamespace(start=target)))
    with _wire(mode) as peer:
        if consumer == "screen":
            screen = _screen(peer, monkeypatch)
            monkeypatch.setattr(screen, "_run_in_thread", lambda job: job())
            screen.request_pull_selected_model()
            if mode == "success":
                assert screen.status_text == f"Model downloaded: tiny at {peer.url}:{peer.port}"
                assert screen.refreshes == [True]
            else:
                assert screen.status_text.startswith("Download failed:")
                assert "Model downloaded:" not in screen.output_log
                assert screen.refreshes == []
            assert not screen.download_in_progress and not screen.download_cancellable
        else:
            panel = _panel(editor, peer)
            panel.pull()
            if mode == "success":
                assert "Done:" in panel.output.text and not failures
            else:
                assert "Done:" not in panel.output.text
                assert failures and failures[0][0] == "Pull failed"
            assert panel._download_cancellation is None and panel.pull_button.text == "Pull"
        if mode == "remote":
            assert [request[1] for request in peer.requests] == ["/api/pull", "/api/tags"]
        elif mode in {"short", "trailing-error"}:
            assert peer.requests == [("POST", "/api/pull", {"model": "tiny", "stream": True})]
            report = screen.output_log if consumer == "screen" else panel.output.text
            assert '"verified": true' not in report
            assert "private-framing-sentinel" not in report
            assert all("private-framing-sentinel" not in str(item) for item in failures)


def test_remote_alias_never_becomes_candidate_success(candidate):
    with _wire("remote") as peer:
        states = []
        with pytest.raises(downloads.RemoteDownloadUnsupported):
            states.extend(service.download_model_progress(
                "tiny", backend="modelito", url=peer.url, port=peer.port))
        assert states and all(not state.verified for state in states)
        assert all(state.phase != "downloaded" for state in states)
        assert len(peer.requests) == 2


@pytest.mark.parametrize("consumer", ["screen", "editor"])
def test_confirmation_has_no_download_side_effect(candidate, editor, monkeypatch, consumer):
    callbacks = []
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog", lambda *a, **kw: callbacks.append(kw["on_confirm"]))
    monkeypatch.setattr(editor, "show_confirmation_dialog", lambda *a: callbacks.append(a[2]))
    with _wire() as peer:
        if consumer == "screen":
            screen = _screen(peer, monkeypatch)
            screen.request_pull_selected_model()
            assert screen._download_cancellation is None
        else:
            panel = _panel(editor, peer)
            panel.pull()
            assert panel._download_cancellation is None
        assert len(callbacks) == 1 and peer.requests == []


@pytest.mark.parametrize("consumer", ["screen", "editor"])
def test_cancel_interrupts_stalled_read_and_retires_queued_callbacks(candidate, editor, monkeypatch, consumer):
    _confirm_now(monkeypatch, editor)
    queued = []
    progress_queued = threading.Event()
    workers = []
    failures = []

    def schedule(callback, *args):
        queued.append(callback)
        if len(queued) >= (2 if consumer == "screen" else 1):
            progress_queued.set()

    def worker(*, target, **kwargs):
        thread = threading.Thread(target=target, **kwargs)
        workers.append(thread)
        return thread

    monkeypatch.setattr(editor.Clock, "schedule_once", schedule)
    monkeypatch.setattr(editor, "info_popup", lambda *args: failures.append(args))
    monkeypatch.setattr(editor, "threading", SimpleNamespace(Thread=worker))
    with _wire("stall") as peer:
        if consumer == "screen":
            screen = _screen(peer, monkeypatch)
            monkeypatch.setattr(screen, "_run_in_thread", lambda job: worker(target=job, daemon=True).start())
            screen.request_pull_selected_model()
            cancel = screen.cancel_active_download
        else:
            panel = _panel(editor, peer)
            panel.pull()
            cancel = panel.cancel_active_download
        try:
            assert peer.blocked.wait(1) and progress_queued.wait(1)
            assert cancel() is True
            for thread in workers:
                thread.join(timeout=1)
                assert not thread.is_alive()
            assert peer.disconnected.wait(0.5)
            while queued:
                queued.pop(0)(0)
            if consumer == "screen":
                text = screen.output_log
                assert "cancelled" in screen.status_text and "unknown" in screen.status_text
                assert screen.refreshes == []
                assert not screen.download_cancellable and not screen.download_in_progress
            else:
                text = panel.output.text
                assert panel.pull_button.text == "Pull" and panel._download_cancellation is None
            assert "pulling layer" not in text and "Done:" not in text and "Model downloaded:" not in text
            assert "unknown" in text and failures == []
            assert len(peer.requests) == 1
        finally:
            cancel()
            for thread in workers:
                thread.join(timeout=2)


@pytest.mark.parametrize("consumer", ["screen", "editor"])
def test_confirmed_operation_keeps_original_endpoint_backend_and_model(candidate, editor, monkeypatch, consumer):
    _clock_now(monkeypatch, editor)
    pending = []
    confirmations = []
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog",
                        lambda title, message, **kw: confirmations.append((message, kw["on_confirm"])))
    monkeypatch.setattr(editor, "show_confirmation_dialog",
                        lambda title, message, confirmed: confirmations.append((message, confirmed)))
    monkeypatch.setattr(editor, "threading", SimpleNamespace(
        Thread=lambda *, target, **kw: SimpleNamespace(start=lambda: pending.append(target))))
    with _wire() as first, _wire() as second:
        if consumer == "screen":
            screen = _screen(first, monkeypatch)
            monkeypatch.setattr(screen, "_run_in_thread", pending.append)
            screen.request_pull_selected_model()
            config.set("llm", "url", second.url)
            config.set("llm", "port", second.port)
            screen.selected_remote_model = "different"
        else:
            app = SimpleNamespace(ollama=editor.OllamaClient(first.url, first.port))
            panel = _panel(editor, first)
            panel.pull_fn = MethodType(editor.BatLLMConfigApp._pull_model, app)
            panel.prepare_download_fn = MethodType(editor.BatLLMConfigApp._prepare_download, app)
            panel.pull()
            app.ollama = editor.OllamaClient(second.url, second.port)
            panel.model_name.text = "different"
        monkeypatch.setenv("BATLLM_DOWNLOAD_BACKEND", "legacy")
        assert len(confirmations) == 1
        assert f"{first.url}:{first.port}" in confirmations[0][0]
        assert first.requests == second.requests == []
        confirmations[0][1]()
        assert len(pending) == 1
        pending[0]()
        assert first.requests == [
            ("POST", "/api/pull", {"model": "tiny", "stream": True}),
            ("GET", "/api/tags", None),
        ]
        assert second.requests == []
        if consumer == "screen":
            assert screen.refreshes == []
            assert f"{first.url}:{first.port}" in screen.status_text
        else:
            assert f"{first.url}:{first.port}" in panel.output.text
            assert "Done:" in panel.output.text


@pytest.mark.parametrize("consumer", ["screen", "editor"])
def test_observed_verified_terminal_cannot_be_retroactively_cancelled(candidate, editor, monkeypatch, consumer):
    _confirm_now(monkeypatch, editor)
    queued = []
    monkeypatch.setattr(editor, "threading", SimpleNamespace(
        Thread=lambda *, target, **kw: SimpleNamespace(start=target)))
    with _wire() as peer:
        if consumer == "screen":
            screen = _screen(peer, monkeypatch)
            monkeypatch.setattr(screen, "_run_in_thread", lambda job: job())
            start = screen.request_pull_selected_model
            cancel = screen.cancel_active_download
            output = lambda: screen.output_log
        else:
            panel = _panel(editor, peer)
            start = panel.pull
            cancel = panel.cancel_active_download
            output = lambda: panel.output.text
        monkeypatch.setattr(editor.Clock, "schedule_once", lambda callback, *a: queued.append(callback))
        start()
        while '"verified": true' not in output():
            assert queued
            queued.pop(0)(0)
        assert queued  # The final application completion callback is still pending.
        assert cancel() is False
        while queued:
            queued.pop(0)(0)
        assert "unknown" not in output().split('"verified": true')[-1]
        if consumer == "screen":
            assert screen.status_text.startswith("Model downloaded: tiny")
            assert not screen.download_in_progress
        else:
            assert "Done:" in output()
