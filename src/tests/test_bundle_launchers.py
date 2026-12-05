import json
import os
import shutil
import subprocess
import venv
from pathlib import Path

import pytest


@pytest.mark.parametrize("channel", ["windows", "macos", "linux"])
@pytest.mark.parametrize("launcher,entrypoint", [
    ("run-batllm", "run_batllm.py"),
    ("run-game-analyzer", "run_game_analyzer.py"),
])
def test_bundle_launcher_requires_installed_environment(tmp_path, channel, launcher, entrypoint):
    from create_release_bundles import (
        linux_wrapper_contents, macos_wrapper_contents, windows_wrapper_contents,
    )

    if (channel == "windows") != (os.name == "nt"):
        pytest.skip("requires matching shell")
    generator, suffix = {
        "windows": (windows_wrapper_contents, ".bat"),
        "macos": (macos_wrapper_contents, ".command"),
        "linux": (linux_wrapper_contents, ".sh"),
    }[channel]
    bundle = tmp_path / "bundle with spaces"
    bundle.mkdir()
    compat = bundle / "src" / "util" / "compat.py"
    compat.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "util" / "compat.py", compat)
    wrapper = bundle / (launcher + suffix)
    wrapper.write_text(generator("0.3.6")[wrapper.name], encoding="utf-8", newline="")
    (bundle / entrypoint).write_text(
        "import json, os, sys\n"
        "print(json.dumps([os.getcwd(), sys.prefix, sys.argv[1:]]))\n"
        "raise SystemExit(7)\n",
        encoding="utf-8",
    )
    commands = tmp_path / "commands"
    commands.mkdir()
    marker = tmp_path / "ambient-called"
    if os.name == "nt":
        (commands / "python.bat").write_text(
            f'@echo off\r\necho called>"{marker}"\r\nexit /b 9\r\n',
            encoding="utf-8", newline="",
        )
        command = [os.environ["COMSPEC"], "/d", "/c", "call", str(wrapper), "two words"]
    else:
        for name in ("python", "python3"):
            candidate = commands / name
            candidate.write_text('#!/bin/sh\nprintf called > "$AMBIENT_MARKER"\nexit 9\n')
            candidate.chmod(0o755)
        command = [shutil.which("bash"), str(wrapper), "two words"]
    env = {
        **os.environ,
        "PATH": str(commands) + os.pathsep + os.environ.get("PATH", ""),
        "AMBIENT_MARKER": str(marker),
        "BATLLM_HOME": str(tmp_path / "state"),
    }

    def launch():
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True,
                              text=True, check=False, timeout=30)

    missing = launch()
    assert missing.returncode == 1, missing.stderr
    assert f"Run install-batllm{suffix} first" in missing.stderr
    assert not marker.exists()

    environment = bundle / ".venv_BatLLM"
    venv.EnvBuilder(with_pip=False, system_site_packages=True).create(environment)
    shared = launch()
    assert shared.returncode == 1, shared.stderr
    assert "requires its isolated bundle environment" in shared.stderr
    assert not marker.exists()
    venv.EnvBuilder(with_pip=False, system_site_packages=False).create(environment)
    # A broken ambient PYTHONHOME must not override the bundled interpreter.
    env["PYTHONHOME"] = str(tmp_path / "unusable Python home")
    installed = launch()
    assert installed.returncode == 7, installed.stderr
    cwd, prefix, args = json.loads(installed.stdout)
    assert Path(cwd).resolve() == bundle.resolve()
    assert Path(prefix).resolve() == environment.resolve()
    assert args == ["two words"]
    assert not marker.exists()
