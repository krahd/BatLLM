"""Application mapping for explicitly selected Modelito installation evidence."""
from __future__ import annotations

import importlib
import os
import re
import sys

from llm.downloads import candidate_download_endpoint


# Match the bounded native verification budgets, including macOS cold launch.
CLI_VERIFICATION_TIMEOUT = 60.0 if sys.platform == "darwin" else 15.0


class InstallationCandidateUnavailable(RuntimeError):
    """The selected upstream API is unavailable."""


def installation_backend(backend=None):
    selected = os.environ.get("BATLLM_INSTALLATION_BACKEND", "legacy") if backend is None else backend
    if not isinstance(selected, str) or selected not in {"legacy", "modelito"}:
        raise ValueError("BATLLM_INSTALLATION_BACKEND must be 'legacy' or 'modelito'.")
    return selected


def installation_target(settings):
    """Validate raw endpoint preferences."""
    url, port = settings.get("url"), settings.get("port")
    return candidate_download_endpoint(
        "http://localhost" if url is None else url, 11434 if port is None else port)


def _runtime(endpoint, backend, runtime_factory):
    if installation_backend(backend) != "modelito":
        raise ValueError("Installation evidence requires the explicit Modelito backend.")
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise InstallationCandidateUnavailable(
            "The selected installation API is unavailable. No legacy fallback was used.") from None
    if not all(hasattr(api, n) for n in ("RuntimeManager", "RuntimeInstallation", "RuntimeInstallPlan")) or not all(
            callable(getattr(api.RuntimeManager, n, None))
            for n in ("inspect_installation", "plan_installation", "verify_installation")):
        raise InstallationCandidateUnavailable("The selected Modelito installation API is incompatible.")
    return api, (runtime_factory or api.RuntimeManager)(
        provider="ollama", endpoint=endpoint, application_id="batllm")


def _checked(result, expected, runtime):
    if (not isinstance(result, expected) or result.provider != "ollama"
            or result.application_id != "batllm" or result.endpoint != runtime.endpoint):
        raise RuntimeError("Modelito returned incompatible installation evidence.")
    return result


def inspect_installation(*, endpoint, backend=None, runtime_factory=None):
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    return _checked(runtime.inspect_installation(), api.RuntimeInstallation, runtime)


def plan_installation(*, endpoint, action="install", backend=None, runtime_factory=None):
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    plan = _checked(runtime.plan_installation(action=action), api.RuntimeInstallPlan, runtime)
    if plan.action != action:
        raise RuntimeError("Modelito returned an installation plan for a different action.")
    return plan


def verify_installation(*, endpoint, executable, timeout=CLI_VERIFICATION_TIMEOUT,
                        backend=None, runtime_factory=None):
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    result = _checked(runtime.verify_installation(expected_executable=executable, timeout=timeout),
                      api.RuntimeInstallation, runtime)
    if result.status == "verified" and (result.executable != executable or not result.client_version
                                        or result.failure is not None):
        raise RuntimeError("Modelito returned incompatible verified CLI evidence.")
    return result


def supports_exact_resume():
    """The existing setup path remains usable with earlier candidate APIs."""
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        return False
    return callable(getattr(getattr(api, "RuntimeManager", None), "resume_installation", None))


def supports_distribution_verification():
    """Availability is independent of earlier installation candidate APIs."""
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        return False
    return (callable(getattr(getattr(api, "RuntimeManager", None),
                             "validate_installation_distribution", None))
            and callable(getattr(api, "CancellationToken", None)))


def supports_distribution_download():
    """Only expose acquisition when the exact upstream operation is available."""
    if not supports_distribution_verification():
        return False
    api = importlib.import_module("modelito.runtime")
    return callable(getattr(api.RuntimeManager, "download_installation_distribution", None))


def download_distribution(*, endpoint, plan, destination, release_version, max_bytes,
                          confirmed, cancellation=None, on_progress=None,
                          backend=None, runtime_factory=None):
    """Stage the explicitly approved asset, never execute or install it."""
    if confirmed is not True:
        raise ValueError("Confirm the official distribution download explicitly.")
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("Specify a positive maximum download size in bytes.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    download = getattr(runtime, "download_installation_distribution", None)
    if not callable(getattr(api.RuntimeManager, "download_installation_distribution", None)) or not callable(download):
        raise InstallationCandidateUnavailable("The selected distribution download API is unavailable.")
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    try:
        digest = download(plan, destination=destination, release_version=release_version,
                          max_bytes=max_bytes, confirmed=True, cancellation=cancellation,
                          on_progress=on_progress)
    except api.RuntimeOperationError as exc:
        raise RuntimeError(f"Distribution download failed ({exc.code}).") from None
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise RuntimeError("Modelito returned incompatible distribution digest evidence.")
    return digest


def supports_distribution_handoff():
    """Expose only the upstream guarded installer operation, not a shell fallback."""
    if not supports_distribution_verification():
        return False
    api = importlib.import_module("modelito.runtime")
    return callable(getattr(api.RuntimeManager, "handoff_installation_distribution", None))


def handoff_distribution(*, endpoint, plan, artifact, release_version, confirmed,
                         cancellation=None, backend=None, runtime_factory=None):
    """Request one guarded native handoff; success remains awaiting user."""
    if confirmed is not True:
        raise ValueError("Confirm opening the exact official OS installer explicitly.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    handoff = getattr(runtime, "handoff_installation_distribution", None)
    if not supports_distribution_handoff() or not callable(handoff):
        raise InstallationCandidateUnavailable("The selected installer handoff API is unavailable.")
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user" or not plan.platform.startswith("win"):
        raise ValueError("Use the matching current Windows installation plan.")
    try:
        result = _checked(handoff(plan, artifact=artifact, release_version=release_version,
                                  confirmed=True, cancellation=cancellation),
                          api.RuntimeInstallPlan, runtime)
    except api.RuntimeOperationError as exc:
        raise RuntimeError(f"Installer handoff failed ({exc.code}).") from None
    if result != plan:
        raise RuntimeError("Modelito returned incompatible installer handoff evidence.")
    return result


def distribution_cancellation():
    if not supports_distribution_verification():
        raise InstallationCandidateUnavailable("The selected distribution verification API is unavailable.")
    return importlib.import_module("modelito.runtime").CancellationToken()


def validate_distribution(*, endpoint, plan, artifact, release_version, confirmed,
                          cancellation=None, backend=None, runtime_factory=None):
    """Check a user-selected staged file; never download or execute it."""
    if confirmed is not True:
        raise ValueError("Confirm the official metadata and local file check explicitly.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    validate = getattr(runtime, "validate_installation_distribution", None)
    if not callable(getattr(api.RuntimeManager, "validate_installation_distribution", None)) or not callable(validate):
        raise InstallationCandidateUnavailable("The selected distribution verification API is unavailable.")
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    try:
        digest = validate(plan, artifact=artifact, release_version=release_version,
                          cancellation=cancellation)
    except api.RuntimeOperationError as exc:
        # Upstream provider failures do not inherit RuntimeError.
        raise RuntimeError(f"Distribution verification failed ({exc.code}).") from None
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise RuntimeError("Modelito returned incompatible distribution digest evidence.")
    return digest


def resume_installation(*, endpoint, plan, executable, release_version, user_step_completed,
                        timeout=CLI_VERIFICATION_TIMEOUT, backend=None, runtime_factory=None):
    """Resume the original, explicitly confirmed local plan; never replan."""
    if user_step_completed is not True:
        raise ValueError("Confirm completion of the user-mediated OS step explicitly.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    resume = getattr(runtime, "resume_installation", None)
    if not callable(getattr(api.RuntimeManager, "resume_installation", None)) or not callable(resume):
        raise InstallationCandidateUnavailable("The selected Modelito exact-release resume API is unavailable.")
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    result = _checked(resume(plan, expected_executable=executable, release_version=release_version,
                             user_step_completed=True, timeout=timeout),
                      api.RuntimeInstallation, runtime)
    if result.status == "verified" and (result.executable != executable
                                        or result.client_version != release_version
                                        or result.failure is not None):
        raise RuntimeError("Modelito returned incompatible exact-release CLI evidence.")
    return result


def installation_message(result):
    """Keep CLI evidence separate from server readiness."""
    if result.status == "verified":
        return f"CLI client version verified: {result.client_version}. Server readiness not tested."
    if result.status == "candidate_found":
        return f"CLI candidate found (not verified): {result.executable}"
    if result.failure is not None:
        return f"{result.failure.message} {result.failure.action}"
    if result.status == "not_found":
        return "No CLI candidate found in the checked locations."
    return "Local installation state is unverified."
