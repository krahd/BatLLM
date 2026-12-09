"""User-approved installation plans, distribution checks and handoff."""
from __future__ import annotations

import importlib
import re
import sys

from llm.endpoint import runtime_backend
from llm.downloads import candidate_download_endpoint


# Match the bounded native verification budgets, including macOS cold launch.
CLI_VERIFICATION_TIMEOUT = 60.0 if sys.platform == "darwin" else 15.0


class InstallationCandidateUnavailable(RuntimeError):
    """The selected upstream API is unavailable."""


def installation_backend(backend=None):
    return runtime_backend("BATLLM_INSTALLATION_BACKEND", backend)


def installation_target(settings):
    """Validate raw endpoint preferences."""
    url, port = settings.get("url"), settings.get("port")
    return candidate_download_endpoint(
        "http://localhost" if url is None else url, 11434 if port is None else port)


def _runtime(endpoint, backend, runtime_factory):
    installation_backend(backend)
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise InstallationCandidateUnavailable(
            "The selected installation API is unavailable. No legacy fallback was used.") from None
    methods = ("inspect_installation", "plan_installation", "verify_installation", "resume_installation",
               "download_installation_distribution", "validate_installation_distribution",
               "handoff_installation_distribution")
    manager = getattr(api, "RuntimeManager", None)
    if (not all(callable(getattr(manager, name, None)) for name in methods)
            or not all(hasattr(api, name) for name in ("RuntimeInstallation", "RuntimeInstallPlan", "CancellationToken"))):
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


def download_distribution(*, endpoint, plan, destination, release_version, max_bytes,
                          confirmed, cancellation=None, on_progress=None,
                          backend=None, runtime_factory=None):
    """Stage the explicitly approved asset, never execute or install it."""
    if confirmed is not True:
        raise ValueError("Confirm the official distribution download explicitly.")
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("Specify a positive maximum download size in bytes.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    try:
        digest = runtime.download_installation_distribution(
            plan, destination=destination, release_version=release_version, max_bytes=max_bytes,
            confirmed=True, cancellation=cancellation, on_progress=on_progress,
        )
    except api.RuntimeOperationError as exc:
        raise RuntimeError(f"Distribution download failed ({exc.code}).") from None
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise RuntimeError("Modelito returned incompatible distribution digest evidence.")
    return digest


def handoff_distribution(*, endpoint, plan, artifact, release_version, confirmed,
                         cancellation=None, backend=None, runtime_factory=None):
    """Request one guarded native handoff; success remains awaiting user."""
    if confirmed is not True:
        raise ValueError("Confirm opening the exact official OS installer explicitly.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user" or not plan.platform.startswith("win"):
        raise ValueError("Use the matching current Windows installation plan.")
    try:
        result = runtime.handoff_installation_distribution(
            plan, artifact=artifact, release_version=release_version, confirmed=True, cancellation=cancellation,
        )
        _checked(result, api.RuntimeInstallPlan, runtime)
    except api.RuntimeOperationError as exc:
        raise RuntimeError(f"Installer handoff failed ({exc.code}).") from None
    if result != plan:
        raise RuntimeError("Modelito returned incompatible installer handoff evidence.")
    return result


def distribution_cancellation():
    return importlib.import_module("modelito.runtime").CancellationToken()


def validate_distribution(*, endpoint, plan, artifact, release_version, confirmed,
                          cancellation=None, backend=None, runtime_factory=None):
    """Check a user-selected staged file; never download or execute it."""
    if confirmed is not True:
        raise ValueError("Confirm the official metadata and local file check explicitly.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    try:
        digest = runtime.validate_installation_distribution(
            plan, artifact=artifact, release_version=release_version, cancellation=cancellation,
        )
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
    _checked(plan, api.RuntimeInstallPlan, runtime)
    if plan.status != "awaiting_user":
        raise ValueError("Use the matching current local installation plan.")
    result = runtime.resume_installation(
        plan, expected_executable=executable, release_version=release_version,
        user_step_completed=True, timeout=timeout,
    )
    _checked(result, api.RuntimeInstallation, runtime)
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
