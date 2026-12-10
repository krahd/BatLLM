"""Installation candidate consumer boundaries without real installation or browsers."""

from dataclasses import replace
from types import SimpleNamespace
from importlib import import_module
import sys

import pytest

from llm import installation, service
from view import installation_dialog
from view.ollama_config_screen import OllamaConfigScreen


_REAL_SHOW_SETUP = installation_dialog._show_setup


@pytest.fixture
def api():
    runtime = import_module("modelito.runtime")
    return runtime


def test_installation_default_and_invalid(monkeypatch):
    monkeypatch.delenv("BATLLM_INSTALLATION_BACKEND", raising=False)
    assert installation.installation_backend() == "modelito"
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
    calls, presented, statuses, watches = [], [], [], []
    monkeypatch.setattr(installation, "inspect_installation", lambda **kw: calls.append(("inspect", kw)) or evidence)
    monkeypatch.setattr(installation, "plan_installation", lambda **kw: calls.append(("plan", kw)) or plan)
    monkeypatch.setattr(installation, "verify_installation", lambda **kw: calls.append(("verify", kw)) or verified)
    monkeypatch.setattr(installation, "resume_installation", lambda **kw: calls.append(("resume", kw)) or verified)
    monkeypatch.setattr(installation, "validate_distribution", lambda **kw: calls.append(("distribution", kw)) or "a" * 64)
    monkeypatch.setattr(installation_dialog.Clock, "schedule_once", lambda fn, *a: fn(0))

    def schedule_interval(fn, interval):
        assert interval == 0.1
        watch = SimpleNamespace(active=True)
        watch.cancel = lambda: setattr(watch, "active", False)

        def tick():
            if watch.active and fn(interval) is False:
                watch.cancel()

        watch.tick = tick
        watches.append(watch)
        return watch

    monkeypatch.setattr(installation_dialog.Clock, "schedule_interval", schedule_interval)
    monkeypatch.setattr(installation_dialog, "_show_setup", lambda *args: presented.append(args))
    monkeypatch.setattr(installation_dialog.webbrowser, "open", lambda url: calls.append(("browser", url)) or True)
    owner = SimpleNamespace(endpoint=endpoint)
    def request(run_worker=lambda f: f()):
        installation_dialog.request_setup(owner, get_endpoint=lambda: owner.endpoint,
                                           set_status=statuses.append, run_worker=run_worker)
    return SimpleNamespace(owner=owner, request=request, calls=calls, presented=presented,
                           statuses=statuses, watches=watches)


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
    assert hasattr(api.RuntimeManager, "resume_installation")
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
    assert hasattr(api.RuntimeManager, "resume_installation")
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
    _, plan, open_instructions, _, resume, _ = flow.presented[0][:6]
    assert resume is not None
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


def test_same_dialog_reinspection_discovers_new_cli_without_execution(flow, monkeypatch):
    flow.request()
    evidence, plan, _, verify, resume, _, check, reinspect = flow.presented[0]
    observed = replace(evidence, executable="/new/ollama")
    monkeypatch.setattr(installation, "inspect_installation",
                        lambda **kw: flow.calls.append(("inspect", kw)) or observed)
    results = []
    assert reinspect(lambda *args: results.append(args))
    assert results == [(observed, installation.installation_message(observed))]
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect"]
    resume(observed.executable, "0.12.6")
    assert flow.calls[-1][0] == "resume"
    assert flow.calls[-1][1]["plan"] is plan
    assert flow.calls[-1][1]["executable"] == observed.executable
    verify()
    assert not reinspect(lambda *_: pytest.fail("consumed dialog"))


@pytest.mark.parametrize("retire", ["cancel", "endpoint", "supersede"])
def test_reinspection_blocks_overlapping_actions_and_stale_results(flow, retire):
    workers, results = [], []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, _, verify, resume, cancel, check, reinspect = flow.presented[0]
    assert reinspect(lambda *args: results.append(args))
    assert not reinspect(lambda *_: pytest.fail("duplicate inspection"))
    assert not check("/fixture/asset", "0.12.6", lambda *_: pytest.fail("overlap"))
    verify()
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 1
    if retire == "cancel":
        cancel()
    elif retire == "endpoint":
        flow.owner.endpoint = "http://127.0.0.1:11435"
    else:
        flow.request()
    workers.pop(0)()
    assert not results
    assert not any(name in ("verify", "resume", "distribution") for name, _ in flow.calls)


def test_reinspection_result_retired_between_worker_and_ui_callback(flow, monkeypatch):
    workers, callbacks, results = [], [], []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    reinspect = flow.presented[0][7]
    monkeypatch.setattr(installation_dialog.Clock, "schedule_once",
                        lambda fn, *a: callbacks.append(fn))
    assert reinspect(lambda *args: results.append(args))
    workers.pop(0)()
    assert len(callbacks) == 1
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect"]
    installation_dialog.retire_setup(flow.owner)
    callbacks.pop(0)(0)
    assert not results


def test_reinspection_failure_clears_previous_verify_authority(flow, monkeypatch):
    flow.request()
    evidence, _, _, verify, _, _, _, reinspect = flow.presented[0]
    missing = replace(evidence, status="not_found", executable=None)
    monkeypatch.setattr(installation, "inspect_installation", lambda **kw: missing)
    results = []
    assert reinspect(lambda *args: results.append(args))
    assert results[0][0] is missing
    verify()
    assert not any(name == "verify" for name, _ in flow.calls)
    monkeypatch.setattr(installation, "inspect_installation",
                        lambda **kw: (_ for _ in ()).throw(OSError("fixture unavailable")))
    assert reinspect(lambda *args: results.append(args))
    assert results[-1][0] is None
    verify()
    assert not any(name == "verify" for name, _ in flow.calls)


@pytest.mark.parametrize("invalid", ["/other/ollama", "ollama", "/fixture/ollama ", None])
def test_resume_requires_exact_discovered_path_before_consuming_plan(flow, invalid):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    resume = flow.presented[0][4]
    resume(invalid, "0.12.6")
    assert not workers
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 1
    workers.pop(0)()
    assert flow.calls[-1][0] == "resume"


def test_resume_requires_reinspection_after_missing_or_failed_discovery(flow, monkeypatch):
    flow.request()
    evidence, plan, _, _, resume, _, _, reinspect = flow.presented[0]
    missing = replace(evidence, status="not_found", executable=None)
    monkeypatch.setattr(installation, "inspect_installation", lambda **kw: missing)
    assert reinspect(lambda *_: None)
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    monkeypatch.setattr(installation, "inspect_installation",
                        lambda **kw: (_ for _ in ()).throw(OSError("fixture unavailable")))
    assert reinspect(lambda *_: None)
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    observed = replace(evidence, executable="/new/ollama")
    monkeypatch.setattr(installation, "inspect_installation", lambda **kw: observed)
    assert reinspect(lambda *_: None)
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    resume(observed.executable, "0.12.6")
    assert flow.calls[-1][0] == "resume"
    assert flow.calls[-1][1]["plan"] is plan
    assert flow.calls[-1][1]["executable"] == observed.executable


def test_same_dialog_resume_rejects_stale_target_and_empty_inputs(flow):
    flow.request()
    resume = flow.presented[0][4]
    assert resume is not None
    resume("", "0.12.6")
    resume("/fixture/ollama", "")
    flow.owner.endpoint = "http://127.0.0.1:11435"
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


@pytest.mark.parametrize("invalid", ["", "latest", "v0.12.6", "0.12", "0.12.6-rc1",
                                     " 0.12.6", "0.12.6 ", "０.12.6", None])
def test_invalid_release_does_not_consume_plan_or_queue_work(flow, invalid):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    resume, check = flow.presented[0][4], flow.presented[0][6]
    resume("/fixture/ollama", invalid)
    assert not check("/fixture/asset", invalid, lambda *_: pytest.fail("unexpected result"))
    assert not check("/fixture/asset", invalid, lambda *_: pytest.fail("unexpected download"),
                     max_bytes=1024)
    assert not workers
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 1
    workers.pop(0)()
    assert flow.calls[-1][0] == "resume"


def test_same_dialog_resume_rejects_superseded_plan(flow):
    flow.request()
    resume = flow.presented[0][4]
    assert resume is not None
    flow.request()
    resume("/fixture/ollama", "0.12.6")
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect", "plan"]


def test_exact_resume_bridge_real_upstream_version_match(api, monkeypatch):
    assert hasattr(api.RuntimeManager, "resume_installation")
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
    _, _, open_instructions, verify, resume, cancel = flow.presented[0][:6]
    assert resume is not None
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
    _, _, open_instructions, _, resume, _ = flow.presented[0][:6]
    assert resume is not None
    open_instructions()
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 2
    workers.pop(0)()
    workers.pop(0)()
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "resume"]


def test_incomplete_installation_api_fails_before_setup(api, monkeypatch):
    monkeypatch.delattr(api.RuntimeManager, "resume_installation")
    with pytest.raises(installation.InstallationCandidateUnavailable, match="incompatible"):
        installation.inspect_installation(endpoint="http://127.0.0.1:11434")


def test_distribution_check_is_explicit_and_retains_plan(flow):
    flow.request()
    _, plan, _, _, resume, _, check = flow.presented[0][:7]
    assert check is not None
    results = []
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    assert check("/fixture/distribution", "0.12.6", results.append)
    call = flow.calls[-1][1]
    assert call["plan"] is plan
    assert call["confirmed"] is True
    assert call["endpoint"] == flow.owner.endpoint
    assert call["artifact"] == "/fixture/distribution"
    assert call["release_version"] == "0.12.6"
    assert "SHA-256 " + "a" * 64 in results[0]
    assert "installed CLI unverified" in results[0]
    resume("/fixture/ollama", "0.12.6")
    assert flow.calls[-1][0] == "resume"
    assert flow.calls[-1][1]["plan"] is plan


def test_distribution_cancel_before_worker_does_not_access_file(flow):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, _, verify, resume, cancel, check = flow.presented[0][:7]
    assert check is not None
    results = []
    assert check("/fixture/distribution", "0.12.6", results.append)
    assert not check("/fixture/other", "0.12.6", results.append)
    verify()
    resume("/fixture/ollama", "0.12.6")
    assert len(workers) == 1
    cancel()
    workers.pop(0)()
    assert not results
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]


def test_distribution_superseded_worker_cannot_publish(flow):
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    check = flow.presented[0][6]
    assert check is not None
    results = []
    assert check("/fixture/distribution", "0.12.6", results.append)
    flow.request()
    workers.pop(0)()
    assert not results
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "inspect", "plan"]


def test_distribution_bridge_consent_and_digest(api, monkeypatch):

    endpoint = "http://127.0.0.1:11434"
    plan = installation.plan_installation(endpoint=endpoint)
    calls = []
    def validate(manager, selected, **kwargs):
        calls.append((manager, selected, kwargs))
        return "a" * 64
    monkeypatch.setattr(api.RuntimeManager, "validate_installation_distribution", validate)
    token = installation.distribution_cancellation()
    args = dict(endpoint=endpoint, plan=plan, artifact="/fixture/distribution",
                release_version="0.12.6", cancellation=token)
    with pytest.raises(ValueError, match="Confirm"):
        installation.validate_distribution(confirmed=False, **args)
    assert not calls
    assert installation.validate_distribution(confirmed=True, **args) == "a" * 64
    assert calls[0][1] is plan
    assert calls[0][2] == dict(artifact="/fixture/distribution", release_version="0.12.6",
                               cancellation=token)
    monkeypatch.setattr(api.RuntimeManager, "validate_installation_distribution", lambda *a, **k: "invalid")
    with pytest.raises(RuntimeError, match="incompatible distribution digest"):
        installation.validate_distribution(confirmed=True, **args)


def test_distribution_bridge_maps_real_provider_failure(api, monkeypatch):

    endpoint = "http://127.0.0.1:11434"
    plan = installation.plan_installation(endpoint=endpoint)
    def fail(*args, **kwargs):
        raise api.RuntimeOperationError("fixture failure", code="distribution_digest")
    monkeypatch.setattr(api.RuntimeManager, "validate_installation_distribution", fail)
    with pytest.raises(RuntimeError, match="distribution_digest"):
        installation.validate_distribution(endpoint=endpoint, plan=plan,
                                           artifact="/fixture/distribution",
                                           release_version="0.12.6", confirmed=True)


def test_distribution_cancellation_during_check_suppresses_result(flow, monkeypatch):
    flow.request()
    _, _, _, _, _, cancel, check = flow.presented[0][:7]
    assert check is not None
    results = []
    def cancelled_check(**kwargs):
        cancel()
        assert kwargs["cancellation"].cancelled
        return "a" * 64
    monkeypatch.setattr(installation, "validate_distribution", cancelled_check)
    assert check("/fixture/distribution", "0.12.6", results.append)
    assert not results


def test_distribution_failure_releases_current_plan_for_explicit_retry(flow, monkeypatch):
    flow.request()
    _, _, _, _, _, _, check = flow.presented[0][:7]
    assert check is not None
    results = []
    def failure(**kwargs):
        raise RuntimeError("distribution_digest")
    monkeypatch.setattr(installation, "validate_distribution", failure)
    assert check("/fixture/distribution", "0.12.6", results.append)
    assert results == ["File check failed: distribution_digest"]
    monkeypatch.setattr(installation, "validate_distribution", lambda **kw: "b" * 64)
    assert check("/fixture/distribution", "0.12.6", results.append)
    assert len(results) == 2
    assert "SHA-256 " + "b" * 64 in results[-1]


@pytest.mark.parametrize("exact_resume", [False, True])
@pytest.mark.parametrize("explicit_timeout", [False, True])
def test_cli_verification_budget_reaches_real_upstream(api, monkeypatch, exact_resume, explicit_timeout):
    """Both consumer bridges delegate exactly once with the bounded native budget."""
    endpoint = "http://127.0.0.1:11434"
    executable = "/fixture/ollama"
    version = "0.40.18"
    calls = []
    module = import_module("modelito._runtime_installation")

    def probe(manager, path, timeout):
        calls.append((manager.endpoint, path, timeout))
        return api.RuntimeInstallation("ollama", endpoint, "batllm", "verified",
                                       executable=path, client_version=version)

    monkeypatch.setattr(module, "verify_installation", probe)
    kwargs = dict(endpoint=endpoint, executable=executable)
    if explicit_timeout:
        kwargs["timeout"] = 2.0
    if exact_resume:
        result = installation.resume_installation(
            plan=installation.plan_installation(endpoint=endpoint), release_version=version,
            user_step_completed=True, **kwargs)
    else:
        result = installation.verify_installation(**kwargs)
    expected = 2.0 if explicit_timeout else (60.0 if sys.platform == "darwin" else 15.0)
    assert result.status == "verified"
    assert calls == [(endpoint, executable, expected)]


def test_download_bridge_explicit_budget_and_exact_plan(api, monkeypatch):

    endpoint = "http://127.0.0.1:11434"
    plan = installation.plan_installation(endpoint=endpoint)
    calls = []

    def download(manager, selected, **kwargs):
        calls.append((manager, selected, kwargs))
        return "c" * 64

    monkeypatch.setattr(api.RuntimeManager, "download_installation_distribution", download)
    token = installation.distribution_cancellation()
    args = dict(endpoint=endpoint, plan=plan, destination="/fixture/asset",
                release_version="0.40.18", cancellation=token, on_progress=None)
    with pytest.raises(ValueError, match="Confirm"):
        installation.download_distribution(confirmed=False, max_bytes=100, **args)
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive maximum"):
            installation.download_distribution(confirmed=True, max_bytes=invalid, **args)
    assert not calls
    assert installation.download_distribution(confirmed=True, max_bytes=100, **args) == "c" * 64
    assert calls[0][1] is plan
    assert calls[0][2] == dict(destination="/fixture/asset", release_version="0.40.18",
                               max_bytes=100, confirmed=True, cancellation=token,
                               on_progress=None)


def test_download_dialog_progress_and_explicit_resume(flow, monkeypatch):

    flow.request()
    _, plan, _, _, resume, _, check = flow.presented[0][:7]
    results, progress = [], []

    def download(**kwargs):
        flow.calls.append(("download", kwargs))
        kwargs["on_progress"](25, 100)
        kwargs["on_progress"](25, 100)
        kwargs["on_progress"](100, 100)
        return "c" * 64

    monkeypatch.setattr(installation, "download_distribution", download)
    assert [name for name, _ in flow.calls] == ["inspect", "plan"]
    assert check("/fixture/asset", "0.40.18", results.append,
                 max_bytes=100, on_progress=progress.append)
    call = flow.calls[-1][1]
    assert call["plan"] is plan and call["confirmed"] is True
    assert call["destination"] == "/fixture/asset" and call["max_bytes"] == 100
    assert len(progress) == 2 and "25%" in progress[0] and "100%" in progress[1]
    assert "No installation performed" in results[0]
    assert not flow.watches[-1].active
    assert [name for name, _ in flow.calls] == ["inspect", "plan", "download"]
    resume("/fixture/ollama", "0.40.18")
    assert flow.calls[-1][0] == "resume"
    assert flow.calls[-1][1]["plan"] is plan


def test_download_supersession_cancels_running_token(flow, monkeypatch):

    flow.request()
    check = flow.presented[0][6]
    results, progress = [], []

    def download(**kwargs):
        flow.request()
        assert kwargs["cancellation"].cancelled
        kwargs["on_progress"](1, 2)
        return "c" * 64

    monkeypatch.setattr(installation, "download_distribution", download)
    assert check("/fixture/asset", "0.40.18", results.append,
                 max_bytes=100, on_progress=progress.append)
    assert not results and not progress


def test_download_dialog_cancel_before_worker(flow, monkeypatch):

    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, _, _, _, cancel, check = flow.presented[0][:7]
    results = []

    def unexpected(**kwargs):
        pytest.fail("cancelled operation must not acquire distribution")

    monkeypatch.setattr(installation, "download_distribution", unexpected)
    assert check("/fixture/asset", "0.40.18", results.append, max_bytes=100)
    cancel()
    workers.pop(0)()
    assert not results


@pytest.mark.parametrize("windows", [False, True])
def test_download_widget_requires_explicit_button_and_mib_ceiling(flow, monkeypatch, windows):

    flow.request()
    evidence, plan = flow.presented[0][:2]
    if windows:

        plan = replace(plan, platform="win32")
    widgets, calls = [], []

    class Widget:
        """Minimal binding surface; no native Kivy rendering."""
        def __init__(self, **kwargs):
            self.text = ""
            self.bindings = {}
            self.children = []
            self.__dict__.update(kwargs)
            widgets.append(self)

        def bind(self, **kwargs):
            self.bindings.update(kwargs)

        def setter(self, name):
            return lambda _, value: setattr(self, name, value)

        def add_widget(self, widget):
            self.children.append(widget)

        def open(self):
            pass

        def dismiss(self):
            if "on_dismiss" in self.bindings:
                self.bindings["on_dismiss"](self)

        def enter(self, text):
            self.text = text
            if "text" in self.bindings:
                self.bindings["text"](self, text)

        def click(self):
            if not self.disabled:
                self.bindings["on_release"](self)

    for name in ("BoxLayout", "ScrollView", "Label", "Popup", "Button", "TextInput"):
        monkeypatch.setattr(installation_dialog, name, Widget)

    def operation(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    # flow replaces _show_setup; use the actual function captured before the fixture.
    show = _REAL_SHOW_SETUP
    inspections = []
    show(evidence, plan, lambda: None, lambda: None, lambda *_: None,
         lambda: None, operation, lambda done: inspections.append(done) or True)
    fields = {getattr(w, "hint_text", ""): w for w in widgets}
    button = next(w for w in widgets if w.text == "Download exact release (no install)")
    assert button.disabled
    reinspect = next(w for w in widgets if w.text == "Reinspect CLI locations")
    reinspect.click()
    assert len(inspections) == 1 and reinspect.disabled
    assert next(w for w in widgets if w.text == "Confirm OS step & verify version").disabled
    inspections[0](replace(evidence, executable="/new/ollama"), "Candidate found, not verified")
    assert fields["Exact discovered CLI path"].text == "/new/ollama"
    assert fields["Exact discovered CLI path"].readonly
    detail = next(w for w in widgets if "Verify CLI runs" in w.text)
    assert "CLI candidate found (not verified): /new/ollama" in detail.text
    assert "/fixture/ollama" not in detail.text
    assert not reinspect.disabled
    assert not calls
    handoff = next((w for w in widgets if w.text == "Verify & open signed Windows installer"), None)
    assert (handoff is not None) is windows
    if windows:
        assert handoff.disabled
    fields["Official asset: absolute file path"].enter("/fixture/asset")
    ceiling = fields["Maximum download size (whole MiB)"]
    ceiling.enter("2048")
    confirm = next(w for w in widgets if w.text == "Confirm OS step & verify version")
    check_button = next(w for w in widgets if w.text == "Check file against official GitHub metadata")
    for invalid in ("latest", "v0.40.18", "0.40.18-rc1", " 0.40.18"):
        fields["Exact stable release (x.y.z)"].enter(invalid)
        assert confirm.disabled and check_button.disabled and button.disabled
        check_button.click()
        button.click()
        confirm.click()
        assert not calls
    fields["Exact stable release (x.y.z)"].enter("0.40.18")
    assert not confirm.disabled and not check_button.disabled
    # Programmatic stale value must also be refused, despite the read-only widget.
    fields["Exact discovered CLI path"].enter("/fixture/ollama")
    assert confirm.disabled
    confirm.click()
    assert not calls
    fields["Exact discovered CLI path"].enter("/new/ollama")
    assert not confirm.disabled
    ceiling.enter("0")
    button.click()
    assert not calls
    ceiling.enter("2048")
    assert not calls
    if windows:
        handoff.click()
        assert not calls
    button.click()
    assert len(calls) == 1
    assert calls[0][0][:2] == ("/fixture/asset", "0.40.18")
    assert calls[0][1]["max_bytes"] == 2048 * 1024 * 1024
    assert button.disabled
    button.click()
    assert len(calls) == 1
    calls[0][1]["on_progress"]("Receiving 50%")
    calls[0][1]["on_observed"]()
    calls[0][0][2]("No installation performed")
    assert not button.disabled
    if windows:
        assert not handoff.disabled
        fields["Exact stable release (x.y.z)"].enter("0.40.19")
        assert handoff.disabled
        fields["Exact stable release (x.y.z)"].enter("0.40.18")
        assert handoff.disabled
        button.click()
        assert len(calls) == 2
        calls[1][1]["on_observed"]()
        calls[1][0][2]("No installation performed")
        handoff.click()
        assert len(calls) == 3 and calls[2][1]["handoff"] is True
        assert calls[2][0][:2] == ("/fixture/asset", "0.40.18")
        calls[2][0][2]("Installer handoff returned awaiting user")
        assert handoff.disabled and button.disabled
        assert next(w for w in widgets if w.text == "Verify CLI").disabled
        assert fields["Exact stable release (x.y.z)"].disabled
        handoff.click()
        assert len(calls) == 3



@pytest.mark.parametrize("download", [False, True])
@pytest.mark.parametrize("change", ["endpoint", "backend", "retire"])
def test_stalled_distribution_context_retirement(flow, monkeypatch, download, change):

    flow.request()
    check = flow.presented[0][6]
    results = []

    def stalled(**kwargs):
        token = kwargs["cancellation"]
        watch = flow.watches[-1]
        assert watch.active and not token.cancelled
        if change == "endpoint":
            flow.owner.endpoint = "http://127.0.0.1:11435"
        elif change == "backend":
            monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "legacy")
        else:
            installation_dialog.retire_setup(flow.owner)
            assert token.cancelled
        # No progress callback or completed worker is necessary to retire it.
        watch.tick()
        assert token.cancelled and not watch.active
        # Even if preferences revert, a retired operation cannot publish.
        flow.owner.endpoint = "http://127.0.0.1:11434"
        monkeypatch.setenv("BATLLM_INSTALLATION_BACKEND", "modelito")
        return "c" * 64

    operation = "download_distribution" if download else "validate_distribution"
    monkeypatch.setattr(installation, operation, stalled)
    assert check("/fixture/asset", "0.40.18", results.append,
                 **({"max_bytes": 100} if download else {}))
    assert not results
    assert flow.owner._installation_distribution_token is None
    assert not flow.watches[-1].active


def test_handoff_bridge_consent_and_original_plan(api, monkeypatch):

    endpoint = "http://127.0.0.1:11434"
    plan = replace(installation.plan_installation(endpoint=endpoint), platform="win32")
    token = installation.distribution_cancellation()
    calls = []

    def open_asset(manager, selected, **kwargs):
        calls.append((selected, kwargs))
        return selected

    monkeypatch.setattr(api.RuntimeManager, "handoff_installation_distribution", open_asset)
    args = dict(endpoint=endpoint, plan=plan, artifact="/fixture/OllamaSetup.exe",
                release_version="0.40.18", cancellation=token)
    with pytest.raises(ValueError, match="Confirm"):
        installation.handoff_distribution(confirmed=False, **args)
    assert not calls
    assert installation.handoff_distribution(confirmed=True, **args) is plan
    assert calls == [(plan, dict(artifact=args["artifact"], release_version="0.40.18",
                                 confirmed=True, cancellation=token))]
    with pytest.raises(ValueError, match="Windows"):
        installation.handoff_distribution(confirmed=True, **dict(args, plan=replace(plan, platform="darwin")))
    assert len(calls) == 1
    monkeypatch.setattr(api.RuntimeManager, "handoff_installation_distribution",
                        lambda *a, **k: replace(plan, action="update"))
    with pytest.raises(RuntimeError, match="incompatible installer handoff"):
        installation.handoff_distribution(confirmed=True, **args)


@pytest.mark.parametrize("fail", [False, True])
def test_windows_handoff_requires_exact_observation_and_never_retries(flow, monkeypatch, fail):

    flow.request()
    plan = replace(flow.presented[0][1], platform="win32")
    monkeypatch.setattr(installation, "plan_installation", lambda **kw: plan)
    flow.request()
    _, _, _, verify, resume, _, check = flow.presented[-1][:7]
    results, calls = [], []

    def open_asset(**kwargs):
        calls.append(kwargs)
        if fail:
            raise RuntimeError("ambiguous native boundary")
        return plan

    monkeypatch.setattr(installation, "handoff_distribution", open_asset)
    asset, version = "/fixture/OllamaSetup.exe", "0.40.18"
    assert not check(asset, version, results.append, handoff=True)
    assert check(asset, version, results.append)
    assert not check(asset + ".other", version, results.append, handoff=True)
    assert not check(asset, "0.40.19", results.append, handoff=True)
    assert not check(asset, version, results.append, handoff=True, max_bytes=100)
    assert not calls
    assert check(asset, version, results.append, handoff=True)
    assert calls[0]["plan"] is plan and calls[0]["confirmed"] is True
    assert not check(asset, version, results.append, handoff=True)
    assert len(calls) == 1
    assert ("failed" if fail else "awaiting user") in results[-1]
    assert not check(asset, "0.40.19", results.append)
    verify()
    assert not any(name == "verify" for name, _ in flow.calls)
    resume("/fixture/ollama", "0.40.19")
    assert not any(name == "resume" for name, _ in flow.calls)
    resume("/fixture/ollama", version)
    assert flow.calls[-1][0] == "resume" and flow.calls[-1][1]["plan"] is plan


def test_handoff_retired_before_worker_does_not_launch(flow, monkeypatch):

    flow.request()
    plan = replace(flow.presented[0][1], platform="win32")
    monkeypatch.setattr(installation, "plan_installation", lambda **kw: plan)
    workers = []
    flow.request(run_worker=workers.append)
    workers.pop(0)()
    _, _, _, _, _, cancel, check = flow.presented[-1][:7]
    results = []
    asset = "/fixture/OllamaSetup.exe"
    assert check(asset, "0.40.18", results.append)
    workers.pop(0)()
    assert check(asset, "0.40.18", results.append, handoff=True)
    monkeypatch.setattr(installation, "handoff_distribution",
                        lambda **kw: pytest.fail("retired handoff must not run"))
    cancel()
    workers.pop(0)()
    assert len(results) == 1
    assert flow.owner._installation_distribution_token is None
