"""Present Modelito's dated variant evidence without inferring runtime suitability."""
from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class ModelChoice:
    """An exact catalogue tag and explicitly non-authoritative size evidence."""

    name: str
    display: str
    evidence: str


def _resource_api():
    try:
        return import_module("modelito.resources")
    except ModuleNotFoundError as exc:
        if exc.name == "modelito.resources":
            return None
        raise


def has_model_guidance() -> bool:
    """Older published Modelito versions retain their existing selection UI."""
    api = _resource_api()
    return api is not None and callable(getattr(api, "portable_model_variants", None))


def _format_bytes(value: int | None) -> str:
    if value is None:
        return "unknown"
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2g} GB"
    return f"{value / 1_000_000:.3g} MB"


def small_model_choices() -> tuple[ModelChoice, ...]:
    """Read a static curated snapshot; no network, selection or state mutation."""
    api = _resource_api()
    if api is None or not callable(getattr(api, "portable_model_variants", None)):
        return ()
    choices = []
    for variant in api.portable_model_variants():
        size = _format_bytes(variant.artifact_size_estimate)
        date = variant.observed_on or "date unknown"
        source = variant.source_url or "source unknown"
        choices.append(ModelChoice(
            name=variant.name,
            display=f"{variant.name} (approx. {size})",
            evidence=f"{variant.name}: approx. {size}; catalogue observation {date}. {source}",
        ))
    return tuple(choices)


def host_resource_note() -> str:
    """Observe this computer only; never assume the configured server is local."""
    api = _resource_api()
    if api is None or not callable(getattr(api, "probe_local_resources", None)):
        return "This computer's memory is not assessed. Serving model-store space is unknown."
    snapshot = api.probe_local_resources()
    available = _format_bytes(snapshot.available_memory_bytes)
    total = _format_bytes(snapshot.total_memory_bytes)
    return (
        f"This computer: {available} memory available; {total} total. "
        "The serving host may differ. Serving model-store space is unknown."
    )


def guidance_note(choices: tuple[ModelChoice, ...]) -> str:
    """Keep the scope and uncertainty visible alongside the exact tags."""
    return "\n".join([
        "Small model options (dated catalogue estimates, not verified availability).",
        *(choice.evidence for choice in choices),
        host_resource_note(),
        "Artefact size is not a RAM requirement or a model-quality ranking.",
        "This action does not download, prepare or change the gameplay model.",
    ])
