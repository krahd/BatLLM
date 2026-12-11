"""Frozen binary boot checks have no model/install/GUI side effects."""

from pathlib import Path
import sys
from importlib import resources
import pytest

from util.frozen_selftest import verify_frozen_bundle


def test_frozen_boot_check_is_unavailable_in_source_mode(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert verify_frozen_bundle() == 2


def test_frozen_boot_check_rejects_missing_embedded_files(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert verify_frozen_bundle() == 3


@pytest.fixture
def frozen_resources(monkeypatch, tmp_path):
    from util.frozen_selftest import _REQUIRED_RESOURCES

    for name in _REQUIRED_RESOURCES:
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("test\n", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    provider = tmp_path / "modelito"
    catalogue = provider / "data" / "ollama_remote_timeout_catalog.json"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_text("{}", encoding="utf-8")
    real_files = resources.files
    monkeypatch.setattr(resources, "files", lambda package: provider if package == "modelito" else real_files(package))
    return catalogue


def test_frozen_boot_check_loads_only_local_files_and_package(frozen_resources):
    assert verify_frozen_bundle() == 0


def test_frozen_boot_check_rejects_missing_provider_data(frozen_resources):
    frozen_resources.unlink()
    assert verify_frozen_bundle() == 8


def test_entrypoint_self_tests_are_before_gui_imports():
    root = Path(__file__).resolve().parents[2]
    for path, module in (("run_batllm.py", "main"), ("run_game_analyzer.py", "analyzer_main"), ("run_batllm_helper.py", "llm.service")):
        text = (root / path).read_text(encoding="utf-8")
        assert text.index("--packaging-self-test") < text.index(f"from {module} import main")


def test_game_boot_checks_actual_helper_route_and_requires_parser_output(monkeypatch, frozen_resources):
    import subprocess
    from util import ollama_helper
    observed = []

    def fake_helper(action, *, timeout):
        observed.append((action, timeout))
        return subprocess.CompletedProcess([action], 0, "inspect-installation", "")

    monkeypatch.setattr(ollama_helper, "run_ollama_helper", fake_helper)
    assert verify_frozen_bundle(check_helper=True) == 0
    assert observed == [("--help", 45.0)]
    assert verify_frozen_bundle() == 0
    assert len(observed) == 1
    monkeypatch.setattr(ollama_helper, "run_ollama_helper", lambda *a, **kw:
                        subprocess.CompletedProcess([], 0, "unrelated", ""))
    assert verify_frozen_bundle(check_helper=True) == 7
    monkeypatch.setattr(ollama_helper, "run_ollama_helper", lambda *a, **kw:
                        subprocess.CompletedProcess([], 1, "inspect-installation", ""))
    assert verify_frozen_bundle(check_helper=True) == 7


def test_upgrade_profile_refuses_source_mode_and_missing_explicit_profile(monkeypatch):
    from util.frozen_selftest import verify_frozen_upgrade_profile

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert verify_frozen_upgrade_profile() == 2
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("BATLLM_HOME", raising=False)
    assert verify_frozen_upgrade_profile() == 9


@pytest.mark.parametrize("defect,expected", [(None, 0), ("font", 10), ("session", 11),
                                             ("missing", 9), ("folder", 10)])
def test_frozen_upgrade_profile_reads_existing_v2_without_writes(monkeypatch, tmp_path, defect, expected):
    import shutil
    from util.frozen_selftest import verify_frozen_upgrade_profile

    profile = tmp_path.resolve()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("BATLLM_HOME", str(profile))
    config_path = profile / "config.yaml"
    font = 20 if defect == "font" else 19
    folder = "other" if defect == "folder" else "saved_sessions"
    config_path.write_text(f"ui:\n  font_size: {font}\ndata:\n  saved_sessions_folder: {folder}\n",
                           encoding="utf-8")
    session = profile / "saved_sessions" / "previous-game.json"
    session.parent.mkdir()
    fixture = (Path(__file__).resolve().parents[2] /
               "research/urucon2026/results/poster_capture/synthetic-replay-v2.json")
    if defect == "session":
        session.write_text("{}", encoding="utf-8")
    elif defect != "missing":
        shutil.copyfile(fixture, session)
    before = {p.relative_to(profile): p.read_bytes() for p in profile.rglob("*") if p.is_file()}
    assert verify_frozen_upgrade_profile() == expected
    assert {p.relative_to(profile): p.read_bytes() for p in profile.rglob("*") if p.is_file()} == before
