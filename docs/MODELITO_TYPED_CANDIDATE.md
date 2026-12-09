# Typed Modelito inference candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

This is a development opt-in for the first paired inference stage of
[Modelito consolidation](ROADMAP.md#modelito-consolidation), tracked in
[BatLLM #75](https://github.com/krahd/BatLLM/issues/75) and
[Modelito #27](https://github.com/krahd/modelito/issues/27). The upstream
implementation is [Modelito PR #29](https://github.com/krahd/modelito/pull/29).
Ordinary installations retain published `modelito==1.4.9` and legacy selection.
The candidate API is identified by its source revision, not its unchanged
package version. No public package publication is implied.

## Selection and ownership

Install the explicitly selected Modelito candidate into a development
environment before enabling typed inference. CI checks the exact upstream
revision declared in `.github/workflows/ci.yml`; its separate ordinary matrix
continues to install the published requirements.

```python
from game.ollama_connector import OllamaConnector
from game.research_runtime import ModelitoChatClient

desktop = OllamaConnector(typed_inference=True)
research_client = ModelitoChatClient(typed_inference=True)
```

Both flags default to false. For a development desktop launch, set
`BATLLM_INFERENCE_BACKEND=modelito` in the process environment. The default is
`legacy`; unknown values and an unavailable candidate API fail explicitly.
This is independent of the management selectors, is not persisted in user
preferences and does not enable diagnostic capture. The board retains its
selected inference and capture policy across manual and completed-game
restarts, with a fresh connector, client and histories. A failed replacement
preflight does not retire the active game. Explicitly injected connectors
retain their selected flags as well.

No configuration file, provider choice, prompt or game mode is changed by
these constructors. Console streaming retains its established route; the
candidate refuses typed streaming. Ordinary desktop activation remains gated
on native acceptance and a verified release.

Modelito owns native protocol validation, settings, transport, completion
metadata and one generation attempt. BatLLM owns prompt/history construction,
attempt policy, command eligibility/grammar, cancellation, consent and exports.
The shared adapter preserves original typed message/settings inputs for strict
validation and rejects unsupported endpoint components before inference.
Reverse-proxy path prefixes and the existing `max_tokens` setting are preserved.

## Response and diagnostics

The typed path returns Modelito's Response from the same request. Only a
completed, nonempty answer reaches the existing command parser. Reasoning,
partial output, tool requests, unknown completion and incomplete outcomes
cannot execute a game action. Prose in the answer remains prose even when a
separate reasoning field contains a valid command.

The desktop continues to trim answer whitespace for its history/parser view;
research history retains exact answer text. Desktop retries timeouts once,
while research retains its default two attempts for any invocation exception.
Modelito does not add hidden retries. The two experimental flags and all
session/game/round/turn behaviour remain unchanged.

Optional constructor flags `capture_reasoning=True` and
`capture_diagnostics=True` have different meanings. Readable capture exposes
provider-declared reasoning in the returned typed Response. Diagnostic capture
retains that response in `client.last_response` until the next request, which
clears it before work starts. Each requires explicit typed inference and an
actual boolean. Neither persists records or enables UI display.

Research runtimes using the application-owned clients reject readable capture,
diagnostic retention or previously retained diagnostics under redacted/hashed
privacy profiles before inference. Full-profile capture requires explicit
selection. Gameplay necessarily uses answer text in memory; these controls
govern optional diagnostic exposure, not erasure of process memory.

Raw capture and native continuation are not enabled by this application path.
Session-v2 and research-v3 export schemas are unchanged. A future persisted
diagnostic record requires its own version, linkage and retention policy; the
latest in-memory response is not a per-attempt history.

## Verification and remaining gates

`src/tests/test_typed_modelito_integration.py` sends real Modelito HTTP requests
to disposable native-protocol fixtures. It exercises actual desktop/research
paths, parser/state changes, all four context/augmentation combinations, all
research privacy profiles, retries, rollback and old export verification.
Candidate-only checks skip on published 1.4.9; the separate candidate CI job
asserts that the intended capability is present before running the full suite.

Current counts and commands are recorded in [STATUS.md](../STATUS.md). These
fixtures establish deterministic protocol/application behaviour. Live Ollama,
native GUI and release acceptance remain distinct gates. The historical
classroom failure remains unexplained without its own request/response evidence.

The next paired management stage starts with deadline/cancellation-safe
downloads. This inference change does not remove BatLLM's management code or
resolve its default download deadline defect. Dependency activation, duplicate
management removal and workshop synchronisation follow verified upstream work.

## Native paired-consumer candidate

The branch-gated Linux paired-consumer candidate reuses the exact Modelito #79 wheel and upstream authenticated official-distribution/private owned-runtime helpers. It requires real typed desktop connector/parser and research gameplay/v3 verification, separate observed reasoning, one application attempt each, pinned local model digest and private-store identity. This is a candidate acceptance harness, not a native GUI, clean-machine installer or upgrade result; exact-head execution remains pending.

The dedicated public hosted Linux PR workflow is restricted to the explicitly selected same-repository branch. It uses a disposable store and exact official Ollama archive, imports the exact installed Modelito wheel, and reports only content-free observations. The desktop path is connector plus parser, not a rendered board. The research path is an actual play and independently verified v3 session. Invalid game commands may be valid provider answers; the test checks parser fidelity, not model obedience. No reasoning or answer text is included in the evidence report.
