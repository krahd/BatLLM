"""Inert command-contract tests; not native trust evidence."""
import importlib.util
import plistlib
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
    (root / "BatLLM-Helper/_internal").mkdir()
    (root / "BatLLM-Helper/_internal/libpython.dylib").write_bytes(bytes.fromhex("cffaedfe"))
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
    assert len(verifies) == 4 and all("--strict" in c for c in verifies)
    assert ["--deep" in c for c in verifies] == [True, True, False, False]
    assert report["helper_native_payload"] == {"_internal/libpython.dylib": {"exit_code": 0}}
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


@pytest.mark.parametrize("magic", sorted(trust.MACHO_MAGIC))
def test_native_inventory_ignores_extension_and_data(candidate, magic):
    helper = candidate / "BatLLM-Helper"
    (helper / "_internal/native-without-extension").write_bytes(magic)
    (helper / "_internal/data.dylib").write_bytes(b"not native")
    assert {p.name for p in trust.helper_native_payload(helper, helper / "BatLLM-Helper")} == {
        "libpython.dylib", "native-without-extension"}


def test_nested_signature_failure_fails_integrity(candidate):
    def run(command, **_):
        code = int(command[1] == "--verify" and command[-1].endswith("libpython.dylib"))
        return subprocess.CompletedProcess(command, code, "", "observed")
    report, intact = trust.observe(candidate, run=run)
    assert not intact
    assert report["helper_native_payload"]["_internal/libpython.dylib"]["exit_code"] == 1
    assert not report["distribution_trust_verified"]


def test_missing_native_payload_fails_closed(candidate):
    (candidate / "BatLLM-Helper/_internal/libpython.dylib").unlink()
    with pytest.raises(ValueError, match="payload is missing"):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_helper_links_are_not_followed(candidate):
    helper = candidate / "BatLLM-Helper"
    alias = helper / "alias"
    try:
        alias.symlink_to(helper / "_internal", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks unavailable")
    assert len(trust.helper_native_payload(helper, helper / "BatLLM-Helper")) == 1
    alias.unlink()
    alias.symlink_to(candidate / "BatLLM.app", target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def framework_binary(candidate, version="3.12", executable="Python", package_type="FMWK"):
    root = candidate / "BatLLM-Helper/_internal/Python.framework"
    binary = root / "Versions" / version / "Python"
    resources = binary.parent / "Resources"
    resources.mkdir(parents=True)
    binary.write_bytes(bytes.fromhex("cffaedfe"))
    (resources / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": executable, "CFBundlePackageType": package_type}))
    return root, binary


@pytest.mark.parametrize("code", [0, 1])
def test_framework_verifies_exact_version_as_bundle(candidate, code):
    root, binary = framework_binary(candidate)
    _, other = framework_binary(candidate, version="3.13")
    commands = []

    def run(command, **_):
        commands.append(command)
        result = code if command[-1] == str(root) else 0
        return subprocess.CompletedProcess(command, result, "", "observed")

    report, intact = trust.observe(candidate, run=run)
    assert intact is (code == 0)
    for version, item in (("3.12", binary), ("3.13", other)):
        assert [trust.CODESIGN, "--verify", "--strict", "--deep",
                f"--bundle-version={version}", str(root)] in commands
        assert not any(c[-1] == str(item) for c in commands)
        record = report["helper_native_payload"][item.relative_to(candidate / "BatLLM-Helper").as_posix()]
        assert record["exit_code"] == code and record["framework_version"] == version
    assert report["helper_native_payload"]["_internal/libpython.dylib"]["exit_code"] == 0
    assert not report["distribution_trust_verified"]


@pytest.mark.parametrize("executable,package_type", [("Decoy", "FMWK"), ("Python", "APPL")])
def test_framework_metadata_mismatch_fails_closed(candidate, executable, package_type):
    framework_binary(candidate, executable=executable, package_type=package_type)
    with pytest.raises(ValueError, match="Framework metadata"):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_framework_missing_metadata_fails_closed(candidate):
    _, binary = framework_binary(candidate)
    (binary.parent / "Resources/Info.plist").unlink()
    with pytest.raises((ValueError, OSError)):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_framework_redirected_metadata_fails_closed(candidate):
    _, binary = framework_binary(candidate)
    info = binary.parent / "Resources/Info.plist"
    decoy = info.with_name("decoy.plist")
    info.rename(decoy)
    try:
        info.symlink_to(decoy)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="framework metadata"):
        trust.observe(candidate, run=lambda *_a, **_kw: pytest.fail("native call"))


def test_other_framework_native_file_still_checked_individually(candidate):
    _, binary = framework_binary(candidate)
    extra = binary.with_name("Other.dylib")
    extra.write_bytes(bytes.fromhex("cffaedfe"))
    command, context = trust.native_verification(extra)
    assert command == [trust.CODESIGN, "--verify", "--strict", str(extra)]
    assert context == {}
