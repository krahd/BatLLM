"""Packaging smoke-validation helpers for BatLLM release workflows."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PureWindowsPath
from tarfile import TarError, TarFile, open as tar_open
from zipfile import BadZipFile, ZipFile


def read_version(root: Path) -> str:
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def expected_release_artifact_paths(root: Path, version: str) -> dict[str, Path]:
    base = root / "dist" / "releases"
    return {
        "source_zip": base / f"BatLLM-v{version}-source.zip",
        "source_tgz": base / f"BatLLM-v{version}-source.tar.gz",
        "windows_zip": base / f"BatLLM-v{version}-windows.zip",
        "macos_zip": base / f"BatLLM-v{version}-macos.zip",
        "linux_tgz": base / f"BatLLM-v{version}-linux.tar.gz",
    }


def required_members_for_artifact(filename: str) -> tuple[str, ...]:
    if filename.endswith("-source.zip") or filename.endswith("-source.tar.gz"):
        return ("run_batllm.py", "run_game_analyzer.py")
    if filename.endswith("-windows.zip"):
        return ("install-batllm.bat", "run-batllm.bat", "run-game-analyzer.bat",
                "packaging/frozen/requirements-modelito.txt")
    if filename.endswith("-macos.zip"):
        return (
            "install-batllm.command",
            "run-batllm.command",
            "run-game-analyzer.command",
            "packaging/frozen/requirements-modelito.txt",
        )
    if filename.endswith("-linux.tar.gz"):
        return ("install-batllm.sh", "run-batllm.sh", "run-game-analyzer.sh",
                "packaging/frozen/requirements-modelito.txt")
    return ()


def archive_members(artifact_path: Path) -> set[str]:
    name = artifact_path.name
    if name.endswith(".zip"):
        with ZipFile(artifact_path, "r") as archive:
            return set(archive.namelist())

    if name.endswith(".tar.gz"):
        with tar_open(artifact_path, "r:gz") as archive:
            assert isinstance(archive, TarFile)
            return {member.name for member in archive.getmembers()}

    raise ValueError(f"Unsupported archive type: {artifact_path}")


def missing_required_members(artifact_path: Path, required: tuple[str, ...]) -> list[str]:
    members = archive_members(artifact_path)
    missing: list[str] = []
    for member in required:
        found = any(path == member or path.endswith(f"/{member}") for path in members)
        if not found:
            missing.append(member)
    return missing


def run_command(
    command: list[str],
    cwd: Path,
    *,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> tuple[int, str, str]:
    proc = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
        env=env,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def installer_artifact_key_for_current_platform() -> str:
    if sys.platform.startswith("win"):
        return "windows_zip"
    if sys.platform == "darwin":
        return "macos_zip"
    return "linux_tgz"


def installer_script_name_for_artifact(filename: str) -> str:
    if filename.endswith("-windows.zip"):
        return "install-batllm.bat"
    if filename.endswith("-macos.zip"):
        return "install-batllm.command"
    if filename.endswith("-linux.tar.gz"):
        return "install-batllm.sh"
    return ""


def _archive_target(destination: Path, name: str, root_name: str) -> Path:
    """Require a literal member of the expected bundle, not an OS path alias."""
    parts = name.removesuffix("/").split("/")
    if parts[0] != root_name or any(
        not part or part in {".", ".."} or part.endswith((" ", "."))
        or any(char in part for char in '\\:<>\"|?*\x00')
        or PureWindowsPath(part).is_reserved()
        for part in parts
    ):
        raise ValueError(f"unsafe archive member: {name!r}")
    return destination.joinpath(*parts)


def _extract_archive(artifact_path: Path, destination: Path) -> None:
    """Extract only ordinary bundle files into a fresh private staging directory."""
    name = artifact_path.name
    root_name = name.removesuffix(".zip").removesuffix(".tar.gz")
    seen: set[str] = set()

    def target(member_name: str) -> Path:
        path = _archive_target(destination, member_name, root_name)
        key = path.relative_to(destination).as_posix().casefold()
        if key in seen:
            raise ValueError(f"duplicate archive member: {member_name!r}")
        seen.add(key)
        return path

    if name.endswith(".zip"):
        with ZipFile(artifact_path, "r") as archive:
            zip_entries = []
            for member in archive.infolist():
                kind = stat.S_IFMT(member.external_attr >> 16)
                if kind not in (0, stat.S_IFDIR if member.is_dir() else stat.S_IFREG):
                    raise ValueError(f"unsupported archive member: {member.filename!r}")
                zip_entries.append((member, target(member.orig_filename)))
            for zip_member, path in zip_entries:
                if zip_member.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(zip_member) as source, path.open("xb") as output:
                        shutil.copyfileobj(source, output)
        return
    if name.endswith(".tar.gz"):
        with tar_open(artifact_path, "r:gz") as archive:
            assert isinstance(archive, TarFile)
            tar_entries = []
            for tar_member in archive.getmembers():
                if not (tar_member.isdir() or tar_member.isreg()):
                    raise ValueError(f"unsupported archive member: {tar_member.name!r}")
                tar_entries.append((tar_member, target(tar_member.name)))
            for tar_member, path in tar_entries:
                if tar_member.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    source = archive.extractfile(tar_member)
                    if source is None:
                        raise ValueError(f"missing archive member data: {tar_member.name!r}")
                    with source, path.open("xb") as output:
                        shutil.copyfileobj(source, output)
        return
    raise ValueError(f"Unsupported archive type: {artifact_path}")


class InstallerCleanupUnverified(RuntimeError):
    """The installer may still have descendants; staging must be preserved."""


def _require_group_exit(group: int, deadline: float) -> None:
    """Verify absence of the owned POSIX group; uncertainty is not success."""
    while True:
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return
        except OSError as exc:
            raise InstallerCleanupUnverified("cannot inspect installer group") from exc
        if time.monotonic() >= deadline:
            raise InstallerCleanupUnverified("installer process group still present")
        time.sleep(0.05)


def _stop_installer(proc: subprocess.Popen) -> None:
    """Bound timeout cleanup without relying on inherited output-pipe EOF."""
    deadline = time.monotonic() + 3.0
    try:
        if os.name == "nt":
            proc.kill()
        else:
            # Popen.wait timed out without reaping this session leader.
            # Signal only the newly created, test-owned process group.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait(timeout=max(0.0, deadline - time.monotonic()))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallerCleanupUnverified("cannot confirm installer termination") from exc
    if os.name == "nt":
        # Killing cmd.exe is not evidence of descendant termination.
        raise InstallerCleanupUnverified("Windows installer descendant cleanup unverified")
    _require_group_exit(proc.pid, deadline)


def _run_installer_script(stage_root: Path, script_name: str, timeout_seconds: float) -> tuple[int, str, str]:
    command = (
        [sys.executable, "-I", str(Path(__file__).with_name("_windows_installer_job.py")), script_name]
        if os.name == "nt" else ["bash", script_name]
    )
    # File-backed output avoids an unbounded communicate() after a child
    # inherits an output pipe. POSIX bundles run in their own session.
    with tempfile.TemporaryFile(mode="w+t", errors="replace") as stdout, \
            tempfile.TemporaryFile(mode="w+t", errors="replace") as stderr:
        proc = subprocess.Popen(
            command, cwd=stage_root, stdout=stdout, stderr=stderr,
            start_new_session=os.name != "nt",
        )
        try:
            proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            _stop_installer(proc)
            raise
        except BaseException as exc:
            # Interrupted waits may have reaped the leader. Do not signal an
            # ambiguous group identity; preserve staging and report failure.
            raise InstallerCleanupUnverified("installer wait interrupted") from exc
        if os.name == "nt" and proc.returncode in {121, 122, 123, 124, 125}:
            reason = {
                121: "job creation failed",
                122: "job containment configuration failed",
                123: "job assignment failed",
                124: "job descendant cleanup unverified",
                125: "installer child launch failed",
            }[proc.returncode]
            raise InstallerCleanupUnverified(f"Windows installer {reason}")
        if os.name != "nt":
            # Even a successful shell exit is insufficient if descendants
            # remain. Do not signal a group after its leader has been reaped.
            _require_group_exit(proc.pid, time.monotonic() + 3.0)
        stdout.seek(0)
        stderr.seek(0)
        return proc.returncode, stdout.read(), stderr.read()


def run_release_installer_smoke(
    root: Path,
    *,
    timeout_seconds: float,
    artifact_key: str | None = None,
    check_profile: Callable[[Path, Path], None] | None = None,
    historical_baseline: bool = False,
) -> list[str]:
    errors: list[str] = []
    version = read_version(root)
    artifacts = expected_release_artifact_paths(root, version)
    selected_key = artifact_key or installer_artifact_key_for_current_platform()
    artifact_path = artifacts.get(selected_key)
    if artifact_path is None:
        return [f"unsupported installer smoke artifact key: {selected_key}"]
    if not artifact_path.exists():
        return [
            f"installer smoke requires an existing artifact; missing: {artifact_path}",
            "run create_release_bundles.py or validate_packaging_smoke.py without --skip-release-bundles first",
        ]

    script_name = installer_script_name_for_artifact(artifact_path.name)
    if not script_name:
        return [f"no installer script mapping for artifact: {artifact_path.name}"]

    tmp_raw = Path(tempfile.mkdtemp(prefix="batllm-installer-smoke-"))
    retain_stage = False
    try:
        tmp = tmp_raw / "bundle with spaces"
        tmp.mkdir()
        try:
            _extract_archive(artifact_path, tmp)
        except (OSError, ValueError, TarError, BadZipFile) as exc:
            return [f"installer smoke failed: invalid release archive: {exc}"]
        stage_root = tmp / artifact_path.name.removesuffix(".zip").removesuffix(".tar.gz")
        if not stage_root.exists():
            return [f"installer smoke failed: extracted stage not found: {stage_root}"]

        script_path = stage_root / script_name
        if not script_path.exists():
            return [f"installer smoke failed: missing installer script: {script_path}"]

        if os.name != "nt":
            script_path.chmod(script_path.stat().st_mode | 0o111)

        try:
            code, out, err = _run_installer_script(stage_root, script_name, timeout_seconds)
        except InstallerCleanupUnverified as exc:
            retain_stage = True
            return [f"installer smoke failed: {exc}; retained staging: {tmp_raw}"]
        except subprocess.TimeoutExpired:
            return [
                f"installer smoke failed: installer timed out after {timeout_seconds:.0f}s",
            ]

        if code != 0:
            errors.append(f"installer smoke failed: {script_name} exited with {code}")
            if out.strip():
                errors.append(out.strip())
            if err.strip():
                errors.append(err.strip())
            return errors

        if os.name == "nt":
            expected_python = stage_root / ".venv_BatLLM" / "Scripts" / "python.exe"
        else:
            expected_python = stage_root / ".venv_BatLLM" / "bin" / "python"
        if not expected_python.exists():
            errors.append(
                f"installer smoke failed: expected virtualenv python not found: {expected_python}"
            )
        else:
            try:
                code, out, err = run_command(
                    [str(expected_python), "-I", "src/util/compat.py"],
                    cwd=stage_root,
                    timeout=timeout_seconds,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"installer smoke failed: cannot validate virtualenv Python: {exc}")
            else:
                if code != 0:
                    errors.append("installer smoke failed: virtualenv Python compatibility check failed")
                    errors.extend(value.strip() for value in (out, err) if value.strip())
            if not errors:
                if historical_baseline:
                    errors.extend(_verify_installed_dependencies(
                        stage_root, expected_python, timeout_seconds, historical_baseline=True))
                else:
                    errors.extend(_verify_installed_dependencies(stage_root, expected_python, timeout_seconds))
            if not errors and check_profile is not None:
                check_profile(stage_root, expected_python)

    finally:
        if not retain_stage:
            shutil.rmtree(tmp_raw)

    return errors


# Run in the installed interpreter, not the checkout or the CI interpreter.
# Check the public exact pin from the bundle rather than duplicating a version.
_INSTALL_DEPENDENCY_PROBE = """
import importlib.metadata as metadata
import importlib.util
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
expected_prefix = Path(sys.argv[2]).resolve()
if Path(sys.prefix).resolve() != expected_prefix.resolve() or sys.prefix == sys.base_prefix:
    raise SystemExit("installer did not create an isolated virtual environment")
config = (expected_prefix / "pyvenv.cfg").read_text(encoding="utf-8")
settings = dict(line.strip().lower().split("=", 1) for line in config.splitlines() if "=" in line)
system_sites = next((value.strip() for key, value in settings.items()
                     if key.strip() == "include-system-site-packages"), None)
# Homebrew intentionally creates venvs with brewed Python site packages enabled.
# This exception never permits Modelito itself to resolve outside the expected prefix.
if system_sites != "false" and not (system_sites == "true" and sys.argv[3] == "homebrew"):
    raise SystemExit("installer environment permits system packages or has unknown isolation")
pins = [line.partition("==")[2].strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip().lower().startswith("modelito==")]
if len(pins) != 1 or not pins[0]:
    raise SystemExit("bundle does not contain exactly one explicit Modelito pin")
historical = sys.argv[3] == "historical-bundle-1.4.9"
if historical and pins != ["1.4.9"]:
    raise SystemExit("historical catalogue exception requires the exact Modelito 1.4.9 pin")
distribution = metadata.distribution("modelito")
if not Path(distribution.locate_file("")).resolve().is_relative_to(expected_prefix.resolve()):
    raise SystemExit("Modelito distribution is not installed in the bundle environment")
if distribution.version != pins[0]:
    raise SystemExit(f"installed Modelito {distribution.version} does not match {pins[0]}")
expected_module = Path(distribution.locate_file("modelito/__init__.py")).resolve()
if not expected_module.is_relative_to(expected_prefix.resolve()) or not expected_module.is_file():
    raise SystemExit("installed Modelito package source is missing or outside the environment")
spec = importlib.util.find_spec("modelito")
if spec is None or spec.origin is None or Path(spec.origin).resolve() != expected_module:
    raise SystemExit("Modelito import would not resolve to the installed package")
import modelito
if Path(modelito.__file__).resolve() != expected_module or not callable(getattr(modelito, "Client", None)):
    raise SystemExit("installed Modelito import or Client API is invalid")
# The 1.5.0 wheel silently fell back to defaults when this resource was missing.
import json
catalogue = expected_module.parent / "data" / "ollama_remote_timeout_catalog.json"
if not catalogue.resolve().is_relative_to(expected_prefix):
    raise SystemExit("installed Modelito timeout catalogue is outside the environment")
# The pinned historical 1.4.9 wheel also omitted this resource. An upgrade
# must start from that real published baseline, not a repaired old package.
# Only absence is permitted, and never for the candidate or Homebrew.
if historical and not catalogue.exists() and not catalogue.is_symlink():
    print("Historical Modelito 1.4.9 baseline: timeout catalogue absent")
else:
    if not catalogue.is_file():
        raise SystemExit("installed Modelito timeout catalogue is missing or outside the environment")
    try:
        data = json.loads(catalogue.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("installed Modelito timeout catalogue is unreadable") from exc
    if not isinstance(data, dict) or not isinstance(data.get("size_bands"), list) or not data["size_bands"]:
        raise SystemExit("installed Modelito timeout catalogue has no size bands")
"""


def _verify_installed_dependencies(
    stage_root: Path, python: Path, timeout_seconds: float, *,
    expected_prefix: Path | None = None, homebrew: bool = False,
    historical_baseline: bool = False,
) -> list[str]:
    """Check installed dependency metadata, import and resources without launching a GUI."""
    if historical_baseline and homebrew:
        return ["historical Modelito catalogue exception is not available for Homebrew"]
    prefix = expected_prefix if expected_prefix is not None else stage_root / ".venv_BatLLM"
    layout = ("historical-bundle-1.4.9" if historical_baseline else
              "homebrew" if homebrew else "bundle")
    for args, description in (
        (["-I", "-c", _INSTALL_DEPENDENCY_PROBE, str(stage_root), str(prefix), layout],
         "Modelito pin and resources in the expected environment"),
        (["-I", "-m", "pip", "check"], "installed dependency consistency"),
    ):
        try:
            code, out, err = run_command(
                [str(python), *args], cwd=stage_root, timeout=timeout_seconds
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [f"installer smoke failed: cannot verify {description}: {exc}"]
        if code != 0:
            return [f"installer smoke failed: {description}", *(
                value.strip() for value in (out, err) if value.strip()
            )]
    return []


def run_homebrew_install_smoke(
    root: Path,
    *,
    formula_path: Path,
    install_timeout_seconds: float,
) -> list[str]:
    errors: list[str] = []
    brew_env = {
        **os.environ,
        "HOMEBREW_NO_AUTO_UPDATE": "1",
        "HOMEBREW_NO_INSTALL_CLEANUP": "1",
        "HOMEBREW_NO_ENV_HINTS": "1",
    }

    def _brew_command(args: list[str], *, timeout: float | None = None) -> tuple[int, str, str]:
        return run_command(["brew", *args], cwd=root, env=brew_env, timeout=timeout)

    try:
        code, out, err = _brew_command(["--repository"])
    except FileNotFoundError:
        return ["homebrew install smoke failed: brew command not found on PATH"]
    if code != 0:
        errors.append("homebrew install smoke failed: unable to resolve Homebrew repository")
        if out.strip():
            errors.append(out.strip())
        if err.strip():
            errors.append(err.strip())
        return errors

    tap_name = f"local/batllm-smoke-{os.getpid()}"
    tap_repo = Path(out.strip()) / "Library" / "Taps" / "local" / \
        f"homebrew-batllm-smoke-{os.getpid()}"
    tap_formula_dir = tap_repo / "Formula"
    tap_formula_path = tap_formula_dir / "batllm.rb"

    # Never remove an existing installation or tap to manufacture a clean test.
    for args, description in (
        (["list", "--formula", "--full-name"], "installed formulae"),
        (["tap"], "existing taps"),
    ):
        try:
            code, out, err = _brew_command(args)
        except OSError as exc:
            return [f"homebrew install smoke failed: cannot inspect {description}: {exc}"]
        if code != 0:
            return [f"homebrew install smoke failed: cannot inspect {description}: {err.strip()}"]
        names = out.splitlines()
        if args[0] == "list" and any(
            name.strip().rsplit("/", 1)[-1] == "batllm" for name in names
        ):
            return ["homebrew install smoke requires a clean host: BatLLM is already installed"]
        if args[0] == "tap" and tap_name in (name.strip() for name in names):
            return ["homebrew install smoke requires an unused temporary tap"]
    if tap_repo.exists() or tap_repo.is_symlink():
        return ["homebrew install smoke requires an unused temporary tap directory"]

    created_tap = False
    installed = False
    install_attempted = False
    formula = f"{tap_name}/batllm"
    try:
        code, out, err = _brew_command(["tap-new", "--no-git", tap_name])
        if code != 0:
            errors.append(f"homebrew install smoke failed: brew tap-new failed for {tap_name}")
            if out.strip():
                errors.append(out.strip())
            if err.strip():
                errors.append(err.strip())
            return errors

        created_tap = True
        tap_formula_dir.mkdir(parents=True, exist_ok=True)
        tap_formula_path.write_text(formula_path.read_text(encoding="utf-8"), encoding="utf-8")

        install_attempted = True
        try:
            code, out, err = _brew_command(
                ["install", formula],
                timeout=install_timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            errors.append(
                f"homebrew install smoke failed: brew install timed out after {install_timeout_seconds:.0f}s"
            )
            return errors
        if code != 0:
            errors.append("homebrew install smoke failed: brew install returned non-zero")
            if out.strip():
                errors.append(out.strip())
            if err.strip():
                errors.append(err.strip())
            return errors

        installed = True
        code, out, err = _brew_command(["test", formula])
        if code != 0:
            errors.append("homebrew install smoke failed: brew test batllm returned non-zero")
            if out.strip():
                errors.append(out.strip())
            if err.strip():
                errors.append(err.strip())
            return errors
    except OSError as exc:
        errors.append(f"homebrew install smoke failed: {exc}")
    finally:
        if created_tap:
            try:
                if installed:
                    code, _, err = _brew_command(["uninstall", formula])
                    if code != 0:
                        errors.append(f"homebrew smoke cleanup failed: {err.strip()}")
                    else:
                        installed = False
                        install_attempted = False
                if not install_attempted:
                    code, _, err = _brew_command(["untap", tap_name])
                    if code != 0:
                        errors.append(f"homebrew smoke tap cleanup failed: {err.strip()}")
                else:
                    errors.append(f"homebrew smoke: inspect temporary tap {tap_name} before cleanup")
            except OSError as exc:
                errors.append(f"homebrew smoke cleanup failed: {exc}")

    return errors


def run_packaging_smoke(
    root: Path,
    *,
    python_executable: str,
    run_release: bool,
    run_homebrew: bool,
    run_homebrew_install_check: bool,
    run_installer_smoke: bool,
    installer_timeout_seconds: float,
    homebrew_install_timeout_seconds: float,
) -> list[str]:
    errors: list[str] = []

    if run_release:
        code, out, err = run_command([python_executable, "create_release_bundles.py"], cwd=root)
        if code != 0:
            errors.append("create_release_bundles.py failed")
            if out.strip():
                errors.append(out.strip())
            if err.strip():
                errors.append(err.strip())
        else:
            version = read_version(root)
            for artifact in expected_release_artifact_paths(root, version).values():
                if not artifact.exists():
                    errors.append(f"missing release artifact: {artifact}")
                    continue
                required = required_members_for_artifact(artifact.name)
                missing = missing_required_members(artifact, required)
                if missing:
                    errors.append(
                        f"{artifact.name} is missing expected members: {', '.join(missing)}"
                    )

    if run_homebrew or run_homebrew_install_check:
        with tempfile.TemporaryDirectory(prefix="batllm-packaging-smoke-") as tmp_raw:
            tmp = Path(tmp_raw)
            archive_path = tmp / "BatLLM-homebrew-source.tar.gz"
            formula_path = tmp / "batllm.rb"
            code, out, err = run_command(
                [
                    python_executable,
                    "create_homebrew_formula.py",
                    "--create-worktree-archive",
                    str(archive_path),
                    "--formula-out",
                    str(formula_path),
                ],
                cwd=root,
            )
            if code != 0:
                errors.append("create_homebrew_formula.py dry-run failed")
                if out.strip():
                    errors.append(out.strip())
                if err.strip():
                    errors.append(err.strip())
            else:
                if not formula_path.exists():
                    errors.append(f"missing generated Homebrew formula: {formula_path}")
                else:
                    if run_homebrew:
                        text = formula_path.read_text(encoding="utf-8")
                        for needle in ('bin/"batllm"', 'bin/"batllm-analyzer"', 'depends_on "ollama"'):
                            if needle not in text:
                                errors.append(
                                    f"generated formula missing expected content: {needle}")
                    if run_homebrew_install_check:
                        errors.extend(
                            run_homebrew_install_smoke(
                                root,
                                formula_path=formula_path,
                                install_timeout_seconds=homebrew_install_timeout_seconds,
                            )
                        )

    if run_installer_smoke:
        errors.extend(
            run_release_installer_smoke(
                root,
                timeout_seconds=installer_timeout_seconds,
            )
        )

    return errors


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run BatLLM packaging smoke validation")
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable used to run packaging scripts.",
    )
    parser.add_argument(
        "--skip-release-bundles",
        action="store_true",
        help="Skip create_release_bundles.py smoke validation.",
    )
    parser.add_argument(
        "--skip-homebrew",
        action="store_true",
        help="Skip create_homebrew_formula.py dry-run smoke validation.",
    )
    parser.add_argument(
        "--run-homebrew-install-smoke",
        action="store_true",
        help=(
            "Run Homebrew install/test/uninstall smoke using a temporary local tap and the generated formula. "
            "This is slower than dry-run validation."
        ),
    )
    parser.add_argument(
        "--homebrew-install-timeout",
        type=float,
        default=1800.0,
        help="Timeout in seconds for Homebrew install during install-level smoke.",
    )
    parser.add_argument(
        "--run-installer-smoke",
        action="store_true",
        help=(
            "Run an install-script smoke test using the current platform release bundle in a temp directory. "
            "This executes the packaged install wrapper and verifies the created virtualenv."
        ),
    )
    parser.add_argument(
        "--installer-timeout",
        type=float,
        default=900.0,
        help="Timeout in seconds for the installer smoke script execution.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    errors = run_packaging_smoke(
        root,
        python_executable=args.python,
        run_release=not args.skip_release_bundles,
        run_homebrew=not args.skip_homebrew,
        run_homebrew_install_check=args.run_homebrew_install_smoke,
        run_installer_smoke=args.run_installer_smoke,
        installer_timeout_seconds=float(args.installer_timeout),
        homebrew_install_timeout_seconds=float(args.homebrew_install_timeout),
    )
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    print("Packaging smoke validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
