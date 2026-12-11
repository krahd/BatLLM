"""Side-effect-free boot check for opt-in frozen distribution candidates."""

from __future__ import annotations

import re
import sys
from pathlib import Path


_REQUIRED_RESOURCES = (
    "VERSION",
    "packaging/frozen/requirements-modelito.txt",
    "src/configs/config.yaml",
    "src/view/home_screen.kv",
    "src/view/analyzer_load_screen.kv",
    "src/assets/images/checkbox_on.png",
    "src/assets/ollama_remote_timeout_catalog.json",
    "src/assets/batllm-session-v3.schema.json",
)


def _locked_modelito_version(root: Path) -> str | None:
    """Read the same wheel lock used for the verified build and archive."""
    try:
        lines = [
            line.strip()
            for line in (root / "packaging/frozen/requirements-modelito.txt")
            .read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    except (OSError, UnicodeError):
        return None
    match = re.fullmatch(
        r"modelito==([0-9]+\.[0-9]+\.[0-9]+) --hash=sha256:[0-9a-f]{64}", lines[0]
    ) if len(lines) == 1 else None
    return match.group(1) if match else None


def _embedded_modelito_matches(root: Path, module) -> bool:
    """Reject a different reported version or an import from outside the bundle."""
    expected = _locked_modelito_version(root)
    origin = getattr(module, "__file__", None)
    if not expected or getattr(module, "__version__", None) != expected or not isinstance(origin, str):
        return False
    # PyInstaller reports a synthetic module filename, which need not exist
    # on disk. Resolve the bundle root, not the package's data directory:
    # macOS app bundles cross-link Frameworks and Resources.
    path = Path(origin)
    try:
        return (
            path.is_absolute() and path.name in ("__init__.py", "__init__.pyc")
            and path.parent.name == "modelito" and path.parent.parent.resolve() == root
        )
    except (OSError, RuntimeError, ValueError):
        return False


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
        import modelito
        from modelito import Client
        if not _embedded_modelito_matches(root, modelito):
            return 12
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


def verify_frozen_upgrade_profile() -> int:
    """Read the previous bundle's disposable acceptance profile; never save it."""
    if not getattr(sys, "frozen", False):
        return 2
    import os

    configured = os.environ.get("BATLLM_HOME")
    if not configured:
        return 9
    profile = Path(configured)
    config_path = profile / "config.yaml"
    session = profile / "saved_sessions" / "previous-game.json"
    if (not profile.is_absolute() or profile.resolve() != profile
            or any(not path.is_file() or path.resolve() != path
                   for path in (config_path, session))):
        return 9

    from configs.app_config import AppConfig
    from game.session_schema import load_session_payload

    config = AppConfig()
    if (config._path != config_path or config.get("ui", "font_size") != 19
            or config.get("data", "saved_sessions_folder") != "saved_sessions"):
        return 10
    try:
        saved = load_session_payload(session)
    except (OSError, ValueError):
        return 11
    if saved.get("schema_version") != 2 or not saved.get("games"):
        return 11
    return 0
