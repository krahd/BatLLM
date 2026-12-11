"""Archive contract tests using inert files, not PyInstaller or Ollama."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tarfile
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("frozen_archive", ROOT / "tools/package_frozen_candidate.py")
assert SPEC is not None and SPEC.loader is not None
archive = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(archive)


def fixture(tmp_path, platform):
    root = tmp_path.resolve()
    candidate = root / "build"
    (candidate / "apps").mkdir(parents=True)
    (root / "VERSION").write_text("0.3.6\n")
    (root / "LICENSE").write_text("test licence")
    lock = root / "packaging/frozen/requirements-modelito.txt"
    lock.parent.mkdir(parents=True)
    lock.write_text("modelito==1.5.2 --hash=sha256:" + "a" * 64 + "\n")
    (candidate / "candidate.json").write_text(json.dumps({
        "schema_version": 1, "status": "unverified-candidate", "platform": platform,
        "applications": list(archive.NAMES), "batllm_version": "0.3.6",
        "modelito_version": "1.5.2", "modelito_wheel_sha256": "a" * 64,
    }))
    for name in archive.NAMES:
        app = candidate / "apps" / name
        if platform == "darwin" and name != archive.NAMES[-1]:
            app.mkdir()  # PyInstaller also emits a redundant onedir tree.
            (app / "excluded").write_text("not distributed")
            app = app.with_suffix(".app") / "Contents" / "MacOS"
        app.mkdir(parents=True)
        executable = app / (name + ".exe" if platform == "win32" else name)
        executable.write_bytes(b"not a real executable")
        executable.chmod(0o755)
        data_root = app.parent / "Frameworks" if platform == "darwin" and name != archive.NAMES[-1] else app / "_internal"
        embedded = data_root / "packaging/frozen/requirements-modelito.txt"
        embedded.parent.mkdir(parents=True)
        embedded.write_bytes(lock.read_bytes())
    (candidate / "work").mkdir()
    (candidate / "work/secret").write_text("not part of the application")
    return root, candidate


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_archive_layout_and_round_trip(tmp_path, platform):
    root, candidate = fixture(tmp_path, platform)
    extracted = root / "extracted with spaces"
    if platform != "win32" and not hasattr(tarfile, "data_filter"):
        pytest.skip("tar data extraction filter unavailable")
    result = archive.package_candidate(candidate, root=root, platform=platform, extract_to=extracted)
    package = extracted / archive.PACKAGE
    assert (package / "LICENSE").read_text() == "test licence"
    assert "No separate Python installation" in (package / "START_HERE.txt").read_text(encoding="utf-8")
    assert not (package / "work").exists()
    if platform == "darwin":
        assert (package / "BatLLM.app/Contents/MacOS/BatLLM").is_file()
        assert not (package / "BatLLM").exists()
    else:
        assert (package / "BatLLM").is_dir()
    if platform == "win32":
        with ZipFile(result) as bundle:
            assert bundle.testzip() is None
    else:
        with tarfile.open(result) as bundle:
            assert not any("excluded" in name for name in bundle.getnames())
    before = result.read_bytes()
    with pytest.raises(FileExistsError):
        archive.package_candidate(candidate, root=root, platform=platform)
    assert result.read_bytes() == before


@pytest.mark.skipif(os.name == "nt", reason="POSIX frozen links")
def test_tar_preserves_only_internal_relative_links(tmp_path):
    root, candidate = fixture(tmp_path, "darwin")
    executable = candidate / "apps/BatLLM.app/Contents/MacOS/BatLLM"
    link = executable.with_name("alias")
    link.symlink_to(executable.name)
    extracted = root / "native extracted"
    result = archive.package_candidate(candidate, root=root, platform="darwin",
                                       extract_to=extracted if hasattr(tarfile, "data_filter") else None)
    if extracted.exists():
        assert (extracted / archive.PACKAGE / "BatLLM.app/Contents/MacOS/alias").is_symlink()
    with tarfile.open(result) as bundle:
        entry = bundle.getmember(f"{archive.PACKAGE}/BatLLM.app/Contents/MacOS/alias")
        assert entry.issym() and entry.linkname == executable.name
        assert bundle.getmember(f"{archive.PACKAGE}/BatLLM.app/Contents/MacOS/BatLLM").mode & 0o100


@pytest.mark.skipif(os.name == "nt", reason="POSIX frozen links")
@pytest.mark.parametrize("target", ["absolute", "external", "missing"])
def test_archive_refuses_unsafe_links(tmp_path, target):
    root, candidate = fixture(tmp_path, "linux")
    app = candidate / "apps/BatLLM"
    link = app / "alias"
    link.symlink_to({"absolute": app / "BatLLM", "external": "../../../LICENSE", "missing": "absent"}[target])
    with pytest.raises((ValueError, FileNotFoundError)):
        archive.package_candidate(candidate, root=root, platform="linux")
    assert not list(candidate.glob("*.tar.gz"))


def test_manifest_and_missing_application_fail_before_archive(tmp_path):
    root, candidate = fixture(tmp_path, "win32")
    manifest = candidate / "candidate.json"
    old = manifest.read_text()
    manifest.write_text(old.replace("1.5.2", "1.4.9"))
    with pytest.raises(ValueError, match="manifest"):
        archive.package_candidate(candidate, root=root, platform="win32")
    manifest.write_text(old)
    (candidate / "apps/BatLLM/BatLLM.exe").unlink()
    with pytest.raises(ValueError, match="application"):
        archive.package_candidate(candidate, root=root, platform="win32")
    assert not list(candidate.glob("*.zip"))


def test_existing_extraction_directory_is_untouched(tmp_path):
    root, candidate = fixture(tmp_path, "win32")
    extracted = root / "existing"
    extracted.mkdir()
    sentinel = extracted / "sentinel"
    sentinel.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        archive.package_candidate(candidate, root=root, platform="win32", extract_to=extracted)
    assert sentinel.read_bytes() == b"preserve"
    assert not list(candidate.glob("*.zip"))


def test_extracted_comparison_rejects_substituted_bytes(tmp_path):
    root, candidate = fixture(tmp_path, "win32")
    extracted = root / "fresh"
    archive.package_candidate(candidate, root=root, platform="win32", extract_to=extracted)
    package = extracted / archive.PACKAGE
    (package / "BatLLM/BatLLM.exe").write_bytes(b"modified")
    with pytest.raises(ValueError, match="file differs"):
        archive.check_extracted(package, archive.package_entries(candidate, root, "win32"),
                                archive.start_here("win32"), platform="win32")


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
@pytest.mark.parametrize("name", archive.NAMES)
@pytest.mark.parametrize("defect", ["missing", "same_version_wrong_hash"])
def test_archive_refuses_inconsistent_embedded_lock(tmp_path, platform, name, defect):
    root, candidate = fixture(tmp_path, platform)
    app = candidate / "apps" / name
    if platform == "darwin" and name != archive.NAMES[-1]:
        data = app.with_suffix(".app") / "Contents/Frameworks"
    else:
        data = app / "_internal"
    lock = data / "packaging/frozen/requirements-modelito.txt"
    if defect == "missing":
        lock.unlink()
    else:
        lock.write_bytes(lock.read_bytes().replace(b"a" * 64, b"b" * 64))
    with pytest.raises(ValueError, match="embedded Modelito wheel lock|Embedded Modelito wheel lock"):
        archive.package_candidate(candidate, root=root, platform=platform)
    assert not list(candidate.glob("*.zip"))
    assert not list(candidate.glob("*.tar.gz"))


@pytest.mark.skipif(os.name == "nt", reason="POSIX frozen links")
def test_embedded_lock_accepts_app_local_frameworks_resource_link(tmp_path):
    root, candidate = fixture(tmp_path, "darwin")
    app = candidate / "apps/BatLLM.app"
    lock = app / "Contents/Frameworks/packaging/frozen/requirements-modelito.txt"
    resource = app / "Contents/Resources/packaging/frozen/requirements-modelito.txt"
    resource.parent.mkdir(parents=True)
    lock.rename(resource)
    lock.symlink_to(os.path.relpath(resource, lock.parent))
    archive.package_candidate(candidate, root=root, platform="darwin")


@pytest.mark.skipif(os.name == "nt", reason="POSIX frozen links")
def test_embedded_lock_rejects_external_equal_bytes(tmp_path):
    root, candidate = fixture(tmp_path, "linux")
    app = candidate / "apps/BatLLM"
    lock = app / "_internal/packaging/frozen/requirements-modelito.txt"
    lock.unlink()
    lock.symlink_to(root / "packaging/frozen/requirements-modelito.txt")
    with pytest.raises(ValueError, match="Unsafe frozen application link"):
        archive.package_candidate(candidate, root=root, platform="linux")
    assert not list(candidate.glob("*.tar.gz"))
