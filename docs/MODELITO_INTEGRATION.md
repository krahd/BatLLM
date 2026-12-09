# Local Modelito integration

This branch uses the published Modelito 1.5.2 wheel in ordinary installations, Homebrew resolution and frozen builds. The wheel digest is recorded in [the packaging lock](../packaging/frozen/requirements-modelito.txt). The Homebrew generator checks downloaded resource bytes against PyPI metadata and requires the Modelito resource to match the verified wheel lock before rendering a formula. The Homebrew formula test and platform installer smoke share the installed-dependency probe; the source bundle requires an isolated virtual environment, while Homebrew retains its standard brewed-Python site-package access. Both require Modelito itself to be installed inside the expected virtual environment and check the exact Modelito pin and import provenance, a nonempty timeout catalogue, and dependency consistency. These checks do not perform inference. Platform bundles also carry the same verified Modelito wheel lock; the installers reinstall that exact hash-checked binary wheel before resolving the ordinary dependencies. The generator rejects disagreement between the lock and the runtime pin. The previously released BatLLM packages retain their own dependency pins.

Desktop, research, the standalone conversation CLI and the configurator use typed inference. Completed answers alone enter game parsing and conversation history. Desktop strips surrounding whitespace and research keeps the exact answer. An Ollama desktop timeout can trigger one retry. An OpenAI desktop move uses the typed Responses client, one explicit confirmation and one attempt. Research retains its explicit attempt limit and privacy profiles. The console captures the endpoint and request settings before scheduling generation, displays provisional answer fragments, checks the terminal response and closes the stream on cancellation or configuration replacement. A retired request cannot send its prompt to a replacement endpoint; cancellation does not establish that an already-started server request stopped. Readable reasoning is opt-in. Session formats remain v2 and v3.

The two management interfaces and CLI use the same endpoint checks. BatLLM freezes the raw configuration and consent target before asynchronous work. Modelito owns protocol validation, inventory, preparation, downloads, local process provenance, installation plans and verified mutations. Only an eligible local origin may start a service or initiate setup. An externally running service can be used without a local CLI. The curated catalogue and endpoint-reported installed inventory are requested separately. Existing legacy backend environment selections must be removed. The default needs no selector.

## Timeouts

The BatLLM download catalogue estimates a model's request time from its family and parameter size. Modelito estimates from input tokens and concurrency. These measurements use 2,048 tokens and one request for the Modelito columns. All values are seconds.

| Model and size | BatLLM catalogue | Modelito source and published 1.5.1 wheel | Modelito published 1.5.0 wheel |
| --- | ---: | ---: | ---: |
| smollm2:latest, 1.7B | 50 | 30 | 15 |
| llama-2-70b, 70B | 210 | 96 | 15 |
| qwen3:30b, 30B | 150 | 30 | 15 |

The 1.5.0 wheel omits Modelito’s tracked JSON resource and uses its built-in fallback. BatLLM retains its own catalogue and request-timeout precedence. The frozen test checks both resources independently. Upstream packaging verification compares the installed JSON with the source. The public 1.5.1 sdist and wheel both contain the source catalogue. [Upstream fix](https://github.com/krahd/modelito/pull/96)

## Acceptance

The ordinary CI matrix uses the pinned public wheel. Additional jobs compare the installed package to release source, exercise private native Linux and Windows runtimes, and build the game, analyser and helper on each supported platform. The frozen graphical fixture uses a disposable loopback server. Separate native acceptance jobs use a real model for desktop and research inference, save and analyser tests. The platform installer test opens an earlier v2 session and compares the previous user profile byte for byte. Actual model play, clean-machine installation, upgrades, platform trust and workshop integration are tracked separately. [Project status](../STATUS.md) · [First-run checks](FIRST_RUN_RELEASE_CHECKLIST.md)
