"""Application mapping for the explicitly selected Modelito download candidate.

The published dependency baseline remains on the named legacy service path.
This module owns selection and presentation only, never HTTP, SDK or process
operations. The temporary selector must be removed with the verified migration.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlsplit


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
    """Resolve an operation-scoped opt-in; never persist it in user preferences."""
    selected = os.environ.get("BATLLM_DOWNLOAD_BACKEND", "legacy") if backend is None else backend
    if not isinstance(selected, str) or selected not in {"legacy", "modelito"}:
        raise ValueError("BATLLM_DOWNLOAD_BACKEND must be 'legacy' or 'modelito'.")
    return selected


def candidate_download_endpoint(url: str, port: int) -> str:
    """Reject unsupported configuration before legacy URL normalisation loses it."""
    from modelito.ollama_service import endpoint_url

    if not isinstance(url, str) or not url or any(char.isspace() for char in url):
        raise ValueError("Download URL must be a non-empty HTTP(S) endpoint without whitespace.")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Download port must be an integer from 1 to 65535.")
    try:
        parsed = urlsplit(url if "://" in url else f"http://{url}")
        if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
            raise ValueError
        if (parsed.port is not None and not 1 <= parsed.port <= 65535) or parsed.netloc.endswith(":"):
            raise ValueError
        return endpoint_url(url, port, "")
    except ValueError:
        raise ValueError("Download URL must be an HTTP(S) endpoint without credentials, query or fragment.") from None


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
    if download_backend(backend) == "legacy":
        return None
    return _candidate_api().CancellationToken()


def download_state_event(state) -> dict[str, Any]:
    """Keep the baseline event shape and expose candidate metadata explicitly."""
    if isinstance(state, DownloadState):
        return asdict(state)
    return {name: getattr(state, name) for name in (
        "model", "phase", "message", "progress", "error",
    )}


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
