# Frozen desktop distribution candidate

This is an **unreleased** experiment for the 1.0 requirement that BatLLM and
its Game Analyser should run without an end user's preinstalled Python. It uses
PyInstaller's established Kivy packaging support on the **target operating
system**. It does not replace the existing source/Homebrew/venv distribution
channels or enable the Modelito candidate by default.

The build machine must have the maintained Python 3.10–3.12 application
dependencies installed, including **the public pinned Modelito wheel**, and
the optional frozen-build tool. The builder verifies that the actual imported
Modelito distribution matches the exact requirement and has a callable
`Client`. Install build-only tooling separately:

```sh
python -m pip install -r packaging/frozen/requirements-build.txt
python tools/build_frozen_candidate.py --output /new/unused/directory
python tools/build_frozen_candidate.py --output /new/unused/directory --allow-build
```

The first command is build-environment setup, **not** part of what a student
must do to launch an eventual verified binary. The second command only prints
the planned operations. Actual build execution requires `--allow-build` and a
nonexistent output directory; it never deletes or overwrites earlier output.
The build produces separate bundled game, analyser and console model-management helper applications and a
candidate manifest explicitly stating what has not been verified. No
installer, Ollama model download, API call, release/tag or distribution upload
runs as part of this command.

For a supported hosted-runner *build-only* check, the repository includes the
manual `Frozen candidate build (manual, no publication)` GitHub Actions
workflow. Its explicit `allow_build` input is required. It builds each
platform independently and executes all three frozen binaries with a side-effect-free
`--packaging-self-test` that checks embedded resources and Modelito import.
The game boot check also invokes the exact bundled sibling helper via the same subprocess route as Settings, requesting only parser help (no runtime action). This deliberately runs before graphical application imports and does not
open a window, contact Ollama or upload executable artefacts. This is build
evidence, not native first-run acceptance.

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
