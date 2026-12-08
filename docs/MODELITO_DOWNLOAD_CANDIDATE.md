# Modelito download candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

This is the paired downloads-first stage of
[Modelito consolidation](ROADMAP.md#modelito-consolidation), tracked in
[BatLLM #75](https://github.com/krahd/BatLLM/issues/75). Its upstream operation is
[Modelito PR #30](https://github.com/krahd/modelito/pull/30), stacked on the
[typed inference candidate](MODELITO_TYPED_CANDIDATE.md).

The public dependency remains `modelito==1.4.9`. The legacy download path is
still the ordinary default; the candidate requires an explicit development
selection and the verified upstream source. This does not close default A4 or
claim that duplicated management code has already been removed.

## Development selection

Install the Modelito candidate identified by `.github/workflows/ci.yml` into the
development environment. Select `BATLLM_DOWNLOAD_BACKEND=modelito` for candidate
downloads; `legacy` is the default. Unknown values fail explicitly. The setting
applies only to downloads, does not change inference/provider selection and is
not written to preferences. The service also accepts a `backend` keyword for
explicit callers and tests. A missing candidate API raises an error without
falling back to the legacy SDK implementation.

The main model screen and standalone configurator share this selection and
application mapping. The candidate delegates transport, timeout, cancellation
and inventory verification to `modelito.runtime.RuntimeManager`. BatLLM adds
no download HTTP, SDK or subprocess implementation.

## Confirmation and progress

Both interfaces capture the model, backend and endpoint before displaying
confirmation. A subsequent configuration change, replacement configurator
client or delayed worker cannot redirect that operation. Confirmation and
completion identify the target. Main-screen completion refreshes inventory
only if the current selected endpoint still matches.

Progress reports a provider status and optional byte counts for one layer.
Unknown totals remain unknown; a layer percentage is not shown as the total
model download percentage. Iterator exhaustion is not success: the candidate
requires Modelito's verified terminal event from the same endpoint.

Inventory presence does not prove local weights. If the terminal entry reports
`remote_model` or `remote_host`, this bounded application candidate rejects it
before displaying successful completion. It sends no inference request, makes
no alternate request and does not delete any registered model. Informed hosted
selection and retention remain a separate later feature.

## Cancellation and recovery

During a candidate download the existing Download/Pull control becomes Cancel.
Cancellation interrupts the client transport, retires queued callbacks from
that operation and leaves the interface responsive. It cannot establish whether
Ollama stopped downloading; the interface reports that the server's status is
unknown. A completed model is not automatically deleted or unloaded.

Once verified terminal completion reaches the interface, cancellation is
retired. An operation generation check prevents stale progress/error/completion
callbacks from altering a cancelled or subsequent operation. Both interfaces
retain their existing thread/UI boundary and confirmation policy.

After an ambiguous timeout or cancellation, inspect inventory before explicitly
trying again. Modelito performs no automatic retry or provider/endpoint switch.
The original finite total budget includes stalled partial reads and terminal
inventory verification.

## Validation and removal gate

`src/tests/test_modelito_download_candidate.py` uses disposable loopback native
servers through both management paths. It covers verified completion, missing
inventory, stalled reads, active cancellation, remote aliases, endpoint changes
before workers start, malformed raw configuration and stale callbacks. The
full combined inference/download/streaming suite and the actual published dependency
baseline are recorded in [STATUS.md](../STATUS.md).

CI installs an exact upstream candidate on Linux/macOS/Windows and asserts the
required runtime metadata API before testing; candidate-only skips cannot stand
in for that check. Ordinary dependency jobs retain the published requirements.
No native GUI or actual model download acceptance is claimed by these fixtures.

After a verified public Modelito release, one explicit migration must update
runtime/Homebrew pins, activate the Modelito path, remove
`_legacy_download_model_progress` and the temporary backend selector, rerun both
interfaces and document the removed production SDK call sites. Other SDK uses
remain until their own inventory/readiness/lifecycle operations have migrated.
