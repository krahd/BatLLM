"""Frozen-packaging candidate invariants; never invoke PyInstaller or Ollama."""

from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import py_compile
import sys
from zipfile import ZipFile

import pytest

from util import paths


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "batllm_frozen_candidate", ROOT / "tools/build_frozen_candidate.py",
)
assert SPEC is not None and SPEC.loader is not None
candidate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(candidate)


def fixture_root(tmp_path: Path) -> Path:
    for directory in candidate.RESOURCE_DIRS:
        (tmp_path / directory).mkdir(parents=True)
    (tmp_path / "VERSION").write_text("0.3.6\n", encoding="utf-8")
    lock = tmp_path / "packaging/frozen/requirements-modelito.txt"
    lock.parent.mkdir(parents=True)
    lock.write_text("modelito==1.5.2 --hash=sha256:" + "a" * 64 + "\n", encoding="utf-8")
    (tmp_path / "run_batllm.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "run_game_analyzer.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "run_batllm_helper.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "src/view/home.kv").write_text("home", encoding="utf-8")
    (tmp_path / "src/game/instructions.txt").write_text("command", encoding="utf-8")
    (tmp_path / "src/configs/config.yaml").write_text("game: {}\n", encoding="utf-8")
    (tmp_path / "src/assets/prompt.txt").write_text("sample", encoding="utf-8")
    (tmp_path / "src/assets/private.py").write_text("pass", encoding="utf-8")
    schema = tmp_path / "research/urucon2026/schema/batllm-session-v3.schema.json"
    schema.parent.mkdir(parents=True)
    schema.write_text('{"type":"object"}', encoding="utf-8")
    return tmp_path


def test_frozen_resources_preserve_relative_asset_paths(tmp_path):
    root = fixture_root(tmp_path)
    files = candidate.bundled_files(root)
    names = {p.relative_to(root).as_posix() for p in files}
    assert names == {
        "VERSION", "src/view/home.kv", "src/game/instructions.txt",
        "src/configs/config.yaml", "src/assets/prompt.txt",
        "packaging/frozen/requirements-modelito.txt",
    }


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_frozen_commands_embed_python_and_all_resources_without_execution(tmp_path, platform):
    root = fixture_root(tmp_path)
    output = tmp_path / "new-candidate"
    libraries = (tmp_path / "libEGL.dll",) if platform == "win32" else ()
    commands = candidate.build_commands(root, output, sys.executable, platform=platform,
                                       graphics_dlls=libraries)
    if libraries:
        assert all(f"{libraries[0]};." in cmd for cmd in commands[:2])
        assert all("win32timezone" in cmd for cmd in commands[:2])
        assert "--add-binary" not in commands[-1]
    assert len(commands) == 3
    assert all(cmd[1:4] == ["-I", "-B", "-m"] for cmd in commands)
    assert all("--onedir" in cmd for cmd in commands)
    assert all("--windowed" in cmd for cmd in commands[:2])
    assert "--console" in commands[2] and "--windowed" not in commands[2]
    assert all("--collect-data" in cmd and "kivymd" in cmd for cmd in commands)
    assert all("--paths" in cmd and str(root / "src") in cmd for cmd in commands)
    delimiter = ";" if platform.startswith("win") else ":"
    for cmd in commands:
        arguments = [cmd[i + 1] for i, value in enumerate(cmd[:-1]) if value == "--add-data"]
        assert len(arguments) == 7
        assert any("requirements-modelito.txt" in value and value.endswith("packaging/frozen") for value in arguments)
        assert all(delimiter in value for value in arguments)
        assert any("batllm-session-v3.schema.json" in value and value.endswith("src/assets") for value in arguments)
        assert not any("private.py" in value for value in arguments)
    assert not output.exists(), "planning must not create or overwrite build state"


def test_frozen_root_uses_bundle_data_and_source_root_without_mutation(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert paths._application_root() == tmp_path.resolve()
    monkeypatch.delattr(paths.sys, "_MEIPASS")
    with pytest.raises(RuntimeError, match="resource root"):
        paths._application_root()
    monkeypatch.setattr(paths.sys, "frozen", False)
    assert paths._application_root() == ROOT


def test_unrecognised_platform_and_missing_data_fail_before_build(tmp_path):
    root = fixture_root(tmp_path)
    with pytest.raises(ValueError, match="unsupported"):
        candidate.build_commands(root, tmp_path / "output", sys.executable, platform="freebsd")
    (root / "VERSION").unlink()
    with pytest.raises(FileNotFoundError, match="VERSION"):
        candidate.build_commands(root, tmp_path / "output", sys.executable, platform="linux")


def test_missing_wheel_lock_refuses_frozen_build(tmp_path):
    root = fixture_root(tmp_path)
    (root / "packaging/frozen/requirements-modelito.txt").unlink()
    with pytest.raises(FileNotFoundError, match="requirements-modelito"):
        candidate.build_commands(root, tmp_path / "output", sys.executable, platform="linux")


def test_dry_run_does_not_mutate_filesystem_or_spawn(monkeypatch, tmp_path, capsys):
    root = fixture_root(tmp_path)
    monkeypatch.setattr(candidate, "ROOT", root)
    monkeypatch.setattr(candidate.subprocess, "run",
                        lambda *_args, **_kwargs: pytest.fail("unexpected build"))
    output = tmp_path / "not-created"
    assert candidate.main(["--output", str(output)]) == 0
    assert "Dry run only" in capsys.readouterr().out
    assert not output.exists()


def test_allow_build_refuses_existing_output_before_spawning(monkeypatch, tmp_path):
    root = fixture_root(tmp_path)
    (root / "src/main.py").write_text("pass", encoding="utf-8")
    monkeypatch.setattr(candidate, "ROOT", root)
    monkeypatch.setattr(candidate, "verify_build_environment", lambda *_args: pytest.fail("unexpected provenance check"))
    monkeypatch.setattr(candidate.subprocess, "run",
                        lambda *_args, **_kwargs: pytest.fail("unexpected build"))
    output = tmp_path / "existing"
    output.mkdir()
    with pytest.raises(SystemExit):
        candidate.main(["--output", str(output), "--allow-build"])



def test_missing_canonical_v3_schema_refuses_frozen_build(tmp_path):
    root = fixture_root(tmp_path)
    (root / "research/urucon2026/schema/batllm-session-v3.schema.json").unlink()
    with pytest.raises(FileNotFoundError, match="research v3 session schema"):
        candidate.build_commands(root, tmp_path / "output", sys.executable, platform="linux")



def test_headless_schema_and_resources_do_not_import_kivy():
    """Schema validation and data paths remain usable by research-only clients."""
    import subprocess

    code = """
import builtins
import sys
sys.path.insert(0, sys.argv[1])
original = builtins.__import__
def refuse_kivy(name, *args, **kwargs):
    if name == "kivy" or name.startswith("kivy."):
        raise AssertionError("headless data paths imported Kivy")
    return original(name, *args, **kwargs)
builtins.__import__ = refuse_kivy
from util.paths import repo_path
from game.session_v3 import _schema_validator
from game.replay_engine import GameplaySettingsSnapshot
from configs.app_config import config
assert GameplaySettingsSnapshot.from_config(config).initial_health > 0
assert repo_path("VERSION").is_file()
assert _schema_validator() is not None
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(ROOT / "src")],
        capture_output=True, text=True, check=False, timeout=10,
    )
    assert result.returncode == 0, result.stderr



def test_frozen_prompt_save_folder_is_user_state_not_shipped_assets(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setenv("BATLLM_HOME", str(tmp_path / "user-state"))
    selected = paths.prompt_save_dir()
    assert selected == tmp_path / "user-state" / "prompts"
    assert selected != paths.prompt_asset_dir()
    assert not selected.exists(), "read-only path calculation must not create state"
    monkeypatch.setattr(paths.sys, "frozen", False)
    assert paths.prompt_save_dir() == paths.prompt_asset_dir()



def test_frozen_prompt_load_prefers_user_saved_files_then_shipped_examples(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setenv("BATLLM_HOME", str(tmp_path / "data"))
    saved = tmp_path / "data" / "prompts"
    assert paths.default_prompt_load_dir() == paths.prompt_asset_dir()
    saved.mkdir(parents=True)
    assert paths.default_prompt_load_dir() == saved
    monkeypatch.setattr(paths.sys, "frozen", False)
    assert paths.default_prompt_load_dir() == paths.prompt_asset_dir()


def test_frozen_build_requires_published_wheel_before_creating_output(monkeypatch, tmp_path):
    root = fixture_root(tmp_path)
    monkeypatch.setattr(candidate, "ROOT", root)
    monkeypatch.setattr(candidate.subprocess, "run",
                        lambda *_args, **_kwargs: pytest.fail("unexpected build"))
    output = tmp_path / "new"
    with pytest.raises(SystemExit):
        candidate.main(["--output", str(output), "--allow-build"])
    assert not output.exists()


def test_exact_wheel_sources_and_data_reject_same_version_substitution(tmp_path):
    root = tmp_path.resolve()
    installed = root / "modelito"
    installed.mkdir()
    wheel = root / "modelito-1.4.9-py3-none-any.whl"
    init = b"class Client: pass\n"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("modelito/__init__.py", init)
        archive.writestr("modelito/data/a.json", b"{}")
    (installed / "__init__.py").write_bytes(init)
    (installed / "data").mkdir()
    (installed / "data/a.json").write_bytes(b"{}")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)
    with pytest.raises(ValueError, match="digest"):
        candidate.verify_wheel_sources(wheel, installed, "1.4.9", "0" * 64)
    (installed / "__init__.py").write_bytes(init + b"# substitute")
    with pytest.raises(ValueError, match="changed=.*__init__"):
        candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)
    (installed / "__init__.py").write_bytes(init)
    (installed / "data/a.json").unlink()
    with pytest.raises(ValueError, match="missing=.*a.json"):
        candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)
    (installed / "data/a.json").write_bytes(b"{}")
    (installed / "extra.py").write_bytes(b"pass")
    with pytest.raises(ValueError, match="extra=.*extra.py"):
        candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)


def test_exact_wheel_rejects_timestamp_valid_unverified_bytecode(tmp_path):
    installed = tmp_path.resolve() / "modelito"
    installed.mkdir()
    source = installed / "__init__.py"
    good = b"Client = lambda: 'genuine'\n"
    bad = b"Client = lambda: 'altered'\n"
    assert len(good) == len(bad)
    source.write_bytes(bad)
    stamp = source.stat()
    cache = Path(py_compile.compile(str(source), doraise=True,
                                     invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP))
    source.write_bytes(good)
    os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    wheel = tmp_path / "modelito-1.4.9-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("modelito/__init__.py", good)
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="extra=.*__pycache__"):
        candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)
    cache.unlink()
    candidate.verify_wheel_sources(wheel, installed, "1.4.9", digest)
