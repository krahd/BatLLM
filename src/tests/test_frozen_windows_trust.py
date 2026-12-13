"""Inert PE inventory and native command contracts, not Windows trust evidence."""
import base64
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("windows_trust", ROOT / "tools/check_frozen_windows_trust.py")
assert SPEC is not None and SPEC.loader is not None
trust = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trust)


def pe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ" + b"\0" * 58 + (64).to_bytes(4, "little") + b"PE\0\0")


@pytest.fixture
def candidate(tmp_path):
    root = tmp_path.resolve() / "extracted [candidate]"
    for name in trust.archive.NAMES:
        pe(root / name / (name + ".exe"))
        pe(root / name / "_internal" / "module.pyd")
        pe(root / name / "_internal" / "lib-'é'.data")
        (root / name / "_internal" / "ordinary.txt").write_text("not a PE")
    return root


def mock_run(transform=lambda rows: rows, *, exit_code=0, stderr=b""):
    def run(command, **kwargs):
        assert command[1:4] == ["-NoProfile", "-NonInteractive", "-Command"]
        assert command[4] == trust.COMMAND
        assert "-LiteralPath" in command[4] and "ExecutionPolicy" not in command[4]
        assert kwargs["timeout"] == 300 and kwargs["capture_output"] and not kwargs["check"]
        request = json.loads(base64.b64decode(kwargs["input"]))
        assert set(request) == {"paths"}
        paths = request["paths"]
        assert len(paths) == 9 and len(set(paths)) == 9
        assert all(Path(p).is_file() for p in paths)
        rows = [{"index": i, "status": "NotSigned", "signer": False} for i in range(len(paths))]
        rows[0] = {"index": 0, "status": "Valid", "signer": True}
        return subprocess.CompletedProcess(command, exit_code, json.dumps(transform(rows)).encode(), stderr)
    return run


def test_complete_observation(candidate):
    report, acceptable = trust.observe(candidate, powershell=Path("powershell.exe"), run=mock_run())
    assert acceptable and not report["distribution_trust_verified"]
    assert len(report["native_payload"]) == 9
    assert all(f"{name}/{name}.exe" in report["native_payload"] for name in trust.archive.NAMES)
    assert any("lib-'é'.data" in name for name in report["native_payload"])


@pytest.mark.parametrize("status,signer", [("HashMismatch", True), ("NotTrusted", True),
    ("UnknownError", False), ("NotSupportedFileFormat", False), ("Incompatible", True),
    ("Valid", False), ("NotSigned", True)])
def test_unacceptable_status(candidate, status, signer):
    def change(rows):
        rows[-1].update(status=status, signer=signer)
        return rows
    report, acceptable = trust.observe(candidate, powershell=Path("powershell.exe"), run=mock_run(change))
    assert not acceptable and not report["distribution_trust_verified"]


@pytest.mark.parametrize("change", [lambda r: r[:-1], lambda r: r[::-1], lambda r: r + r[:1],
    lambda r: [dict(r[0], index=True)] + r[1:], lambda r: [dict(r[0], signer=1)] + r[1:],
    lambda r: [dict(r[0], status="unknown")] + r[1:], lambda r: {"rows": r}])
def test_malformed_observations(candidate, change):
    with pytest.raises(ValueError):
        trust.observe(candidate, powershell=Path("powershell.exe"), run=mock_run(change))


@pytest.mark.parametrize("kwargs", [{"exit_code": 1}, {"stderr": b"error"}])
def test_native_failure(candidate, kwargs):
    with pytest.raises(ValueError):
        trust.observe(candidate, powershell=Path("powershell.exe"), run=mock_run(**kwargs))


@pytest.mark.parametrize("name,data", [("bad.dll", b"not PE"), ("bad.data", b"MZ"),
    ("bad.data", b"MZ" + b"\0" * 62), ("bad.data", b"MZ" + b"\0" * 58 + (64).to_bytes(4, "little") + b"NOPE")])
def test_bad_payload(candidate, name, data):
    (candidate / "BatLLM" / name).write_bytes(data)
    with pytest.raises(ValueError):
        trust.inventory(candidate)


def test_missing_app(candidate):
    (candidate / "BatLLM/BatLLM.exe").unlink()
    with pytest.raises(ValueError):
        trust.inventory(candidate)


def test_link_refusal(candidate):
    try:
        (candidate / "BatLLM/redirect.dll").symlink_to(candidate / "BatLLM/BatLLM.exe")
    except OSError:
        pytest.skip("symlink unavailable")
    with pytest.raises(ValueError):
        trust.inventory(candidate)
