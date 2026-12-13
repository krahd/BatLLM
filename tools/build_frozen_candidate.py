"""Opt-in, unreleased PyInstaller candidate for no-Python BatLLM launches.

Build only on the target OS with the maintained Python/dependency environment.
No installer, model download, release, tag, or upload is performed.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib import metadata, util
import io
import json
import os
import plistlib
import stat
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINTS = (("BatLLM", "run_batllm.py"), ("BatLLM-Analyzer", "run_game_analyzer.py"), ("BatLLM-Helper", "run_batllm_helper.py"))
RESOURCE_DIRS = ("src/assets", "src/view", "src/game", "src/configs")
IGNORED_PARTS = {"__pycache__", ".pytest_cache", "tests"}


def bundled_files(root: Path = ROOT) -> tuple[Path, ...]:
    """Enumerate only shipped non-Python resources; retain relative paths."""
    entries = [root / "VERSION", root / "packaging/frozen/requirements-modelito.txt"]
    for folder in RESOURCE_DIRS:
        source = root / folder
        if not source.is_dir():
            raise FileNotFoundError(f"Missing required frozen resource directory: {folder}")
        for path in source.rglob("*"):
            if path.is_file() and path.suffix not in {".py", ".pyc", ".pyo"} and not (
                IGNORED_PARTS & set(path.relative_to(root).parts)
            ):
                entries.append(path)
    for required in entries[:2]:
        if not required.is_file():
            raise FileNotFoundError(f"Missing {required.relative_to(root)}")
    return tuple(sorted(set(entries)))


def build_commands(root: Path, output: Path, python: str, *, platform: str,
                   graphics_dlls: tuple[Path, ...] = ()) -> tuple[list[str], ...]:
    """Pure command planning; PyInstaller owns binary bundling and OS-specific hooks."""
    if not (platform == "darwin" or platform.startswith(("linux", "win"))):
        raise ValueError("Frozen distribution is unsupported for this platform")
    files = bundled_files(root)
    # Source bundles copy this canonical schema under src/assets for v3 readers.
    schema = root / "research/urucon2026/schema/batllm-session-v3.schema.json"
    if not schema.is_file():
        raise FileNotFoundError("Missing canonical research v3 session schema")
    commands = []
    for name, entry in ENTRYPOINTS:
        if not (root / entry).is_file():
            raise FileNotFoundError(f"Missing application entry point: {entry}")
        cmd = [
            python, "-I", "-B", "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onedir", "--windowed" if name != "BatLLM-Helper" else "--console", "--name", name,
            "--paths", str(root / "src"),
            "--distpath", str(output / "apps"),
            "--workpath", str(output / "work" / name),
            "--specpath", str(output / "spec"),
            "--collect-data", "kivymd",
            # KV directives are evaluated at runtime and invisible to Python import analysis.
            "--hidden-import", "kivymd.icon_definitions",
            "--hidden-import", "view.analyzer_theme",
            "--collect-submodules", "modelito",
            "--collect-data", "modelito",
        ]
        if platform.startswith("win") and name != "BatLLM-Helper":
            # PyWin32 imports this module from native code during file attribute lookup.
            cmd.extend(["--hidden-import", "win32timezone"])
            for library in graphics_dlls:
                cmd.extend(["--add-binary", f"{library};."])
        for file in files:
            relative = file.relative_to(root)
            cmd.extend(["--add-data", f"{file}{';' if platform.startswith('win') else ':'}{relative.parent.as_posix()}"])
        cmd.extend(["--add-data", f"{schema}{';' if platform.startswith('win') else ':'}src/assets"])
        cmd.append(str(root / entry))
        commands.append(cmd)
    return tuple(commands)


def verify_wheel_sources(wheel: Path, installed: Path, version: str, expected_sha256: str) -> None:
    """Compare all installed package files against the independently pinned wheel."""
    if wheel.name != f"modelito-{version}-py3-none-any.whl":
        raise ValueError("Unexpected Modelito wheel filename")
    raw = wheel.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Modelito wheel digest does not match the published pin")
    with ZipFile(io.BytesIO(raw)) as archive:
        names = [item.filename for item in archive.infolist()
                 if item.filename.startswith("modelito/") and not item.is_dir()]
        if not names or len(names) != len(set(names)) or "modelito/__init__.py" not in names:
            raise ValueError("Invalid Modelito wheel package inventory")
        expected = {name.removeprefix("modelito/"): archive.read(name) for name in names}
    actual = {}
    for path in installed.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Redirected installed Modelito package path")
        relative = path.relative_to(installed)
        # Python can execute timestamp-valid cached bytecode instead of the
        # verified source, even with -B. No unverified cache is admissible.
        if path.is_file():
            actual[relative.as_posix()] = path.read_bytes()
        elif not path.is_dir():
            raise ValueError("Non-ordinary installed Modelito package path")
    if expected != actual:
        missing = sorted(expected.keys() - actual.keys())
        extra = sorted(actual.keys() - expected.keys())
        changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
        raise ValueError(f"Installed Modelito differs from published wheel: missing={missing}; extra={extra}; changed={changed}")


def verify_build_environment(root: Path, wheel: Path) -> tuple[str, str]:
    """Require the hash-pinned publication and exact installed package before import."""
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.pycache_prefix is not None:
        raise ValueError("Use python -I -B in a fresh, cache-free build environment")
    if any(name == "modelito" or name.startswith("modelito.") for name in sys.modules):
        raise ValueError("Modelito was imported before provenance verification")
    pins = [
        line.partition("==")[2].strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip().lower().startswith("modelito==")
    ]
    if len(pins) != 1 or not pins[0]:
        raise ValueError("Frozen candidate requires exactly one public Modelito pin")
    version = pins[0]
    lock = [
        line.split() for line in (root / "packaging/frozen/requirements-modelito.txt").read_text(
            encoding="utf-8"
        ).splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(lock) != 1 or len(lock[0]) != 2 or lock[0][0] != f"modelito=={version}":
        raise ValueError("Frozen Modelito wheel hash pin must match the application requirement")
    prefix = "--hash=sha256:"
    expected_sha256 = lock[0][1].removeprefix(prefix)
    if (not lock[0][1].startswith(prefix) or len(expected_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_sha256)):
        raise ValueError("Invalid frozen Modelito SHA-256 pin")
    dist = metadata.distribution("modelito")
    installed = Path(dist.locate_file("modelito")).absolute()
    expected_module = installed / "__init__.py"
    spec = util.find_spec("modelito")
    if (
        dist.version != version or spec is None or not spec.origin
        or installed.resolve() != installed
        or Path(spec.origin).resolve() != expected_module
    ):
        raise ValueError("Imported Modelito does not match the verified public pinned installation")
    verify_wheel_sources(wheel, installed, version, expected_sha256)
    # Import only after the actual files have been checked against the pinned wheel.
    import modelito

    if (Path(modelito.__file__).resolve() != expected_module
            or getattr(modelito, "__version__", None) != version
            or not callable(getattr(modelito, "Client", None))):
        raise ValueError("Imported Modelito does not match the verified public pinned installation")
    if not (root / "src" / "main.py").is_file():
        raise FileNotFoundError("Missing gameplay source")
    return version, expected_sha256


def seal_macos_helper_framework(output: Path, *, platform: str, run=subprocess.run) -> None:
    """Complete PyInstaller's ad hoc framework seal in a fresh build only."""
    if platform != "darwin":
        return
    framework = output / "apps/BatLLM-Helper/_internal/Python.framework"
    if not framework.exists() and not framework.is_symlink():
        return  # Non-framework Python builds require no framework repair.
    version = framework / "Versions" / f"{sys.version_info.major}.{sys.version_info.minor}"
    binary = version / "Python"
    info = version / "Resources/Info.plist"
    if any(path.resolve(strict=True) != path for path in (framework, version, binary, info)):
        raise ValueError("Redirected generated Python framework")
    if (not framework.is_dir() or not version.is_dir() or not binary.is_file()
            or binary.stat().st_nlink != 1 or not info.is_file()
            or (framework / "Versions/Current").resolve(strict=True) != version
            or (framework / "Python").resolve(strict=True) != binary):
        raise ValueError("Unexpected generated Python framework layout")
    with info.open("rb") as handle:
        manifest = plistlib.load(handle)
    if (not isinstance(manifest, dict) or manifest.get("CFBundleExecutable") != "Python"
            or manifest.get("CFBundlePackageType") != "FMWK"):
        raise ValueError("Unexpected generated Python framework metadata")

    def fail(error):
        raise error

    for parent, directories, files in os.walk(framework, followlinks=False, onerror=fail):
        for name in directories + files:
            entry = Path(parent) / name
            mode = entry.lstat().st_mode
            if stat.S_ISLNK(mode):
                if not entry.resolve(strict=True).is_relative_to(framework):
                    raise ValueError("Generated framework link escapes its bundle")
            elif not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("Unsupported generated framework entry")

    selector = [f"--bundle-version={version.name}", str(framework)]
    def invoke(*arguments):
        return run(["/usr/bin/codesign", *arguments, *selector],
                   capture_output=True, text=True, errors="replace", check=False,
                   stdin=subprocess.DEVNULL, timeout=90, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"})

    verify = ("--verify", "--strict", "--deep")
    initial = invoke(*verify)
    if initial.returncode == 0:
        return
    # Do not mask corrupt signatures or replace any established signing
    # identity. Only the observed absent resource seal is eligible here.
    seal = version / "_CodeSignature/CodeResources"
    if (seal.exists() or seal.is_symlink()
            or "code has no resources but signature indicates they must be present" not in initial.stderr):
        raise RuntimeError(f"Generated framework failed integrity: {initial.stderr[-2000:]}")
    details = invoke("--display", "--verbose=4")
    if details.returncode or "Signature=adhoc" not in (details.stdout + details.stderr).splitlines():
        raise RuntimeError("Refusing to replace a non-ad-hoc framework signature")
    signed = invoke("--force", "--sign", "-", "--timestamp=none")
    if signed.returncode:
        raise RuntimeError(f"Generated framework ad hoc sealing failed: {signed.stderr[-2000:]}")
    final = invoke(*verify)
    if final.returncode:
        raise RuntimeError(f"Generated framework remains invalid: {final.stderr[-2000:]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New, unused candidate directory")
    parser.add_argument("--allow-build", action="store_true", help="Explicitly run packaging subprocesses")
    parser.add_argument("--modelito-wheel", type=Path, help="Exact published Modelito wheel used in the build environment")
    args = parser.parse_args(argv)

    output = args.output.expanduser().resolve()
    graphics_dlls = ()
    if sys.platform == "win32":
        # SDL and ANGLE load companion DLLs dynamically. PyInstaller cannot
        # discover all of them from the executable import table.
        from kivy_deps import angle, glew, sdl2
        graphics_dlls = tuple(sorted({dll for folder in (*angle.dep_bins, *glew.dep_bins, *sdl2.dep_bins)
                                     for dll in Path(folder).glob("*.dll")}))
        if not {"libegl.dll", "libglesv2.dll", "sdl2.dll", "glew32.dll"} <= {
                dll.name.lower() for dll in graphics_dlls}:
            parser.error("Kivy Windows graphics dependencies are incomplete")
    commands = build_commands(ROOT, output, sys.executable, platform=sys.platform, graphics_dlls=graphics_dlls)
    if not args.allow_build:
        print("Dry run only. --allow-build is required for PyInstaller execution.")
        print(json.dumps(commands, indent=2))
        return 0
    if output.exists():
        parser.error("Output directory already exists; refusing to replace any prior build")
    if args.modelito_wheel is None:
        parser.error("--allow-build requires --modelito-wheel for provenance verification")
    version, wheel_sha256 = verify_build_environment(ROOT, args.modelito_wheel)
    # A PyInstaller executable is not evidence of native first-run correctness.
    output.mkdir(parents=True, exist_ok=False)
    for command in commands:
        proc = subprocess.run(command, cwd=ROOT, check=False)
        if proc.returncode:
            print(f"Frozen candidate build failed ({proc.returncode}); preserve {output}", file=sys.stderr)
            return 1
    seal_macos_helper_framework(output, platform=sys.platform)
    (output / "candidate.json").write_text(json.dumps({
        "schema_version": 1, "status": "unverified-candidate",
        "batllm_version": (ROOT / "VERSION").read_text(encoding="utf-8").strip(),
        "modelito_version": version, "modelito_wheel_sha256": wheel_sha256,
        "platform": sys.platform,
        "applications": [name for name, _ in ENTRYPOINTS],
        "not_verified": [
            "native_GUI", "model_inference", "downloads", "installation",
            "upgrades", "signing_or_notarisation", "release",
        ],
    }, indent=2) + "\n", encoding="utf-8")
    print(f"Unverified frozen application candidates: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
