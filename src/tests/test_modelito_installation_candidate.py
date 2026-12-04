"""Installation candidate consumer boundaries without real installation or browsers."""

from types import SimpleNamespace
from importlib import import_module

import pytest

from llm import installation, service
from view import installation_dialog
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture
def api(monkeypatch):
    try:
        runtime = import_module("modelito.runtime")
    except ImportError:
        pytest.skip("requires Modelito installation candidate")
    if not hasattr(runtime.RuntimeManager, "inspect_installation"):
        pytest.skip("requires Modelito installation candidate")
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "modelito")
    return runtime


def test_installation_default_and_invalid(monkeypatch):
    monkeypatch.delenv("BATLLM_INSTALLATION_BACKEND", raising=False)
    assert installation.installation_backend() == "legacy"
    with pytest.raises(ValueError):
        installation.installation_backend("invalid")


def test_remote_not_local(api):
    evidence = installation.inspect_installation(endpoint="https://example.invalid:11434")
    assert evidence.status == "unsupported"


@pytest.fixture
def flow(api, monkeypatch):
    endpoint = "http://127.0.0.1:11434"
    evidence = api.RuntimeInstallation("ollama", endpoint, "batllm", "candidate_found",
                                       executable="/fixture/ollama")
    plan = api.RuntimeInstallPlan("ollama", endpoint, "batllm", "update", "linux",
                                  "awaiting_user", "https://docs.ollama.com/linux")
    verified = api.RuntimeInstallation("ollama", endpoint, "batllm", "verified",
                                       executable=evidence.executable, client_version="0.12.6")
    calls, presented, statuses = [], [], []
    monkeypatch.setattr(installation, "inspect_installation", lambda **kw: calls.append(("inspect", kw)) or evidence)
    monkeypatch.setattr(installation, "plan_installation", lambda **kw: calls.append(("plan", kw)) or plan)
    monkeypatch.setattr(installation, "verify_installation", lambda **kw: calls.append(("verify", kw)) or verified)
    monkeypatch.setattr(installation_dialog.Clock, "schedule_once", lambda fn, *a: fn(0))
    monkeypatch.setattr(installation_dialog, "_show_setup", lambda *args: presented.append(args))
    monkeypatch.setattr(installation_dialog.webbrowser, "open", lambda url: calls.append(("browser", url)) or True)
    owner = SimpleNamespace(endpoint=endpoint)
    def request():
        installation_dialog.request_setup(owner, get_endpoint=lambda: owner.endpoint,
                                           set_status=statuses.append, run_worker=lambda f: f())
    return SimpleNamespace(owner=owner, request=request, calls=calls, presented=presented, statuses=statuses)


def test_discovery_requires_explicit_action(flow):
    flow.request()
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    _, _, _, verify = flow.presented[0]
    verify()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "verify"]
    assert flow.calls[-1][1]["executable"] == "/fixture/ollama"


def test_browser_requires_explicit_action(flow):
    flow.request()
    _, _, open_instructions, _ = flow.presented[0]
    open_instructions()
    assert flow.calls[-1] == ("browser", "https://docs.ollama.com/linux")
    assert not any(name == "verify" for name, _ in flow.calls)


def test_stale_endpoint_rejects_actions(flow):
    flow.request()
    _, _, open_instructions, verify = flow.presented[0]
    flow.owner.endpoint = "http://127.0.0.1:11435"
    open_instructions()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


def test_superseded_dialog_rejects_actions(flow):
    flow.request()
    _, _, open_instructions, verify = flow.presented[0]
    flow.request()
    open_instructions()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect", "plan"]


def test_main_screen_routes_candidate(api, monkeypatch):
    calls = []
    monkeypatch.setattr(installation_dialog, "request_setup", lambda *a, **kw: calls.append((a, kw)))
    owner = SimpleNamespace(_readiness_target=lambda: "endpoint", _run_in_thread=lambda f: f())
    OllamaConfigScreen.request_install_ollama(owner)
    assert calls[0][0] == (owner,)
    assert calls[0][1]["get_endpoint"]() == "endpoint"


def test_cli_distinguishes_awaiting_user_and_verification(flow, monkeypatch):
    monkeypatch.setattr(service, "load_config_data", lambda *_: {"llm": {"url": flow.owner.endpoint}})
    assert service.main(["install", "--installation-backend", "modelito"]) == 2
    assert service.main(["inspect-installation", "--installation-backend", "modelito"]) == 2
    assert service.main(["verify-installation", "--installation-backend", "modelito"]) == 1
    assert service.main(["verify-installation", "--installation-backend", "modelito",
                         "--executable", "/fixture/ollama"]) == 0


def test_missing_candidate_never_falls_back(monkeypatch):
    monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "modelito")
    def unavailable(_):
        raise ImportError("not installed")
    monkeypatch.setattr(installation.importlib, "import_module", unavailable)
    with pytest.raises(installation.InstallationCandidateUnavailable, match="No legacy fallback"):
        installation.inspect_installation(endpoint="http://127.0.0.1:11434")


def test_standalone_routes_candidate_with_owner_guard(api, monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    mod = import_module("configs.configurator")
    calls = []
    monkeypatch.setattr(installation_dialog, "request_setup", lambda *a, **kw: calls.append((a, kw)))
    client = SimpleNamespace(readiness_target=lambda: "endpoint")
    owner = SimpleNamespace(ollama=client, _set_status=lambda _: None)
    cls = next(c for c in vars(mod).values() if isinstance(c, type)
               and c.__module__ == mod.__name__ and "request_install_ollama" in vars(c))
    cls.request_install_ollama(owner)
    assert calls[0][0] == (owner,)
    assert calls[0][1]["get_endpoint"]() == "endpoint"
    assert calls[0][1]["context_current"]()
    owner.ollama = object()
    assert not calls[0][1]["context_current"]()
