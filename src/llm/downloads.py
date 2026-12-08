"""Application mapping for the explicitly selected Modelito download candidate.

The published dependency baseline remains on the named legacy service path.
This module owns selection and presentation only, never HTTP, SDK or process
operations. The temporary selector must be removed with the verified migration.
"""

from __future__ import annotations

import importlib
from llm.endpoint import runtime_backend
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any
from llm.endpoint import runtime_endpoint as candidate_download_endpoint


class DownloadCandidateUnavailable(RuntimeError):
    """The explicitly selected candidate API is not installed."""


class DownloadCancelled(RuntimeError):
    """The client stopped waiting; the server's download state remains unknown."""

    server_cancellation = "unknown"


class RemoteDownloadUnsupported(RuntimeError):
    """This download UI does not authorise remote/cloud model selection."""


@dataclass(frozen=True)
class PreparedDownload:
    """A confirmation target and callable bound before a worker is scheduled."""

    endpoint: str
    pull: Callable[..., dict[str, Any]]


@dataclass(frozen=True)
class DownloadState:
    """Presentation state with separate per-layer counts and verified completion."""

    model: str
    phase: str
    message: str
    progress: float | None = None
    error: str | None = None
    backend: str = "modelito"
    verified: bool = False
    layer_digest: str | None = None
    completed_bytes: int | None = None
    total_bytes: int | None = None
    operation_id: str | None = None
    endpoint: str | None = None


def download_backend(backend: str | None = None) -> str:
    return runtime_backend("BATLLM_DOWNLOAD_BACKEND", backend)


def _candidate_api():
    try:
        api = importlib.import_module("modelito.runtime")
    except ImportError:
        raise DownloadCandidateUnavailable(
            "Modelito downloads were explicitly selected, but this Modelito build "
            "does not provide the runtime download API. No legacy fallback was used."
        ) from None
    required = (
        "RuntimeManager", "CancellationToken", "DownloadProgress", "DownloadCompleted",
        "RuntimeCancelledError", "InstalledModel",
    )
    if not all(hasattr(api, name) for name in required) or not all(
        hasattr(api.InstalledModel, field) for field in ("remote_model", "remote_host")
    ):
        raise DownloadCandidateUnavailable(
            "The selected Modelito build has an incompatible runtime download API."
        )
    return api


def new_download_cancellation(backend: str | None = None):
    """Return the upstream token only for an explicitly selected candidate."""
    download_backend(backend)
    return _candidate_api().CancellationToken()


def download_state_event(state) -> dict[str, Any]:
    """Convert verified progress to its display fields."""
    return asdict(state)


def candidate_download_progress(
    model: str, *, endpoint: str, timeout: float, cancellation=None,
    runtime_factory=None,
):
    """Delegate one operation; normal exhaustion requires verified completion."""
    api = _candidate_api()
    factory = runtime_factory or api.RuntimeManager
    runtime = factory(provider="ollama", endpoint=endpoint, application_id="batllm")
    operation = runtime.download(model, timeout=timeout, cancellation=cancellation)
    completed = False
    try:
        with operation:
            for event in operation:
                if completed:
                    raise RuntimeError("Modelito returned data after download completion.")
                identity = event.identity
                shared = {"model": model, "operation_id": identity.operation_id,
                          "endpoint": identity.endpoint}
                if isinstance(event, api.DownloadProgress):
                    message = event.status
                    if event.completed_bytes is not None or event.total_bytes is not None:
                        transferred = "unknown" if event.completed_bytes is None else str(event.completed_bytes)
                        total = "unknown" if event.total_bytes is None else str(event.total_bytes)
                        message += f"; layer bytes: {transferred} / {total}"
                    yield DownloadState(
                        **shared, phase="downloading", message=message,
                        layer_digest=event.layer_digest, completed_bytes=event.completed_bytes,
                        total_bytes=event.total_bytes,
                    )
                elif isinstance(event, api.DownloadCompleted):
                    if event.installed_model.remote_model is not None or event.installed_model.remote_host is not None:
                        raise RemoteDownloadUnsupported(
                            "Ollama returned a remote model entry. This download flow "
                            "does not support remote/cloud model selection."
                        )
                    completed = True
                    yield DownloadState(
                        **shared, phase="downloaded", message="Download complete.",
                        progress=1.0, verified=True,
                    )
                else:
                    raise TypeError("Modelito returned an unsupported download event.")
            if not completed:
                raise RuntimeError("Modelito ended the download without verified completion.")
    except api.RuntimeCancelledError:
        raise DownloadCancelled("Download cancelled. Server download status is unknown.") from None
