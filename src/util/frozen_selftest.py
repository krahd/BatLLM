"""Side-effect-free boot check for opt-in frozen distribution candidates."""

from __future__ import annotations

import sys


_REQUIRED_RESOURCES = (
    "VERSION",
    "src/configs/config.yaml",
    "src/view/home_screen.kv",
    "src/view/analyzer_load_screen.kv",
    "src/assets/images/checkbox_on.png",
    "src/assets/ollama_remote_timeout_catalog.json",
    "src/assets/batllm-session-v3.schema.json",
)


def verify_frozen_bundle(*, check_helper: bool = False) -> int:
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
        from importlib.resources import files
        from modelito import Client
        if not files("modelito").joinpath("data", "ollama_remote_timeout_catalog.json").is_file():
            print("Bundled Modelito timeout data is missing.", file=sys.stderr)
            return 8
    except ImportError:
        return 5
    if not callable(Client):
        return 6
    if check_helper:
        # Exercise exactly the same subprocess route as the graphical settings
        # screen. argparse handles --help before any runtime operation.
        from subprocess import SubprocessError
        from util.ollama_helper import run_ollama_helper

        try:
            result = run_ollama_helper("--help", timeout=45.0)
        except (OSError, SubprocessError):
            return 7
        if result.returncode != 0 or "inspect-installation" not in (result.stdout or ""):
            return 7
    return 0
