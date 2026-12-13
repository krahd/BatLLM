# Frozen desktop distribution candidate

This is an **unreleased** experiment for the 1.0 requirement that BatLLM and
its Game Analyser should run without an end user's preinstalled Python. It uses
PyInstaller's established Kivy packaging support on the **target operating
system**. It does not replace the existing source/Homebrew/venv distribution
channels.

The build machine must have the maintained Python 3.10–3.12 application
dependencies installed, including **the public pinned Modelito wheel**, and
the optional frozen-build tool. The builder requires the wheel whose SHA-256 matches the committed publication pin, compares installed package files (including data) with that wheel before importing Modelito, and verifies the import and callable `Client`. The hash pin comes from the actual v1.5.2 [publishing job](https://github.com/krahd/modelito/actions/runs/48186470948/job/147903678861). This is package provenance checking, not attestation of the entire build environment. Use a fresh build environment, install without compiling bytecode, and do not import Modelito before verification. A cached `.pyc` can override the verified source even with `-B`, so existing cache files are rejected, not deleted. Run the builder and its PyInstaller subprocesses in isolated no-bytecode-write mode:

```sh
python -m pip download --require-hashes --no-deps --only-binary=:all: -r packaging/frozen/requirements-modelito.txt --dest /new/wheel-directory
python -m pip install --no-compile -r requirements.txt /new/wheel-directory/modelito-1.5.2-py3-none-any.whl
python -m pip install --no-compile -r packaging/frozen/requirements-build.txt
python -I -B tools/build_frozen_candidate.py --output /new/unused/directory
python -I -B tools/build_frozen_candidate.py --output /new/unused/directory --allow-build --modelito-wheel /new/wheel-directory/modelito-1.5.2-py3-none-any.whl
```

These are build-environment commands, **not** steps a student must perform to
launch an eventual verified binary. The fourth command only prints the planned operations. Actual build execution requires `--allow-build`, the exact wheel and a
nonexistent output directory; it never deletes or overwrites earlier output.
The build produces separate bundled game, analyser and console model-management helper applications and a
candidate manifest explicitly stating what has not been verified. No
installer, Ollama model download, API call, release/tag or distribution upload
runs as part of this command.

To assemble a locally usable, still unapproved desktop archive from that exact build:

```sh
python -I -B tools/package_frozen_candidate.py /new/unused/directory --extract-to "/new/extracted candidate"
```

The assembler creates a Windows ZIP or POSIX tar.gz, including only the three
sibling applications, candidate metadata, project licence and START_HERE.txt.
It refuses existing output and redirected or escaping application paths, checks
the build manifest against the maintained version and Modelito wheel lock, and
preserves relative internal links and executable bits in POSIX archives. The
optional extraction check requires Python 3.12 or newer on the build machine
and checks the complete inventory, file bytes, link targets and user-execute
bits. The extracted programs do not need an ambient Python installation.
Keep the helper beside both applications. No archive is uploaded or published.
The existing frozen workflow also accepts the explicit canonical
`acceptance/frozen-archive-*` branch and tests the extracted programs from a
path containing spaces, subject to the existing renderer gate. The separate
`acceptance/frozen-native-local-*` workflow also assembles and verifies the archive
before running real private Ollama preparation, gameplay, save and analyser
checks. The harness accepts only the exact extracted path in runner temporary
storage, not the raw build. The frozen native child processes run with a restricted
executable search path (only the private Ollama directory and, on Windows,
System32), no ambient Python launcher on that path and an isolated working
directory; the exact sibling helper must also load its command parser. This is
hosted-runner PATH isolation, not clean-machine acceptance.

The explicit canonical `acceptance/frozen-archive-linux-clean-*` PR additionally
runs all three extracted Linux x86_64 boot/resource checks as an unprivileged
user in an official Ubuntu 24.04 container, with a read-only root and archive,
a disposable writable temporary directory, no container networking and no
host interpreter or runtime mount. It records the resolved base image identity
and glibc version and rejects ambient Python and Ollama executables. It does not
install packages, open a GUI, start a model or establish older-distribution,
clean-machine or human first-run acceptance. This reference-rootfs check is
verified on the [#158 native hosted Linux job](https://github.com/krahd/BatLLM/actions/runs/48903659934).

The explicit canonical `acceptance/frozen-archive-macos-trust-*` PR observes
native signature integrity on the extracted game and analyser bundles and the
helper executable, independently of the renderer gate. It requires strict
`codesign` verification (deep for bundles) and records the signature metadata,
Gatekeeper policy status and each assessment's native exit code/output. It
never signs, notarises or alters trust policy. Even a positive assessment is
not distribution trust sign-off. The [#159 native hosted macOS job](https://github.com/krahd/BatLLM/actions/runs/48923643821) passed the original bundle and helper executable checks. The follow-on candidate inventories regular thin/universal Mach-O files in the helper's onedir payload without following links, rejects escaping links and missing native payload, and requires strict verification of each native file. The [first retrievable #160 native run](https://github.com/krahd/BatLLM/actions/runs/48939951248) failed only on the Python framework executable: detached Mach-O verification reported missing resource context. Gatekeeper rejected all three targets. The corrected check binds the inventoried framework version and its ordinary Info.plist to the executable, then verifies the full versioned framework with strict, deep native verification and an explicit `--bundle-version` (see [Apple Code Signing Guide](https://developer.apple.com/library/archive/documentation/Security/Conceptual/CodeSigningGuide/Procedures/Procedures.html)). Ordinary Mach-O checks remain unchanged. A missing, redirected or mismatched framework manifest fails closed; there is no signing or fallback. The [second #160 native run](https://github.com/krahd/BatLLM/actions/runs/48945558676/job/150540424976) confirmed the resource-seal error persists even in the correct framework context. The build now completes the ad hoc seal only for the freshly generated helper Python framework, only for the observed missing-resource-seal failure with no existing CodeResources and an ad hoc signature, before writing candidate metadata. It uses the fixed native ad hoc identity (no developer identity or keychain credentials), verifies the result strictly, and refuses other failures, redirected paths or hardlinked executables. The separate extracted-archive verifier remains read-only and mandatory. Native re-verification is pending; this does not attest non-native data or distribution trust.

The explicit canonical `acceptance/frozen-archive-windows-trust-*` PR additionally inventories all three extracted Windows applications using the archive path-safety helper, requires their PE executables, and observes Authenticode on every recognised PE file (including libraries and extension modules). It sends paths as data to one bounded native PowerShell invocation using literal paths. Every file must have one complete observation; valid signatures with a signer and unsigned files without a signer are recorded distinctly. Invalid, untrusted, unknown, missing or inconsistent results fail the check. No signing, execution of the inventoried files, trust-policy changes or SmartScreen assessment are performed by this observation. Native execution is pending; distribution trust remains unverified.

An explicit canonical `acceptance/frozen-archive-upgrade-*` PR additionally
installs the exact previously validated 1.4.9-pinned platform bundle in a
disposable environment, uses its installed interpreter to save a nondefault
preference and read the existing v2 fixture, then invokes the actual extracted
game and analyser's read-only profile checks. The driver verifies unchanged
preference, session and historical receipt bytes after each binary. This
checks source-bundle-to-frozen profile compatibility independently of the
renderer; it does not establish interactive migration or distribution trust.

The public integration branch and the explicitly authorised manual workflow build on Linux, macOS and Windows. The packaged game opens a native window, plays against a disposable loopback fixture, saves and opens the session in its analyser. A second check opens that saved game in the standalone analyser window and exercises the console helper. The resource test checks both timeout catalogues, the GUI-to-helper route, and the reported Modelito version and bundle-local import origin against the embedded existing wheel lock in all three actual binaries. The archive assembler also compares each application's embedded wheel-lock bytes to the current verified build lock before creating an archive; a same-version lock with a different digest or a missing lock is rejected. This verifies the loaded package identity and consistency of the archived lock, not the authenticity of a distributed executable. The 1.5.1 patch ships the catalogue omitted from 1.5.0. [Packaging evidence](MODELITO_INTEGRATION.md)

The frozen resource root is `sys._MEIPASS`; shipped game assets, KV views,
configuration defaults and the version file are placed underneath that root.
Preferences and sessions remain in the normal user-writable BatLLM directory.
In frozen mode, newly saved prompt files default to its `prompts` folder,
not the read-only bundle; the load dialog prefers this folder when present
and otherwise shows shipped prompt examples. Source-mode paths are unchanged.
Python source test files are not bundled as application data. The GUI invokes a
bundled console helper for its existing model-management commands instead of
attempting to treat the GUI executable as an external Python interpreter. The exact sibling path must not be redirected by a symbolic link or junction; missing or redirected helpers fail closed. Modelito is
imported from the built application's Python environment, not from a
developer checkout.

**Release gates remain open.** A successful PyInstaller invocation is not a
passing app. On each OS verify the actual result on a clean machine without
Python, Kivy or Ollama: start both programs without a terminal, detect or guide
Ollama installation, select and download a model with consent and meaningful
progress, run a complete game, save/reopen in the analyser, cancel/recover,
upgrade preserving preferences and saved sessions, and validate native
permissions, graphics/audio, signing, distribution trust and model state.
A macOS candidate requires normal application signing/notarisation assessment
before distribution. Linux portability must be tested against the supported
distribution baseline; an executable built on one glibc version need not run
on older systems. No candidate is a public release until the existing
`RELEASE_CRITERIA_1_0.md` checks and maintainer authorisation pass.

Kivy packaging reference:
https://kivy.org/doc/stable/guide/packaging.html
and PyInstaller usage:
https://www.pyinstaller.org/en/latest/usage.html
