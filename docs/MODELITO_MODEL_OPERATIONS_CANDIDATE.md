# Explicit Modelito model operations candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

This stage delegates confirmed installed-model mutations to Modelito's verified
[unload and deletion contracts](https://github.com/krahd/modelito/blob/956e05c68a30c89cd703bed36ec54d74e4010e28/docs/RUNTIME-READINESS.md).
Select `BATLLM_MODEL_OPERATIONS_BACKEND=modelito` in a development environment
with the exact candidate installed. The default remains `legacy` for published
Modelito 1.4.9; missing candidate capabilities fail without legacy fallback.

The main settings screen's Delete action and standalone Local Models panel's
Stop and Delete actions use one shared confirmation flow. A read-only
inspection captures the installed tag, reported digest and configured endpoint
before confirmation. The application displays that exact target and shared-use
warning. Superseded selections, endpoint changes, or cancelled dialogs cannot
send a mutation; overlapping confirmations on the same panel are refused while
verification is pending; confirmed workers never retarget to another endpoint. Stale
completion callbacks cannot write preferences or refresh a different selection.
Main-screen timeout overrides are removed only after verified deletion.

The headless `llm.model_operations` functions expose the same explicit
`prepare_mutation`, `execute_mutation` and read-only `running_models` boundaries.
Execution requires literal `confirm_shared=True`; no CLI, SDK or HTTP code is
implemented in this application candidate. Modelito rechecks identity and
observes absence; a running target or digest alias prevents deletion. Unloading
is a separate explicit operation. These observations neither establish exclusive
use, atomicity nor reclaimed disk bytes. Client errors or timeouts do not prove
that a delivered mutation was cancelled.

The typed main readiness status can additionally select running-model inventory
when both readiness and model operations use their explicit Modelito selectors.
It preserves endpoint prefixes and reports unavailable inventory as unknown,
not an empty running list. The ordinary status path remains unchanged. Existing ordinary dependency pins
and legacy code are unchanged. Candidate fixtures and CI are separate from
native Ollama/GUI acceptance and actual legacy removal.
