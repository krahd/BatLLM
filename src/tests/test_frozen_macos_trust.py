"""Inert command-contract tests; not native trust evidence."""
import importlib.util
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("frozen_trust", ROOT / "tools/check_frozen_macos_trust.py")
assert SPEC is not None and SPEC.loader is not None
trust = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trust)


@pytest.fixture
def candidate(tmp_path):
    root = tmp_path.resolve() / "extracted with spaces"
    for name in ("BatLLM.app", "BatLLM-Analyzer.app", "BatLLM-Helper"):
        (root / name).mkdir(parents=True)
    (root / "BatLLM-Helper/BatLLM-Helper").write_bytes(b"inert")
    return root


@pytest.mark.parametrize("assessment", [0, 1, 3])
def test_observation_is_not_trust(candidate, assessment):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        assert kwargs["timeout"] == 90 and kwargs["check"] is False
        assert kwargs["stdin"] == subprocess.DEVNULL
        code = assessment if command[0] == trust.SPCTL else 0
        return subprocess.CompletedProcess(command, code, "", "observed")

    report, intact = trust.observe(candidate, run=run)
    assert intact and report["distribution_trust_verified"] is False
    assert report["gatekeeper_policy"]["exit_code"] == assessment
    assert len(report["targets"]) == 3
    assert all(t["gatekeeper_assessment"]["exit_code"] == assessment for t in report["targets"].values())
    assert commands[0] == [trust.SPCTL, "--status"]
    verifies = [c for c in commands if c[:2] == [trust.CODESIGN, "--verify"]]
    assert len(verifies) == 3 and all("--strict" in c for c in verifies)
    assert ["--deep" in c for c in verifies] == [True, True, False]
    assert all(str(candidate) in c[-1] for c in commands[1:])
    assert all(c[1] in ("--status", "--verify", "--display", "--assess") for c in commands)


@pytest.mark.parametrize("action", ["--verify", "--display"])
def test_invalid_integrity_fails_even_when_policy_accepts(candidate, action):
    def run(command, **_):
        code = int(command[1] == action and command[-1].endswith("BatLLM-Analyzer.app"))
        return subprocess.CompletedProcess(command, code, "", "observed")

    report, intact = trust.observe(candidate, run=run)
    assert not intact
    assert not report["distribution_trust_verified"]
    assert len(report["targets"]) == 3


def test_missing_target_fails_before_native_commands(candidate):
    (candidate / "BatLLM-Analyzer.app").rmdir()
    with pytest.raises((ValueError, OSError)):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_redirected_target_fails_before_native_commands(candidate):
    target = candidate / "BatLLM-Analyzer.app"
    target.rmdir()
    try:
        target.symlink_to(candidate / "BatLLM.app", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    with pytest.raises(ValueError):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_timeout_is_not_success(candidate):
    def run(command, **_):
        raise subprocess.TimeoutExpired(command, 90)
    with pytest.raises(subprocess.TimeoutExpired):
        trust.observe(candidate, run=run)
