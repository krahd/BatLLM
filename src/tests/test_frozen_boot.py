"""Frozen binary boot checks have no model/install/GUI side effects."""

from pathlib import Path
import sys

from util.frozen_selftest import verify_frozen_bundle


def test_frozen_boot_check_is_unavailable_in_source_mode(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert verify_frozen_bundle() == 2


def test_frozen_boot_check_rejects_missing_embedded_files(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert verify_frozen_bundle() == 3


def test_frozen_boot_check_loads_only_local_files_and_package(monkeypatch, tmp_path):
    from util.frozen_selftest import _REQUIRED_RESOURCES

    for name in _REQUIRED_RESOURCES:
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("test\n", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert verify_frozen_bundle() == 0


def test_entrypoint_self_tests_are_before_gui_imports():
    root = Path(__file__).resolve().parents[2]
    for path, module in (("run_batllm.py", "main"), ("run_game_analyzer.py", "analyzer_main"), ("run_batllm_helper.py", "llm.service")):
        text = (root / path).read_text(encoding="utf-8")
        assert text.index("--packaging-self-test") < text.index(f"from {module} import main")


def test_game_boot_checks_actual_helper_route_and_requires_parser_output(monkeypatch, tmp_path):
    import subprocess
    from util import ollama_helper
    from util.frozen_selftest import _REQUIRED_RESOURCES

    for name in _REQUIRED_RESOURCES:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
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
