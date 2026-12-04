"""Explicit application boundary for confirmed Modelito model operations."""
from __future__ import annotations

from dataclasses import dataclass
import importlib
import os
from typing import Literal


class ModelOperationsUnavailable(RuntimeError):
    """The explicitly selected upstream runtime API is unavailable."""


def model_operations_backend(backend=None):
    selected = os.environ.get("BATLLM_MODEL_OPERATIONS_BACKEND", "legacy") if backend is None else backend
    if not isinstance(selected, str) or selected not in {"legacy", "modelito"}:
        raise ValueError("BATLLM_MODEL_OPERATIONS_BACKEND must be 'legacy' or 'modelito'.")
    return selected


@dataclass(frozen=True)
class ModelMutationTarget:
    """Immutable endpoint, installed tag and digest shown before confirmation."""

    endpoint: str
    model: str
    digest: str
    operation: Literal["unload", "delete"]


def _runtime(endpoint, backend, runtime_factory):
    if model_operations_backend(backend) != "modelito":
        raise ValueError("Model operations require the explicit Modelito backend.")
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise ModelOperationsUnavailable(
            "Modelito model operations are unavailable; no legacy fallback was used."
        ) from None
    required = ("RuntimeManager", "RuntimeInspection", "InstalledModel", "RunningModel",
                "UnloadedModel", "DeletedModel")
    if not all(hasattr(api, name) for name in required) or not all(
            callable(getattr(api.RuntimeManager, name, None))
            for name in ("inspect", "list_running_models", "unload", "delete")):
        raise ModelOperationsUnavailable("The selected Modelito model operations API is incompatible.")
    runtime = (runtime_factory or api.RuntimeManager)(
        provider="ollama", endpoint=endpoint, application_id="batllm")
    return api, runtime


def _checked(result, expected, runtime):
    if (not isinstance(result, expected) or result.provider != "ollama"
            or result.application_id != "batllm" or result.endpoint != runtime.endpoint):
        raise RuntimeError("Modelito returned incompatible model operation evidence.")
    return result


def prepare_mutation(model, *, operation, endpoint, backend=None, timeout=5.0,
                     cancellation=None, runtime_factory=None):
    """Inspect a unique installed model before seeking shared-resource consent."""
    if operation not in ("unload", "delete"):
        raise ValueError("Unsupported model operation.")
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    snapshot = _checked(runtime.inspect(model, timeout=timeout, cancellation=cancellation),
                        api.RuntimeInspection, runtime)
    if snapshot.model != model or snapshot.verified_runtime is not True:
        raise RuntimeError("The selected endpoint and model were not verified.")
    if snapshot.failure is not None:
        raise RuntimeError(f"{snapshot.failure.message} {snapshot.failure.action}")
    installed = snapshot.installed_model
    if (snapshot.model_present is not True or not isinstance(installed, api.InstalledModel)
            or not isinstance(installed.digest, str) or not installed.digest.strip()):
        raise RuntimeError("A unique installed model with a reported digest is required.")
    if installed.remote_model is not None or installed.remote_host is not None:
        raise RuntimeError("Remote aliases are not supported by local model operations.")
    return ModelMutationTarget(runtime.endpoint, installed.name, installed.digest, operation)


def execute_mutation(target, *, confirm_shared, backend=None, timeout=30.0,
                     cancellation=None, runtime_factory=None):
    """Execute one confirmed operation; never substitute a target or retry."""
    if (not isinstance(target, ModelMutationTarget)
            or target.operation not in ("unload", "delete") or confirm_shared is not True):
        raise ValueError("An explicit, confirmed model mutation target is required.")
    api, runtime = _runtime(target.endpoint, backend, runtime_factory)
    if runtime.endpoint != target.endpoint:
        raise RuntimeError("Confirmed endpoint changed.")
    method = runtime.unload if target.operation == "unload" else runtime.delete
    expected = api.UnloadedModel if target.operation == "unload" else api.DeletedModel
    result = _checked(method(target.model, expected_digest=target.digest, confirm_shared=True,
                             timeout=timeout, cancellation=cancellation), expected, runtime)
    if result.model != target.model or result.digest != target.digest:
        raise RuntimeError("Modelito returned evidence for a different model or digest.")
    if target.operation == "unload" and result.disposition not in ("unloaded", "already_absent"):
        raise RuntimeError("Modelito returned an unverified unload outcome.")
    return result


def running_models(*, endpoint, backend=None, timeout=5.0,
                   cancellation=None, runtime_factory=None):
    """Return the actual typed running snapshot; errors never become empty lists."""
    api, runtime = _runtime(endpoint, backend, runtime_factory)
    result = runtime.list_running_models(timeout=timeout, cancellation=cancellation)
    if not isinstance(result, tuple) or not all(isinstance(entry, api.RunningModel) for entry in result):
        raise RuntimeError("Modelito returned incompatible running-model evidence.")
    return result
