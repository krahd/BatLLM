from __future__ import annotations

from importlib import import_module
import py_compile
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULTS = import_module("configs.app_config").DEFAULTS
compat = import_module("util.compat")
ollama_service = import_module("llm.service")
paths = import_module("util.paths")


def test_resolve_repo_relative_finds_system_instruction_file() -> None:
    resolved = paths.resolve_repo_relative(
        "src/assets/system_instructions/augmented_independent_1.txt"
    )

    assert resolved.is_absolute()
    assert resolved.exists()
    assert resolved.name == "augmented_independent_1.txt"


def test_supported_python_version_range_is_enforced(monkeypatch) -> None:
    monkeypatch.setattr(compat.sys, "version_info", (3, 12, 9))
    compat.require_supported_python("BatLLM")

    monkeypatch.setattr(compat.sys, "version_info", (3, 9, 18))
    try:
        compat.require_supported_python("BatLLM")
    except SystemExit as exc:
        assert "Python 3.10 through 3.12" in str(exc)
    else:
        raise AssertionError("Python below the supported floor should be rejected")

    monkeypatch.setattr(compat.sys, "version_info", (3, 13, 0))
    try:
        compat.require_supported_python("BatLLM")
    except SystemExit as exc:
        assert "Detected Python 3.13.0" in str(exc)
    else:
        raise AssertionError("Python at the unsupported upper bound should be rejected")


def test_prompt_asset_dir_is_absolute_and_exists() -> None:
    prompt_dir = paths.prompt_asset_dir()

    assert prompt_dir.is_absolute()
    assert prompt_dir.exists()
    assert prompt_dir.name == "prompts"


def test_alternate_config_files_use_current_keys_and_valid_assets() -> None:
    expected_models = {
        "config-llama.yaml": "llama3.2:latest",
        "config-phi.yaml": "phi3:14b",
    }

    for filename, expected_model in expected_models.items():
        config_path = ROOT / "src" / "configs" / filename
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        game = data.get("game") or {}
        llm = data.get("llm") or {}

        assert game.get("bot_step_length") is not None
        assert "step_length" not in game
        assert llm.get("model") == expected_model
        assert "warmup_timeout" in llm
        assert "model_timeouts" in llm

        for key, value in llm.items():
            if not key.startswith("system_instructions_"):
                continue
            assert paths.resolve_repo_relative(value).exists(), f"{filename}: {key}"


def test_load_llm_config_reads_yaml_defaults(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "llm:\n  model: qwen3:latest\n  url: http://localhost\n  port: 11434\n",
        encoding="utf-8",
    )

    loaded = ollama_service.load_llm_config(config_path)

    assert loaded == {
        "last_served_model": "",
        "model": "qwen3:latest",
        "model_timeouts": {},
        "timeout": None,
        "warmup_timeout": 30.0,
        "url": "http://localhost",
        "port": 11434,
    }


def test_resolve_warmup_timeout_uses_configured_value() -> None:
    assert ollama_service.resolve_warmup_timeout({"warmup_timeout": 45}) == 45.0
    assert ollama_service.resolve_warmup_timeout({"warmup_timeout": "60"}) == 60.0


def test_resolve_warmup_timeout_falls_back_to_default() -> None:
    assert ollama_service.resolve_warmup_timeout({"warmup_timeout": None}) == 30.0
    assert ollama_service.resolve_warmup_timeout({"warmup_timeout": "bad"}) == 30.0


def test_resolve_request_timeout_uses_configured_value() -> None:
    assert ollama_service.resolve_request_timeout({"timeout": 75}) == 75.0
    assert ollama_service.resolve_request_timeout({"timeout": "90"}) == 90.0


def test_resolve_request_timeout_prefers_model_override() -> None:
    assert ollama_service.resolve_request_timeout(
        {
            "model": "qwen3:30b",
            "model_timeouts": {"qwen3:30b": "180"},
            "timeout": 75,
        },
        model="qwen3:30b",
    ) == 180.0


def test_resolve_request_timeout_uses_common_model_default() -> None:
    assert ollama_service.resolve_request_timeout(
        {
            "model": "llama3.2:latest",
            "model_timeouts": {},
            "timeout": None,
        },
        model="llama3.2:latest",
    ) == 75.0


def test_load_remote_timeout_catalog_contains_family_rules() -> None:
    catalog = ollama_service.load_remote_timeout_catalog()

    assert catalog["default_timeout"] == 120.0
    assert catalog["family_overrides"]
    assert catalog["size_bands"]


def test_estimate_remote_model_timeout_uses_family_rule() -> None:
    timeout, source = ollama_service.estimate_remote_model_timeout_details(
        "qwen3", size_label="30b")

    assert timeout == 120.0
    assert "Qwen 3 family rule" in source


def test_estimate_remote_model_timeout_uses_keyword_adjustment() -> None:
    timeout, source = ollama_service.estimate_remote_model_timeout_details(
        "llava-phi3",
        size_label="3.8b",
    )

    assert timeout == 90.0
    assert "multimodal-model adjustment" in source


def test_estimate_remote_model_timeout_falls_back_to_size_band() -> None:
    timeout, source = ollama_service.estimate_remote_model_timeout_details(
        "llama3.1",
        size_label="8b",
    )

    assert timeout == 80.0
    assert "8B remote size band" in source


def test_resolve_request_timeout_falls_back_to_default() -> None:
    assert ollama_service.resolve_request_timeout({"timeout": None}) == 120.0
    assert ollama_service.resolve_request_timeout({"timeout": 0}) == 120.0
    assert ollama_service.resolve_request_timeout({"timeout": "invalid"}) == 120.0


def test_preferred_start_model_prefers_last_served_model() -> None:
    llm = {
        "last_served_model": "mistral-small:latest",
        "model": "qwen3:latest",
        "url": "http://localhost",
        "port": 11434,
    }

    assert ollama_service.preferred_start_model(llm) == "mistral-small:latest"


def test_preferred_start_model_falls_back_to_configured_model() -> None:
    llm = {
        "last_served_model": "",
        "model": "smollm2",
        "url": "http://localhost",
        "port": 11434,
    }

    assert ollama_service.preferred_start_model(llm) == "smollm2"


def test_save_last_served_model_updates_yaml(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "llm:\n  model: qwen3:latest\n  url: http://localhost\n  port: 11434\n",
        encoding="utf-8",
    )

    ollama_service.save_last_served_model("mistral-small:latest", config_path)

    saved = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    assert saved["llm"]["last_served_model"] == "mistral-small:latest"


def test_build_parser_accepts_warmup_timeout() -> None:
    parser = ollama_service.build_parser()
    args = parser.parse_args(["start", "--warmup-timeout", "45"])

    assert args.action == "start"
    assert args.warmup_timeout == 45.0


def test_cross_platform_launchers_compile() -> None:
    root = ROOT

    for script in (
        root / "run_batllm.py",
        root / "run_game_analyzer.py",
        root / "run_tests.py",
        root / "create_release_bundles.py",
        root / "create_homebrew_formula.py",
    ):
        py_compile.compile(str(script), doraise=True)


def test_root_launchers_bootstrap_src_before_local_imports() -> None:
    for script in (
        ROOT / "run_batllm.py",
        ROOT / "run_game_analyzer.py",
        ROOT / "run_tests.py",
    ):
        text = script.read_text(encoding="utf-8")
        path_insert_index = text.index("sys.path.insert(0, str(SRC))")
        local_import_index = text.index("from util.compat import require_supported_python")

        assert path_insert_index < local_import_index


def test_release_bundle_wrappers_include_game_analyzer_launchers() -> None:
    from create_release_bundles import (
        linux_wrapper_contents,
        macos_wrapper_contents,
        windows_wrapper_contents,
    )

    assert "run-game-analyzer.bat" in windows_wrapper_contents("0.2.3")
    assert "run-game-analyzer.command" in macos_wrapper_contents("0.2.3")
    assert "run-game-analyzer.sh" in linux_wrapper_contents("0.2.3")


def test_app_config_defaults_match_shipped_config_for_fallback_keys() -> None:
    config_path = Path(__file__).resolve().parents[1] / "configs" / "config.yaml"
    shipped = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    for section in ("game", "ui", "llm"):
        values = DEFAULTS[section]
        for key, value in values.items():
            assert shipped[section][key] == value
