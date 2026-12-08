"""BatLLM preferences, model selection and command-line runtime actions."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping
import json
import math
import logging
import re
import sys
from pathlib import Path
import argparse

from util.paths import ROOT_DIR, resolve_config_path
from llm.endpoint import runtime_endpoint
from llm.downloads import (
    DownloadCancelled as DownloadCancelled,
    candidate_download_endpoint as candidate_download_endpoint,
    candidate_download_progress,
    download_backend,
    download_state_event as download_state_event,
    new_download_cancellation as new_download_cancellation,
)
from llm.readiness import (
    candidate_readiness_endpoint as candidate_readiness_endpoint,
    inspect_inventory as inspect_inventory,
    inspect_runtime as inspect_runtime,
    new_readiness_cancellation as new_readiness_cancellation,
    prepare_model as prepare_model,
    readiness_backend as readiness_backend,
)
from llm import installation
from llm.lifecycle import (
    inspect_lifecycle as inspect_lifecycle,
    lifecycle_backend as lifecycle_backend,
    lifecycle_failure_message as lifecycle_failure_message,
    lifecycle_request_current as lifecycle_request_current,
    lifecycle_start_request as lifecycle_start_request,
    lifecycle_stop_code as lifecycle_stop_code,
    lifecycle_stop_message as lifecycle_stop_message,
    lifecycle_target as lifecycle_target,
    lifecycle_target_current as lifecycle_target_current,
    new_lifecycle_cancellation as new_lifecycle_cancellation,
    start_candidate_service as start_candidate_service,
    stop_candidate_service as stop_candidate_service,
    wait_for_lifecycle_workers as wait_for_lifecycle_workers,
)

_logger = logging.getLogger(__name__)

try:
    from modelito import ollama_service as _MODELITO  # type: ignore
    from modelito import Client, normalize_metadata  # type: ignore
except Exception as exc:  # pragma: no cover - environment misconfiguration
    raise RuntimeError("`modelito` is required for `llm.service`; install modelito") from exc


# Paths and defaults (shipped config + remote timeout catalog)
ROOT = ROOT_DIR
SHIPPED_CONFIG_PATH = ROOT / "src" / "configs" / "config.yaml"
REMOTE_TIMEOUT_CATALOG_PATH = ROOT / "src" / "assets" / "ollama_remote_timeout_catalog.json"

COMMON_MODEL_TIMEOUTS = {
    "mistral-small": 60.0,
    "mistral-small:latest": 60.0,
    "smollm2": 35.0,
    "smollm2:latest": 35.0,
    "llama3.2": 75.0,
    "llama3.2:latest": 75.0,
    "phi3": 90.0,
    "phi3:14b": 90.0,
    "qwen3:30b": 120.0,
}
DEFAULT_WARMUP_TIMEOUT = 30.0


# Compatibility names expected by tests and other modules
CONFIG_PATH = resolve_config_path(SHIPPED_CONFIG_PATH)

def default_config_path() -> Path:
    """Return the active runtime config path for the current process."""
    return resolve_config_path(SHIPPED_CONFIG_PATH)


def load_config_data(path: Path | None = None) -> dict[str, Any]:
    """Load the shipped config plus any active user overlay config."""
    from configs.app_config import load_config_data as load_preferences
    return load_preferences(path, shipped_path=SHIPPED_CONFIG_PATH)


def load_llm_config(path: Path | None = None) -> dict[str, Any]:
    """Resolve service configuration exclusively from BatLLM preferences."""
    llm = load_config_data(path).get("llm", {})
    return {
        "timeout": llm.get("timeout"),
        "warmup_timeout": llm.get("warmup_timeout"),
        "last_served_model": str(llm.get("last_served_model") or "").strip(),
        "model": str(llm.get("model") or "").strip(),
        "model_timeouts": dict(llm.get("model_timeouts") or {}),
        "url": llm.get("url", "http://localhost"),
        "port": llm.get("port", 11434),
    }


def _parse_positive_timeout(raw_timeout: Any) -> float | None:
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        return None
    return timeout if math.isfinite(timeout) and timeout > 0 else None


def common_model_timeout(model_name: str) -> float | None:
    normalized = str(model_name or "").strip()
    if not normalized:
        return None
    if normalized in COMMON_MODEL_TIMEOUTS:
        return COMMON_MODEL_TIMEOUTS[normalized]
    family = normalized.split(":", 1)[0]
    return COMMON_MODEL_TIMEOUTS.get(family)


def resolve_warmup_timeout(llm: Mapping[str, Any], default: float = DEFAULT_WARMUP_TIMEOUT) -> float:
    timeout = _parse_positive_timeout(llm.get("warmup_timeout"))
    if timeout is not None:
        return timeout
    return float(default)


def lookup_model_metadata(
    model: str | None = None,
    *,
    host: str | None = None,
    port: int | None = None,
) -> dict[str, Any]:
    llm = load_llm_config()
    selected_model = str(model or llm.get("model") or "").strip()
    if not selected_model:
        return {}
    base_url = llm["url"] if host is None else host
    resolved_port = llm["port"] if port is None else port
    try:
        runtime_endpoint(base_url, resolved_port)
        client = Client(provider="ollama", model=selected_model, host=base_url, port=resolved_port)
        raw = client.model_metadata(model=selected_model)
        return normalize_metadata(raw)
    except Exception:
        return {}


def build_saved_llm_metadata_snapshot(path: Path | None = None) -> dict[str, Any]:
    data = load_config_data(path)
    llm = data.get("llm") or {}
    config_llm = llm
    selected_model = str(config_llm.get("model") or "").strip()
    last_served_model = str(config_llm.get("last_served_model") or "").strip()
    snapshot = {
        "configured_model": selected_model,
        "last_served_model": last_served_model,
        "request_timeout": resolve_request_timeout(config_llm, model=selected_model) if selected_model else None,
        "warmup_timeout": resolve_warmup_timeout(config_llm),
        "url": str(config_llm.get("url") or "http://localhost"),
        "port": int(config_llm.get("port") or 11434),
        "config_snapshot": {
            "num_ctx": llm.get("num_ctx"),
            "num_predict": llm.get("num_predict"),
            "num_thread": llm.get("num_thread"),
            "max_tokens": llm.get("max_tokens"),
            "temperature": llm.get("temperature"),
            "top_k": llm.get("top_k"),
            "top_p": llm.get("top_p"),
            "path": llm.get("path"),
        },
        "provider_metadata": {},
    }
    snapshot["config_snapshot"] = {
        key: value for key, value in snapshot["config_snapshot"].items() if value is not None
    }
    return snapshot


def load_remote_timeout_catalog(path: Path = REMOTE_TIMEOUT_CATALOG_PATH) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _parse_model_scale_billions(size_label: str) -> float | None:
    normalized = str(size_label or "").strip().lower().replace(" ", "")
    if not normalized:
        return None
    multiplicative = re.fullmatch(r"([0-9.]+)x([0-9.]+)([bmk])", normalized)
    if multiplicative:
        factor = float(multiplicative.group(1))
        value = float(multiplicative.group(2))
        suffix = multiplicative.group(3)
        scale = value * factor
    else:
        simple = re.search(r"([0-9.]+)([bmk])", normalized)
        if simple is None:
            return None
        scale = float(simple.group(1))
        suffix = simple.group(2)
    if suffix == "b":
        return scale
    if suffix == "m":
        return scale / 1000.0
    if suffix == "k":
        return scale / 1_000_000.0
    return None


def estimate_remote_model_timeout_details(
    model_name: str,
    *,
    size_label: str = "",
    default: float | None = None,
) -> tuple[float, str]:
    catalog = load_remote_timeout_catalog()
    fallback = float(catalog.get("default_timeout") or default or 120.0)
    normalized_name = str(model_name or "").strip().lower()
    for rule in catalog.get("family_overrides", []):
        pattern = str(rule.get("pattern") or "")
        if pattern and re.search(pattern, normalized_name, re.IGNORECASE):
            timeout = _parse_positive_timeout(rule.get("timeout"))
            if timeout is not None:
                return timeout, str(rule.get("source") or "the remote family catalog")
    size_billions = _parse_model_scale_billions(size_label)
    timeout = fallback
    source = "the remote timeout catalog fallback"
    if size_billions is not None:
        for band in catalog.get("size_bands", []):
            max_billions = band.get("max_billions")
            band_timeout = _parse_positive_timeout(band.get("timeout"))
            try:
                band_limit = float(max_billions)
            except (TypeError, ValueError):
                continue
            if band_timeout is None:
                continue
            if size_billions <= band_limit:
                timeout = band_timeout
                source = str(band.get("source") or f"the {band_limit:g}B remote size band")
                break
    for rule in catalog.get("keyword_adjustments", []):
        pattern = str(rule.get("pattern") or "")
        if not pattern or not re.search(pattern, normalized_name, re.IGNORECASE):
            continue
        try:
            offset = float(rule.get("offset") or 0.0)
        except (TypeError, ValueError):
            offset = 0.0
        minimum = _parse_positive_timeout(rule.get("minimum"))
        timeout = timeout + offset
        if minimum is not None:
            timeout = max(timeout, minimum)
        timeout = max(20.0, timeout)
        source = str(rule.get("source") or source)
    return timeout, source


def resolve_request_timeout_details(
    llm: Mapping[str, Any],
    default: float = 120.0,
    *,
    model: str | None = None,
) -> tuple[float, str]:
    model_name = str(model or llm.get("model") or "").strip()
    model_timeouts = llm.get("model_timeouts")
    if isinstance(model_timeouts, dict) and model_name:
        model_timeout = _parse_positive_timeout(model_timeouts.get(model_name))
        if model_timeout is not None:
            return model_timeout, "model_override"
    configured_timeout = _parse_positive_timeout(llm.get("timeout"))
    if configured_timeout is not None:
        return configured_timeout, "global_override"
    model_default = common_model_timeout(model_name)
    if model_default is not None:
        return model_default, "model_default"
    return default, "fallback_default"


def resolve_request_timeout(
    llm: Mapping[str, Any],
    default: float = 120.0,
    *,
    model: str | None = None,
) -> float:
    timeout, _source = resolve_request_timeout_details(llm, default=default, model=model)
    return timeout


def preferred_start_model(llm: Mapping[str, Any]) -> str:
    last_served_model = str(llm.get("last_served_model") or "").strip()
    model = str(llm.get("model") or "").strip()
    return last_served_model or model


def save_last_served_model(model: str, path: Path | None = None) -> None:
    """Persist service preferences through the guarded atomic config writer."""
    from configs.app_config import AppConfig  # pylint: disable=import-outside-toplevel

    resolved_path = default_config_path() if path is None else path
    preferences = AppConfig(path=resolved_path, default_path=SHIPPED_CONFIG_PATH)
    preferences.set("llm", "last_served_model", model.strip())
    preferences.save()


def persist_lifecycle_start(request, outcome, *, preferences=None, cancellation=None, backend=None) -> bool:
    """Save only a successful, still-current candidate startup selection."""
    if not outcome.ok or (cancellation is not None and cancellation.cancelled):
        return False
    settings = preferences.as_dict().get("llm", {}) if preferences is not None else None
    path = preferences._path if preferences is not None else request.target.config_path  # pylint: disable=protected-access
    if not lifecycle_request_current(request, llm=settings, config_path=path, backend=backend):
        return False
    if request.model:
        if preferences is None:
            save_last_served_model(request.model, path)
        else:
            preferences.set("llm", "last_served_model", request.model)
            preferences.save()
    return True


def start_service(config_path: Path | None = None, warmup_timeout: float | None = None,
                  *, backend=None, cancellation=None, runtime_factory=None) -> int:
    selected = lifecycle_backend(backend)
    request = lifecycle_start_request(config_path, warmup_timeout=warmup_timeout, backend=selected)
    outcome = start_candidate_service(request, cancellation=cancellation, runtime_factory=runtime_factory)
    if outcome.ok:
        if not persist_lifecycle_start(request, outcome, cancellation=cancellation, backend=selected):
            print("Startup completed for the captured target, but preferences changed or the operation "
                  "was cancelled. The selection was not saved.", file=sys.stderr)
            return 1
        print(outcome.message)
        return 0
    print(outcome.message, file=sys.stderr)
    return 130 if outcome.preparation == "cancelled" or outcome.runtime.disposition == "cancelled" else 1


class RemoteCatalogueUnavailable(RuntimeError):
    """The provider has no supported remote catalogue discovery contract."""


def validate_model_name(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@+-]*", name):
        raise ValueError("Enter a model name or registry/model:tag without spaces.")
    return name


def list_remote_model_catalog(*, url=None, port=None, timeout=30.0):
    """Discover model families and installed state at the configured endpoint."""
    settings = load_config_data().get("llm", {}) if url is None or port is None else {}
    endpoint = candidate_download_endpoint(
        settings.get("url", "http://localhost") if url is None else url,
        settings.get("port", 11434) if port is None else port)
    try:
        entries = _MODELITO.list_remote_model_catalog(timeout=timeout, include_installed=False)
        inventory = inspect_inventory(endpoint=endpoint, timeout=timeout)
        installed = set(inventory.models)
        return [replace(entry, installed=entry.name in installed or
                        (":" not in entry.name and f"{entry.name}:latest" in installed))
                for entry in entries]
    except Exception as exc:
        raise RemoteCatalogueUnavailable(
            "Automatic catalogue discovery failed. Enter a model name from "
            "https://ollama.com/library, then confirm its download."
        ) from exc


def download_model_progress(
    model_name: str, timeout: float = 600.0, *, url=None, port=None,
    backend=None, cancellation=None, runtime_factory=None,
):
    """Stream verified Modelito download progress under one total deadline."""
    download_backend(backend)
    model_name = validate_model_name(model_name)
    llm = load_config_data().get("llm", {}) if url is None or port is None else {}
    if not isinstance(llm, Mapping):
        raise ValueError("Download endpoint preferences must be a mapping.")
    resolved_url = llm.get("url", "http://localhost") if url is None else url
    resolved_port = llm.get("port", 11434) if port is None else port
    yield from candidate_download_progress(
        model_name, endpoint=candidate_download_endpoint(resolved_url, resolved_port),
        timeout=timeout, cancellation=cancellation, runtime_factory=runtime_factory,
    )


def stop_service(config_path: Path | None = None, verbose: bool = False, *, url=None, port=None,
                 backend=None, cancellation=None, runtime_factory=None) -> int:
    """Stop only a server launched by BatLLM, verified against its birth time."""
    selected = lifecycle_backend(backend)
    target = lifecycle_target(config_path, url=url, port=port, backend=selected)
    result = stop_candidate_service(target, cancellation=cancellation, runtime_factory=runtime_factory)
    code = lifecycle_stop_code(result)
    print(lifecycle_stop_message(result), file=sys.stderr if code else sys.stdout)
    return code
def build_parser() -> 'argparse.ArgumentParser':
    import argparse
    parser = argparse.ArgumentParser(description="Centralized Ollama/modelito helper")
    parser.add_argument("action", choices=("install", "start", "stop", "inspect-installation", "verify-installation"))
    parser.add_argument("--installation-backend", choices=("modelito",))
    parser.add_argument("--executable")
    parser.add_argument(
        "-c",
        "--config",
        default=None,
        help="Path to the BatLLM YAML config file.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print verbose status when stopping the service.",
    )
    parser.add_argument(
        "--reinstall",
        action="store_true",
        help="Request update guidance for an existing installation.",
    )
    parser.add_argument(
        "--warmup-timeout",
        type=float,
        default=None,
        help="Override the Ollama service warmup timeout in seconds for this start operation.",
    )
    parser.add_argument(
        "--lifecycle-backend", choices=("modelito",), default=None,
        help="Select only start/stop operations; uses Modelito.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config_path = Path(args.config).resolve() if args.config else None
    if args.action in ("install", "inspect-installation", "verify-installation"):
        try:
            backend = installation.installation_backend(args.installation_backend)
            endpoint = installation.installation_target(load_config_data(config_path).get("llm", {}))
            if args.action == "install":
                plan = installation.plan_installation(endpoint=endpoint, action="update" if args.reinstall else "install", backend=backend)
                print(plan.instructions)
                if plan.instructions_url:
                    print(plan.instructions_url)
                return 2 if plan.status == "awaiting_user" else 1
            if args.action == "inspect-installation":
                evidence = installation.inspect_installation(endpoint=endpoint, backend=backend)
            else:
                if not args.executable:
                    print("--executable is required for explicit verification.", file=sys.stderr)
                    return 1
                evidence = installation.verify_installation(endpoint=endpoint, executable=args.executable, backend=backend)
            print(installation.installation_message(evidence))
            return 0 if evidence.status == "verified" else 2 if evidence.status == "candidate_found" else 1
        except (ValueError, TypeError, RuntimeError, OSError) as exc:
            print(f"Installation operation failed: {exc}", file=sys.stderr)
            return 1
    selected = {} if args.lifecycle_backend is None else {"backend": args.lifecycle_backend}
    try:
        if args.action == "start":
            return start_service(config_path, warmup_timeout=args.warmup_timeout, **selected)
        return stop_service(config_path, verbose=args.verbose, **selected)
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
