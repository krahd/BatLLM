# BatLLM status

Last updated: 2026-12-08 08:40

## Project and release phase

BatLLM is a Python/Kivy research, education and two-player battle game. Human prompts mediate model commands inside a deterministic game world. Version `0.3.6` remains in `0.x` hardening. Runtime and Homebrew requirements pin published Modelito 1.4.9; the non-live suite passes against it. Upstream Modelito 1.5.0 is published; consumer adoption is a separate gate. Native UI and download-deadline findings keep stable 1.0 gates unsigned.

## Active consolidation plan

The branch-gated Linux paired-consumer candidate reuses the exact Modelito #87 wheel and upstream authenticated official-distribution/private owned-runtime helpers. It requires real typed desktop connector/parser and research gameplay/v3 verification, separate observed reasoning, one application attempt each, pinned local model digest and private-store identity. The exact #111 native Linux run and all 20 PR checks passed; the merged tree matches the tested candidate and subsequent main CI, multiplatform validation and dependency audit passed. This is a candidate acceptance harness, not a native GUI, clean-machine installer or upgrade result.

Homebrew install-smoke safety repair #88 merged at `b906fef540c8ed668bbd365af55e7c104f789ae5`; all 19 PR checks passed and all three changed blobs match. It refuses existing installations/taps and preserves uncertain partial installs. The release-installer smoke candidate now stages under a path containing spaces, checks the isolated interpreter, verifies the installed exact bundled Modelito pin and virtual-environment isolation, and runs offline `pip check`. PR #89 is merged at `16f60e76f5998d05374258c04ae117344aa04636`; all 19 applicable PR checks passed and the merged tree matches the tested head. Native install/GUI acceptance remains pending.

The agreed [Modelito implementation plan](https://github.com/krahd/modelito/pull/28) is tracked upstream in [Modelito #27](https://github.com/krahd/modelito/issues/27) and here in [BatLLM #75](https://github.com/krahd/BatLLM/issues/75). Typed inference, downloads and inventory/readiness are integrated as explicit candidates; the paired local lifecycle candidate is now implemented and tested. Defaults and release pins remain on published 1.4.9. Native acceptance, public release activation and actual legacy removal remain open, including default A4. See the [inference contract](docs/MODELITO_TYPED_CANDIDATE.md), [lifecycle contract](docs/MODELITO_LIFECYCLE_CANDIDATE.md) and [roadmap sequence](docs/ROADMAP.md#modelito-consolidation).

BatLLM retains prompts, histories, game rules, parsing, explicit retry policies, recording policy and UI/consent. Existing dependency pins and v2/v3 records remain unchanged; new reasoning/provenance records need an explicit compatibility decision. The opt-in [frozen desktop candidate](docs/FROZEN_CANDIDATE.md) now plans
PyInstaller one-directory game, analyser and console model-management helper bundles with included Python,
Kivy resources, shipped configuration and version, writable user prompt save/load defaults, and an exact-public-Modelito
build preflight. The provenance repair candidate compares installed package contents against the hash-pinned published wheel before import and records the wheel SHA-256. Separate review reproduced a timestamp-valid substituted bytecode cache despite matching source; the follow-up rejects unverified cache files, requires isolated no-bytecode-write build invocation and installs without precompiling. PR #104 merged at `0fe4e6ff…`; all 22 applicable PR jobs passed, including frozen builds and boot checks on all three platforms. Subsequent main CI, multiplatform and dependency audit passed. It cannot replace an existing candidate, requires explicit
build permission, and neither builds automatically in ordinary CI nor publishes.
PR #101 merged at `bae13d7cccabab83daa642e4249f8bb69a5433af` with all 23 exact-head hosted jobs passing, including three OS frozen build and no-GUI boot checks; merged tree matched the tested tree. PR #102 merged at `560433bd70d44f2877fe38e6dbb5ee2bd2656dfb`, with all 22 hosted PR checks and the subsequent main CI, multiplatform and dependency audit successful. The game boot check exercises the GUI's actual bundled-helper subprocess route using parser help, not a runtime operation. Native
install/game/save/analyser/recovery/signing acceptance remains mandatory.
The analyser recovery follow-up avoids failing on stale recent-session entries and rejects non-regular session files, including a POSIX FIFO raced into the open path. It reports unavailable save folders and permits browsing elsewhere; PR #105 is integrated at `64234de9cd094b64e39dedea038b6c1edc7e4fd8`; all 20 PR jobs and all four subsequent main workflows passed. Non-technical first-run distribution and native platform acceptance remain release work. The Modelito workshop fork is deferred until the local contract and integration are stable; hosted-provider expansion is independent.

The [download candidate](docs/MODELITO_DOWNLOAD_CANDIDATE.md) now delegates both
management interfaces to [Modelito PR #30](https://github.com/krahd/modelito/pull/30)
when explicitly selected. It provides active cancellation, per-layer/unknown
progress, verified inventory and fixed confirmation targets. Remote aliases
cannot become local-success claims. The default remains the named legacy path
until public release activation; A4 and actual duplicate removal remain open.
The shared setup now has an additional opt-in official asset acquisition candidate: explicit exact release, unused absolute destination and positive user-entered MiB ceiling, observed byte progress, cancellation and separately labelled staged digest. Acquisition alone never executes an installer or activates the public path. Setup retirement cancels active distribution operations directly on owner invalidation and through a bounded UI-clock context check independent of transfer progress. Six stalled-operation regressions cover both file verification and acquisition; #112 is merged. The next opt-in candidate adds an explicitly approved Windows-only installer handoff after observing the exact selected asset and release in the same plan. Modelito owns revalidation, signature and native launch identity; a returned plan remains awaiting user, the selected release is frozen through resume, generic CLI verification cannot consume the handed-off plan, and no automatic retry is permitted. macOS/Linux remain manual. Exact-head #113 passed all 19 PR jobs and merged with identical changed blobs. All three post-merge workflows passed; native GUI acceptance remains pending.

The explicit [installation candidate](docs/MODELITO_INSTALLATION_CANDIDATE.md) delegates discovery, official setup plans and explicit CLI version evidence to Modelito #36. The startup missing-CLI candidate now respects the independently selected installation backend and routes affirmative consent to the existing guarded setup without legacy installer execution. A focused startup safety candidate treats an already-running endpoint as sufficient regardless of local CLI presence, refuses local setup/start for unavailable remote endpoints, and binds both legacy and candidate setup and legacy start confirmations to the current configuration and selectors. Late inspection results and duplicate confirmations are discarded. Candidate CI is pending; service-level worker ownership/cleanup and legacy pull deadline defects remain separate. Stale selection/endpoint and duplicate consent are rejected; leaving or quitting retires the setup. Native GUI acceptance and exact-head CI remain pending. Both management interfaces and the headless helper distinguish awaiting-user setup from verified evidence. Candidate CI and native installer/signature acceptance remain separate; release pins and legacy defaults are unchanged.

The explicit [model operations candidate](docs/MODELITO_MODEL_OPERATIONS_CANDIDATE.md) delegates installed-model confirmation, unload, deletion and running inventory to the matching Modelito source. Both management interfaces freeze the endpoint and installed digest before confirmation; stale callbacks cannot change preferences. The ordinary dependency and legacy paths remain unchanged. Candidate CI and native acceptance remain open.

The independent unit-4 consumer candidate presents Modelito's curated exact-tag
size estimates in both management interfaces, with a separate local-host memory
observation and unknown serving-store space. Guidance is read-only; the normal
catalogue, manual entry, explicit download confirmation and gameplay selection
remain separate. The guidance was integrated through [PR #81](https://github.com/krahd/BatLLM/pull/81)
and is unavailable on published 1.4.9. Native resource/store acceptance remains
pending.

The [readiness candidate](docs/MODELITO_READINESS_CANDIDATE.md) separately selects
Modelito inspection, inventory and no-prompt preparation. Both interfaces retain
their preference, consent and threading policy. Preparation captures the chosen
endpoint/model/timeout; failed or superseded work cannot save a selection.
Changed endpoints and failed refreshes clear stale model choices. Inspection
reports installation/ownership/readiness as unknown, and never launches a
service. Readiness selection alone does not change lifecycle or startup policy.

The [lifecycle candidate](docs/MODELITO_LIFECYCLE_CANDIDATE.md) has its own explicit
selector. It uses direct local protocol evidence, preserves startup consent and
the already-running no-warm-up branch, and applies the independently selected
preparation policy after start/attach. Frozen targets and current-operation
guards protect preference writes. Shutdown reports preserved or unknown service
state truthfully; launch provenance never grants exclusive shutdown authority.
Quit cancels pending main/screen operations and waits under one bounded cleanup
budget. Windows private-state support remains unavailable pending an ACL
capability and native validation; the application reports external management
without falling back to legacy.

The explicit headless hosted research candidate uses the existing inference
Client and upstream OpenAI Responses typed capability. It requires affirmative
transmission/cost/retention consent, an injected credential, exact model, timeout,
output budget and matching one-attempt research policy. Storage is explicitly
disabled, but this is not a provider retention guarantee. Local defaults,
ordinary dependency pins and session schemas are unchanged. Desktop cloud
selection, live acceptance and exact-head candidate CI remain pending. See
[hosted candidate](docs/MODELITO_HOSTED_CANDIDATE.md).

Development-only candidate CI now acquires the exact published Modelito 1.5.0 wheel using the SHA-256 from its trusted publishing attestation and checks the isolated installed Python sources against release commit `2cbe013a7783c0f6592f0d0561521fd853203e7f`. This replaces the previous #87 source-build candidate in that job only; the ordinary public 1.4.9 requirements, Homebrew pin and defaults are unchanged. Initial exact-head #114 Linux and macOS typed jobs passed, but Windows rejected every Python source in the strict byte verifier (no missing or extra files), consistent with Git CRLF checkout conversion. An isolated Git fixture reproduced that mismatch and verified that re-materialising the tracked release checkout with core.autocrlf=false and core.eol=lf restores exact blob bytes. The candidate now performs that checkout step without normalising wheel bytes or weakening the upstream verifier. Refreshed exact-head #114 CI passed all 19 applicable jobs; main post-merge workflows also passed. Modelito #87 and #88 are merged. The previous #111 native Linux acquisition and paired consumer passed with Modelito #85, but Windows consumer CI exposed an obsolete POSIX-only private-state fixture. The revised regression injects the actual Windows guarded-root refusal, preserves the POSIX refusal, and asserts no runtime inspection, fallback, preparation or configuration write. The first refreshed native job built and verified all 55 installed source files but failed before acquisition completion with only RuntimeDownloadError (no diagnostic code); the harness now reports allowlisted, content-free acquisition/validation codes without retrying. Exact-head rerun and ordinary CI are pending; the preceding #110 native consumer pass applies only to Modelito #79. This is not system installer or native GUI acceptance. Modelito #79 previously passed eight applicable PR jobs and eight main checks, including native Windows cancellation at both startup boundaries. The candidate CLI verification and exact-release resume now use the bounded native budgets of 60 seconds on macOS and 15 elsewhere, preserving explicit caller overrides and one attempt; the earlier real macOS cold probe timed out at 15 seconds. Exact paired consumer CI is required. The #71 exact-release distribution and user-step resume capabilities remain required. Cross-application, unconfirmed and remote-plan refusal regressions exercise the actual paired API; #106 and its three post-merge workflows passed. The shared opt-in setup dialog candidate retains the original local plan through the explicit user-mediated OS step and offers exact CLI release verification without installer execution. PR #107 and all three post-merge workflows passed. The next opt-in shared-dialog candidate adds explicitly requested official-metadata and staged-file digest verification while retaining the same plan; no download, installer execution, OS-signature claim or public activation. Exact-head CI and native acceptance remain separate. Earlier paired PR #99 verified the strict HTTP completion repair and both confirmation-worker regressions. PR #103 passed all 19 applicable hosted jobs, including the full three-platform exact-source consumer suite, and merged at `165f26a6c1f342851db202dfab0041862165d9f7` with the exact tested tree. Subsequent main CI, multiplatform validation and dependency audit passed; no native or public activation is implied. Published dependency and ordinary defaults remain unchanged. The new consumer candidate builds the wheel from the sdist, installs it over the published baseline, checks dependency consistency and runs the upstream exact-source verifier with the isolated installed interpreter before the existing capability and non-live checks. PR #90 merged at `a18d583b23bd1067c55d92232a2ec6344d478758`; all 19 PR checks and 18 subsequent main-push jobs passed. The installer-smoke follow-up requires the actual installed Modelito import and callable Client, rejecting missing source, import errors and shadowed modules even when distribution metadata matches. PR #91 merged at `e856ebbd3f917989f48595f82b0a7af8a0a51c90`; all 19 applicable checks passed and all three changed blobs match. Main verification pending. The archive-containment candidate refuses unsafe member names, duplicate members and non-ordinary filesystem objects before executing the installer; extraction uses exclusive regular-file creation in the disposable staging directory. PR #92 merged at `aaef11baee766ccc50911a4111ae68342d7349c9`; all 19 PR checks passed and the merged tree equals the candidate. The next bundle launcher candidate requires the installed bundle environment, ignores ambient Python environment variables, preserves arguments and process exit codes, and reports the corresponding installer when missing. PR #93 merged at `edcf9ac7f9f60fd840969f54903ede7c20b779a1`; all 19 PR checks passed and all four changed blobs match the tested head. The environment-verification follow-up checks the actual bundle prefix and excludes system/user site packages before launch and dependency installation; installer interpreter invocations use isolated mode. Supported-platform exact-head CI and native acceptance remain pending; public pins and platform activation gates are unchanged.

## Current capabilities

- Two players, two bots, round prompts, shared or independent conversation histories, and optional game-state prompt augmentation.
- Asynchronous gameplay requests, guarded inference callbacks and guarded scheduled turns; fresh histories for new games and conversation/state rollback for cancelled rounds.
- Strict native Ollama inference through the shared Modelito adapter; structured roles, generation options, `stream: false`, explicit deadlines and propagated errors.
- Explicit candidate typed inference for desktop/research: only completed answer text reaches the parser; readable reasoning and latest-response diagnostics are independent opt-ins. Redacted/hashed research profiles reject those capture options. Console streaming retains its established route. Standard v2/v3 exports remain unchanged.
- Ollama status, start, warm-up, local inventory, downloads and deletion at BatLLM’s configured endpoint. Default shutdown retains its legacy receipt checks; the explicit lifecycle candidate preserves established services and distinguishes already-stopped, external and unknown-authority outcomes.
- Only the latest model selection persists after readiness succeeds; selection never automatically unloads other models. Both management interfaces confirm deletion, unload and download actions. Startup never pulls missing models.
- Remote model-family catalogue discovery uses Modelito at the configured endpoint; failures remain explicit and both interfaces retain confirmed downloads by entered model name.
- Atomic configuration and session persistence. Session-v2 exports contain completed turns, frozen rules and a configuration metadata snapshot, without live metadata queries during saving.
- Game Analyzer validates action records and replay states, and flags response–command disagreement and turn-continuity breaks.
- Headless schema-v3 research runtime and verifier use the committed JSON Schema before semantic checks and preserve application-level invocation evidence, grounding, replay and semantic-event checks. This does not authenticate model execution or historical traces.

## Environment and commands

Python `3.10`–`3.12` (`3.12` recommended); macOS, Linux and Windows. Homebrew targets Apple Silicon macOS. Runtime dependencies are maintained in `requirements.txt`; the Homebrew subset is in `packaging/homebrew/requirements.txt`.

```bash
python -m pip install -r requirements.txt
python run_batllm.py
python run_game_analyzer.py
python run_tests.py core
python run_tests.py non-live
python tools/check_docs.py
```

Headless validation uses `KIVY_WINDOW=mock`, `KIVY_NO_ARGS=1` and `KIVY_NO_CONSOLELOG=1`. The non-live suite binds temporary loopback HTTP servers and isolates `BATLLM_HOME`. `python run_tests.py full` mutates a real Ollama service and requires explicit maintainer intent.

## Architecture and important paths

- `src/game/`: Kivy coordination, pure replay semantics, histories, v2 sessions and v3 research traces.
- `src/llm/chat.py`: shared strict inference adapter for desktop and research.
- `src/llm/service.py`: BatLLM configuration, explicit-endpoint management facade and legacy lifecycle compatibility.
- `src/llm/downloads.py`, `readiness.py` and `lifecycle.py`: independent candidate selectors and typed application mapping; selected runtime mechanisms belong to Modelito.
- `src/configs/app_config.py`: section-validated loading, execution-only setting overrides and atomic preference writes.
- `src/configs/configurator.py`: standalone editor using the same strict transport and explicit-endpoint management operations.
- `src/util/paths.py`: resources, user state and legacy-session copying.
- `src/view/` and `src/analyzer_model.py`: Kivy screens and analyser presentation.
- `create_release_bundles.py`: full source archives and smaller platform runtime bundles; research packaging is separate.
- `research/urucon2026/`: implementation-owned corpus, results, schema, claims and reproducibility package. The editable paper remains in `krahd/academic-writing`.
- `.github/workflows/`: platform, dependency, research and release checks, with actions pinned by commit.
- `README.md`, `docs/USER_GUIDE.md`, `docs/CONTRIBUTING.md` and `docs/RELEASE_CRITERIA_1_0.md`: public, user, developer and release references.

## Configuration and mutable state

Shipped defaults in `src/configs/config.yaml` are read-only. Preferences and relative session directories use `BATLLM_HOME` when set, otherwise the platform user data directory. Legacy checkout JSON sessions are copied on default-directory access without moving originals or overwriting existing files. Absolute session paths retain their meaning. See [state and installation](docs/STATE_AND_INSTALLATION.md).

Both management interfaces use explicit BatLLM endpoints and the guarded service facade. Temporary game/UI settings are excluded from incidental preference saves. Legacy receipts remain in the user directory. Candidate lifecycle state uses a distinct private `modelito-runtime` child directory; receipts record provenance without establishing exclusive use. No legacy receipt is adopted or migrated.

## Validation evidence

The Windows timeout regressions preserve distinct pre-send attempt accounting
and real loopback delivery, using a one-second dispatch budget against a
three-second response delay. Expected aborted connections are handled by the
fixture; production retry policy and transport deadlines are unchanged.
The canonical [repair PR #80](https://github.com/krahd/BatLLM/pull/80) passed all
20 checks and remains intact in this integration.
Editor and runtime timeout fixtures separately verify observed request delivery
and real total-deadline expiry; short budgets may expire before sending.
The proxy-isolation regression controls refusal only for its reserved endpoint,
retaining the real hostile proxy and explicit direct-connection assertion.

The guidance integration at `c322f83f` passed all 19 CI checks, including
**558 passed, 2 skipped** on Linux/macOS and **552 passed, 8 skipped** on Windows,
each with **4 core-history checks**. Native resource/store acceptance remains open.

Combined inference/download/streaming/readiness/lifecycle/guidance validation
(4 December): **640 passed, 2 live skips**, plus **4 core-history checks**,
against [Modelito lifecycle PR #35](https://github.com/krahd/modelito/pull/35)
at `fe59e59c25ee5ca0f2915e4c7ad3a7852032adad`. The actual published 1.4.9 wheel
passed **422 tests, 220 skipped** (218 candidate capability checks and 2 live
gates), plus **4 core-history checks**; its import path and version were verified.
Full Pylint passed at **8.60/10**; documentation, new-module Ruff and diff checks
passed.

Independent review and **184** focused lifecycle, readiness and editor tests
cover direct local inspection, hostile ambient proxies, startup consent,
captured targets,
separate preparation policy, truthful stop/CLI outcomes and bounded quit waits
for actual worker threads. Loopback fixtures verify attachment, no-prompt
preparation, stalls, cancellation and preservation of the external fixture
server. Existing tests retain desktop/research modes, privacy/retry policies,
rollback and unchanged v2/v3 verification. Candidate CI requires the exact
runtime and resource APIs before full Linux/macOS/Windows consumer tests; ordinary CI keeps
the published dependency baseline.

No real Ollama executable launch, native model preparation, download, installer
or native GUI acceptance was performed. POSIX fixtures do not establish Windows
ACL support. Public pins/defaults, native acceptance and actual legacy removal
remain open; earlier candidate evidence belongs in the changelog and PRs.

The 30 November Modelito 1.4.9 consumer audit passed the Python 3.12 core
preflight (**4 passed**) and non-live suite (**349 passed, 2 skipped**) in a
fresh environment installed from the pinned requirements. All 45 installed
Modelito Python files matched the published-release source. Twelve new tests
use real loopback HTTP through BatLLM's adapter and connector to cover
reasoning/tool-call chunks, malformed answer fields, partial-stream failures,
and failed-request history rollback followed by recovery. Dependency
consistency, compilation and documentation checks passed. Native GUI and live
Ollama acceptance were not repeated; A3/A4 remain open.

Modelito 1.4.9 migration: a fresh public PyPI package installed into an isolated
target passed the Python 3.12 core preflight (**4 passed**) and non-live suite
(**337 passed, 2 skipped**); the import path and version were checked. No live
Ollama, native GUI or install-level packaging validation was performed.

Urgent audit repairs on 10 November 2026 fixed the prompt-history retrieve crash,
the configurator's first-run placeholder configuration, unsubstituted rule
placeholders and an invalid example in the augmented system instructions, and
the Ollama shell scripts' module path and interpreter selection. A fresh Python
3.12 environment installed from `requirements.txt` passed **337 non-live tests,
2 live tests skipped**, the four-test core preflight, the documentation check and
Pylint at **8.83/10**, including five new Homebrew generator and workflow
checks. The 17 urgent-repair regressions execute both shell scripts up to
argument parsing; 15 of them fail against the previous code. No real Ollama
operation, native GUI rehearsal or `python run_tests.py full` run was performed.

Pre-fork verification on 6 November 2026 used a fresh Python 3.12 environment
installed from `requirements.txt`, including the published Modelito 1.4.8:
**315 non-live tests passed, 2 live tests skipped**, plus the four-test core
preflight. Pylint passed at **8.84/10**; dependency consistency, compilation,
documentation and diff checks passed. The scripted v3 command and verifier ran
from a shell without `KIVY_NO_ARGS`, with **8/8 transitions verified**. No real
Ollama installation, model operation, native GUI rehearsal, or release publication
was performed during this review.

Workshop preparation now selects Python 3.12 explicitly in source-install
commands, documents coordinator/student fork targets and keeps test-owned HTTP
traffic independent of inherited proxies. Research CLI launchers prevent Kivy
from consuming their arguments, and newly built research packages exclude local
poster-capture state. Historical committed artefacts remain unchanged. See
[workshop setup](docs/CONTRIBUTING.md#workshop-forks).

The targeted A1/A2 repairs passed **314 non-live tests, 2 live tests skipped**, the four-test core preflight, Pylint **8.83/10**, compilation and documentation checks. A fresh macOS bundle selected Python **3.12.16** despite a default Python **3.15.2**; both native launchers opened successfully. Physical analyser row selection, preview changes and opening the selected save passed in source and installed-bundle checks at 800×600. Directory navigation and Refresh also passed. See [repair verification](docs/MAIN_AUDIT_2026_10_30.md#targeted-repair-verification--30-october-2026).

The [30 October main audit](docs/MAIN_AUDIT_2026_10_30.md) records results against merged application commit `b1f7d3d` and distinguishes source, live, native and installation acceptance:

- All five post-merge hosted workflows passed, including the Python 3.10–3.12 Linux/macOS/Windows CI matrix, multiplatform validation, dependency audit, research validation and Pages deployment.
- Fresh public Modelito 1.4.8 installation verified; `python run_tests.py full` passed **310 tests with no skips**, following the four-test core preflight. Live smoke used the existing Ollama service with isolated application state and left that external service running.
- Native macOS SDL2 source rehearsal passed one complete game using the shipped two-round/eight-turn length: **32 real `smollm2:latest` plays**. Save, in-app/standalone analyser, replay navigation and compatibility rejection passed through Recent Sessions. Independent traversal of **48 replay positions found zero mismatches**; a tampered control was detected.
- A test-owned Ollama server started, warmed the installed model, established ownership and stopped; the pre-existing external server remained running. No real model download, deletion or explicit unload was performed.
- Compilation, documentation validation and `pip check` passed. Maintained Pylint passed at **8.83/10** with existing warnings. Runtime dependency audit reported no known vulnerabilities at audit time.
- Isolated research experiments passed: 60 sessions, 1,080 equivalent plays, 5,000 reference cases, 1,560/1,560 injected faults detected and 180/180 serialisation controls accepted; the 206-file artefact built successfully.
- Source/platform archive generation, actual formula dependency resolution, and Apple Silicon Homebrew install/test/uninstall passed. The existing bundle installer smoke also returned success, but an additional actual-launch check **failed**: the installer selected unsupported Python 3.15.2. Homebrew GUI launch was not tested.

Earlier evidence remains in the [27 October native rehearsal](docs/NATIVE_REHEARSAL_2026_10_27.md), [26 October adversarial audit](docs/ADVERSARIAL_AUDIT_2026_10_26.md), changelog and merged pull requests. Those historical results are not substitutes for the current audit's explicit limits.

## Known limitations and pending work

- The [5 December consolidation audit](https://github.com/krahd/modelito/blob/main/docs/audits/CONSOLIDATION-2026-12-05.md) reproduced candidate consumer preflight defects F2/F3. PR #96 is merged at `883e75795b8091a0223bc6bcc25529839268add4`, with the exact tested tree and all 20 applicable PR checks successful. It validates the original loaded download endpoint before confirmation, freezes the same pair for transmission, and rejects whitespace/control characters and explicitly empty embedded ports before typed inference URL reconstruction. Native acceptance remains separate. Modelito #65 merged F1; paired PR #99 integrated the confirmation-worker regressions and development CI pin. The development desktop now accepts an independent process-level `BATLLM_INFERENCE_BACKEND=modelito` opt-in, retains the selected inference/capture policy across New Game, and does not copy histories or retained responses. Failed replacement preflight leaves the active game intact. PR #98 merged at `58e27d5688c66507dd4de4b33535212c19f72783` after all 20 applicable checks passed and its tested tree was verified. Native acceptance remains pending; ordinary defaults and pins are unchanged.
- The same audit found an inherited install-smoke cleanup defect (F4): a shell timeout can leave its descendant running after staging is removed. A Linux synthetic archive reproduced it at the plan baseline, main and PR #94; all fixture children were reaped. PR #97 is merged at `4d24ec0bfe0ef695c7ad38244fc99b605d060359` with all 19 applicable PR checks passing on the exact integrated tree. POSIX installers run in a fresh session, use file-backed output, terminate the owned group on timeout and preserve staging if group absence cannot be verified. Windows installer smoke now has a candidate fail-closed Job Object executor: the isolated wrapper joins a kill-on-close job before launching cmd.exe, and retains staging when cleanup is unverified. The native Windows exit/descendant and Job Object ABI regressions, together with all 19 PR checks (including Windows Python 3.10–3.12), passed at `9da44d5c…`. This is test-harness evidence, not installed-app acceptance or a claim of verified shutdown of arbitrary processes. This is not a sandbox for deliberately detached processes.
- Independent Linux/Python 3.12 audit baselines at `edcf9ac7…` passed **744/4 plus four core** with exact Modelito `aea074db…` and **480/268 plus four core** with actual published 1.4.9 (passed/skipped). PR #94 head `8727f018…` passed **60/2** focused launcher/packaging tests and all **19** remote checks. These historical results do not replace native first-run acceptance or the separate repair evidence.
- **Homebrew channel not yet published:** `krahd/homebrew-tap` contains no `batllm` formula and the newest repository tag is `v0.3.0`, so the README's `brew install` command cannot succeed until a `v0.3.6` tag is pushed and the publishing workflow runs. The job is restricted to `krahd/BatLLM`, now renders the formula on an Apple Silicon macOS runner, and the generator rejects wheels for other platforms or Python versions. The CI Homebrew dry-run uses the same runner and Python 3.12. On 10 November 2026 the generator rendered a syntactically valid 31-resource formula from the worktree on Apple Silicon macOS; no Homebrew install was run against it, and the workflow itself, the shared token's provider-side scope and its rotation remain unvalidated.

- **A1/A2 repaired:** bundle installers select/check Python 3.10–3.12 and smoke checks validate the installed interpreter; the analyser uses a single custom file-list layout so native row selection works. Windows/Linux native installer acceptance remains unrun.
- **A3 — small-window gameplay:** focused source candidate reserves a readable command column, gives History actions fixed height, stacks the board title and footer at narrow widths, and removes the game-state title's fixed inline font override. Source contract regressions cover 800×600, 1024×768 and wide layouts; native SDL2 readability and pointer checks remain required before closure.
- **A4 — download deadline:** management downloads check elapsed time only after an event arrives. A local delayed stream exceeded the requested total timeout. Enforce the remaining deadline during reads and add a partial-progress stall regression.
- Native first-run on Linux/Windows, Homebrew GUI gameplay/save, missing/stopped/unresponsive Ollama UI recovery, actual download/deletion, native malformed-output and damage/fatal-shot paths, exhaustive save/exit/recovery and accessibility remain acceptance work. See the audit for the exact scope.
- User configurations created by the configurator's earlier first-run behaviour may still hold an empty model, a 10-second timeout and a null context size; they are not repaired automatically. Deleting those keys from the user `config.yaml` restores the shipped defaults.
- The non-augmented system-instruction files are empty, so non-augmented games send no command grammar to the model. Whether this is intended remains to confirm.
- Saved v2 sessions do not preserve context/augmentation modes per round or authenticate per-request model identity. v2 analysis is weaker than the v3 research contract; neither authenticates a serving binary or model weights.
- Ownership receipts identify BatLLM-launched processes, not per-client model ownership within a shared server. Explicit model deletion/download controls still affect real shared resources.
- Candidate lifecycle is limited to checked HTTP loopback origins and supported private-state permissions. Internal Windows ACL/state/process components and disposable-child tests exist upstream, but public Windows lifecycle activation, actual native Ollama/application acceptance and remaining consumer parity are pending. Established-service shutdown remains deliberately unavailable where exclusive authority cannot be established.
- Console cancellation retires UI output immediately and closes its iterator when a fragment or configured read deadline returns; it does not abort a blocked provider read instantly.
- Finish the UI consistency and accessibility work in `docs/UI_UNIFICATION_PLAN_1_0.md` before 1.0 sign-off.
- Longer term: separate remaining Kivy coordination, then design the server contract for networked play before adding clients or shared repositories.

Last updated: 2026-12-08 08:40
