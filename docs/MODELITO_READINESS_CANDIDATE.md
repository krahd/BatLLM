# Modelito inventory and readiness candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

This bounded stage consumes Modelito's typed runtime inspection, inventory and
explicit model preparation. It follows the [download candidate](MODELITO_DOWNLOAD_CANDIDATE.md)
under [BatLLM #75](https://github.com/krahd/BatLLM/issues/75) and
[Modelito #27](https://github.com/krahd/modelito/issues/27), paired with
[Modelito PR #32](https://github.com/krahd/modelito/pull/32).

## Explicit selection

Published requirements remain `modelito==1.4.9`. Install the verified upstream
readiness candidate in a development environment, then select
`BATLLM_READINESS_BACKEND=modelito`. The default is `legacy`; unknown values
fail before starting an operation. A missing or incompatible candidate API
raises an explicit error, without falling back to legacy helpers.

This selector applies to manual runtime status, model inventory and explicit
model preparation. It is independent of `BATLLM_DOWNLOAD_BACKEND`, inference
selection and service lifecycle. It is never saved in user preferences.
Installation remains on its existing explicitly confirmed path. Startup and
shutdown default to legacy; the separate [lifecycle candidate](MODELITO_LIFECYCLE_CANDIDATE.md)
can select those operations independently. When lifecycle is explicitly selected,
its application-requested startup warm-up follows this captured readiness
selection. Selecting readiness alone does not change service lifecycle.

## Consumer behaviour

| Consumer | Candidate operation | Preserved application behaviour |
|---|---|---|
| Main screen: Refresh Status | Read-only `RuntimeManager.inspect` for the configured model | Reports protocol/version and model presence; installation, ownership and loaded/readiness state remain explicitly unassessed. |
| Main screen: Local Models | `RuntimeManager.list_models` | Refreshes the chooser without saving a selection. Reported remote aliases are excluded and counted. |
| Main screen: Use Selected | One `RuntimeManager.prepare` | Saves `llm.model` and `llm.last_served_model` only after successful preparation, for the latest selection at the still-current endpoint. |
| Standalone: Test Conn | Read-only `RuntimeManager.inspect` | Reports protocol verification, without claiming model readiness or writing preferences. |
| Standalone: Local Models and Console lists | `RuntimeManager.list_models` | Returns the existing list-of-name-dictionaries shape; remote aliases are excluded from these local selectors. |
| Standalone: Set / Set+Snap | Existing preference operations | Saves preferences/snapshots without introducing a warm-up. |
| Standalone: Run | Existing prompted chat operation | Retains the explicit `ping` request and response display. |

Inspection does not load a model. A present inventory entry does not establish
loaded weights, future readiness, local weight authenticity or exclusive use.
Operational inspection failures are structured results; a truthy result object
alone is never success. A failed protocol check is not treated as permission to
install or start a service.

Preparation verifies the endpoint's native protocol and current inventory,
then makes one no-prompt warm-up request with `keep_alive: "30m"` and
`stream: false`. Missing, ambiguous or reported remote/cloud aliases fail
before warm-up. Preparation neither downloads a missing model nor unloads
another model. A previous inventory refresh cannot substitute for preparation's
fresh checks.

## Targets, timeouts and asynchronous work

The main selection freezes model, endpoint, backend and resolved model timeout
before its worker is queued. Both interfaces capture inventory targets before
queuing work. Endpoint changes or newer operations retire obsolete callbacks;
preparing an earlier endpoint cannot save a model for the new endpoint.
Changed targets and failed inventory refreshes clear cached model choices.
Obsolete inventory cannot reopen a picker or remain a selection for a different
endpoint. Status callbacks also retain the configured model they inspected.

Candidate endpoints validate the original configuration before legacy URL or
port normalisation can discard credentials, query strings or invalid values.
HTTP(S) endpoint prefixes and separately configured ports are retained. A
reachable remote Ollama endpoint does not require a local CLI for these
candidate operations.

Preparation uses the existing request-timeout precedence: per-model override,
global override, common-model default, then the 120-second fallback. The chosen
budget covers protocol verification, inventory and warm-up together. Read-only
inspection and inventory default to five seconds. The separate startup
`warmup_timeout` and legacy startup polling are unchanged.

A new main-screen selection cancels the previous candidate's client wait and
retires its callbacks. Headless callers can supply the upstream cancellation
token. Client cancellation does not prove that the server stopped preparing a
model. Timeout/cancellation produces no successful selection save, no automatic
retry and no compensating unload or deletion.

## Explicit headless access

The service facade exposes the same candidate mapping without introducing HTTP
or SDK calls in BatLLM:

```python
from llm import service

endpoint = service.candidate_readiness_endpoint("http://localhost", 11434)
inspection = service.inspect_runtime(
    "smollm2", endpoint=endpoint, timeout=5, backend="modelito"
)
if inspection.failure is None and inspection.verified_runtime is True:
    prepared = service.prepare_model(
        "smollm2", endpoint=endpoint, timeout=35, backend="modelito"
    )
```

The caller owns the decision to prepare and any preference writes. Existing
`inspect_service_state`, `list_local_models`, `preload_model` and lifecycle
helpers retain their published compatibility behaviour.

## Verification and remaining gates

`src/tests/test_modelito_readiness_candidate.py` exercises typed injection and
real disposable HTTP endpoints through the service and both management
interfaces. It covers exact no-prompt preparation, failure without preference
changes, endpoint/model/timeout capture, stale callbacks, remote/ambiguous
inventory, fresh presence checks, blocked-read deadlines and cancellation.
Existing management tests and the actual published dependency baseline remain
separate compatibility gates. No real model load, native GUI rehearsal or
service lifecycle operation is established by these fixtures.

This is a candidate delegation stage. Default production helpers and the
remaining SDK/process mechanisms have not been removed. Release activation
must deliberately update both dependency pins, remove replaced legacy
implementations and temporary selectors, and verify the combined consumer
paths. Native acceptance and the installation/lifecycle stages remain open.
