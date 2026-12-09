# BatLLM project status

Last updated: 2026-12-09 05:16

BatLLM 0.3.6 is a two-player Python/Kivy game and research instrument. Players prompt bots and can compare shared or independent histories with game-state augmentation on or off. The application uses published Modelito 1.5.2. The current public BatLLM release predates this migration.

## Application and state

- Ollama is the default desktop provider. OpenAI Responses uses an editable model, masked in-memory key, optional macOS Keychain save/load and explicit consent for each move. The connection test looks up model access. Hosted play consumes each desktop move approval before its single provider attempt, including ambiguous failures, with a 256-output-token limit and storage disabled. Failed moves show the sanitised OpenAI code and distinguish temporary rate limits, exhausted quota and spending limits.
- Desktop gameplay uses completed typed answers. BatLLM owns prompts, parsing, turn execution, timeout policy, retries and rollback. Research captures exact answer text and emits verifiable v3 traces. The graphical game writes v2 sessions. The built-in and standalone Game Analyzer read saved games.
- The configurator captures its console generation endpoint, prompt and timeout before queueing work; replacing configuration retires its provisional output and closes any active stream.
- Both model-management interfaces use Modelito for installation discovery, readiness, inventory, downloads, service lifecycle and digest-confirmed mutations. Setup requires the complete pinned installation API before offering actions. Installing, downloading and deleting require separate consent. Startup can use a verified remote endpoint. Service control requires an eligible local origin and private state.
- Configuration defaults ship under `src/configs/`. Preferences, sessions and Modelito runtime state live in the platform user directory or `BATLLM_HOME`. Older checkout sessions are copied without overwriting existing files. Older service receipts remain user data and confer no authority on the new manager.
- `src/game/` contains gameplay, replay, persistence and research. `src/llm/` maps application settings to the provider and runtime. `src/view/` and `src/configs/configurator.py` provide the two management interfaces. BatLLM retains its parameter-size timeout catalogue and the existing per-model and global override precedence. [Migration contract and measurements](docs/MODELITO_INTEGRATION.md)

The canonical research archive includes the LXAI 2026 comparison of English, standard Spanish and Rioplatense Spanish commands. Its frozen results and offline audits are under [research/lxai2026](research/lxai2026/MAIN-RUN-RESULTS.md).

## Development and validation

Use Python 3.10–3.12 (3.12 recommended) on macOS, Linux or Windows. The Homebrew formula targets Apple Silicon. Source and platform archives are produced by `create_release_bundles.py`. Frozen builds are experimental.

```sh
python -m pip install -r requirements.txt
python run_batllm.py
python run_game_analyzer.py
python run_tests.py non-live
python tools/check_docs.py
```

Tests isolate application state and use loopback fixtures. The full runner can start an actual local service and requires maintainer intent. The 1.5.0 pin-only baseline passed 879 non-live tests and four core checks. After the migration, the 1.5.1 wheel passed 813 full-suite tests with five skips, plus the four core checks. The existing Ollama service remained running. Apple Silicon native play produced two real model commands, saved a v2 session and reopened it in the analyser. The three frozen macOS binaries passed their boot, resource and helper checks. The packaged game played a loopback fixture and the standalone analyser opened its saved file. The macOS platform-bundle upgrade preserved the previous profile, session and service receipt byte for byte. On hosted Linux and Windows, private Ollama installations served typed desktop and research calls and a graphical game. The standalone analyser reopened each saved session. The Windows runner verified the official archive and native CLI signature. On a disposable Apple Silicon runner, the generated Homebrew formula passed installation, its formula test and removal.

The native macOS game sent one confirmed request to OpenAI using `gpt-4o-mini-2024-07-18`, executed the returned `M` and changed the bot’s position. This live check used Modelito 1.5.1. A synthetic 429 on the published 1.5.2 wheel displayed `insufficient_quota` and billing guidance in the native command history. The masked key field, model and actions fit at 800 × 600 and 1024 × 768. A disposable macOS Keychain test covered storing, reading and replacing a synthetic key. The public 1.5.2 wheel passed four core checks and 833 non-live tests with seven skips on the initial diagnostics branch.

## Open verification and release work

- Modelito 1.5.1 ships the timeout data omitted from 1.5.0. The frozen check requires both catalogues. The frozen build includes the KivyMD icon definitions and analyser theme referenced by KV at runtime. [Modelito packaging fix](https://github.com/krahd/modelito/pull/96)
- The platform matrix exercises source-bundle installation and upgrades, frozen graphical first launch, and model-backed gameplay. Both hosted macOS architectures failed to create an accelerated SDL/OpenGL pixel format. The macOS workflow records that limitation when the unmodified Kivy wheel reproduces it. Native graphical verification ran on physical Apple Silicon. Interactive installer and desktop sign-off still require a person on each supported system. Signing, distribution trust and accessibility still need native acceptance. The A3 small-window interaction and central runtime acceptance issues retain their existing owners. The default download path now uses the deadline-bound implementation covered by stalled-transfer tests.
- Experimental v2 records do not establish per-request model identity or preserve all game modes per round. Shipped non-augmented instruction files are empty. Earlier configurator-created profiles with empty model settings can restore shipped defaults by removing the affected keys.
- The Homebrew generator checks downloaded resource bytes against PyPI metadata and requires the Modelito wheel digest and version to match the verified packaging lock. All #123 main workflows passed; native formula generation passed, but the install step was skipped. The install-level formula test now reuses the bundle dependency probe against the Homebrew virtual environment (which intentionally permits brewed Python site packages), checking the exact Modelito pin, import provenance, timeout catalogue and dependency consistency. All three post-merge workflows for #124 passed. Platform bundle installers now carry and use the existing verified Modelito wheel lock before the ordinary dependencies. Platform installers isolate all pip commands from ambient pip configuration and environment settings, preventing an ordinary dependency resolution from replacing the hash-verified wheel under an ambient force-reinstall setting. All 18 ordinary #126 main jobs passed. Actual platform-bundle installation and upgrade revalidation uses the explicit same-repository `acceptance/platform-bundle-install-*` PR branch or the `run_platform_bundle_acceptance` manual workflow input. This runs the previous and candidate Python installers in disposable native runner environments, not an Ollama or system installer; native interactive acceptance and actual Homebrew revalidation remain separate. The first native Linux revalidation reproduced the historical 1.4.9 wheel's missing catalogue. The upgrade harness allows this known omission only for the exact historical baseline and retains the current candidate's strict catalogue, pin, import and dependency checks. Revalidation of the repaired harness is pending.
- Stable 1.0 and workshop integration await platform acceptance. The longer-term roadmap covers networked play. Live OpenAI gameplay from a packaged BatLLM application remains unverified. [Release criteria](docs/RELEASE_CRITERIA_1_0.md) · [Roadmap](docs/ROADMAP.md)

Last updated: 2026-12-09 05:16
