"""Inert build-time framework sealing contracts; no native signing is run."""
import importlib.util
from pathlib import Path
import plistlib
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("frozen_builder", ROOT / "tools/build_frozen_candidate.py")
assert SPEC is not None and SPEC.loader is not None
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)

MISSING = "code has no resources but signature indicates they must be present"


@pytest.fixture
def framework(tmp_path):
    root = tmp_path.resolve() / "candidate"
    bundle = root / "apps/BatLLM-Helper/_internal/Python.framework"
    version = bundle / "Versions" / f"{sys.version_info.major}.{sys.version_info.minor}"
    (version / "Resources").mkdir(parents=True)
    (version / "Python").write_bytes(b"inert")
    (version / "Resources/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": "Python", "CFBundlePackageType": "FMWK"}))
    try:
        (bundle / "Versions/Current").symlink_to(version.name, target_is_directory=True)
        (bundle / "Python").symlink_to(Path("Versions") / "Current" / "Python")
    except OSError:
        pytest.skip("framework symlinks unavailable")
    return root, bundle, version


def runner(responses, commands):
    def run(command, **kwargs):
        commands.append(command)
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["timeout"] == 90
        assert kwargs["env"] == {"LC_ALL": "C", "PATH": "/usr/bin:/bin"}
        code, stderr = responses.pop(0)
        return subprocess.CompletedProcess(command, code, "", stderr)
    return run


def test_only_missing_adhoc_seal_is_repaired(framework):
    root, bundle, version = framework
    commands = []
    responses = [(1, MISSING), (0, "Signature=adhoc\n"), (0, ""), (0, "")]
    builder.seal_macos_helper_framework(root, platform="darwin", run=runner(responses, commands))
    selector = [f"--bundle-version={version.name}", str(bundle)]
    verify = ["/usr/bin/codesign", "--verify", "--strict", "--deep", *selector]
    assert commands == [verify, ["/usr/bin/codesign", "--display", "--verbose=4", *selector],
                        ["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", *selector], verify]
    assert not responses


def test_valid_framework_is_not_resigned(framework):
    root, _, _ = framework
    commands = []
    builder.seal_macos_helper_framework(root, platform="darwin", run=runner([(0, "")], commands))
    assert len(commands) == 1 and "--verify" in commands[0]


@pytest.mark.parametrize("responses,match", [
    ([(1, "invalid signature")], "failed integrity"),
    ([(1, MISSING), (0, "Authority=Developer ID Application\n")], "non-ad-hoc"),
    ([(1, MISSING), (1, "Signature=adhoc\n")], "non-ad-hoc"),
    ([(1, MISSING), (0, "Signature=adhoc\n"), (1, "sign failed")], "sealing failed"),
    ([(1, MISSING), (0, "Signature=adhoc\n"), (0, ""), (1, "bad seal")], "remains invalid"),
])
def test_unexpected_failure_never_becomes_success(framework, responses, match):
    root, _, _ = framework
    commands = []
    with pytest.raises(RuntimeError, match=match):
        builder.seal_macos_helper_framework(root, platform="darwin", run=runner(list(responses), commands))
    assert len(commands) == len(responses)


def test_existing_resource_seal_not_replaced(framework):
    root, _, version = framework
    seal = version / "_CodeSignature/CodeResources"
    seal.parent.mkdir()
    seal.write_bytes(b"inert")
    commands = []
    with pytest.raises(RuntimeError, match="failed integrity"):
        builder.seal_macos_helper_framework(root, platform="darwin", run=runner([(1, MISSING)], commands))
    assert len(commands) == 1


def test_escaping_link_rejected_before_native_call(framework):
    root, bundle, _ = framework
    (bundle / "escape").symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        builder.seal_macos_helper_framework(root, platform="darwin", run=lambda *a, **k: pytest.fail("native call"))


def test_hardlinked_framework_executable_rejected(framework):
    root, _, version = framework
    (root / "alias").hardlink_to(version / "Python")
    with pytest.raises(ValueError, match="layout"):
        builder.seal_macos_helper_framework(root, platform="darwin", run=lambda *a, **k: pytest.fail("native call"))


@pytest.mark.parametrize("platform", ["linux", "win32", "darwin"])
def test_nonframework_build_never_signs(tmp_path, platform):
    builder.seal_macos_helper_framework(tmp_path, platform=platform, run=lambda *a, **k: pytest.fail("native call"))
