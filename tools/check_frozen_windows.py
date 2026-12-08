"""Drive the frozen windows on a native display using only a local HTTP fixture."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading

from ollama_mock_server import MockHandler


def executable(directory, name):
    if sys.platform == "darwin" and name != "BatLLM-Helper":
        return directory / f"{name}.app" / "Contents" / "MacOS" / name
    return directory / name / (name + ".exe" if sys.platform == "win32" else name)


def main(directory):
    with tempfile.TemporaryDirectory() as area, ThreadingHTTPServer(("127.0.0.1", 0), MockHandler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for name in ("BatLLM", "BatLLM-Analyzer"):
                diagnostic = Path(area) / name
                env = {**os.environ, "BATLLM_WINDOW_TEST_DIAGNOSTIC": str(diagnostic),
                       "BATLLM_WINDOW_TEST_SESSION": str(Path(area) / "saved-session.json")}
                env.pop("KIVY_NO_CONSOLELOG", None)
                env["KCFG_KIVY_LOG_DIR"] = area
                def print_window_log():
                    logs = sorted(Path(area).glob("kivy*.txt"), key=lambda path: path.stat().st_mtime)
                    if logs:
                        print(logs[-1].read_text(errors="replace")[-5000:], file=sys.stderr)

                try:
                    result = subprocess.run([str(executable(directory, name)), "--packaging-window-test",
                                             str(server.server_port)], env=env, timeout=90)
                except subprocess.TimeoutExpired:
                    print_window_log()
                    raise
                if result.returncode or diagnostic.is_file():
                    print_window_log()
                if diagnostic.is_file():
                    raise RuntimeError(diagnostic.read_text(encoding="utf-8"))
                result.check_returncode()
            helper = subprocess.run([str(executable(directory, "BatLLM-Helper")), "--help"],
                                    capture_output=True, text=True, check=True, timeout=45)
            if "inspect-installation" not in helper.stdout:
                raise RuntimeError("Frozen helper did not load its command parser.")
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
