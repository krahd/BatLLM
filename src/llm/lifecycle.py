"""Application mapping for the explicitly selected Modelito lifecycle candidate.

Modelito owns process, receipt and transport mechanisms. BatLLM retains the
configured target, model warm-up policy, consent and preference writes.
"""

from __future__ import annotations

import importlib
import math
import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llm import readiness
from llm.downloads import candidate_download_endpoint


class LifecycleCandidateUnavailable(RuntimeError):
    """The explicitly selected lifecycle API is unavailable or incompatible."""


class LifecycleCancelled(RuntimeError):
    """Read-only inspection was cancelled; no service state is implied."""


@dataclass(frozen=True)
class LifecycleTarget:
    """An endpoint and application state location captured before work begins."""

    endpoint: str
    url: str
    port: int
    state_dir: Path
    config_path: Path


@dataclass(frozen=True)
class LifecycleStartRequest:
    """Application start policy, independent of the runtime's process operation."""

    target: LifecycleTarget
    model: str
    configured_model: str
    last_served_model: str
    startup_timeout: float
    model_timeout: float
    readiness_backend: str


@dataclass(frozen=True)
class LifecycleInspection:
    """Separate protocol, provenance and legacy installation observations."""

    inspection: Any
    ownership: Any
    installed: bool | None = None


@dataclass(frozen=True)
class LifecycleStartOutcome:
    """Runtime outcome plus the application's separately requested warm-up."""

    runtime: Any
    model: str
    preparation: str
    message: str

    @property
    def ok(self) -> bool:
        return (self.runtime.disposition in {"started", "attached"}
                and self.preparation in {"ready", "not_requested"})


def lifecycle_backend(backend: str | None = None) -> str:
    """Select lifecycle only; do not change any other operation's backend."""
    selected = os.environ.get("BATLLM_LIFECYCLE_BACKEND", "legacy") if backend is None else backend
    if not isinstance(selected, str) or selected not in {"legacy", "modelito"}:
        raise ValueError("BATLLM_LIFECYCLE_BACKEND must be 'legacy' or 'modelito'.")
    return selected


def _candidate_api():
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise LifecycleCandidateUnavailable(
            "Modelito lifecycle was explicitly selected, but this build does not "
            "provide its lifecycle API. No legacy fallback was used."
        ) from None
    required = ("RuntimeManager", "RuntimeInspection", "RuntimeLifecycleInspection", "RuntimeOwnership",
                "RuntimeStartResult", "RuntimeStopResult", "CancellationToken", "RuntimeCancelledError")
    if (not all(hasattr(api, name) for name in required)
            or not all(hasattr(api.RuntimeManager, name)
                       for name in ("inspect_lifecycle", "inspect_ownership", "start", "stop"))):
        raise LifecycleCandidateUnavailable("The selected Modelito lifecycle API is incompatible.")
    return api


def new_lifecycle_cancellation(backend=None):
    if lifecycle_backend(backend) == "legacy":
        return None
    return _candidate_api().CancellationToken()


def wait_for_lifecycle_workers(workers, *, timeout=4.0):
    """Allow cancelled startup cleanup to finish under one application-exit budget."""
    deadline = time.monotonic() + _duration(timeout)
    current = threading.current_thread()
    for worker in workers:
        if worker is not current and worker.is_alive():
            worker.join(timeout=max(0.0, deadline - time.monotonic()))
    return not any(worker.is_alive() for worker in workers)


def _duration(value):
    try:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError
        result = float(value)
        if not math.isfinite(result) or result <= 0:
            raise ValueError
        return result
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Lifecycle timeout must be a finite positive number.") from None


def _model(value):
    if value is None:
        return ""
    if not isinstance(value, str) or any(char in value for char in "\r\n\0"):
        raise ValueError("The configured lifecycle model must be a model name.")
    return value.strip()


def _configuration(llm, config_path):
    from llm import service

    path = Path(config_path if config_path is not None else service.default_config_path()).absolute()
    settings = service.load_config_data(path).get("llm", {}) if llm is None else llm
    if not isinstance(settings, Mapping):
        raise TypeError("Lifecycle requires an llm configuration mapping.")
    return settings, path


def lifecycle_target(config_path=None, *, llm=None, url=None, port=None, backend=None):
    """Validate raw preferences before lossy legacy endpoint normalisation."""
    if lifecycle_backend(backend) != "modelito":
        raise ValueError("This operation requires the explicit Modelito lifecycle backend.")
    settings, path = _configuration(llm, config_path)
    raw_url = settings.get("url", "http://localhost") if url is None else url
    raw_port = settings.get("port", 11434) if port is None else port
    raw_url = "http://localhost" if raw_url is None else raw_url
    raw_port = 11434 if raw_port is None else raw_port
    try:
        endpoint = candidate_download_endpoint(raw_url, raw_port)
    except (TypeError, ValueError):
        raise ValueError(
            "Lifecycle requires an HTTP(S) endpoint without credentials, query, fragment "
            "or whitespace, and an integer port from 1 to 65535."
        ) from None
    _candidate_api()
    from util.paths import configured_batllm_home, default_batllm_home

    home = configured_batllm_home() or default_batllm_home()
    # Do not resolve symlinks or create/chmod state here: Modelito validates it.
    state_dir = (home / "modelito-runtime").absolute()
    return LifecycleTarget(endpoint, raw_url, raw_port, state_dir, path)


def lifecycle_start_request(config_path=None, *, llm=None, warmup_timeout=None, backend=None):
    """Freeze model, endpoint, destination and both independent timeout policies."""
    from llm import service

    if lifecycle_backend(backend) != "modelito":
        raise ValueError("This operation requires the explicit Modelito lifecycle backend.")
    settings, path = _configuration(llm, config_path)
    target = lifecycle_target(path, llm=settings, backend="modelito")
    configured = _model(settings.get("model"))
    last_served = _model(settings.get("last_served_model"))
    model = last_served or configured
    selected_readiness = readiness.readiness_backend()
    if selected_readiness == "modelito" and model:
        # Fail before launching if independently selected preparation is missing.
        readiness._candidate_api()  # pylint: disable=protected-access
    try:
        startup_timeout = (service.resolve_warmup_timeout(settings)
                           if warmup_timeout is None else _duration(warmup_timeout))
        model_timeout = service.resolve_request_timeout(settings, model=model)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Lifecycle timeout must be a finite positive number.") from None
    return LifecycleStartRequest(
        target, model, configured, last_served, _duration(startup_timeout),
        _duration(model_timeout), selected_readiness,
    )


def lifecycle_target_current(target, *, llm=None, config_path=None, backend=None):
    try:
        return lifecycle_target(config_path, llm=llm, backend=backend) == target
    except (ValueError, TypeError, RuntimeError, OSError):
        return False


def lifecycle_request_current(request, *, llm=None, config_path=None, backend=None):
    try:
        settings, path = _configuration(llm, config_path)
        return (lifecycle_target_current(request.target, llm=settings, config_path=path, backend=backend)
                and _model(settings.get("model")) == request.configured_model
                and _model(settings.get("last_served_model")) == request.last_served_model
                and readiness.readiness_backend() == request.readiness_backend)
    except (ValueError, TypeError, RuntimeError, OSError):
        return False


def _runtime(target, runtime_factory):
    api = _candidate_api()
    factory = runtime_factory or api.RuntimeManager
    runtime = factory(provider="ollama", endpoint=target.endpoint,
                      application_id="batllm", state_dir=target.state_dir)
    return api, runtime


def _checked(result, expected, runtime):
    if (not isinstance(result, expected) or result.provider != "ollama"
            or result.application_id != "batllm" or result.endpoint != runtime.endpoint):
        raise RuntimeError("Modelito returned incompatible lifecycle evidence.")
    return result


def lifecycle_failure_message(failure):
    return f"{failure.message} {failure.action}" if failure is not None else "Runtime state is unverified."


def inspect_lifecycle(target, *, timeout=5.0, cancellation=None, runtime_factory=None):
    """Read direct lifecycle evidence; installation discovery is a separate seam."""
    from llm import service

    api, runtime = _runtime(target, runtime_factory)
    try:
        result = _checked(runtime.inspect_lifecycle(timeout=_duration(timeout), cancellation=cancellation),
                          api.RuntimeLifecycleInspection, runtime)
        inspection = _checked(result.inspection, api.RuntimeInspection, runtime)
        ownership = _checked(result.ownership, api.RuntimeOwnership, runtime)
    except api.RuntimeCancelledError:
        raise LifecycleCancelled("Lifecycle inspection cancelled. Server state is unknown.") from None
    installed = None
    if (inspection.reachable is False and ownership.failure is None
            and ownership.receipt_status in {"absent", "stale"}
            and ownership.process_running is not True):
        installed = service.ollama_installed()
    return LifecycleInspection(inspection, ownership, installed)


def _start_failure_message(result):
    text = lifecycle_failure_message(result.failure)
    if result.cleanup == "stopped":
        return text + " The new startup child was stopped during cleanup."
    if result.cleanup == "unknown":
        return text + " Startup child cleanup is unverified; inspect the endpoint before retrying."
    return text


def start_candidate_service(request, *, cancellation=None, runtime_factory=None):
    """Start/attach explicitly, then apply the separately selected warm-up policy."""
    from llm import service

    api, runtime = _runtime(request.target, runtime_factory)
    result = _checked(runtime.start(timeout=request.startup_timeout, cancellation=cancellation,
                                    cleanup_timeout=3.0), api.RuntimeStartResult, runtime)
    if result.disposition not in {"started", "attached"}:
        return LifecycleStartOutcome(result, request.model, "not_started", _start_failure_message(result))
    if cancellation is not None and cancellation.cancelled:
        return LifecycleStartOutcome(result, request.model, "cancelled",
                                     "Startup cancelled after the service became available. Ollama was left running.")
    verb = "started" if result.disposition == "started" else "already running"
    if not request.model:
        return LifecycleStartOutcome(result, "", "not_requested",
                                     f"Ollama is {verb} at {result.endpoint}; no model was requested.")
    try:
        if request.readiness_backend == "modelito":
            readiness.prepare_model(request.model, endpoint=request.target.endpoint,
                                    timeout=request.model_timeout, backend="modelito",
                                    cancellation=cancellation, runtime_factory=lambda **_kwargs: runtime)
        else:
            service.preload_model(request.target.url, request.target.port, request.model,
                                  timeout=request.model_timeout)
        if cancellation is not None and cancellation.cancelled:
            raise readiness.ReadinessCancelled("Preparation cancelled.")
    except (api.RuntimeCancelledError, readiness.ReadinessCancelled):
        return LifecycleStartOutcome(result, request.model, "cancelled",
                                     "Model preparation cancelled. Ollama remains running; server preparation status is unknown.")
    except Exception:  # noqa: BLE001 - map both provider exception families without leaking response data
        return LifecycleStartOutcome(
            result, request.model, "failed",
            "Ollama is running, but model preparation failed. The selection was not saved. "
            "Check the selected endpoint and model; use the confirmed Download Model action for missing models.",
        )
    return LifecycleStartOutcome(result, request.model, "ready",
                                 f"Ollama is {verb} at {result.endpoint}; warmed model '{request.model}'.")


def stop_candidate_service(target, *, timeout=5.0, cancellation=None, runtime_factory=None):
    api, runtime = _runtime(target, runtime_factory)
    return _checked(runtime.stop(timeout=_duration(timeout), cancellation=cancellation),
                    api.RuntimeStopResult, runtime)


def lifecycle_stop_message(result):
    if result.disposition == "already_stopped":
        return f"Ollama is already stopped at {result.endpoint}."
    if result.disposition == "external_left_running":
        return f"Ollama remains running at {result.endpoint}; the external service was preserved."
    if result.disposition == "ownership_unknown":
        state = ("Ollama remains running" if result.inspection is not None
                 and result.inspection.verified_runtime is True else "Ollama was not stopped; its state is unknown")
        return f"{state} at {result.endpoint}. Exclusive shutdown authority is unknown."
    return "Ollama was not stopped. " + lifecycle_failure_message(result.failure)


def lifecycle_stop_code(result):
    if result.disposition == "already_stopped":
        return 0
    if result.disposition in {"external_left_running", "ownership_unknown"}:
        return 2
    return 130 if result.disposition == "cancelled" else 1
