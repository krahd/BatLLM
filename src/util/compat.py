"""Compatibility helpers.

Keep a single place for small runtime checks such as Python version
requirements so entry scripts can import and run them early.
"""
from __future__ import annotations

import site
import sys
from pathlib import Path

MIN_PYTHON: tuple[int, int] = (3, 10)
MAX_PYTHON_EXCLUSIVE: tuple[int, int] = (3, 13)


def require_supported_python(app_name: str = "BatLLM") -> None:
    """Exit early with a clear message on unsupported Python versions.

    Args:
        app_name: Display name used in the error message.
    """
    if MIN_PYTHON <= sys.version_info < MAX_PYTHON_EXCLUSIVE:
        return
    version = ".".join(str(part) for part in sys.version_info[:3])
    supported = (
        f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]} through "
        f"{MAX_PYTHON_EXCLUSIVE[0]}.{MAX_PYTHON_EXCLUSIVE[1] - 1}"
    )
    raise SystemExit(
        f"{app_name} requires Python {supported}. "
        f"Detected Python {version}."
    )


def require_bundle_environment(expected: Path) -> None:
    """Refuse an absent, wrong or system-site-enabled bundle environment."""
    prefix = Path(sys.prefix).resolve()
    if (
        prefix != expected.resolve()
        or prefix == Path(sys.base_prefix).resolve()
        or site.ENABLE_USER_SITE is not False
        or any(not Path(path).resolve().is_relative_to(prefix)
               for path in site.getsitepackages())
    ):
        raise SystemExit(
            "BatLLM requires its isolated bundle environment. "
            "Run the included installer or extract a fresh bundle."
        )


if __name__ == "__main__":
    require_supported_python()
    if sys.argv[1:] == ["--bundle-venv"]:
        require_bundle_environment(Path(__file__).resolve().parents[2] / ".venv_BatLLM")
