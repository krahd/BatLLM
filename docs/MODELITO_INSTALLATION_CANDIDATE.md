# Modelito installation candidate

Select `BATLLM_INSTALLATION_BACKEND=modelito` with the exact candidate from [Modelito #36](https://github.com/krahd/modelito/pull/36). Published 1.4.9 and legacy defaults remain unchanged. The main Ollama configuration screen and the standalone configurator share a setup interaction.

Discovery does not execute the executable. A plan identifies official instructions and an awaiting-user outcome, not an installed service. The user may open the official instructions, complete any installer interaction independently, then inspect again. Explicit Verify CLI runs the captured candidate's version probe through Modelito; this is version evidence, not signature verification, server readiness or permission to launch. Remote endpoints cannot become local-installation successes. The interaction rejects stale actions and results after endpoint or owner changes.

Headless equivalents (with the checkout's `src` on PYTHONPATH):

```sh
python -m llm.service install --installation-backend modelito
python -m llm.service inspect-installation --installation-backend modelito
python -m llm.service verify-installation --installation-backend modelito --executable /path/to/ollama
```

Exit 2 denotes awaiting user or candidate found; 0 denotes verified evidence; 1 denotes unsuccessful or unsupported evidence. The install command may take `--reinstall` to request update guidance. The candidate never executes an installer or opens a browser from the headless helper. Legacy behaviour remains available independently.

Native setup, platform signature/installer acceptance, lifecycle executable consistency, release activation and actual legacy removal are not established by fixture or CI tests.
