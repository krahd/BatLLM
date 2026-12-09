# Modelito installation candidate

> Historical implementation notes. For current defaults, supported settings and release gates, see the [local Modelito integration](MODELITO_INTEGRATION.md).

Select `BATLLM_INSTALLATION_BACKEND=modelito` with the exact candidate from [Modelito #36](https://github.com/krahd/modelito/pull/36). Published 1.4.9 and legacy defaults remain unchanged. The main Ollama configuration screen and the standalone configurator share a setup interaction. When the installation candidate is selected independently of the lifecycle backend, the missing-Ollama startup confirmation opens the same configuration-screen setup, rather than the legacy installer. The captured selection and endpoint must remain current; repeated confirmation cannot open another setup. Leaving the screen or quitting retires the plan. Startup checks endpoint reachability before requiring a local CLI. An unavailable remote endpoint cannot prompt local installation or startup. The startup confirmations for both installation selections and for legacy lifecycle startup are single-use and expire if the configuration destination, endpoint, either selection or application lifetime changes. Late legacy startup observations are discarded under the same context check. These guards do not establish service-level process ownership or cleanup. After an OS step, explicitly verify the CLI and use the existing Start action; verification alone does not start a server.

Discovery does not execute the executable. A plan identifies official instructions and an awaiting-user outcome, not an installed service. The user may open the official instructions, complete any installer interaction independently, then inspect again. Explicit Verify CLI runs the captured candidate's version probe through Modelito; this is version evidence, not signature verification, server readiness or permission to launch. Remote endpoints cannot become local-installation successes. The interaction rejects stale actions and results after endpoint or owner changes.

With the integrated Modelito #71 candidate, the same setup dialog also permits an optional exact-release check: open the official instructions, leave the dialog open while completing the OS step, enter the exact discovered CLI path and stable release version, and explicitly confirm completion. The original local plan is retained, and the upstream resume operation rechecks it and the observed executable/version. This is not installer execution, artifact/signature verification or a server-readiness claim. Earlier candidate APIs retain the original discovery/verification interaction. The headless helper retains its existing generic verification path.

The explicit CLI verification and exact-release resume each make one bounded probe (60 seconds on macOS, 15 seconds on other platforms); callers of the candidate Python bridge may supply their own explicit timeout. The real Intel macOS cold CLI check in Modelito #74 timed out at 15 seconds and passed with the 60-second budget. These budgets do not imply a retry or verify server readiness.

The optional staged-distribution check accepts an absolute path to the exact platform asset and the selected stable release. Only the explicit check button fetches official release metadata and hashes the local file through Modelito. The dialog retains the original plan and separates the observed file digest from CLI version evidence, OS signatures and server readiness. The check itself never downloads, extracts or launches an installer. Cancel retires the queued check and requests cancellation of a running check; stale results are not displayed.

With the newer explicit download API, the same dialog accepts an unused absolute
official asset path and an explicit whole-MiB ceiling. Clicking **Download exact
release (no install)** approves that exact release, path and maximum size
(1 MiB = 1,048,576 bytes). Modelito owns metadata, transport, size/digest,
exclusive publication and cancellation; the UI displays observed byte progress
and the returned staged digest, not an installation or OS-signature result.
The existing explicit OS step and exact-version resume remain separate. Closing
or superseding the setup cancels its pending operation. Screen departure and
configurator client replacement invalidate the plan directly; while a file
operation is outstanding the UI clock also checks context independently of
download progress, so a stalled metadata request can be cancelled. This does not select
a release automatically or run an installer; native GUI acceptance remains open.

On a matching Windows plan, the optional **Verify & open signed Windows installer**
button requires a successful observation of the exact selected path and release
in the same dialog, then separate affirmative consent. Modelito revalidates
the official file, signature and native launch identity at handoff; BatLLM
does not invoke a shell or implement installer execution. No automatic handoff
on macOS or Linux. The original plan remains awaiting user; the OS step and
exact-version resume are still separate. One handoff attempt per dialog, even
on ambiguous failure. The generic CLI check is disabled after handoff, including ambiguous failure.
The selected release is frozen for the subsequent resume;
a different release requires a new setup. Cancellation requests retirement but cannot undo a
native OS step that has already begun. No native installer is executed by the
offline regression suite. Ordinary pins and defaults are unchanged.

Headless equivalents (with the checkout's `src` on PYTHONPATH):

```sh
python -m llm.service install --installation-backend modelito
python -m llm.service inspect-installation --installation-backend modelito
python -m llm.service verify-installation --installation-backend modelito --executable /path/to/ollama
```

Exit 2 denotes awaiting user or candidate found; 0 denotes verified evidence; 1 denotes unsuccessful or unsupported evidence. The install command may take `--reinstall` to request update guidance. The candidate never executes an installer or opens a browser from the headless helper. Legacy behaviour remains available independently.

Native setup, platform signature/installer acceptance, lifecycle executable consistency, release activation and actual legacy removal are not established by fixture or CI tests.
