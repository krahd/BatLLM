# BatLLM project status

Last updated: 2026-12-08 13:28

BatLLM 0.3.6 is a two-player Python/Kivy game and research instrument. Players prompt bots and can compare shared or independent histories with game-state augmentation on or off. This integration branch adopts published Modelito 1.5.1. The current public BatLLM release predates this migration.

## Application and state

- Desktop gameplay uses completed typed answers. BatLLM owns prompts, parsing, turn execution, timeout policy, retries and rollback. Research captures exact answer text and emits verifiable v3 traces. The graphical game writes v2 sessions. The built-in and standalone Game Analyzer read saved games.
- Both model-management interfaces use Modelito for installation discovery, readiness, inventory, downloads, service lifecycle and digest-confirmed mutations. Installing, downloading and deleting require separate consent. Startup can use a verified remote endpoint. Service control requires an eligible local origin and private state.
- Configuration defaults ship under `src/configs/`. Preferences, sessions and Modelito runtime state live in the platform user directory or `BATLLM_HOME`. Older checkout sessions are copied without overwriting existing files. Older service receipts remain user data and confer no authority on the new manager.
- `src/game/` contains gameplay, replay, persistence and research. `src/llm/` maps application settings to the provider and runtime. `src/view/` and `src/configs/configurator.py` provide the two management interfaces. BatLLM retains its parameter-size timeout catalogue and the existing per-model and global override precedence. [Migration contract and measurements](docs/MODELITO_INTEGRATION.md)

## Development and validation

Use Python 3.10–3.12 (3.12 recommended) on macOS, Linux or Windows. The Homebrew formula targets Apple Silicon. Source and platform archives are produced by `create_release_bundles.py`. Frozen builds are experimental.

```sh
python -m pip install -r requirements.txt
python run_batllm.py
python run_game_analyzer.py
python run_tests.py non-live
python tools/check_docs.py
```

Tests isolate application state and use loopback fixtures. The full runner can start an actual local service and requires maintainer intent. The public-wheel pin-only change passed 879 tests with seven skips, plus four core tests. On macOS a real Ollama model completed both bot plays, the game saved a v2 session and the built-in analyser reopened it in the native Kivy window. This exercised application callbacks in an existing installation. The 1.5.0 integration passed 811 non-live tests plus four core checks and a separate macOS source-bundle upgrade preserved preferences, a saved session and a previous service receipt.

## Open verification and release work

- Modelito 1.5.1 ships the timeout data omitted from 1.5.0. The frozen check requires both catalogues. Native GUI checks exposed a dynamically imported KivyMD module missing from the frozen build. [Modelito packaging fix](https://github.com/krahd/modelito/pull/96)
- Verify same-wheel first installation and upgrade, preserving existing preferences and sessions, on all supported systems. Signing, distribution trust, Homebrew installation and accessibility still need native acceptance. The A3 small-window interaction and central runtime acceptance issues retain their existing owners. The default download path now uses the deadline-bound implementation covered by stalled-transfer tests.
- Experimental v2 records do not establish per-request model identity or preserve all game modes per round. Shipped non-augmented instruction files are empty. Earlier configurator-created profiles with empty model settings can restore shipped defaults by removing the affected keys.
- Stable 1.0 and workshop integration await platform acceptance. The longer-term roadmap covers networked play. Live hosted-provider acceptance requires separate consent. [Release criteria](docs/RELEASE_CRITERIA_1_0.md) · [Roadmap](docs/ROADMAP.md)

Last updated: 2026-12-08 13:28
