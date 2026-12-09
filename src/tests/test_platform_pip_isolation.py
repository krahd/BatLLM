"""Offline pip configuration regression for the platform bundle installers."""

import hashlib
import os
import subprocess
import venv
from zipfile import ZipFile


def test_isolated_pip_preserves_verified_wheel(tmp_path):
    """A same-version alternate wheel must not replace the verified wheel."""
    name = "batllm_packaging_fixture"
    version = "1.0.0"
    dist = f"{name}-{version}.dist-info"

    def make_wheel(directory, marker):
        directory.mkdir()
        wheel = directory / f"{name}-{version}-py3-none-any.whl"
        files = {
            f"{name}/__init__.py": f"MARKER = {marker!r}\n",
            f"{dist}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
            f"{dist}/WHEEL": (
                "Wheel-Version: 1.0\nGenerator: fixture\n"
                "Root-Is-Purelib: true\nTag: py3-none-any\n"
            ),
        }
        files[f"{dist}/RECORD"] = "".join(
            f"{path},,\n" for path in [*files, f"{dist}/RECORD"]
        )
        with ZipFile(wheel, "w") as archive:
            for path, content in files.items():
                archive.writestr(path, content)
        return wheel

    verified = make_wheel(tmp_path / "verified", "verified")
    alternate = make_wheel(tmp_path / "alternate", "alternate")
    locked = tmp_path / "locked.txt"
    locked.write_text(
        f"{name}=={version} --hash=sha256:{hashlib.sha256(verified.read_bytes()).hexdigest()}\n",
        encoding="utf-8",
    )
    envdir = tmp_path / "venv"
    venv.EnvBuilder(with_pip=True).create(envdir)
    python = envdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1")

    def run(*args, environment):
        result = subprocess.run(
            [str(python), "-I", *args], env=environment, cwd=tmp_path,
            capture_output=True, text=True, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    def restore():
        run(
            "-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-index",
            "--find-links", str(verified.parent), "--force-reinstall", "--no-deps",
            "--only-binary=:all:", "--require-hashes", "-r", str(locked), environment=env,
        )

    def marker():
        return run("-c", f"import {name}; print({name}.MARKER)", environment=env)

    restore()
    assert marker() == "verified"
    install = (
        "install", "--disable-pip-version-check", "--no-index",
        "--find-links", str(alternate.parent), f"{name}=={version}",
    )
    unsafe = {**env, "PIP_FORCE_REINSTALL": "1"}
    run("-m", "pip", *install, environment=unsafe)
    assert marker() == "alternate"
    restore()
    run("-m", "pip", "--isolated", *install, environment=unsafe)
    assert marker() == "verified"

    # Isolated mode alone still loads site configuration.
    (envdir / ("pip.ini" if os.name == "nt" else "pip.conf")).write_text(
        "[install]\nforce-reinstall = true\n", encoding="utf-8"
    )
    site_env = {key: value for key, value in env.items() if key != "PIP_CONFIG_FILE"}
    run("-m", "pip", "--isolated", *install, environment=site_env)
    assert marker() == "alternate"
    restore()
    run("-m", "pip", "--isolated", *install, environment=unsafe)
    assert marker() == "verified"
