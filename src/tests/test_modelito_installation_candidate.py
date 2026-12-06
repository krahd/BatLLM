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
    monkeypatch.setattr(installation, "resume_installation", lambda **kw: calls.append(("resume", kw)) or verified)
    monkeypatch.setattr(installation_dialog.Clock, "schedule_once", lambda fn, *a: fn(0))
    monkeypatch.setattr(installation_dialog, "_show_setup", lambda *args: presented.append(args))
    monkeypatch.setattr(installation_dialog.webbrowser, "open", lambda url: calls.append(("browser", url)) or True)
    owner = SimpleNamespace(endpoint=endpoint)
    def request(run_worker=lambda f: f()):
        installation_dialog.request_setup(owner, get_endpoint=lambda: owner.endpoint,
                                           set_status=statuses.append, run_worker=run_worker)
    return SimpleNamespace(owner=owner, request=request, calls=calls, presented=presented, statuses=statuses)


def test_discovery_requires_explicit_action(flow):
    flow.request()
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    _, _, _, verify = flow.presented[0][:4]
    verify()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "verify"]
    assert flow.calls[-1][1]["executable"] == "/fixture/ollama"


def test_browser_requires_explicit_action(flow):
    flow.request()
    _, _, open_instructions, _ = flow.presented[0][:4]
    open_instructions()
    assert flow.calls[-1] == ("browser", "https://docs.ollama.com/linux")
    assert not any(name == "verify" for name, _ in flow.calls)


def test_stale_endpoint_rejects_actions(flow):
    flow.request()
    _, _, open_instructions, verify = flow.presented[0][:4]
    flow.owner.endpoint = "http://127.0.0.1:11435"
    open_instructions()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


def test_superseded_dialog_rejects_actions(flow):
    flow.request()
    _, _, open_instructions, verify = flow.presented[0][:4]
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


def test_exact_release_resume_refuses_unconfirmed_or_foreign_plan(api):
    """Exercise the real upstream boundary with BatLLM's actual scoped plan."""
    if not hasattr(api.RuntimeManager, "resume_installation"):
        pytest.skip("requires Modelito exact-release installation candidate")
    endpoint = "http://127.0.0.1:11434"
    plan = installation.plan_installation(endpoint=endpoint, action="update")
    runtime = api.RuntimeManager(provider="ollama", endpoint=endpoint, application_id="batllm")
    other = api.RuntimeManager(provider="ollama", endpoint=endpoint, application_id="other-app")
    assert plan.status == "awaiting_user"
    assert plan.application_id == "batllm"
    kwargs = dict(expected_executable="/never-execute/ollama", release_version="0.40.18")
    with pytest.raises(ValueError, match="Confirm completion"):
        runtime.resume_installation(plan, user_step_completed=False, **kwargs)
    with pytest.raises(ValueError, match="matching current local installation plan"):
        other.resume_installation(plan, user_step_completed=True, **kwargs)


def test_exact_release_resume_and_distribution_refuse_remote_plan(api, tmp_path):
    if not hasattr(api.RuntimeManager, "resume_installation"):
        pytest.skip("requires Modelito exact-release installation candidate")
    endpoint = "https://example.invalid:11434"
    plan = installation.plan_installation(endpoint=endpoint)
    runtime = api.RuntimeManager(provider="ollama", endpoint=endpoint, application_id="batllm")
    assert plan.status == "unsupported"
    with pytest.raises(ValueError, match="matching current local installation plan"):
        runtime.resume_installation(plan, expected_executable="/never-execute/ollama",
                                    release_version="0.40.18", user_step_completed=True)
    with pytest.raises(ValueError, match="matching current local installation plan"):
        runtime.validate_installation_distribution(plan, artifact=tmp_path / "absent",
                                                   release_version="0.40.18")


def test_same_dialog_resumes_original_plan_after_guide(flow):
    flow.request()
    _, plan, open_instructions, _, resume, _ = flow.presented[0]
    if resume is None:
        pytest.skip("requires Modelito exact-release installation candidate")
    open_instructions()
    open_instructions()
    resume("/fixture/ollama", "0.12.6")
    resume("/fixture/other", "0.12.7")
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "browser", "resume"]
    assert flow.calls[-1][1] == dict(endpoint=flow.owner.endpoint, plan=plan,
                                    executable="/fixture/ollama", release_version="0.12.6",
                                    user_step_completed=True, backend="modelito")
    assert flow.calls[-1][1]["plan"] is plan
    assert flow.statuses[-1] == "CLI client version verified: 0.12.6. Server readiness not tested."


def test_same_dialog_resume_rejects_stale_target_and_empty_inputs(flow):
    flow.request()
    resume = flow.presented[0][4]
    if resume is None:
        pytest.skip("requires Modelito exact-release installation candidate")
    resume("", "0.12.6")
    resume("/fixture/ollama", "")
    flow.owner.endpoint = "http://127.0.0.1:11435"
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


def test_same_dialog_resume_rejects_superseded_plan(flow):
    flow.request()
    resume = flow.presented[0][4]
    if resume is None:
        pytest.skip("requires Modelito exact-release installation candidate")
    flow.request()
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect", "plan"]


def test_exact_resume_bridge_real_upstream_version_match(api, monkeypatch):
    if not hasattr(api.RuntimeManager, "resume_installation"):
        pytest.skip("requires Modelito exact-release installation candidate")
    endpoint = "http://127.0.0.1:11434"
    plan = installation.plan_installation(endpoint=endpoint)
    executable = "/fixture/ollama"
    module = import_module("modelito._runtime_installation")
    calls = []

    def probe(manager, path, timeout):
        calls.append((manager.endpoint, path, timeout))
        return api.RuntimeInstallation("ollama", endpoint, "batllm", "verified",
                                       executable=path, client_version="0.12.6")

    monkeypatch.setattr(module, "verify_installation", probe)
    kwargs = dict(endpoint=endpoint, plan=plan, executable=executable,
                  release_version="0.12.6", timeout=3.0)
    with pytest.raises(ValueError, match="Confirm completion"):
        installation.resume_installation(user_step_completed=False, **kwargs)
    assert not calls
    evidence = installation.resume_installation(user_step_completed=True, **kwargs)
    assert evidence.status == "verified"
    assert calls == [(endpoint, executable, 3.0)]
    kwargs["release_version"] = "0.12.7"
    evidence = installation.resume_installation(user_step_completed=True, **kwargs)
    assert evidence.status == "unknown"
    assert evidence.failure.code == "installation_version_changed"
    assert len(calls) == 2


def test_cancelled_setup_does_not_open_queued_browser_or_resume(flow):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, open_instructions, verify, resume, cancel = flow.presented[0]
    if resume is None:
        pytest.skip("requires Modelito exact-release installation candidate")
    open_instructions()
    assert len(workers) == 1
    cancel()
    workers.pop(0)()
    verify()
    resume("/fixture/ollama", "0.12.6")
    assert not workers
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


def test_resume_retires_queued_guide(flow):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, open_instructions, _, resume, _ = flow.presented[0]
    if resume is None:
        pytest.skip("requires Modelito exact-release installation candidate")
    open_instructions()
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 2
    workers.pop(0)()
    workers.pop(0)()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "resume"]


def test_earlier_candidate_preserves_original_one_shot_guide(flow, monkeypatch):
    monkeypatch.setattr(installation, "supports_exact_resume", lambda: False)
    flow.request()
    _, _, open_instructions, verify, resume, _ = flow.presented[0]
    assert resume is None
    open_instructions()
    verify()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "browser"]
