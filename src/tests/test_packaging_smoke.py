from __future__ import annotations

import io
import stat
import tarfile
import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from util import packaging_smoke


def test_required_members_for_platform_bundles_include_analyzer_launchers() -> None:
    assert "run-game-analyzer.bat" in packaging_smoke.required_members_for_artifact(
        "BatLLM-v0.3.4-windows.zip"
    )
    assert "run-game-analyzer.command" in packaging_smoke.required_members_for_artifact(
        "BatLLM-v0.3.4-macos.zip"
    )
    assert "run-game-analyzer.sh" in packaging_smoke.required_members_for_artifact(
        "BatLLM-v0.3.4-linux.tar.gz"
    )


def test_missing_required_members_detects_missing_files_in_zip(tmp_path: Path) -> None:
    archive_path = tmp_path / "bundle.zip"
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("BatLLM-v0.3.4-windows/run-batllm.bat", "echo ok")

    missing = packaging_smoke.missing_required_members(
        archive_path,
        ("run-batllm.bat", "run-game-analyzer.bat"),
    )

    assert missing == ["run-game-analyzer.bat"]


def test_missing_required_members_detects_missing_files_in_tar(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "run-batllm.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    archive_path = tmp_path / "bundle.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(stage / "run-batllm.sh", arcname="BatLLM-v0.3.4-linux/run-batllm.sh")

    missing = packaging_smoke.missing_required_members(
        archive_path,
        ("run-batllm.sh", "run-game-analyzer.sh"),
    )

    assert missing == ["run-game-analyzer.sh"]


def test_expected_release_artifact_paths_uses_versioned_dist_layout(tmp_path: Path) -> None:
    paths = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.4")

    assert paths["source_zip"] == tmp_path / "dist" / "releases" / "BatLLM-v0.3.4-source.zip"
    assert paths["linux_tgz"] == tmp_path / "dist" / "releases" / "BatLLM-v0.3.4-linux.tar.gz"


def test_installer_artifact_key_for_platform_maps_expected(monkeypatch) -> None:
    monkeypatch.setattr(packaging_smoke.sys, "platform", "darwin")
    assert packaging_smoke.installer_artifact_key_for_current_platform() == "macos_zip"

    monkeypatch.setattr(packaging_smoke.sys, "platform", "win32")
    assert packaging_smoke.installer_artifact_key_for_current_platform() == "windows_zip"

    monkeypatch.setattr(packaging_smoke.sys, "platform", "linux")
    assert packaging_smoke.installer_artifact_key_for_current_platform() == "linux_tgz"


def test_installer_script_name_for_artifact_maps_expected() -> None:
    assert packaging_smoke.installer_script_name_for_artifact(
        "BatLLM-v0.3.4-windows.zip") == "install-batllm.bat"
    assert packaging_smoke.installer_script_name_for_artifact(
        "BatLLM-v0.3.4-macos.zip") == "install-batllm.command"
    assert packaging_smoke.installer_script_name_for_artifact(
        "BatLLM-v0.3.4-linux.tar.gz") == "install-batllm.sh"


def test_run_packaging_smoke_calls_installer_smoke_when_enabled(monkeypatch, tmp_path: Path) -> None:
    called = {}
    monkeypatch.setattr(packaging_smoke, "run_command", lambda *_args, **_kwargs: (0, "", ""))
    monkeypatch.setattr(
        packaging_smoke,
        "run_release_installer_smoke",
        lambda _root, timeout_seconds, artifact_key=None: called.update(
            {"timeout_seconds": timeout_seconds, "artifact_key": artifact_key}
        ) or [],
    )

    errors = packaging_smoke.run_packaging_smoke(
        tmp_path,
        python_executable="python3",
        run_release=False,
        run_homebrew=False,
        run_homebrew_install_check=False,
        run_installer_smoke=True,
        installer_timeout_seconds=321.0,
        homebrew_install_timeout_seconds=999.0,
    )

    assert errors == []
    assert called == {"timeout_seconds": 321.0, "artifact_key": None}


def test_run_packaging_smoke_calls_homebrew_install_smoke_when_enabled(monkeypatch, tmp_path: Path) -> None:
    called = {}

    def _fake_run_command(command, cwd, **_kwargs):
        _ = cwd
        if command and command[1:2] == ["create_homebrew_formula.py"]:
            archive_path = Path(command[3])
            formula_path = Path(command[5])
            archive_path.write_text("archive", encoding="utf-8")
            formula_path.write_text(
                'depends_on "ollama"\nbin/"batllm"\nbin/"batllm-analyzer"\n', encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(packaging_smoke, "run_command", _fake_run_command)
    monkeypatch.setattr(
        packaging_smoke,
        "run_homebrew_install_smoke",
        lambda _root, formula_path, install_timeout_seconds: called.update(
            {
                "formula_exists": Path(formula_path).exists(),
                "install_timeout_seconds": install_timeout_seconds,
            }
        ) or [],
    )

    errors = packaging_smoke.run_packaging_smoke(
        tmp_path,
        python_executable="python3",
        run_release=False,
        run_homebrew=False,
        run_homebrew_install_check=True,
        run_installer_smoke=False,
        installer_timeout_seconds=111.0,
        homebrew_install_timeout_seconds=456.0,
    )

    assert errors == []
    assert called == {"formula_exists": True, "install_timeout_seconds": 456.0}


def test_run_homebrew_install_smoke_reports_missing_brew(monkeypatch, tmp_path: Path) -> None:
    formula_path = tmp_path / "batllm.rb"
    formula_path.write_text("class Batllm < Formula\nend\n", encoding="utf-8")

    def _missing_brew(*_args, **_kwargs):
        raise FileNotFoundError("brew")

    monkeypatch.setattr(packaging_smoke, "run_command", _missing_brew)

    errors = packaging_smoke.run_homebrew_install_smoke(
        tmp_path,
        formula_path=formula_path,
        install_timeout_seconds=60.0,
    )

    assert errors == ["homebrew install smoke failed: brew command not found on PATH"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer execution")
@pytest.mark.parametrize("supported_available,lock_ok", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize("channel", ["macos", "linux"])
def test_bundle_installer_skips_unsupported_default(tmp_path, supported_available, lock_ok, channel):
    from create_release_bundles import linux_wrapper_contents, macos_wrapper_contents

    bundle = tmp_path / "Bundle with spaces"
    bundle.mkdir()
    generator, filename = {
        "macos": (macos_wrapper_contents, "install-batllm.command"),
        "linux": (linux_wrapper_contents, "install-batllm.sh"),
    }[channel]
    script = bundle / filename
    script.write_text(generator("0.3.6")[script.name])
    commands = tmp_path / "commands"
    commands.mkdir()
    (commands / "dirname").symlink_to(shutil.which("dirname"))
    log = tmp_path / "commands.log"

    # Test interpreter discovery without creating real environments or using pip.
    # Reject unexpected invocations rather than letting a stale fixture pass.
    for name, supported in (("python3", False), ("python3.12", supported_available)):
        candidate = commands / name
        candidate.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\nfrom pathlib import Path\n"
            "if os.environ.get('PIP_CONFIG_FILE') != os.devnull: sys.exit(3)\n"
            f"with Path({str(log)!r}).open('a') as log:\n"
            f"    log.write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
            "args = sys.argv[1:]\n"
            f"if not {supported!r}: sys.exit(1)\n"
            "if args == ['-I', 'src/util/compat.py']: sys.exit(0)\n"
            "if args == ['-I', '-m', 'venv', '.venv_BatLLM']:\n"
            "    target = Path(args[3]) / 'bin' / 'python'\n"
            "    target.parent.mkdir(parents=True)\n"
            "    target.write_text(Path(__file__).read_text())\n"
            "    target.chmod(0o755)\n"
            "elif args == ['-I', '-m', 'pip', '--isolated', 'install', '--force-reinstall', '--no-deps', "
            "'--only-binary=:all:', '--require-hashes', '-r', 'packaging/frozen/requirements-modelito.txt']:\n"
            f"    sys.exit({0 if lock_ok else 1})\n"
            "elif args not in (\n"
            "    ['-I', 'src/util/compat.py', '--bundle-venv'],\n"
            "    ['-I', '-m', 'pip', '--isolated', 'install', '--upgrade', 'pip'],\n"
            "    ['-I', '-m', 'pip', '--isolated', 'install', '-r', 'requirements.txt'],\n"
            "): sys.exit(2)\n"
        )
        candidate.chmod(0o755)

    result = subprocess.run(
        [shutil.which("bash"), str(script)], cwd=tmp_path,
        env={**os.environ, "PATH": str(commands), "PIP_CONFIG_FILE": str(tmp_path / "ambient.conf"),
             "PIP_FORCE_REINSTALL": "1"}, capture_output=True, text=True, check=False,
    )
    calls = log.read_text().splitlines()
    discovery = ["python3 -I src/util/compat.py", "python3.12 -I src/util/compat.py"]
    if supported_available:
        assert (result.returncode == 0) == lock_ok, result.stderr
        assert calls == discovery + [
            "python3.12 -I -m venv .venv_BatLLM",
            "python3.12 -I src/util/compat.py --bundle-venv",
            "python3.12 -I -m pip --isolated install --upgrade pip",
            "python3.12 -I -m pip --isolated install --force-reinstall --no-deps --only-binary=:all: "
            "--require-hashes -r packaging/frozen/requirements-modelito.txt",
        ] + (["python3.12 -I -m pip --isolated install -r requirements.txt"] if lock_ok else [])
        assert (bundle / ".venv_BatLLM/bin/python").exists()
    else:
        assert result.returncode != 0
        assert "Install Python 3.10, 3.11, or 3.12" in result.stderr
        assert calls == discovery
        assert not (bundle / ".venv_BatLLM").exists()


@pytest.mark.parametrize("returncode", [0, 1])
def test_installer_smoke_checks_created_python(monkeypatch, tmp_path, returncode):
    (tmp_path / "VERSION").write_text("0.3.6")
    archive = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.6")["macos_zip"]
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("BatLLM-v0.3.6-macos/install-batllm.command", "exit 0\n")

    def installed(stage, *_args):
        python = stage / ".venv_BatLLM" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True)
        python.touch()
        return 0, "", ""

    def check_python(command, cwd, **_kwargs):
        assert Path(command[0]).is_relative_to(cwd / ".venv_BatLLM")
        assert "bundle with spaces" in str(cwd)
        if command[1:] == ["-I", "src/util/compat.py"]:
            return returncode, "", "Detected Python 3.15.2." if returncode else ""
        assert not returncode
        assert command[1:3] == ["-I", "-c"] or command[1:] == ["-I", "-m", "pip", "check"]
        return 0, "", ""

    monkeypatch.setattr(packaging_smoke, "_run_installer_script", installed)
    monkeypatch.setattr(packaging_smoke, "run_command", check_python)
    errors = packaging_smoke.run_release_installer_smoke(
        tmp_path, timeout_seconds=10, artifact_key="macos_zip")
    if returncode:
        assert errors and "Detected Python 3.15.2." in errors
    else:
        assert not errors


@pytest.mark.parametrize("version, returncode", [((3, 12, 0), 0), ((3, 15, 2), 1)])
def test_installer_python_probe_uses_launcher_version_bounds(version, returncode):
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-c",
         f"import runpy, sys; sys.version_info = {version!r}; "
         "runpy.run_path('src/util/compat.py', run_name='__main__')"],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode == returncode
    if returncode:
        assert "requires Python 3.10 through 3.12" in result.stderr


@pytest.mark.parametrize("existing", ["batllm", "other/tap/batllm", "unknown", "tap"])
def test_homebrew_smoke_preserves_existing_state(monkeypatch, tmp_path, existing):
    formula = tmp_path / "batllm.rb"
    formula.write_text("formula")
    calls = []

    def fake(command, **_kwargs):
        args = command[1:]
        calls.append(args)
        if args == ["--repository"]:
            return 0, str(tmp_path), ""
        if args == ["list", "--formula", "--full-name"]:
            if existing == "unknown":
                return 1, "", "inspection failed"
            return 0, existing if existing != "tap" else "", ""
        if args == ["tap"]:
            return 0, f"local/batllm-smoke-{os.getpid()}", ""
        pytest.fail(f"Unexpected mutation: {args}")

    monkeypatch.setattr(packaging_smoke, "run_command", fake)
    assert packaging_smoke.run_homebrew_install_smoke(
        tmp_path, formula_path=formula, install_timeout_seconds=10
    )
    assert all(args[0] in {"--repository", "list", "tap"} for args in calls)


@pytest.mark.parametrize("install_code,test_code", [(0, 0), (0, 1), (1, 0)])
def test_homebrew_smoke_only_cleans_its_own_install(monkeypatch, tmp_path, install_code, test_code):
    formula = tmp_path / "batllm.rb"
    formula.write_text("formula")
    calls = []
    tap = f"local/batllm-smoke-{os.getpid()}"
    qualified = f"{tap}/batllm"

    def fake(command, **_kwargs):
        args = command[1:]
        calls.append(args)
        if args == ["--repository"]:
            return 0, str(tmp_path), ""
        if args == ["install", qualified]:
            return install_code, "", ""
        if args == ["test", qualified]:
            return test_code, "", ""
        return 0, "", ""

    monkeypatch.setattr(packaging_smoke, "run_command", fake)
    errors = packaging_smoke.run_homebrew_install_smoke(
        tmp_path, formula_path=formula, install_timeout_seconds=10
    )
    assert bool(errors) == bool(install_code or test_code)
    if install_code:
        assert not any(args[0] in {"uninstall", "untap"} for args in calls)
        assert any("inspect temporary tap" in error for error in errors)
    else:
        assert calls[-2:] == [["uninstall", qualified], ["untap", tap]]

@pytest.mark.parametrize("failure", ["pin", "pip", "timeout", None])
def test_installer_dependency_checks_fail_closed(monkeypatch, tmp_path, failure):
    calls = []
    python = tmp_path / "python"

    def check(command, cwd, timeout):
        assert cwd == tmp_path and timeout == 10
        assert command[0] == str(python)
        calls.append(command[1:])
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, timeout)
        if failure == "pin" and command[2] == "-c":
            return 1, "", "wrong Modelito"
        if failure == "pip" and command[2] == "-m":
            return 1, "broken dependency", ""
        return 0, "", ""

    monkeypatch.setattr(packaging_smoke, "run_command", check)
    errors = packaging_smoke._verify_installed_dependencies(tmp_path, python, 10)
    assert bool(errors) == (failure is not None)
    assert calls[0][:2] == ["-I", "-c"]
    assert calls[0][-3:] == [str(tmp_path), str(tmp_path / ".venv_BatLLM"), "bundle"]
    if failure in {"pin", "timeout"}:
        assert len(calls) == 1
    else:
        assert calls[1] == ["-I", "-m", "pip", "check"]


@pytest.mark.parametrize("layout", ["bundle", "homebrew", "shared_bundle"])
@pytest.mark.parametrize("installed_version,package_state,expected_success", [
    ("1.5.2", "valid", True),
    ("1.5.1", "valid", False),
    (None, "valid", False),
    ("1.5.2", "missing", False),
    ("1.5.2", "broken", False),
    ("1.5.2", "no_client", False),
    ("1.5.2", "shadowed", False),
    ("1.5.2", "missing_catalogue", False),
    ("1.5.2", "invalid_catalogue", False),
    ("1.5.2", "empty_catalogue", False),
    ("1.5.2", "wrong_prefix", False),
])
def test_installer_dependency_probe_in_real_isolated_venv(
    tmp_path, layout, installed_version, package_state, expected_success
):
    import venv

    stage = tmp_path / "bundle with spaces"
    stage.mkdir()
    (stage / "requirements.txt").write_text("modelito==1.5.2\n", encoding="utf-8")
    environment = (stage / ".venv_BatLLM" if layout != "homebrew"
                   else tmp_path / "libexec" / "venv")
    venv.EnvBuilder(with_pip=False, system_site_packages=layout != "bundle").create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if installed_version is not None:
        # Supply disposable package metadata and source; no network or model access.
        site = subprocess.check_output(
            [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            text=True,
        ).strip()
        info = Path(site) / f"modelito-{installed_version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: modelito\nVersion: {installed_version}\n",
            encoding="utf-8",
        )
        if package_state != "missing":
            package = Path(site) / "modelito"
            package.mkdir()
            source = {
                "broken": "raise ImportError(\"broken fixture\")\n",
                "no_client": "pass\n",
            }.get(package_state, "class Client: pass\n")
            (package / "__init__.py").write_text(source, encoding="utf-8")
            if package_state != "missing_catalogue":
                data = package / "data"
                data.mkdir()
                contents = {"invalid_catalogue": "{", "empty_catalogue": "{}"}.get(
                    package_state, '{"size_bands": [{"max_input_tokens": 256, "timeout_seconds": 6}]}'
                )
                (data / "ollama_remote_timeout_catalog.json").write_text(contents, encoding="utf-8")
        if package_state == "shadowed":
            foreign = tmp_path / "foreign"
            foreign.mkdir()
            (foreign / "modelito.py").write_text("raise RuntimeError(\"foreign import\")\n", encoding="utf-8")
            (Path(site) / "shadow.pth").write_text(
                f"import sys; sys.path.insert(0, {str(foreign)!r})\n", encoding="utf-8"
            )
    expected_prefix = environment if package_state != "wrong_prefix" else tmp_path / "other"
    result = subprocess.run(
        [str(python), "-I", "-c", packaging_smoke._INSTALL_DEPENDENCY_PROBE,
         str(stage), str(expected_prefix), "homebrew" if layout == "homebrew" else "bundle"],
        capture_output=True, text=True, check=False,
    )
    assert (result.returncode == 0) == (expected_success and layout != "shared_bundle"), result.stderr
    if package_state == "wrong_prefix":
        assert "did not create an isolated virtual environment" in result.stderr
    elif layout == "shared_bundle":
        assert "permits system packages" in result.stderr
    elif package_state == "shadowed":
        assert "would not resolve" in result.stderr
        assert "foreign import" not in result.stderr


@pytest.mark.parametrize("pin,installed,layout,catalogue,success", [
    ("1.4.9", "1.4.9", "historical-bundle-1.4.9", None, True),
    ("1.4.9", "1.4.9", "bundle", None, False),
    ("1.4.9", "1.4.9", "homebrew", None, False),
    ("1.5.2", "1.5.2", "historical-bundle-1.4.9", None, False),
    ("1.4.9", "1.5.2", "historical-bundle-1.4.9", None, False),
    ("1.4.9", "1.4.9", "historical-bundle-1.4.9", "{", False),
    ("1.4.9", "1.4.9", "historical-bundle-1.4.9", "{}", False),
    ("1.5.2", "1.5.2", "bundle", None, False),
])
def test_historical_catalogue_exception_is_exact_and_candidate_stays_strict(
    tmp_path, pin, installed, layout, catalogue, success
):
    import venv

    (tmp_path / "requirements.txt").write_text(f"modelito=={pin}\n", encoding="utf-8")
    environment = tmp_path / ".venv_BatLLM"
    venv.EnvBuilder(with_pip=False).create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = Path(subprocess.check_output(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    ).strip())
    info = site / f"modelito-{installed}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: modelito\nVersion: {installed}\n", encoding="utf-8"
    )
    package = site / "modelito"
    package.mkdir()
    (package / "__init__.py").write_text("class Client: pass\n", encoding="utf-8")
    if catalogue is not None:
        data = package / "data"
        data.mkdir()
        (data / "ollama_remote_timeout_catalog.json").write_text(catalogue, encoding="utf-8")
    result = subprocess.run(
        [str(python), "-I", "-c", packaging_smoke._INSTALL_DEPENDENCY_PROBE,
         str(tmp_path), str(environment), layout],
        capture_output=True, text=True, check=False,
    )
    assert (result.returncode == 0) == success, result.stderr
    if success:
        assert "Historical Modelito 1.4.9 baseline: timeout catalogue absent" in result.stdout


@pytest.mark.parametrize("suffix", [".zip", ".tar.gz"])
@pytest.mark.parametrize("case", [
    "valid", "traversal", "absolute", "other_root", "backslash", "drive",
    "duplicate", "link", "device", "trailing_dot",
])
def test_installer_archive_containment(tmp_path, suffix, case):
    archive_path = tmp_path / ("bundle" + suffix)
    destination = tmp_path / "stage"
    destination.mkdir()
    names = {
        "traversal": "bundle/../../outside", "absolute": "/outside",
        "other_root": "outside/file", "backslash": r"bundle/..\outside",
        "drive": "bundle/C:outside", "duplicate": "bundle/INSTALL",
        "link": "bundle/link", "device": "bundle/NUL",
        "trailing_dot": "bundle/install.",
    }
    name = names.get(case)
    if suffix == ".zip":
        with ZipFile(archive_path, "w") as archive:
            archive.writestr("bundle/install", "ok")
            if case == "link":
                member = ZipInfo(name)
                member.create_system = 3
                member.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(member, "../outside")
            elif name:
                archive.writestr(name, "bad")
    else:
        with tarfile.open(archive_path, "w:gz") as archive:
            info = tarfile.TarInfo("bundle/install")
            info.size = 2
            archive.addfile(info, io.BytesIO(b"ok"))
            if name:
                info = tarfile.TarInfo(name)
                if case == "link":
                    info.type = tarfile.SYMTYPE
                    info.linkname = "../outside"
                    archive.addfile(info)
                else:
                    info.size = 3
                    archive.addfile(info, io.BytesIO(b"bad"))
    if case == "valid":
        packaging_smoke._extract_archive(archive_path, destination)
        assert (destination / "bundle/install").read_text() == "ok"
    else:
        with pytest.raises(ValueError):
            packaging_smoke._extract_archive(archive_path, destination)
        assert not list(destination.iterdir())
    assert not (tmp_path / "outside").exists()


def test_invalid_installer_archive_never_runs_wrapper(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("0.3.6")
    archive = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.6")["macos_zip"]
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("BatLLM-v0.3.6-macos/install-batllm.command", "exit 0\n")
        bundle.writestr("BatLLM-v0.3.6-macos/../../outside", "bad")

    def unexpected(*_args):
        pytest.fail("unsafe archive reached installer")

    monkeypatch.setattr(packaging_smoke, "_run_installer_script", unexpected)
    errors = packaging_smoke.run_release_installer_smoke(
        tmp_path, timeout_seconds=10, artifact_key="macos_zip"
    )
    assert errors and "invalid release archive" in errors[0]

@pytest.mark.skipif(os.name == "nt", reason="POSIX owned installer process group")
@pytest.mark.parametrize("code", [0, 7])
def test_owned_installer_preserves_exit_and_output(tmp_path, code):
    script = tmp_path / "install.sh"
    script.write_text(f"echo output\necho error >&2\nexit {code}\n", encoding="utf-8")
    assert packaging_smoke._run_installer_script(tmp_path, script.name, 5) == (
        code, "output\n", "error\n",
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX owned installer process group")
def test_installer_timeout_cannot_leave_running_child_after_stage_removal(tmp_path):
    import shlex
    import time

    (tmp_path / "VERSION").write_text("0.3.6")
    archive = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.6")["macos_zip"]
    archive.parent.mkdir(parents=True)
    started = tmp_path / "child-started"
    survived = tmp_path / "child-survived"
    child = (
        "import os, time; from pathlib import Path; "
        f"Path({str(started)!r}).write_text(os.getcwd()); "
        "time.sleep(3); "
        f"Path({str(survived)!r}).write_text('child survived')"
    )
    script = f"{shlex.quote(sys.executable)} -c {shlex.quote(child)} &\nwait\n"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("BatLLM-v0.3.6-macos/install-batllm.command", script)
    before = time.monotonic()
    errors = packaging_smoke.run_release_installer_smoke(
        tmp_path, timeout_seconds=1.5, artifact_key="macos_zip",
    )
    assert time.monotonic() - before < 7
    assert started.exists(), "test-owned child did not start"
    stage = Path(started.read_text())
    time.sleep(3.2)
    assert not survived.exists(), "installer descendant continued after timeout"
    if stage.exists():
        # A zombie in an environment with a non-reaping PID 1 can keep the
        # group visible. Never claim verified cleanup in that case.
        assert any("retained staging:" in error for error in errors)
    else:
        assert any("timed out" in error for error in errors)


def test_uncertain_installer_cleanup_preserves_staging(monkeypatch, tmp_path):
    (tmp_path / "VERSION").write_text("0.3.6")
    archive = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.6")["macos_zip"]
    archive.parent.mkdir(parents=True)
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("BatLLM-v0.3.6-macos/install-batllm.command", "exit 0\n")
    observed = []

    def uncertain(stage, *_args):
        observed.append(stage)
        raise packaging_smoke.InstallerCleanupUnverified("fixture uncertain")

    monkeypatch.setattr(packaging_smoke, "_run_installer_script", uncertain)
    errors = packaging_smoke.run_release_installer_smoke(
        tmp_path, timeout_seconds=5, artifact_key="macos_zip",
    )
    stage = observed[0]
    try:
        assert stage.exists()
        assert "fixture uncertain" in errors[0]
        assert str(stage.parents[1]) in errors[0]
    finally:
        shutil.rmtree(stage.parents[1])


@pytest.mark.skipif(os.name != "nt", reason="Native Windows job containment")
def test_windows_installer_job_preserves_exit_code(tmp_path):
    script = tmp_path / "install-test.bat"
    script.write_text("@echo off\necho owned\nexit /b 7\n", encoding="utf-8")
    code, out, err = packaging_smoke._run_installer_script(tmp_path, script.name, 10)
    assert code == 7 and "owned" in out and not err.strip()


@pytest.mark.skipif(os.name != "nt", reason="Native Windows job containment")
def test_windows_timeout_terminates_installer_descendant_and_preserves_stage(tmp_path):
    import time

    (tmp_path / "VERSION").write_text("0.3.6", encoding="utf-8")
    archive = packaging_smoke.expected_release_artifact_paths(tmp_path, "0.3.6")["windows_zip"]
    archive.parent.mkdir(parents=True)
    started = tmp_path / "child-started"
    survived = tmp_path / "child-survived"
    # The child has a side effect only if it escapes its enclosing Windows job.
    code = (
        "import time; from pathlib import Path; "
        f"Path({str(started)!r}).write_text('started'); "
        "time.sleep(3.5); "
        f"Path({str(survived)!r}).write_text('survived')"
    )
    command = f'@echo off\n"{sys.executable}" -c "{code}"\n'
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("BatLLM-v0.3.6-windows/install-batllm.bat", command)
    errors = packaging_smoke.run_release_installer_smoke(
        tmp_path, timeout_seconds=1.5, artifact_key="windows_zip",
    )
    assert started.exists(), "test-owned child did not start; job may be unavailable"
    assert errors and "retained staging:" in errors[0]
    stage_path = Path(errors[0].split("retained staging: ", 1)[1])
    try:
        time.sleep(3.8)
        assert not survived.exists(), "installer descendant escaped Windows containment"
    finally:
        if stage_path.is_dir():
            shutil.rmtree(stage_path)


@pytest.mark.skipif(os.name != "nt", reason="Native Windows Job Object ABI")
def test_windows_job_accounting_layout_matches_win32_abi():
    import ctypes
    from util._windows_installer_job import JobAccounting

    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: four LARGE_INTEGER followed
    # by four DWORD. A shorter definition misreads ActiveProcesses and can
    # mistake an exited installer for a running descendant.
    assert ctypes.sizeof(JobAccounting) == 48
    assert JobAccounting.active_processes.offset == 40


@pytest.mark.parametrize("pin,lock,valid", [
    ("modelito==1.5.2", "modelito==1.5.2 --hash=sha256:" + "a" * 64, True),
    ("modelito==1.5.1", "modelito==1.5.2 --hash=sha256:" + "a" * 64, False),
    ("modelito==1.5.2", "modelito==1.5.2 --hash=sha256:bad", False),
    ("modelito==1.5.2", "modelito==1.5.2 --hash=sha256:" + "a" * 64 + "\n--extra-index-url https://example.invalid", False),
    ("modelito==1.5.2\nmodelito==1.5.2", "modelito==1.5.2 --hash=sha256:" + "a" * 64, False),
])
def test_platform_bundle_modelito_lock_validation(tmp_path, pin, lock, valid):
    from create_release_bundles import MODELITO_LOCK, validate_modelito_lock
    lock_path = tmp_path / MODELITO_LOCK
    lock_path.parent.mkdir(parents=True)
    lock_path.write_text(lock, encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(pin, encoding="utf-8")
    if valid:
        validate_modelito_lock(tmp_path)
    else:
        with pytest.raises(ValueError, match="verified wheel lock"):
            validate_modelito_lock(tmp_path)


def test_windows_installer_checks_locked_wheel_before_other_dependencies():
    from create_release_bundles import windows_wrapper_contents
    script = windows_wrapper_contents("0.3.6")["install-batllm.bat"]
    assert 'set "PIP_CONFIG_FILE=nul"\r\n' in script
    assert script.index('PIP_CONFIG_FILE=nul') < script.index('-m pip --isolated')
    assert script.count('-m pip --isolated install') == 3
    assert (
        "pip --isolated install --force-reinstall --no-deps --only-binary=:all: --require-hashes "
        "-r packaging\\frozen\\requirements-modelito.txt\r\n"
        "if errorlevel 1 exit /b 1\r\n"
        ".\\.venv_BatLLM\\Scripts\\python -I -m pip --isolated install -r requirements.txt"
    ) in script
