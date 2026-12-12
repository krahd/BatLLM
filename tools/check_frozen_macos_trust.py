"""Observe macOS code integrity and Gatekeeper policy without changing either."""
from pathlib import Path
import json
import subprocess
import sys


CODESIGN = "/usr/bin/codesign"
SPCTL = "/usr/sbin/spctl"


def observe(directory, *, run=subprocess.run):
    """Require intact native signatures; report policy separately, never sign."""
    directory = Path(directory).absolute()
    if directory.resolve(strict=True) != directory or not directory.is_dir():
        raise ValueError("Redirected or missing extracted directory")
    targets = [(directory / "BatLLM.app", True),
               (directory / "BatLLM-Analyzer.app", True),
               (directory / "BatLLM-Helper" / "BatLLM-Helper", False)]
    for target, bundle in targets:
        if (target.resolve(strict=True) != target
                or not (target.is_dir() if bundle else target.is_file())):
            raise ValueError("Redirected or missing native target")

    def invoke(command):
        return run(command, capture_output=True, text=True, errors="replace",
                   stdin=subprocess.DEVNULL, timeout=90, check=False)

    def evidence(result):
        return {"exit_code": result.returncode,
                "output": (result.stdout + result.stderr)[-2000:]}

    report = {"gatekeeper_policy": evidence(invoke([SPCTL, "--status"])),
              "targets": {}, "distribution_trust_verified": False}
    intact = True
    for target, bundle in targets:
        verify = [CODESIGN, "--verify", "--strict"]
        if bundle:
            verify.append("--deep")
        signature = invoke(verify + [str(target)])
        details = invoke([CODESIGN, "--display", "--verbose=4", str(target)])
        assessment = invoke([SPCTL, "--assess", "--type", "execute", "--verbose=2", str(target)])
        report["targets"][target.name] = {"integrity": evidence(signature),
                                         "signature": evidence(details),
                                         "gatekeeper_assessment": evidence(assessment)}
        intact = intact and signature.returncode == 0 and details.returncode == 0
    return report, intact


def main():
    if sys.platform != "darwin" or len(sys.argv) != 2:
        raise SystemExit("Native macOS and an extracted candidate directory are required.")
    report, intact = observe(sys.argv[1])
    print(json.dumps(report, indent=2))
    return 0 if intact else 1


if __name__ == "__main__":
    raise SystemExit(main())
