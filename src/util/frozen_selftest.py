"""Side-effect-free boot check for opt-in frozen distribution candidates."""

from __future__ import annotations

import sys


_REQUIRED_RESOURCES = (
    "VERSION",
    "src/configs/config.yaml",
    "src/view/home_screen.kv",
    "src/view/analyzer_load_screen.kv",
    "src/assets/images/checkbox_on.png",
    "src/assets/batllm-session-v3.schema.json",
)


def verify_frozen_bundle() -> int:
    """Verify embedded data and provider imports without opening GUI/model APIs."""
    if not getattr(sys, "frozen", False):
        return 2
    from util.paths import _application_root

    root = _application_root()
    if not all((root / path).is_file() for path in _REQUIRED_RESOURCES):
        return 3
    if not (root / "VERSION").read_text(encoding="utf-8").strip():
        return 4
    # Check the actual embedded provider. No inference or network is attempted.
    try:
        from modelito import Client
    except ImportError:
        return 5
    return 0 if callable(Client) else 6
