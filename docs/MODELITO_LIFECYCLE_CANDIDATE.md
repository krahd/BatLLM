# Modelito lifecycle candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

BatLLM can explicitly delegate local Ollama lifecycle operations to the candidate
`modelito.runtime.RuntimeManager` interface. Published requirements and normal
application defaults remain on Modelito 1.4.9. This development path does not
complete the public release, native acceptance or duplicate-removal gates.

## Selection and scope

With a compatible Modelito lifecycle candidate installed, select the operation
backend before starting BatLLM:

```bash
export BATLLM_LIFECYCLE_BACKEND=modelito
python run_batllm.py
```

`legacy` is the default. Unknown values and missing candidate APIs fail
explicitly; no fallback is attempted. Selection is not written to preferences.
The lifecycle selector does not change inference, downloads or readiness.

The headless helper and existing shell launchers share this selection. An
explicit helper argument overrides the lifecycle environment selection:

```bash
PYTHONPATH=src python -m llm.service start --lifecycle-backend modelito
PYTHONPATH=src python -m llm.service stop --lifecycle-backend modelito
```

The existing `--config`, `--warmup-timeout` and `--verbose` arguments retain
their meanings. Installation remains a separate, explicitly confirmed action.

## Application behaviour

| Surface | Candidate behaviour | Retained application policy |
| --- | --- | --- |
| Application startup | Read-only direct lifecycle inspection before any launch | An already verified running endpoint is not warmed; an unavailable supported local endpoint follows the auto-start preference or a confirmation. Installation requires its separate confirmation. |
| Main screen: Start Ollama | Typed start or attach, followed by application-requested preparation | Captures endpoint, preferred model, readiness backend, timeouts and preference destination before queuing. |
| Main screen: Stop Ollama | Displays the typed shutdown assessment | Preserved services and unknown authority are never labelled as stopped. |
| Application quit | Cancels pending candidate startup; assesses shutdown only when the existing exit preference requests it | Reports preservation or uncertainty without claiming successful termination. |
| Standalone service adapter: `stop(None)` | Returns the actual service disposition and a corresponding `ok` value | Preserved or unknown outcomes return `ok: false`. |
| Standalone visible Stop | Existing confirmed model unload | This action selects a model and does not stop the server. It is outside the lifecycle selector. |
| Standalone Console Stop | Existing cancellation of console output | Does not unload a model or stop a server. |
| Helper CLI and shell launchers | Use the same application mapping | Preserve explicit configuration and warm-up policy; service preservation is not an exit-code success. |

Startup inspection uses the library's `RuntimeManager.inspect_lifecycle` direct
local probe. General
readiness inspection remains independent; an ambient HTTP proxy cannot supply
the evidence used to skip local startup. Protocol observations and ownership
capability failures remain separate.

## Warm-up and preferences

`RuntimeManager.start` starts or attaches to a service without loading,
downloading or selecting a model. BatLLM then applies its existing startup
policy: use `llm.last_served_model` when set, otherwise `llm.model`.

The service startup budget uses `llm.warmup_timeout`, with the existing
30-second default or an explicit helper override. Model preparation has its
separate request budget: model-specific override, global override, common-model
default, then the generic default. These remain two operations and two budgets.

Preparation follows the captured `BATLLM_READINESS_BACKEND` selection. Its
default `legacy` path retains the existing preload helper. When explicitly
set to `modelito`, preparation uses the typed, no-prompt readiness operation
described in [the readiness contract](MODELITO_READINESS_CANDIDATE.md). A missing
preparation API fails preflight before a service can be launched.

No preparation occurs when the configured preferred model is empty. Successful
preparation may save `last_served_model`; startup does not replace `llm.model`.
Only the current operation can persist, after checking the captured endpoint,
model selection, configuration destination and backend selection. Superseded,
cancelled or failed work cannot save a selection. Changed targets retire old
confirmation callbacks.

A preparation failure leaves an established service running. Missing models
require the separate confirmed Download Model action. BatLLM never responds to
failed preparation by downloading, retrying or terminating a shared service.

## Provenance, shutdown and cancellation

The application passes `application_id="batllm"` and an explicit absolute
`modelito-runtime` child directory under its existing user-state location.
Modelito creates and validates its own private state. BatLLM neither migrates
legacy receipts nor adds process, socket, locking or permission mechanisms.

An endpoint-bound launch receipt records provenance. It does not establish
exclusive use of a server. This bounded candidate therefore never signals an
established service, including one with a matching receipt. The possible stop
results are `already_stopped`, `external_left_running`, `ownership_unknown`,
`failed` and `cancelled`. Only `already_stopped` maps to CLI exit code 0;
preserved or unknown outcomes use 2, failure uses 1 and cancellation uses 130.

Modelito may clean up only the new child of an unsuccessful or cancelled
startup, using a separate three-second cleanup budget. BatLLM preserves the
reported `not_needed`, `stopped` or `unknown` cleanup outcome. A pending operation
is cancelled when superseded or when the application exits, and stale callbacks
cannot update preferences. On exit, the application retains worker handles and
waits under one four-second budget for pending candidate cleanup, including
work started from the main configuration screen. If workers remain active,
the application reports unverified cleanup rather than claiming termination.

Cancellation of typed preparation interrupts the client wait but does not prove
server-side preparation stopped. When readiness remains `legacy`, its existing
request deadline bounds the blocked call; cancellation retires its eventual
result. Neither case triggers service shutdown.

## Capability boundaries and verification

Process operations require an HTTP loopback origin: a numeric loopback address
or checked literal `localhost`, without a proxy path or TLS. Remote services
remain eligible for the separate read-only/readiness interfaces but cannot be
started or stopped through this candidate.

Private lifecycle state initially requires the library's POSIX capability.
Windows returns a recoverable unsupported-permissions result until its ACL
capability and native validation exist. The application reports external
management as the recovery path; it does not select the legacy implementation
on the user's behalf.

`src/tests/test_modelito_lifecycle_candidate.py` covers the application mapping,
both management paths, CLI outcomes, consent, frozen targets, preference guards,
cleanup reporting and selector independence. Real loopback fixtures exercise
native attachment, preparation, stalled reads, cancellation and preservation of
the external fixture server. They do not establish native executable launch,
GUI acceptance, installer behaviour or authority to stop shared services.

The published 1.4.9 baseline and legacy source remain until a verified public
Modelito release and deliberate activation/removal change. Native process and
platform acceptance remain separate gates.
