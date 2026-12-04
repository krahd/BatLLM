"""Application selection and mapping for candidate runtime readiness operations.

This opt-in is independent of downloads, inference and service lifecycle. It
adds no transport, process, retry or preference-writing implementation.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from dataclasses import dataclass

from llm.downloads import candidate_download_endpoint


class ReadinessCandidateUnavailable(RuntimeError):
    """An explicitly requested Modelito readiness API is unavailable."""


class ReadinessCancelled(RuntimeError):
    """The client stopped waiting; server-side preparation may continue."""

    server_cancellation = "unknown"


@dataclass(frozen=True)
class LocalInventory:
    """Local-eligible names, keeping reported remote aliases separate."""

    endpoint: str
    models: tuple[str, ...]
    remote_models: tuple[str, ...]


@dataclass(frozen=True)
class PreparedInventory:
    """A list operation and UI guard captured before its worker is queued."""

    endpoint: str
    list_models: Callable
    is_current: Callable[[], bool]


def readiness_backend(backend: str | None = None) -> str:
    """Select only inventory, inspection and explicit model preparation."""
    selected = os.environ.get("BATLLM_READINESS_BACKEND", "legacy") if backend is None else backend
    if not isinstance(selected, str) or selected not in {"legacy", "modelito"}:
        raise ValueError("BATLLM_READINESS_BACKEND must be 'legacy' or 'modelito'.")
    return selected


def candidate_readiness_endpoint(url: str, port: int) -> str:
    """Reuse strict endpoint mapping without selecting the download backend."""
    try:
        return candidate_download_endpoint(url, port)
    except (TypeError, ValueError):
        raise ValueError(
            "Readiness requires an HTTP(S) endpoint without credentials, query, "
            "fragment or whitespace, and an integer port from 1 to 65535."
        ) from None


def _candidate_api():
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise ReadinessCandidateUnavailable(
            "Modelito readiness was explicitly selected, but this build does not "
            "provide the runtime readiness API. No legacy fallback was used."
        ) from None
    required = (
        "RuntimeManager", "RuntimeInspection", "PreparedModel", "InstalledModel",
        "CancellationToken", "RuntimeCancelledError", "RuntimeOperationError",
    )
    if not all(hasattr(api, name) for name in required) or not all(
        hasattr(api.RuntimeManager, name) for name in ("inspect", "prepare", "list_models")
    ):
        raise ReadinessCandidateUnavailable(
            "The selected Modelito build has an incompatible runtime readiness API."
        )
    return api


def new_readiness_cancellation(backend: str | None = None):
    if readiness_backend(backend) == "legacy":
        return None
    return _candidate_api().CancellationToken()


def _runtime(endpoint, backend, runtime_factory):
    if readiness_backend(backend) != "modelito":
        raise ValueError("This operation requires the explicit Modelito readiness backend.")
    api = _candidate_api()
    factory = runtime_factory or api.RuntimeManager
    return api, factory(provider="ollama", endpoint=endpoint, application_id="batllm")


def inspect_runtime(model=None, *, endpoint, timeout=5.0, backend=None,
                    cancellation=None, runtime_factory=None):
    """Return typed read-only evidence; operational failures remain snapshots."""
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    try:
        result = runtime.inspect(model, timeout=timeout, cancellation=cancellation)
    except api.RuntimeCancelledError:
        raise ReadinessCancelled("Inspection cancelled. Server state is unknown.") from None
    if (not isinstance(result, api.RuntimeInspection) or result.endpoint != runtime.endpoint
            or result.model != model or result.provider != "ollama" or result.application_id != "batllm"):
        raise RuntimeError("Modelito returned incompatible runtime inspection evidence.")
    return result


def inspect_inventory(*, endpoint, timeout=5.0, backend=None,
                      cancellation=None, runtime_factory=None) -> LocalInventory:
    """Map reported inventory without presenting remote aliases as local models."""
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    try:
        entries = runtime.list_models(timeout=timeout, cancellation=cancellation)
    except api.RuntimeCancelledError:
        raise ReadinessCancelled("Inventory inspection cancelled. Server state is unknown.") from None
    local, remote = [], []
    for entry in entries:
        if not isinstance(entry, api.InstalledModel):
            raise TypeError("Modelito returned incompatible runtime inventory evidence.")
        names = remote if entry.remote_model is not None or entry.remote_host is not None else local
        if entry.name not in names:
            names.append(entry.name)
    return LocalInventory(runtime.endpoint, tuple(local), tuple(remote))


def prepare_model(model, *, endpoint, timeout=120.0, backend=None,
                  cancellation=None, runtime_factory=None):
    """Observe one no-prompt warm-up; do not persist a model or manage a service."""
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    try:
        result = runtime.prepare(model, timeout=timeout, cancellation=cancellation)
    except api.RuntimeCancelledError:
        raise ReadinessCancelled(
            "Model preparation cancelled. Server preparation status is unknown."
        ) from None
    if (not isinstance(result, api.PreparedModel) or result.endpoint != runtime.endpoint
            or result.model != model or result.provider != "ollama" or result.application_id != "batllm"):
        raise RuntimeError("Modelito returned incompatible model preparation evidence.")
    return result
