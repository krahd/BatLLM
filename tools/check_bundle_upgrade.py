"""Install the previous and current platform bundles against one disposable profile."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HISTORICAL_BASELINE = "ebe2153b4e8fd421866edebbd75f9647297bcd8a"


def verified_frozen_upgrade_directory(directory: Path) -> Path:
    """Restrict the installer-to-frozen acceptance to its disposable hosted archive."""
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != "krahd/BatLLM"
            or os.environ.get("BATLLM_FROZEN_UPGRADE") != "github-hosted"):
        raise RuntimeError("Frozen upgrade requires explicit standard hosted acceptance.")
    expected = (Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) /
                "extracted frozen candidate" / "BatLLM-frozen-candidate")
    if directory != expected or not directory.is_dir() or directory.resolve(strict=True) != directory:
        raise RuntimeError("Unexpected frozen upgrade archive directory.")
    return directory


def run(previous: Path, frozen: Path | None = None):
    if frozen is not None:
        frozen = verified_frozen_upgrade_directory(frozen)
        if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=previous,
                                   text=True).strip() != HISTORICAL_BASELINE:
            raise RuntimeError("Unexpected previous bundle source.")
    sys.path.insert(0, str(ROOT / "src"))
    from util.packaging_smoke import run_release_installer_smoke
    with tempfile.TemporaryDirectory(prefix="batllm-upgrade-") as folder:
        profile = Path(folder).resolve()
        env = {**os.environ, "BATLLM_HOME": str(profile), "KIVY_HOME": str(profile / "kivy"),
               "KIVY_NO_ARGS": "1", "KIVY_WINDOW": "mock"}
        session = profile / "saved_sessions" / "previous-game.json"
        session.parent.mkdir()
        shutil.copyfile(ROOT / "research/urucon2026/results/poster_capture/synthetic-replay-v2.json", session)
        key = hashlib.sha256(b"http://localhost:11434").hexdigest()[:24]
        receipt = profile / f"ollama-owned-{key}.json"
        receipt.write_text('{"host":"http://localhost:11434","pid":0,"created":0}', encoding="utf-8")

        def inspect_installed(stage: Path, interpreter: Path):
            subprocess.run([str(interpreter), "-I", str(Path(__file__).resolve()), "--probe",
                            str(stage), phase], env=env, check=True, timeout=45)

        def hashes():
            return [hashlib.sha256(p.read_bytes()).digest() for p in (profile/"config.yaml", session, receipt)]

        stages = (("previous", previous),) if frozen is not None else (("previous", previous), ("candidate", ROOT))
        for phase, checkout in stages:
            subprocess.run([sys.executable, "create_release_bundles.py"], cwd=checkout, check=True)
            # Only the exact historical checkout may omit its known missing
            # catalogue. The candidate always runs the full current probe.
            historical = (phase == "previous" and subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
            ).strip() == HISTORICAL_BASELINE)
            if historical:
                print("Checking exact historical 1.4.9 baseline with known catalogue omission.")
            errors = run_release_installer_smoke(
                checkout, timeout_seconds=600, check_profile=inspect_installed,
                historical_baseline=historical,
            )
            if errors:
                raise RuntimeError("\n".join(errors))
            if phase == "previous":
                before = hashes()
            elif hashes() != before:
                raise RuntimeError("The upgrade changed existing preferences, session or receipt.")
        if frozen is not None:
            for name in ("BatLLM", "BatLLM-Analyzer"):
                if sys.platform == "darwin":
                    executable = frozen / f"{name}.app" / "Contents" / "MacOS" / name
                else:
                    executable = frozen / name / (name + ".exe" if sys.platform == "win32" else name)
                if not executable.is_file() or executable.resolve(strict=True) != executable:
                    raise RuntimeError("Missing or redirected frozen upgrade executable.")
                subprocess.run([str(executable), "--packaging-profile-test"], env=env,
                               cwd=profile, check=True, timeout=75)
                if hashes() != before:
                    raise RuntimeError("Frozen upgrade changed previous preferences, session or receipt.")
            print("Both extracted frozen executables loaded the previous installed bundle profile and preserved its bytes.")
        else:
            print("Both installed bundle interpreters loaded the saved session and preserved the user profile.")


def probe(stage: Path, phase: str):
    # Import application code only from the installed bundle.
    sys.path.insert(0, str(stage / "src"))
    from configs.app_config import config
    from game.session_schema import load_session_payload
    from util.paths import resolve_saved_sessions_dir
    if phase == "previous":
        config.set("ui", "font_size", 19)
        config.save()
    if config.get("ui", "font_size") != 19:
        raise RuntimeError("Previous preference was lost.")
    session = resolve_saved_sessions_dir(config.get("data", "saved_sessions_folder")) / "previous-game.json"
    if not load_session_payload(session)["games"]:
        raise RuntimeError("Previous session could not be opened.")


if __name__ == "__main__":
    if sys.argv[1] == "--probe":
        probe(Path(sys.argv[2]), sys.argv[3])
    else:
        import argparse

        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("previous", type=Path)
        parser.add_argument("--frozen-apps", type=Path)
        args = parser.parse_args()
        run(args.previous.resolve(), args.frozen_apps)
