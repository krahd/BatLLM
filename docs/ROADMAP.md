> ![BatLLM logo](./images/logo-small.png) **[Project](../README.md) · [Documentation](README.md) · [Status](../STATUS.md) · [1.0 Criteria](RELEASE_CRITERIA_1_0.md) · [Contributing](CONTRIBUTING.md)**

# Roadmap

BatLLM's current priority is a stable local desktop release. The core game, saved-session analysis, deterministic replay helpers, local Ollama integration, cross-platform launchers, and research runtime already exist. The remaining 1.0 work is release hardening rather than a new game design.

Version 2.0 is the planned architectural change towards networked play and additional clients.

## 1.0: stable local desktop release

### Goals

- Make first-run setup understandable for non-specialist users.
- Make gameplay and analysis feel like one coherent application.
- Preserve deterministic game, session, and replay behaviour.
- Release with defensible cross-platform and packaging validation.

### Remaining work

- Consolidate reusable model infrastructure in Modelito using the sequence below.
- Complete native first-run testing on macOS, Linux, and Windows.
- Finish the interface-consistency work in [UI_UNIFICATION_PLAN_1_0.md](UI_UNIFICATION_PLAN_1_0.md).
- Improve recovery and messages for missing, stopped, slow, or non-responsive Ollama states.
- Validate native release-bundle launchers and the shared platform user-directory behaviour.
- Complete install-level Apple Silicon Homebrew validation.
- Continue testing malformed model output, timeouts, save/load compatibility, and analyzer edge cases.
- Sign off the [1.0 release criteria](RELEASE_CRITERIA_1_0.md) and [first-run checklist](FIRST_RUN_RELEASE_CHECKLIST.md).

### Modelito consolidation

The detailed contract and acceptance evidence belong in [Modelito PR #28](https://github.com/krahd/modelito/pull/28). [Modelito #27](https://github.com/krahd/modelito/issues/27) tracks upstream implementation; [BatLLM #75](https://github.com/krahd/BatLLM/issues/75) tracks this consumer migration. The integration branch has completed the code migration. The remaining adoption gates are the published package resource, platform acceptance and workshop synchronisation. See the [current integration contract](MODELITO_INTEGRATION.md).

1. Inventory current callers and contracts, then deliver typed native non-streaming Ollama inference through the existing Modelito interface into BatLLM (plan units 0, 1, 2a and 5a). Preserve supported request text/roles; reject unsupported semantic input explicitly. Keep answer, optional provider-exposed reasoning and completion metadata separate, and pass only eligible completed answers to the existing command parser.
2. Consolidate management operations incrementally (units 3 and 5b): downloads first, including A4's stalled-read deadline; then inventory/readiness, lifecycle/ownership and installation. Migrate the main configuration screen, standalone configurator and headless paths. Remove each old implementation only after its Modelito replacement is verified; retain application preferences, consent and UI.
3. Complete streaming/generate and consumer compatibility (unit 2b), then verify the Modelito release and update both BatLLM dependency pins (unit 6). Synchronise the workshop BatLLM fork against the verified published dependency. Experimental editable checkouts remain confined to integration development.
4. Complete technical resource assessment, model-selection guidance and non-technical onboarding (units 4 and 7). Ordinary supported installation should require neither terminal commands nor preinstalled Python. Verify clean installation, model setup/recovery, gameplay, save/analysis and upgrade on each supported platform. These remain 1.0 acceptance requirements without blocking the initial inference migration.
5. Complete live desktop acceptance of the OpenAI Responses provider. The desktop settings, consent and gameplay route are implemented. Open a Modelito workshop fork only after the consolidated local interfaces and BatLLM integration are stable; additional hosted providers need not delay it. Keep one canonical library and no separate workshop package.

Preserve both experimental flags (shared/independent histories and augmentation on/off), current prompts, session/game/round/turn semantics, cancellation rollback and command normalisation. Modelito's one-attempt contract must coexist with explicit BatLLM retry policy: Ollama desktop play retries a timeout once, hosted desktop play makes one attempt, and research defaults to two attempts and retries broader exceptions. Changing either policy requires a documented behavioural decision. Exact answer capture must not silently change existing history or parsing behaviour.

Reasoning, provider outcomes and per-attempt evidence must use a deliberately versioned recording extension or separate diagnostics, with old v2/v3 records still readable and historical artefacts unchanged. Preserve redacted/hashed retention modes. The original classroom failure remains undiagnosed until an actual failing response is captured; fixtures establish interface handling without claiming that incident was reproduced.

### Not in scope for 1.0

- client-server migration;
- networked play;
- web clients;
- central prompt or game repositories; and
- single-player or NPC modes.

## 2.0: networked play architecture

### Goals

- Move from a desktop-only process to a service-backed platform.
- Support remote human-vs-human play without losing deterministic replay.
- Make the game engine usable by desktop and web clients.

### Planned sequence

1. Separate remaining game/session coordination from Kivy-bound UI code.
2. Define a versioned server contract for game creation, prompt submission, turn execution, session storage, and replay retrieval.
3. Preserve state-transition tests and schema compatibility during the split.
4. Implement networked desktop play.
5. Add a web client after the server and desktop behaviours agree.
6. Consider shared prompt and game repositories only after authentication, moderation, provenance, and versioning are designed.

The server contract comes before new clients. Shared repositories are optional later 2.x work, not a prerequisite for networked play.
