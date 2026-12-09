"""Launch BatLLM's existing model-management CLI without importing Kivy."""

from __future__ import annotations

import os
import subprocess
import sys

from util.paths import ROOT_DIR, frozen_helper_executable


def run_ollama_helper(action: str, *args: str, timeout: float = 900.0) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        # A frozen graphical executable is not a Python interpreter.
        # Refuse ambient Python and unknown helper executables.
        helper = frozen_helper_executable()
        if helper is None:
            return subprocess.CompletedProcess(
                [action, *args], 1, "", "Bundled model-management helper is missing."
            )
        for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONSTARTUP"):
            env.pop(key, None)
        command = [str(helper), action, *args]
    else:
        src_path = str(ROOT_DIR / "src")
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = src_path + (os.pathsep + existing if existing else "")
        command = [sys.executable, "-m", "llm.service", action, *args]
    # Console-capable helper must not open a terminal window behind the GUI.
    no_window = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if getattr(sys, "frozen", False) and sys.platform == "win32" else 0
    )
    return subprocess.run(
        command, cwd=ROOT_DIR, text=True, capture_output=True, check=False,
        timeout=timeout, env=env, creationflags=no_window,
    )

