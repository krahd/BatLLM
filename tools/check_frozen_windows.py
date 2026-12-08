"""Drive the frozen windows on a native display using only a local HTTP fixture."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import threading

from ollama_mock_server import MockHandler


def executable(directory, name):
    if sys.platform == "darwin" and name != "BatLLM-Helper":
        return directory / f"{name}.app" / "Contents" / "MacOS" / name
    return directory / name / (name + ".exe" if sys.platform == "win32" else name)


def main(directory):
    with ThreadingHTTPServer(("127.0.0.1", 0), MockHandler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for name in ("BatLLM", "BatLLM-Analyzer"):
                subprocess.run([str(executable(directory, name)), "--packaging-window-test",
                                str(server.server_port)], check=True, timeout=90)
            helper = subprocess.run([str(executable(directory, "BatLLM-Helper")), "--help"],
                                    capture_output=True, text=True, check=True, timeout=45)
            if "inspect-installation" not in helper.stdout:
                raise RuntimeError("Frozen helper did not load its command parser.")
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
