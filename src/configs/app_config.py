"""Configuration loader module"""
import copy
import os
import tempfile
import threading
from pathlib import Path

import yaml
from kivy.config import Config as KivyConfig

from util.paths import resolve_config_path, src_path

APP_NAME = "BatLLM"
SHIPPED_CONFIG_PATH = Path(__file__).parent / "config.yaml"
CONFIG_PATH = resolve_config_path(SHIPPED_CONFIG_PATH)
_SAVE_LOCK = threading.Lock()

# Maximize the window on startup
KivyConfig.set("graphics", "window_state", "maximized")

# Default fallback values
DEFAULTS = {
    "game": {
        "total_rounds": 2,
        "turns_per_round": 8,
        "independent_contexts": True,
        "prompt_augmentation": True,
        "initial_health": 30,
        "bullet_damage": 5,
        "bullet_diameter": 0.02,
        "shield_size": 70,
    },
    "ui": {
        "font_size": 16,
        "frame_rate": 60,
        "confirm_on_exit": True,
        "prompt_save_on_exit": False,
        "auto_start_ollama": False,
        "stop_ollama_on_exit": False,
    },
    "llm": {
        "last_served_model": "",
        "timeout": None,
        "model_timeouts": {},
        "warmup_timeout": 30.0,
    },
}


def _read_yaml(path: Path) -> dict:
    """Read a YAML mapping, returning an empty mapping for missing or empty files."""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Configuration must be a mapping: {path}")
    return data


def _merge_config(target: dict, overlay: dict) -> None:
    """Merge a sectioned config mapping into the target mapping."""
    for section, values in overlay.items():
        if not isinstance(values, dict):
            raise ValueError(f"Configuration section {section!r} must be a mapping")
        target.setdefault(section, {}).update(values)


def load_config_data(
    path: Path | None = None,
    *,
    shipped_path: Path = SHIPPED_CONFIG_PATH,
) -> dict:
    """Load defaults, then the shipped config, then an optional user overlay config."""
    resolved_path = resolve_config_path(shipped_path) if path is None else path
    merged = copy.deepcopy(DEFAULTS)
    _merge_config(merged, _read_yaml(shipped_path))
    if resolved_path != shipped_path:
        _merge_config(merged, _read_yaml(resolved_path))
    return merged


class AppConfig:
    """This class handles the application configuration.
    It loads the configuration from a YAML file and provides methods to get and set configuration values.
    """

    def __init__(self, path: Path | None = None, default_path: Path = SHIPPED_CONFIG_PATH):
        self._default_path = default_path
        self._config = copy.deepcopy(DEFAULTS)
        self._path = resolve_config_path(default_path) if path is None else path
        self.load(self._path)


    def load(self, path: Path | None = None):
        """Loads the configuration from the specified path.
        If the file does not exist, it initialises with default values.
        """
        resolved_path = resolve_config_path(self._default_path) if path is None else path
        self._path = resolved_path
        self._config = load_config_data(resolved_path, shipped_path=self._default_path)
        self._overrides = {}



    def save(self, path: Path | None = None):
        """Saves the current configuration to the specified path or the default path.
        If the path is None, it uses the path set during initialisation.
        """

        if path is None:
            path = self._path

        if path.resolve() in {
            self._default_path.resolve(), SHIPPED_CONFIG_PATH.resolve()
        }:
            raise ValueError("Cannot save preferences over shipped configuration defaults")

        path.parent.mkdir(parents=True, exist_ok=True)

        with _SAVE_LOCK:
            fd, temporary = tempfile.mkstemp(prefix=".batllm-", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    yaml.safe_dump(self._config, handle, sort_keys=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            except Exception:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
                raise



    def get(self, section, key):
        """Gets a configuration value from the specified section and key."""
        if key in self._overrides.get(section, {}):
            return self._overrides[section][key]
        return self._config.get(section, {}).get(
            key, DEFAULTS.get(section, {}).get(key)
        )


    def set(self, section, key, value):
        """Sets a configuration value for the specified section and key.
        If the section does not exist, it creates it.
        """

        if section not in self._config:
            self._config[section] = {}

        self._config[section][key] = value
        self._overrides.get(section, {}).pop(key, None)


    def set_temporary(self, section, key, value):
        """Apply an execution override without changing saved preferences."""
        self._overrides.setdefault(section, {})[key] = value

    def as_dict(self):
        """Returns the configuration as a dictionary."""
        effective = copy.deepcopy(self._config)
        _merge_config(effective, self._overrides)
        return effective


# Singleton instance
config = AppConfig()
