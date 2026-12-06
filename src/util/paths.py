"""Filesystem path helpers for BatLLM."""

from __future__ import annotations

import os
import shutil
import tempfile
import sys
from pathlib import Path



def _application_root() -> Path:
    """The original repository in source mode, or PyInstaller's data root."""
    if getattr(sys, "frozen", False):
        root = getattr(sys, "_MEIPASS", None)
        if not isinstance(root, str) or not root:
            raise RuntimeError("Frozen BatLLM has no resource root")
        return Path(root).resolve()
    return Path(__file__).resolve().parents[2]


ROOT_DIR = _application_root()
SRC_DIR = ROOT_DIR / "src"
ASSETS_DIR = SRC_DIR / "assets"
VIEW_DIR = SRC_DIR / "view"
GAME_DIR = SRC_DIR / "game"
DOCS_DIR = ROOT_DIR / "docs"
BATLLM_HOME_ENV = "BATLLM_HOME"


def repo_path(*parts: str) -> Path:
    """Return an absolute path inside the repository root."""
    return ROOT_DIR.joinpath(*parts)


def configured_batllm_home() -> Path | None:
    """Return the user-writable BatLLM home directory, when explicitly configured."""
    configured = os.environ.get(BATLLM_HOME_ENV, "").strip()
    if not configured:
        return None
    return Path(configured).expanduser()


def default_batllm_home() -> Path:
    """Return the default user-writable BatLLM home for the current platform."""
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "BatLLM"
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "BatLLM"
        return home / "AppData" / "Roaming" / "BatLLM"
    return home / ".local" / "share" / "BatLLM"


def active_batllm_home() -> Path:
    """Return the writable state directory for every installation channel."""
    configured = configured_batllm_home()
    if configured is not None:
        return configured
    return default_batllm_home()


def resolve_config_path(default_path: Path | None = None) -> Path:
    """Return writable preferences, independently of the shipped defaults path.

    ``default_path`` is retained for caller compatibility; shipped defaults are
    only read by the configuration loaders, never used as the save destination.
    Session paths share the same user directory.
    """
    del default_path
    home_dir = configured_batllm_home() or default_batllm_home()
    return home_dir / "config.yaml"


def src_path(*parts: str) -> Path:
    """Return an absolute path inside ``src``."""
    return SRC_DIR.joinpath(*parts)


def asset_path(*parts: str) -> Path:
    """Return an absolute path inside ``src/assets``."""
    return ASSETS_DIR.joinpath(*parts)


def view_path(*parts: str) -> Path:
    """Return an absolute path inside ``src/view``."""
    return VIEW_DIR.joinpath(*parts)


def prompt_asset_dir() -> Path:
    """Return the prompt samples directory."""
    return asset_path("prompts")


def prompt_save_dir() -> Path:
    """Keep user-created prompts outside a read-only frozen application."""
    if getattr(sys, "frozen", False):
        return active_batllm_home() / "prompts"
    return prompt_asset_dir()


def default_prompt_load_dir() -> Path:
    """Prefer saved user prompts while retaining packaged examples as fallback."""
    saved = prompt_save_dir()
    return saved if saved.is_dir() else prompt_asset_dir()


def theme_colors_path() -> Path:
    """Return the path to the Kivy theme colour properties file."""
    return view_path("theme_colors.properties")


def resolve_repo_relative(path_like: str | Path) -> Path:
    """Resolve a config or resource path relative to the repository."""
    path = Path(path_like)
    if path.is_absolute():
        return path

    candidates = (
        ROOT_DIR / path,
        SRC_DIR / path,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate

    return ROOT_DIR / path


def resolve_saved_sessions_dir(folder_name: str | Path) -> Path:
    """Resolve the saved-sessions folder and ensure it exists."""
    path = Path(folder_name)
    if not path.is_absolute():
        home_dir = active_batllm_home()
        if home_dir is not None:
            path = home_dir / path
        else:
            path = ROOT_DIR / path
    path.mkdir(parents=True, exist_ok=True)
    # Copy legacy JSON saves once; never move or overwrite existing evidence.
    if not Path(folder_name).is_absolute() and configured_batllm_home() is None:
        legacy = ROOT_DIR / folder_name
        if legacy.resolve() != path.resolve() and legacy.is_dir():
            for source in legacy.glob("*.json"):
                destination = path / source.name
                if source.is_file() and not destination.exists():
                    fd, temporary = tempfile.mkstemp(prefix=".legacy-session-", dir=path)
                    try:
                        with os.fdopen(fd, "wb") as target, source.open("rb") as origin:
                            shutil.copyfileobj(origin, target)
                        try:
                            os.link(temporary, destination)
                        except FileExistsError:
                            pass
                    finally:
                        os.unlink(temporary)

    return path


def frozen_helper_executable() -> Path | None:
    """Locate only the packaged sibling helper; never search ambient Python."""
    if not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        # apps/BatLLM.app/Contents/MacOS/BatLLM
        if (executable.parent.name != "MacOS"
                or executable.parent.parent.name != "Contents"
                or executable.parent.parent.parent.name != "BatLLM.app"):
            return None
        apps = executable.parents[3]
    else:
        # apps/BatLLM/BatLLM[.exe]
        if executable.parent.name != "BatLLM":
            return None
        apps = executable.parents[1]
    suffix = ".exe" if sys.platform.startswith("win") else ""
    helper = apps / "BatLLM-Helper" / ("BatLLM-Helper" + suffix)
    # A symlink or Windows junction in the parent directory must not redirect
    # the exact sibling name to an executable elsewhere.
    try:
        if helper.resolve(strict=True) != helper or helper.is_symlink():
            return None
        return helper if helper.is_file() else None
    except (OSError, RuntimeError):
        return None


def register_kivy_resource_paths() -> None:
    """Register the app resource directories with Kivy."""
    from kivy.resources import resource_add_path

    for path in (
        SRC_DIR,
        ASSETS_DIR,
        ASSETS_DIR / "images",
        ASSETS_DIR / "sounds",
        VIEW_DIR,
        GAME_DIR,
    ):
        resource_add_path(str(path))
