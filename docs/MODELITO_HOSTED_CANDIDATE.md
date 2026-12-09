# Explicit hosted Modelito research candidate

This document records the earlier headless candidate. For current desktop controls, see [Playing through OpenAI](USER_GUIDE.md#playing-through-openai).

This bounded unit-8 consumer uses Modelito's explicit OpenAI Responses Client
([upstream #44](https://github.com/krahd/modelito/pull/44)) in the existing
BatLLM headless research runtime. It is not a desktop cloud selector or an
ordinary installation feature. Public Modelito 1.4.9 remains pinned.

## Explicit programmatic selection

```python
from llm.chat import Client
from game.research_runtime import InvocationPolicy, MediatedGameRuntime

# Only after informed participant consent; obtain the key independently.
client = Client.for_openai_responses(
    model=chosen_exact_model, api_key=credential, timeout=30,
    max_output_tokens=256, consent=True,
)
runtime = MediatedGameRuntime(
    client=client, initial_state=initial_state, rules=rules,
    policy=InvocationPolicy(**client.hosted_invocation),
)
```

Consent covers sending prompts, history and (if augmentation is enabled) game
state to the hosted provider, possible charges for input and output, and
provider retention. The output token budget is not a monetary or input-token
limit. Consent is not inferred from environment variables, preferences, or
the presence of a credential. The application does not persist the API key
or consent flag in configuration or session records. The caller owns informed
participant consent and credential resolution.

This deliberately narrow hosted candidate requires one attempt per play,
an explicit positive output budget and timeout, and `store=False`. It does
not translate Ollama settings or allow a different model, endpoint, storage
policy or retry count. This is a new hosted-only policy, not a change to
existing local desktop/research retry behaviour. The deadline is recorded
as application invocation metadata, and passed separately to Modelito.
The provider may retain data despite the store control. Redacted and hashed
exports do not redact what is transmitted; optional reasoning and diagnostic
capture remain forbidden in those profiles.

The request uses Modelito's native typed path; no automatic provider selection,
fallback, tool execution, raw capture or continuation is allowed. Only completed
answer text reaches the existing parser. A non-answer/failed request rolls back
the appended prompt under the existing research policy. The standard v3 schema
remains unchanged; its trace is application-level evidence, not proof of
provider execution. Hosted desktop/GUI selection, pricing display, a cumulative
spending limit, and native paid acceptance are not implemented here.

Tests use a disposable loopback fixture replacing the upstream transport
destination **only in tests**, with a fake credential; no paid call is made.
The exact candidate source is pinned only in candidate CI. Ordinary published
dependencies remain unchanged.
