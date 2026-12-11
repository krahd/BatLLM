"""Assemble a local, unreleased archive from the target-native frozen build."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("BatLLM", "BatLLM-Analyzer", "BatLLM-Helper")
PACKAGE = "BatLLM-frozen-candidate"


def start_here(platform: str) -> bytes:
    if platform == "darwin":
        game, analyser = "BatLLM.app", "BatLLM-Analyzer.app"
    elif platform == "win32":
        game, analyser = "BatLLM/BatLLM.exe", "BatLLM-Analyzer/BatLLM-Analyzer.exe"
    else:
        game, analyser = "BatLLM/BatLLM", "BatLLM-Analyzer/BatLLM-Analyzer"
    return ("BatLLM — unreleased desktop candidate\n\n"
            f"Extract the whole archive to a writable folder. Open {game} to play,\n"
            f"or {analyser} to analyse saved games. Keep all three application\n"
            "directories together; the game uses the bundled helper. Do not run\n"
            "directly from the archive. No separate Python installation is needed.\n\n"
            "Ollama is not included. Follow the application's guided setup and\n"
            "model-selection steps. Installation and downloads require consent.\n"
            "Preferences and sessions remain in the normal BatLLM user directory.\n"
            "This is not a signed or approved public release. Do not bypass OS\n"
            "security warnings. Native first-run acceptance is still required.\n"
            "User guide: https://github.com/krahd/BatLLM/blob/main/docs/USER_GUIDE.md\n"
            ).encode("utf-8")


def collect(path: Path, name: str, boundary: Path, *, links: bool):
    """Enumerate actual entries without following directory links."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(path)
        if (not links or os.path.isabs(target)
                or not path.resolve(strict=True).is_relative_to(boundary)):
            raise ValueError("Unsafe frozen application link")
        yield path, name
        return
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Redirected frozen application path")
    if stat.S_ISDIR(info.st_mode):
        yield path, name
        for child in sorted(path.iterdir()):
            yield from collect(child, f"{name}/{child.name}" if name else child.name,
                               boundary, links=links)
    elif stat.S_ISREG(info.st_mode):
        yield path, name
    else:
        raise ValueError("Non-ordinary frozen application entry")


def verify_embedded_lock(app: Path, expected: bytes) -> None:
    """Compare the actual PyInstaller data root with the independently read build lock."""
    # PyInstaller 6 onedir uses _internal; macOS windowed apps use Frameworks
    # with relative links to Resources. The target must remain inside this app.
    data_root = app / "Contents/Frameworks" if app.suffix == ".app" else app / "_internal"
    lock = data_root / "packaging/frozen/requirements-modelito.txt"
    try:
        target = lock.resolve(strict=True)
        if not target.is_relative_to(app) or not target.is_file() or target.read_bytes() != expected:
            raise ValueError("Embedded Modelito wheel lock differs from the current build lock")
    except (OSError, RuntimeError) as exc:
        raise ValueError("Missing or invalid embedded Modelito wheel lock") from exc


def package_entries(candidate: Path, root: Path, platform: str):
    if platform not in ("linux", "darwin", "win32"):
        raise ValueError("Unsupported frozen archive platform")
    apps = candidate / "apps"
    if candidate.resolve(strict=True) != candidate or apps.resolve(strict=True) != apps:
        raise ValueError("Redirected frozen candidate directory")
    manifest = candidate / "candidate.json"
    licence = root / "LICENSE"
    for path in (manifest, licence):
        if not path.is_file() or path.resolve(strict=True) != path:
            raise ValueError("Missing or redirected candidate metadata")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    expected_lock = (root / "packaging/frozen/requirements-modelito.txt").read_bytes()
    lock = [line.strip() for line in expected_lock.decode("utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]
    pin = re.fullmatch(r"modelito==([0-9]+\.[0-9]+\.[0-9]+) --hash=sha256:([0-9a-f]{64})",
                       lock[0]) if len(lock) == 1 else None
    if (pin is None or metadata.get("schema_version") != 1
            or metadata.get("status") != "unverified-candidate"
            or metadata.get("platform") != platform
            or metadata.get("applications") != list(NAMES)
            or metadata.get("batllm_version") != (root / "VERSION").read_text(encoding="utf-8").strip()
            or metadata.get("modelito_version") != pin.group(1)
            or metadata.get("modelito_wheel_sha256") != pin.group(2)):
        raise ValueError("Frozen candidate manifest differs from the current build contract")
    entries = [(manifest, "candidate.json"), (licence, "LICENSE")]
    for name in NAMES:
        app = apps / (f"{name}.app" if platform == "darwin" and name != NAMES[-1] else name)
        executable = (app / "Contents" / "MacOS" / name if app.suffix == ".app"
                      else app / (name + ".exe" if platform == "win32" else name))
        if (not app.is_dir() or app.resolve(strict=True) != app or not executable.is_file()
                or not executable.resolve(strict=True).is_relative_to(app)):
            raise ValueError("Missing or redirected frozen application")
        entries.extend(collect(app, app.name, app, links=platform != "win32"))
        verify_embedded_lock(app, expected_lock)
    return entries


def digest(path: Path) -> bytes:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.digest()


def check_extracted(directory: Path, entries, guide: bytes, *, platform: str) -> None:
    """Check the entire extracted inventory and exact regular-file contents."""
    expected = {name: path for path, name in entries}
    actual = {name: path for path, name in collect(directory, "", directory,
                                                  links=platform != "win32") if name}
    if set(actual) != set(expected) | {"START_HERE.txt"}:
        raise ValueError("Extracted frozen archive inventory differs")
    if actual["START_HERE.txt"].is_symlink() or actual["START_HERE.txt"].read_bytes() != guide:
        raise ValueError("Extracted frozen archive guide differs")
    for name, source in expected.items():
        target = actual[name]
        before, after = source.lstat().st_mode, target.lstat().st_mode
        if stat.S_IFMT(before) != stat.S_IFMT(after):
            raise ValueError("Extracted frozen archive entry type differs")
        if stat.S_ISLNK(before):
            if os.readlink(source) != os.readlink(target):
                raise ValueError("Extracted frozen archive link differs")
        elif stat.S_ISREG(before):
            if (digest(source) != digest(target) or (platform != "win32"
                    and bool(before & stat.S_IXUSR) != bool(after & stat.S_IXUSR))):
                raise ValueError("Extracted frozen archive file differs")


def package_candidate(candidate: Path, *, root: Path = ROOT, platform: str = sys.platform,
                      extract_to: Path | None = None) -> Path:
    candidate = candidate.absolute()
    entries = package_entries(candidate, root.absolute(), platform)
    guide = start_here(platform)
    archive = candidate / (PACKAGE + (".zip" if platform == "win32" else ".tar.gz"))
    if extract_to is not None:
        extract_to = extract_to.absolute()
        if extract_to.exists() or extract_to.is_symlink():
            raise FileExistsError("Extraction directory already exists")
        if extract_to.parent.resolve(strict=True) != extract_to.parent:
            raise ValueError("Redirected extraction parent")
    # Exclusive creation: never replace a previous build's archive, even a symlink.
    with archive.open("xb") as output:
        if platform == "win32":
            with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=3) as bundle:
                for path, name in entries:
                    bundle.write(path, f"{PACKAGE}/{name}")
                bundle.writestr(f"{PACKAGE}/START_HERE.txt", guide)
        else:
            with tarfile.open(fileobj=output, mode="w:gz", compresslevel=3) as bundle:
                for path, name in entries:
                    bundle.add(path, arcname=f"{PACKAGE}/{name}", recursive=False)
                entry = tarfile.TarInfo(f"{PACKAGE}/START_HERE.txt")
                entry.size = len(guide)
                entry.mode = 0o644
                bundle.addfile(entry, io.BytesIO(guide))
    if extract_to is not None:
        # Only unpack the newly generated archive, not a supplied third-party archive.
        extract_to.mkdir(exist_ok=False)
        if platform == "win32":
            with ZipFile(archive) as bundle:
                bundle.extractall(extract_to)
        else:
            with tarfile.open(archive, "r:gz") as bundle:
                bundle.extractall(extract_to, filter="data")
        check_extracted(extract_to / PACKAGE, entries, guide, platform=platform)
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--extract-to", type=Path, help="Fresh directory for a verified round trip (Python 3.12+)")
    args = parser.parse_args()
    print(package_candidate(args.candidate, extract_to=args.extract_to))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
