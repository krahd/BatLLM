"""Confirmed model-operation candidate, with no live daemon or destructive tests."""
from importlib import import_module
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from types import SimpleNamespace, MethodType

import pytest

from llm import model_operations as operations
from view import model_mutation_dialog as dialog
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture(autouse=True)
def isolate_selector(monkeypatch):
    monkeypatch.delenv("BATLLM_MODEL_OPERATIONS_BACKEND", raising=False)


@pytest.fixture
def api(monkeypatch):
    try:
        api = import_module("modelito.runtime")
    except ImportError:
        pytest.skip("Requires the explicit Modelito model operations candidate")
    if not hasattr(api, "DeletedModel"):
        pytest.skip("Requires the explicit Modelito model operations candidate")
    monkeypatch.setenv("BATLLM_MODEL_OPERATIONS_BACKEND", "modelito")
    return api


@pytest.fixture
def runtime(api):
    endpoint = "http://127.0.0.1:11434"
    calls = []

    class Runtime:
        def __init__(self, *, provider, endpoint, application_id):
            assert provider == "ollama" and application_id == "batllm"
            self.endpoint = endpoint

        def inspect(self, model, **kwargs):
            calls.append(("inspect", self.endpoint, model, kwargs))
            return api.RuntimeInspection(
                "ollama", self.endpoint, "batllm", model=model, verified_runtime=True,
                model_present=True, installed_model=api.InstalledModel("tiny:latest", "digest"))

        def delete(self, model, **kwargs):
            calls.append(("delete", self.endpoint, model, kwargs))
            return api.DeletedModel("ollama", self.endpoint, "batllm", model, "digest")

        def unload(self, model, **kwargs):
            calls.append(("unload", self.endpoint, model, kwargs))
            return api.UnloadedModel("ollama", self.endpoint, "batllm", model, "digest", "unloaded")

        def list_running_models(self, **kwargs):
            calls.append(("running", self.endpoint, kwargs))
            return (api.RunningModel("tiny:latest", "digest"),)

    return SimpleNamespace(endpoint=endpoint, factory=Runtime, calls=calls)


def test_default_legacy_and_invalid_selectors():
    assert operations.model_operations_backend() == "modelito"
    with pytest.raises(ValueError):
        operations.model_operations_backend("auto")


def test_no_candidate_fallback(monkeypatch):
    def missing(_):
        raise ImportError("missing")
    monkeypatch.setattr(operations.importlib, "import_module", missing)
    with pytest.raises(operations.ModelOperationsUnavailable, match="no legacy fallback"):
        operations.prepare_mutation("tiny", operation="delete", endpoint="http://localhost:11434",
                                    backend="modelito")


@pytest.mark.parametrize("operation", ["delete", "unload"])
def test_headless_target_and_consent(runtime, operation):
    target = operations.prepare_mutation(
        "tiny", endpoint=runtime.endpoint, operation=operation, runtime_factory=runtime.factory)
    assert target == operations.ModelMutationTarget(runtime.endpoint, "tiny:latest", "digest", operation)
    assert [call[0] for call in runtime.calls] == ["inspect"]
    with pytest.raises(ValueError):
        operations.execute_mutation(target, confirm_shared=False, runtime_factory=runtime.factory)
    result = operations.execute_mutation(target, confirm_shared=True, runtime_factory=runtime.factory)
    assert result.digest == "digest"
    assert runtime.calls[-1][:3] == (operation, runtime.endpoint, "tiny:latest")
    assert runtime.calls[-1][3]["expected_digest"] == "digest"
    assert runtime.calls[-1][3]["confirm_shared"] is True


def test_running_inventory_does_not_mutate(runtime):
    assert operations.running_models(endpoint=runtime.endpoint, runtime_factory=runtime.factory)[0].name == "tiny:latest"
    assert [call[0] for call in runtime.calls] == ["running"]


@pytest.fixture
def flow(api, runtime, monkeypatch):
    owner = SimpleNamespace(endpoint=runtime.endpoint, model="tiny")
    prepared = operations.prepare_mutation
    executed = operations.execute_mutation
    dialogs, statuses, completed, workers, callbacks = [], [], [], [], []
    monkeypatch.setattr(operations, "prepare_mutation",
                        lambda *a, **kw: prepared(*a, **kw, runtime_factory=runtime.factory))
    monkeypatch.setattr(operations, "execute_mutation",
                        lambda *a, **kw: executed(*a, **kw, runtime_factory=runtime.factory))
    monkeypatch.setattr(dialog, "show_confirmation_dialog", lambda *a: dialogs.append(a))
    monkeypatch.setattr(dialog.Clock, "schedule_once", lambda fn, *a: callbacks.append(fn))

    def request(operation="delete"):
        dialog.request_mutation(
            owner, operation=operation, model=owner.model, get_endpoint=lambda: owner.endpoint,
            set_status=statuses.append, on_verified=completed.append,
            context_current=lambda: owner.model == "tiny", run_worker=workers.append)
        workers.pop(0)()
        callbacks.pop(0)(0)

    return SimpleNamespace(owner=owner, request=request, calls=runtime.calls, dialogs=dialogs,
                           statuses=statuses, completed=completed, workers=workers, callbacks=callbacks)


def test_dialog_freezes_target_before_consent_and_executes_once(flow):
    flow.request()
    assert [call[0] for call in flow.calls] == ["inspect"]
    _, message, confirm, _ = flow.dialogs[0]
    assert flow.owner.endpoint in message and "tiny:latest" in message and "digest" in message
    confirm()
    confirm()
    assert len(flow.workers) == 1
    flow.workers.pop(0)()
    flow.callbacks.pop(0)(0)
    assert [call[0] for call in flow.calls] == ["inspect", "delete"]
    assert len(flow.completed) == 1


@pytest.mark.parametrize("change", ["endpoint", "model", "superseded"])
def test_stale_dialog_cannot_mutate(flow, change):
    flow.request()
    _, _, confirm, _ = flow.dialogs[0]
    if change == "endpoint":
        flow.owner.endpoint = "http://127.0.0.1:11435"
    elif change == "model":
        flow.owner.model = "other"
    else:
        flow.request("unload")
    confirm()
    assert not flow.workers
    assert all(call[0] == "inspect" for call in flow.calls)


def test_cancel_prevents_mutation(flow):
    flow.request()
    _, _, confirm, cancel = flow.dialogs[0]
    cancel()
    confirm()
    assert not flow.workers
    assert [call[0] for call in flow.calls] == ["inspect"]


def test_queued_worker_retires_when_target_changes(flow):
    flow.request()
    flow.dialogs[0][2]()
    flow.owner.endpoint = "http://127.0.0.1:11435"
    flow.workers.pop(0)()
    flow.callbacks.pop(0)(0)
    assert not flow.owner._model_mutation_inflight
    assert [call[0] for call in flow.calls] == ["inspect"]


def test_stale_verified_callback_cannot_change_preferences(flow):
    flow.request()
    flow.dialogs[0][2]()
    flow.workers.pop(0)()
    flow.owner.model = "other"
    flow.callbacks.pop(0)(0)
    assert not flow.completed
    assert not flow.owner._model_mutation_inflight
    assert [call[0] for call in flow.calls] == ["inspect", "delete"]


def test_main_delete_routes_candidate_without_legacy(api, monkeypatch):
    calls = []
    monkeypatch.setattr(dialog, "request_mutation", lambda *a, **kw: calls.append(kw))
    owner = SimpleNamespace(selected_local_model="tiny", _readiness_target=lambda: "endpoint",
                            _set_status=lambda _: None, _run_in_thread=lambda f: f())
    OllamaConfigScreen.request_delete_selected_model(owner)
    assert calls[0]["operation"] == "delete" and calls[0]["model"] == "tiny"
    assert calls[0]["get_endpoint"]() == "endpoint"
    owner.selected_local_model = "other"
    assert not calls[0]["context_current"]()


@pytest.mark.parametrize("operation,method", [("unload", "stop"), ("delete", "delete")])
def test_standalone_routes_candidate_and_guards_client(api, monkeypatch, operation, method):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    editor = import_module("configs.configurator")
    calls = []
    monkeypatch.setattr(dialog, "request_mutation", lambda *a, **kw: calls.append(kw))
    original = SimpleNamespace(readiness_target=lambda: "endpoint")
    owner = SimpleNamespace(client=original, spinner=SimpleNamespace(text="tiny"))
    owner.mutation_client_fn = lambda: owner.client
    owner._request_candidate_mutation = MethodType(editor.LocalModelsPanel._request_candidate_mutation, owner)
    getattr(editor.LocalModelsPanel, method)(owner)
    assert calls[0]["operation"] == operation and calls[0]["model"] == "tiny"
    assert calls[0]["context_current"]()
    owner.client = object()
    assert not calls[0]["context_current"]()

@contextmanager
def _peer(operation):
    requests = []
    state = {"installed": True, "running": operation == "unload"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, data):
            body = json.dumps(data).encode() if data is not None else b""
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            requests.append(("GET", self.path, None))
            if self.path == "/prefix/api/version":
                self.reply({"version": "fixture"})
            elif self.path in ("/prefix/api/tags", "/prefix/api/ps"):
                present = state["installed"] if self.path.endswith("tags") else state["running"]
                self.reply({"models": [{"name": "tiny:latest", "digest": "digest"}] if present else []})
            else:
                self.send_error(404)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(("POST", self.path, payload))
            state["running"] = False
            self.reply({"model": "tiny:latest", "done": True, "done_reason": "unload", "response": ""})

        def do_DELETE(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(("DELETE", self.path, payload))
            state["installed"] = False
            self.reply(None)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/prefix", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("operation,method,path", [
    ("unload", "POST", "/prefix/api/generate"),
    ("delete", "DELETE", "/prefix/api/delete"),
])
def test_actual_modelito_wire_target_and_verified_operation(api, operation, method, path, monkeypatch):
    monkeypatch.setattr("modelito._http_deadline._PROXIES", {})
    with _peer(operation) as (endpoint, requests):
        target = operations.prepare_mutation("tiny", endpoint=endpoint, operation=operation)
        assert all(row[0] == "GET" for row in requests)
        result = operations.execute_mutation(target, confirm_shared=True)
        assert result.endpoint == endpoint and result.model == "tiny:latest"
        mutations = [row for row in requests if row[0] != "GET"]
        assert len(mutations) == 1 and mutations[0][:2] == (method, path)
        assert mutations[0][2]["model"] == "tiny:latest"
        assert requests[-1][1] == ("/prefix/api/ps" if operation == "unload" else "/prefix/api/tags")

def test_inflight_mutation_refuses_overlapping_confirmation(flow):
    flow.request()
    flow.dialogs[0][2]()
    assert flow.owner._model_mutation_inflight
    dialog.request_mutation(
        flow.owner, operation="unload", model="tiny", get_endpoint=lambda: flow.owner.endpoint,
        set_status=flow.statuses.append, on_verified=flow.completed.append,
        run_worker=flow.workers.append)
    assert len(flow.workers) == 1 and len(flow.dialogs) == 1
    assert "already awaiting verification" in flow.statuses[-1]
    flow.workers.pop(0)()
    flow.callbacks.pop(0)(0)
    assert not flow.owner._model_mutation_inflight
    assert [call[0] for call in flow.calls] == ["inspect", "delete"]
