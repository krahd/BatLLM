"""Observe macOS code integrity and Gatekeeper policy without changing either."""
from pathlib import Path
import json
import os
import plistlib
import stat
import subprocess
import sys


CODESIGN = "/usr/bin/codesign"
SPCTL = "/usr/sbin/spctl"
# Thin and universal Mach-O, including swapped and 64-bit fat headers.
MACHO_MAGIC = {bytes.fromhex(value) for value in (
    "feedface", "cefaedfe", "feedfacf", "cffaedfe",
    "cafebabe", "bebafeca", "cafebabf", "bfbafeca",
)}


def helper_native_payload(root, executable):
    """Inventory regular Mach-O files without traversing symlinks."""
    def fail(error):
        raise error

    payload = []
    for parent, directories, files in os.walk(root, followlinks=False, onerror=fail):
        directories.sort()
        for name in sorted(directories + files):
            entry = Path(parent) / name
            mode = entry.lstat().st_mode
            if stat.S_ISLNK(mode):
                if not entry.resolve(strict=True).is_relative_to(root):
                    raise ValueError("Helper payload link escapes its directory")
            elif stat.S_ISREG(mode):
                if entry == executable:
                    continue
                with entry.open("rb") as handle:
                    if handle.read(4) in MACHO_MAGIC:
                        payload.append(entry)
            elif not stat.S_ISDIR(mode):
                raise ValueError("Unsupported helper payload entry")
    if not payload:
        raise ValueError("Helper native payload is missing")
    return payload


def native_verification(library):
    """Verify a framework executable in its versioned signing context."""
    version = library.parent
    framework = version.parent.parent
    verify = [CODESIGN, "--verify", "--strict"]
    if (version.parent.name != "Versions" or framework.suffix != ".framework"
            or library.name != framework.stem):
        return verify + [str(library)], {}
    # A framework's seal includes resources; verifying its Mach-O alone
    # incorrectly treats it as a detached executable. Bind the native check
    # to the exact inventoried version and its declared main executable.
    info = version / "Resources" / "Info.plist"
    if info.resolve(strict=True) != info or not info.is_file():
        raise ValueError("Redirected or missing framework metadata")
    with info.open("rb") as handle:
        metadata = plistlib.load(handle)
    if (not isinstance(metadata, dict) or metadata.get("CFBundleExecutable") != library.name
            or metadata.get("CFBundlePackageType") != "FMWK"):
        raise ValueError("Framework metadata does not identify the inventoried executable")
    return (verify + ["--deep", f"--bundle-version={version.name}", str(framework)],
            {"framework_version": version.name})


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

    helper_root = directory / "BatLLM-Helper"
    payload = helper_native_payload(helper_root, targets[-1][0])

    payload_checks = [(library, *native_verification(library)) for library in payload]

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
    # The standalone helper is not an app bundle: --deep on its executable
    # does not cover neighbouring Python/framework libraries.
    checked = {}
    for library, command, context in payload_checks:
        result = invoke(command)
        checked[library.relative_to(helper_root).as_posix()] = {
            **context, **({"exit_code": 0} if result.returncode == 0 else evidence(result))}
        intact = intact and result.returncode == 0
    report["helper_native_payload"] = checked
    return report, intact


def main():
    if sys.platform != "darwin" or len(sys.argv) != 2:
        raise SystemExit("Native macOS and an extracted candidate directory are required.")
    report, intact = observe(sys.argv[1])
    print(json.dumps(report, indent=2))
    return 0 if intact else 1


if __name__ == "__main__":
    raise SystemExit(main())
