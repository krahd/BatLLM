"""Offline fixture exchange contracts; real frozen replay is a separate gate."""
import importlib.util
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    spec = importlib.util.spec_from_file_location("frozen_windows", ROOT / "tools/check_frozen_windows.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_export_exact_bytes_and_no_overwrite(driver, tmp_path):
    source, destination = tmp_path / "source.json", tmp_path / "output.json"
    data = b'{"synthetic": true}\n'
    source.write_bytes(data)
    driver.export_fixture_session(source, destination)
    assert destination.read_bytes() == data
    source.write_bytes(b"changed")
    with pytest.raises(FileExistsError):
        driver.export_fixture_session(source, destination)
    assert destination.read_bytes() == data


@pytest.mark.parametrize("kind", ["missing", "empty", "directory", "symlink"])
def test_invalid_source(driver, tmp_path, kind):
    source, destination = tmp_path / "source.json", tmp_path / "output.json"
    if kind == "empty":
        source.touch()
    elif kind == "directory":
        source.mkdir()
    elif kind == "symlink":
        target = tmp_path / "target.json"
        target.write_bytes(b"unrelated")
        try:
            source.symlink_to(target)
        except OSError:
            pytest.skip("symlink unavailable")
    with pytest.raises(RuntimeError):
        driver.export_fixture_session(source, destination)
    assert not destination.exists()


def test_export_after_both_windows_and_helper(driver, monkeypatch, tmp_path):
    destination = tmp_path / "output.json"
    calls = []

    def run(command, **kwargs):
        calls.append(command[1])
        assert not destination.exists()
        if len(calls) == 1:
            Path(kwargs["env"]["BATLLM_WINDOW_TEST_SESSION"]).write_bytes(b"synthetic")
        return subprocess.CompletedProcess(command, 0, stdout="inspect-installation")

    monkeypatch.setattr(driver.subprocess, "run", run)
    driver.main(tmp_path, fixture_session=destination)
    assert calls == ["--packaging-window-test", "--packaging-window-test", "--help"]
    assert destination.read_bytes() == b"synthetic"


@pytest.mark.parametrize("failure", ["game", "analyser", "diagnostic", "helper"])
def test_no_export_after_failed_acceptance(driver, monkeypatch, tmp_path, failure):
    destination = tmp_path / "output.json"
    calls = []

    def run(command, **kwargs):
        calls.append(command[1])
        if len(calls) == 1:
            Path(kwargs["env"]["BATLLM_WINDOW_TEST_SESSION"]).write_bytes(b"synthetic")
        if len(calls) == 2 and failure == "diagnostic":
            Path(kwargs["env"]["BATLLM_WINDOW_TEST_DIAGNOSTIC"]).write_text("failure")
        code = int((failure == "game" and len(calls) == 1)
                   or (failure == "analyser" and len(calls) == 2))
        return subprocess.CompletedProcess(command, code, stdout="" if failure == "helper" else "inspect-installation")

    monkeypatch.setattr(driver.subprocess, "run", run)
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        driver.main(tmp_path, fixture_session=destination)
    assert not destination.exists()
