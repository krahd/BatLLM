"""Observe native Authenticode for the extracted candidate, never sign it."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

SPEC = importlib.util.spec_from_file_location(
    "frozen_archive", Path(__file__).with_name("package_frozen_candidate.py"))
assert SPEC is not None and SPEC.loader is not None
archive = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(archive)

# No path or file content is interpolated into the PowerShell program.
COMMAND = r"""
$ErrorActionPreference = 'Stop'
# A top-level object avoids Windows PowerShell 5.1 array pipeline wrapping.
$request = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())))
$paths = $request.paths
$rows = @()
for ($i = 0; $i -lt $paths.Count; $i++) {
    $sig = Get-AuthenticodeSignature -LiteralPath $paths[$i]
    if (@($sig).Count -ne 1 -or $null -eq $sig) { throw 'Missing signature observation' }
    $rows += [pscustomobject]@{index=$i; status=$sig.Status.ToString(); signer=($null -ne $sig.SignerCertificate)}
}
[Console]::WriteLine((ConvertTo-Json -InputObject $rows -Compress))
"""
STATUSES = {"Valid", "NotSigned", "HashMismatch", "NotTrusted", "UnknownError",
            "NotSupportedFileFormat", "Incompatible"}


def is_pe(path: Path) -> bool:
    """Recognise the PE header, including native files without PE suffixes."""
    with path.open("rb") as handle:
        header = handle.read(64)
        if header[:2] != b"MZ":
            return False
        if len(header) != 64:
            raise ValueError("Truncated DOS header")
        offset = int.from_bytes(header[60:64], "little")
        if offset < 64 or offset > path.stat().st_size - 4:
            raise ValueError("Invalid PE header offset")
        handle.seek(offset)
        if handle.read(4) != b"PE\0\0":
            raise ValueError("Missing PE signature")
        return True


def inventory(directory: Path) -> list[Path]:
    directory = directory.absolute()
    if directory.resolve(strict=True) != directory or not directory.is_dir():
        raise ValueError("Redirected or missing extracted directory")
    # Validate the root itself and every descendant, including non-PE files.
    entries = list(archive.collect(directory, "", directory, links=False))
    files = {name: path for path, name in entries if path.is_file()}
    payload = []
    for name in archive.NAMES:
        executable = f"{name}/{name}.exe"
        if executable not in files:
            raise ValueError("Missing application executable")
        for relative, path in sorted(files.items()):
            if not relative.startswith(name + "/"):
                continue
            native = is_pe(path)
            if path.suffix.lower() in (".exe", ".dll", ".pyd", ".ocx") and not native:
                raise ValueError("Native payload has no PE header")
            if native:
                payload.append(path)
    return payload


def observe(directory: Path, *, powershell: Path, run=subprocess.run):
    """Return complete observations and fail on any status other than valid/unsigned."""
    directory = directory.absolute()
    paths = inventory(directory)
    encoded = base64.b64encode(json.dumps({"paths": [str(path) for path in paths]},
                                          ensure_ascii=False).encode("utf-8"))
    result = run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", COMMAND],
                 input=encoded, capture_output=True, timeout=300, check=False)
    if result.returncode != 0 or result.stderr:
        raise ValueError("Native Authenticode observation failed")
    rows = json.loads(result.stdout)
    if not isinstance(rows, list) or len(rows) != len(paths):
        raise ValueError("Incomplete Authenticode observations")
    observations = {}
    acceptable = True
    for index, (path, row) in enumerate(zip(paths, rows)):
        if (not isinstance(row, dict) or set(row) != {"index", "status", "signer"}
                or type(row["index"]) is not int or row["index"] != index
                or not isinstance(row["status"], str) or row["status"] not in STATUSES
                or type(row["signer"]) is not bool):
            raise ValueError("Malformed Authenticode observation")
        status, signer = row["status"], row["signer"]
        acceptable = acceptable and ((status == "Valid" and signer)
                                     or (status == "NotSigned" and not signer))
        observations[path.relative_to(directory).as_posix()] = {"status": status, "signer": signer}
    return {"native_payload": observations, "distribution_trust_verified": False}, acceptable


def main() -> int:
    if sys.platform != "win32" or len(sys.argv) != 2:
        raise SystemExit("Native Windows and an extracted candidate directory are required.")
    system_root = Path(os.environ["SystemRoot"])
    powershell = system_root / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not system_root.is_absolute() or not powershell.is_file():
        raise SystemExit("Native Windows PowerShell is unavailable.")
    report, acceptable = observe(Path(sys.argv[1]), powershell=powershell)
    print(json.dumps(report, indent=2))
    return 0 if acceptable else 1


if __name__ == "__main__":
    raise SystemExit(main())
