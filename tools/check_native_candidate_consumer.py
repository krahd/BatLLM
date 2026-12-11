"""Explicit native paired-consumer acceptance on a disposable hosted runner.

The desktop connector/parser and research gameplay run against actual Ollama.
The native windows save and reopen a gameplay session in a disposable profile.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import socket
import subprocess
import sys
from unittest.mock import patch


class AcceptanceFailure(RuntimeError):
    """A fixed, locally defined diagnostic code."""


def require(condition, code):
    if not condition:
        raise AcceptanceFailure(code)


def verify_response(response, consumer_text, model, *, trim):
    """Bind the consumer input to the same retained typed response."""
    require(response is not None, "missing_response")
    require(response.status == "completed", "response_not_completed")
    require(response.model == model, "wrong_response_model")
    require(isinstance(response.text, str) and bool(response.text.strip()), "empty_answer")
    require("".join(part.text for part in response.answer_parts) == response.text,
            "answer_parts_mismatch")
    require(response.reasoning_status == "available"
            and isinstance(response.reasoning_text, str) and bool(response.reasoning_text.strip()),
            "reasoning_not_observed")
    require(response.raw is None and response.continuation is None, "unexpected_retention")
    require(consumer_text == (response.text.strip() if trim else response.text),
            "consumer_answer_mismatch")


def distribution_failure_code(error):
    """Return only known, content-free distribution diagnostics."""
    code = getattr(error, "code", None)
    known = {
        "release_metadata", "release_asset", "distribution_path",
        "distribution_exists", "distribution_exceeds_consent",
        "distribution_transfer", "distribution_size", "distribution_digest",
        "distribution_changed", "timeout", "cancelled",
    }
    return code if isinstance(code, str) and code in known else "unknown"


def fresh_archive_destination(path, temp):
    """Require a new official asset in the already-resolved runner temp."""
    require(path.is_absolute() and path.parent == temp
            and path.name == "ollama-linux-amd64.tar.zst"
            and not path.exists() and not path.is_symlink(),
            "unexpected_archive_destination")
    return path


def verified_extracted_apps(directory, temp):
    """Refuse raw build directories and redirected extracted candidate paths."""
    expected = temp / "extracted native candidate" / "BatLLM-frozen-candidate"
    require(directory == expected and directory.is_dir()
            and directory.resolve(strict=True) == directory,
            "unexpected_frozen_apps_directory")
    return directory


def restricted_frozen_environment(env, root, *, windows):
    """Remove ambient interpreter discovery from frozen child launches only."""
    install = root / "install"
    cli_dir = install if windows else install / "bin"
    require(root.is_absolute() and root.resolve(strict=True) == root
            and cli_dir.resolve() == cli_dir, "redirected_frozen_search_path")
    # Windows os.environ exposes uppercase keys; a plain dict loses its
    # case-insensitive lookup. Canonicalise before reading or replacing PATH.
    result = {key.upper(): value for key, value in env.items()} if windows else dict(env)
    paths = [str(cli_dir)]
    if windows:
        system = Path(result.get("SYSTEMROOT", "")) / "System32"
        require(system.is_absolute() and system.is_dir(), "missing_windows_system_path")
        paths.append(str(system))
        result["NODEFAULTCURRENTDIRECTORYINEXEPATH"] = "1"
    result["PATH"] = os.pathsep.join(paths)
    for key in tuple(result):
        if key.upper().startswith("PYTHON") or key.upper() in ("VIRTUAL_ENV", "CONDA_PREFIX"):
            result.pop(key)
    for name in ("python", "python3", "python3.10", "python3.11", "python3.12",
                 "python3.13", "python3.14", "pythonw", "py", "pypy", "pypy3", "pip", "pip3"):
        require(shutil.which(name, path=result["PATH"]) is None,
                "ambient_python_in_frozen_search_path")
    return result


def frozen_executable(directory, name, *, windows):
    """Require the exact non-redirected sibling executable."""
    executable = directory / name / (name + ".exe" if windows else name)
    require(executable.is_file() and executable.resolve() == executable,
            "missing_or_redirected_frozen_executable")
    return str(executable)


def frozen_window_command(directory, app, port, model_name, *, windows, startup_state=None):
    """Select the exact native executable, never an ambient Python launcher."""
    require(app in ("game", "analyser"), "unexpected_frozen_application")
    name = "BatLLM" if app == "game" else "BatLLM-Analyzer"
    executable = frozen_executable(directory, name, windows=windows)
    if startup_state is not None:
        require(app == "game" and model_name is None and startup_state in ("missing", "stopped"),
                "unexpected_startup_acceptance")
        return [str(executable), "--packaging-startup-test", str(port), startup_state]
    return [str(executable), "--packaging-window-test", str(port), model_name]


def require_stopped_endpoint(port):
    """Only an observed loopback connection refusal establishes the stopped precondition."""
    # Winsock may report a closed loopback port only after roughly two seconds.
    # Allow the OS time to return a definitive refusal; a timeout is not proof.
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10):
            pass
    except ConnectionRefusedError:
        return
    except TimeoutError:
        raise AcceptanceFailure("startup_endpoint_probe_timeout") from None
    except OSError:
        raise AcceptanceFailure("startup_endpoint_probe_failed") from None
    raise AcceptanceFailure("startup_endpoint_not_refused")


def ensure_native_cold_model(runtime, child, model):
    """Unload only the exact model on the freshly verified private child."""
    require(child.poll() is None, "native_cold_child_exited")
    lifecycle = runtime.inspect_lifecycle(timeout=10)
    ownership = lifecycle.ownership
    require(lifecycle.inspection.verified_runtime is True
            and ownership.receipt_status == "matched"
            and ownership.listener_matches is True and ownership.receipt is not None
            and ownership.receipt.pid == child.pid and child.poll() is None,
            "native_cold_ownership_unverified")
    require(runtime.list_models(timeout=10) == (model,), "native_cold_inventory_changed")
    running = runtime.list_running_models(timeout=10)
    if running:
        require(len(running) == 1 and running[0].name == model.name
                and running[0].digest == model.digest
                and running[0].remote_model is None and running[0].remote_host is None,
                "native_cold_running_identity_changed")
        unloaded = runtime.unload(model.name, expected_digest=model.digest,
                                  confirm_shared=True, timeout=30)
        require(unloaded.disposition == "unloaded" and unloaded.model == model.name
                and unloaded.digest == model.digest and unloaded.endpoint == runtime.endpoint,
                "native_cold_unload_unverified")
    require(not runtime.list_running_models(timeout=10)
            and runtime.list_models(timeout=10) == (model,) and child.poll() is None,
            "native_cold_state_unverified")


def verify_switch_manifest(store, digest):
    """Verify the fixed second model's authoritative v2 manifest and blob."""
    digest = digest.removeprefix("sha256:")
    require(re.fullmatch(r"[0-9a-f]{64}", digest) is not None
            and digest.startswith("dbc9f6c89cb0"), "switch_model_digest_changed")
    named = store / "manifests-v2" / "ollama.com" / "library" / "smollm2" / "135m-instruct-q4_0"
    blob = store / "blobs" / ("sha256-" + digest)
    try:
        require(store.resolve(strict=True) == store
                and named.parent.resolve(strict=True) == named.parent
                and blob.resolve(strict=True) == blob, "switch_manifest_path_redirected")
        target = named.resolve(strict=True)
        require(target == (blob if named.is_symlink() else named), "switch_manifest_path_redirected")
        for path in (blob, named) if target == named else (blob,):
            require(path.is_file(), "switch_manifest_unverified")
            with path.open("rb") as handle:
                content = handle.read(8 * 1024 * 1024 + 1)
            require(len(content) <= 8 * 1024 * 1024
                    and hashlib.sha256(content).hexdigest() == digest, "switch_manifest_mismatch")
        require(named.resolve(strict=True) == target and blob.resolve(strict=True) == blob,
                "switch_manifest_path_redirected")
    except (OSError, RuntimeError) as exc:
        if isinstance(exc, AcceptanceFailure):
            raise
        raise AcceptanceFailure("switch_manifest_unverified") from None


def verify_pair_inventory(runtime, expected):
    observed = runtime.list_models(timeout=10)
    require(len(observed) == len(expected) and all(model in observed for model in expected),
            "model_changed_after_gui")


def verify_native_prepared_preferences(path, model):
    """Require saved preference values, not merely an in-process override."""
    import yaml

    require(path.is_file() and path.resolve() == path, "native_model_preferences_missing_or_redirected")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raise AcceptanceFailure("native_model_preferences_unreadable") from None
    llm = data.get("llm") if isinstance(data, dict) else None
    require(isinstance(llm, dict) and llm.get("model") == model
            and llm.get("last_served_model") == model, "native_model_preferences_mismatch")


def startup_diagnostic_code(path):
    """Read only a bounded traceback tail and return fixed, content-free codes."""
    messages = {
        "Unexpected startup consent prompt.": "unexpected_prompt",
        "Unexpected first-run modal state.": "unexpected_modal",
        "Expected exactly one enabled button: Yes": "yes_control",
        "Expected exactly one enabled button: No": "no_control",
        "Expected exactly one enabled button: Ollama Config": "config_control",
        "Expected exactly one enabled button: Install Ollama": "install_control",
        "Expected exactly one enabled button: Start Ollama": "start_control",
        "Declining startup did not leave the game open.": "decline_navigation",
        "Settings did not open after declining startup.": "settings_navigation",
        "Ollama Config did not open after declining startup.": "config_navigation",
        "Unexpected setup modal.": "setup_modal",
        "Unexpected setup fields.": "setup_fields",
        "Missing CLI setup fields are not safe.": "setup_field_safety",
        "Missing CLI setup permits verification.": "setup_verification_enabled",
        "Found CLI setup identity is not exact.": "setup_cli_identity",
        "Found CLI setup release control is incorrect.": "setup_release_control",
        "Expected exactly one enabled button: Reinspect CLI locations": "setup_reinspect_control",
        "Expected exactly one enabled button: Cancel": "setup_cancel_control",
        "Setup closed during read-only discovery.": "setup_discovery_closed",
        "Setup reinspection lost the selected release.": "setup_release_lost",
        "Setup cancellation did not return to Ollama Config.": "setup_cancel_navigation",
        "Ollama Config did not return to Settings.": "return_settings",
        "The game did not remain accessible after declining startup.": "return_game",
        "Unexpected native model-selection phase.": "model_selection_phase",
        "Unexpected native model-selection navigation.": "model_selection_navigation",
        "Unexpected native local-model picker.": "model_picker",
        "Unexpected native model-selection modal.": "model_selection_modal",
        "Native model-selection readiness was already recorded.": "model_readiness_preexisting",
        "Native local-model inventory differs.": "model_inventory",
        "Unexpected native local-model control.": "model_picker_control",
        "Native local-model selection differs.": "model_selection",
        "Native prepared-model preferences differ.": "model_preferences",
        "Native model residency differs from the expected state.": "model_residency",
        "Expected exactly one enabled button: Use Selected": "model_use_control",
        "Expected exactly one enabled button: qwen3:0.6b": "model_picker_item",
        "Expected exactly one enabled button: smollm2:135m-instruct-q4_0": "model_picker_item",
        "Unexpected native final-results phase.": "final_results_phase",
        "Unexpected native final-results modal.": "final_results_modal",
        "Unexpected native save phase.": "save_phase",
        "Unexpected native save modal.": "save_modal",
        "Native save cancellation or fresh-path check failed.": "save_fresh_path",
        "Unexpected native save confirmation.": "save_confirmation",
        "Unexpected native save filename dialog.": "save_filename_dialog",
        "Native save dialog did not write the expected session.": "save_file_missing",
        "Expected exactly one enabled button: Save Session": "save_control",
        "Expected exactly one enabled button: Save": "save_confirm_control",
        "Live game did not execute the recorded model command.": "game_command",
        "The game did not record two model answers.": "game_answers",
    }
    try:
        if path.is_symlink() or not path.is_file():
            return "unavailable"
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - 8192))
            lines = handle.read(8192).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return "unavailable"
    final = lines[-1] if lines else ""
    prefix = "RuntimeError: "
    return messages.get(final[len(prefix):], "unknown") if final.startswith(prefix) else "unknown"


def hosted_report_path():
    """Permit only the fixed unused report on an explicitly gated hosted runner."""
    require(os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "krahd/BatLLM"
            and os.environ.get("BATLLM_NATIVE_PAIR") == "github-hosted",
            "explicit_standard_hosted_only")
    path = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) / "batllm-native-pair-report.json"
    require(not path.exists() and not path.is_symlink(), "report_destination_exists")
    return path


def run_frozen_startup(directory, root, port, state, graphics, *, windows, cli=None):
    """Exercise the real decline and recovery controls without starting a runtime."""
    require((state == "missing" and cli is None) or
            (state == "stopped" and cli is not None and cli.is_absolute()
             and cli.resolve(strict=True) == cli and cli.is_relative_to(root / "install")),
            "unexpected_startup_cli")
    require_stopped_endpoint(port)
    require(not any((root / "models").iterdir()), "unexpected_startup_model_store")
    if state == "missing":
        require(not any((root / "install").iterdir()), "unexpected_startup_install")
    diagnostic = root / ("startup-" + state + "-diagnostic.txt")
    env = {**os.environ, **graphics, "KIVY_WINDOW": "sdl2", "KCFG_GRAPHICS_MULTISAMPLES": "0",
           "BATLLM_WINDOW_TEST_DIAGNOSTIC": str(diagnostic)}
    if windows:
        env["KIVY_GL_BACKEND"] = "angle_sdl2"
    if cli is not None:
        env["BATLLM_WINDOW_TEST_CLI"] = str(cli)
    command = frozen_window_command(directory, "game", port, None, windows=windows, startup_state=state)
    try:
        subprocess.run(command, env=restricted_frozen_environment(env, root, windows=windows),
                       cwd=root / "tmp", check=True, timeout=125 if cli is not None else 80)
    except subprocess.TimeoutExpired:
        raise AcceptanceFailure("startup_" + state + "_window_timeout") from None
    except subprocess.CalledProcessError:
        raise AcceptanceFailure("startup_" + state + "_window_failed:"
                                + startup_diagnostic_code(diagnostic)) from None
    require(not diagnostic.exists(), "startup_" + state + "_window_diagnostic:"
            + startup_diagnostic_code(diagnostic))
    require_stopped_endpoint(port)
    require(not any((root / "models").iterdir()), "unexpected_startup_model_store")
    if state == "missing":
        require(not any((root / "install").iterdir()), "unexpected_startup_install")


def run(args, report):
    windows = sys.platform == "win32" and platform.machine().lower() == "amd64"
    linux = sys.platform == "linux" and platform.machine() == "x86_64"
    require((windows or linux) and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("GITHUB_REPOSITORY") == "krahd/BatLLM"
            and os.environ.get("BATLLM_NATIVE_PAIR") == "github-hosted",
            "explicit_standard_hosted_only")
    graphics = {key: os.environ[key] for key in ("DISPLAY", "XAUTHORITY") if key in os.environ}
    windows_system = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "COMSPEC")
                      if windows and key in os.environ}
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root = temp / "batllm-native-pair"
    require(not root.exists(), "root_already_exists")
    frozen_apps = args.frozen_apps
    if frozen_apps is not None:
        frozen_apps = verified_extracted_apps(frozen_apps, temp)
    source = args.modelito_source.resolve(strict=True)
    if windows:
        artifact = args.archive
        require(artifact.parent == temp and artifact.name == "ollama-windows-amd64.zip"
                and artifact.resolve(strict=True) == artifact, "unexpected_archive_destination")
    else:
        artifact = fresh_archive_destination(args.archive, temp)
    root.mkdir(mode=0o700)
    for name in ("home", "tmp", "models", "install", "app"):
        (root / name).mkdir(mode=0o700)
    os.environ.clear()
    os.environ.update({
        "HOME": str(root / "home"), "TMPDIR": str(root / "tmp"),
        "PATH": str(root / "install" / "bin") + ":/usr/bin:/bin:/usr/sbin",
        "LANG": "C.UTF-8", "OLLAMA_MODELS": str(root / "models"),
        "OLLAMA_NO_CLOUD": "1", "OLLAMA_CONTEXT_LENGTH": "2048",
        "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1",
        "BATLLM_HOME": str(root / "app"),
        "KIVY_WINDOW": "mock", "KIVY_NO_ARGS": "1",
        "KIVY_NO_CONSOLELOG": "1", "KIVY_NO_FILELOG": "1",
    })
    if windows:
        require("SystemRoot" in windows_system, "missing_windows_root")
        os.environ.update(windows_system)
        os.environ.update(PATH=str(root / "install") + os.pathsep + str(Path(windows_system["SystemRoot"]) / "System32"),
                          USERPROFILE=str(root / "home"), APPDATA=str(root / "home"),
                          LOCALAPPDATA=str(root / "home"), TMP=str(root / "tmp"), TEMP=str(root / "tmp"))
    # The workflow verifies the exact upstream checkout and installed wheel.
    upstream = runpy.run_path(str(source / "scripts" / "check_hosted_native_ollama.py"))
    from modelito.runtime import RuntimeManager, DownloadProgress, RuntimeOperationError
    from modelito._http_deadline import _direct_origin

    model_name = upstream["MODEL"]
    preflight = RuntimeManager(endpoint=upstream["new_endpoint"](),
                               application_id="hosted-native-paired-consumer")
    if frozen_apps is not None:
        startup_port = int(preflight.endpoint.rsplit(":", 1)[1])
        run_frozen_startup(frozen_apps, root, startup_port, "missing", graphics, windows=windows)
        report["frozen_startup_missing_declined"] = True
        report["frozen_missing_setup_reinspected"] = True
    plan = preflight.plan_installation()
    if windows:
        cli = upstream["install_windows_zip"](artifact, root / "install", report)
    else:
        # Exercise the installed wheel's consent-bound public acquisition, not curl.
        # The exact release, unused destination and byte ceiling are fixed for this
        # disposable standard hosted runner. No system installation is performed.
        try:
            acquired = preflight.download_installation_distribution(
                plan, destination=artifact, release_version=upstream["RELEASE"],
                max_bytes=1_648_243_083, confirmed=True, timeout=420,
            )
        except RuntimeOperationError as exc:
            raise AcceptanceFailure(
                "official_acquisition:" + distribution_failure_code(exc)
            ) from None
        require(acquired == upstream["ASSET_SHA256"]
                and artifact.stat().st_size == 1_648_243_083,
                "archive_acquisition_mismatch")
        report["public_distribution_acquisition"] = True
        try:
            digest = preflight.validate_installation_distribution(
                plan, artifact=artifact, release_version=upstream["RELEASE"], timeout=180,
            )
        except RuntimeOperationError as exc:
            raise AcceptanceFailure(
                "official_validation:" + distribution_failure_code(exc)
            ) from None
        require(digest == upstream["ASSET_SHA256"], "archive_digest_mismatch")
        report["official_asset_sha256"] = digest
        install = root / "install"
        subprocess.run(["/usr/bin/tar", "--zstd", "--no-same-owner", "--no-same-permissions",
                        "-xf", str(artifact), "-C", str(install)], check=True, timeout=180)
        cli = (install / "bin" / "ollama").resolve(strict=True)
        require(cli.is_relative_to(install), "installed_cli_outside_staging")
    upstream["verify_native_cli"](preflight, plan, cli, windows, report)
    if frozen_apps is not None:
        run_frozen_startup(frozen_apps, root, startup_port, "stopped", graphics, windows=windows, cli=cli)
        report["frozen_startup_stopped_declined"] = True
        report["frozen_stopped_setup_cli_verified"] = True
        report["frozen_stopped_setup_wrong_release_refused"] = True
        report["frozen_stopped_setup_exact_release_resumed"] = True
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo / "src"))
    from configs.app_config import config
    from game.ollama_connector import OllamaConnector
    from game.replay_engine import parse_model_response
    from game.research_runtime import InvocationPolicy, MediatedGameRuntime, ModelitoChatClient
    from game.trace_verifier import verify_payload
    from tests.test_trace_contract import initial_state, rules

    require(config._path.resolve().is_relative_to(root / "app"), "configuration_not_isolated")
    with upstream["owned_server"](root, "paired-consumer", report) as (runtime, child):
        with _direct_origin(runtime.endpoint):
            require(not runtime.list_models(timeout=10), "store_not_empty")
            progress = 0
            with runtime.download(model_name, timeout=420) as operation:
                for event in operation:
                    if isinstance(event, DownloadProgress):
                        progress += 1
                completed = operation.result
                require(completed is not None and operation.state == "completed",
                        "native_download_unverified")
            model = completed.installed_model
            require(model.digest is not None and model.remote_model is None
                    and model.remote_host is None and model.name == model_name,
                    "local_model_unverified")
            manifest_digest = model.digest.removeprefix("sha256:")
            require(manifest_digest.startswith(upstream["MODEL_DIGEST_PREFIX"]),
                    "selected_model_changed")
            upstream["verify_serving_store_manifest"](root / "models", manifest_digest)
            inventory = runtime.list_models(timeout=10)
            require(inventory == (model,), "unexpected_inventory")
            report["model_digest"] = model.digest
            report["download_progress_events"] = progress
            port = int(runtime.endpoint.rsplit(":", 1)[1])
            for section, key, value in (
                ("llm", "url", "http://127.0.0.1"),
                ("llm", "port", port), ("llm", "model", model_name),
                ("llm", "model_timeouts", {}), ("llm", "timeout", 180),
                ("llm", "num_ctx", 2048), ("llm", "num_predict", 1024),
                ("llm", "max_tokens", None), ("llm", "stop", None),
                ("llm", "debug_requests", False),
                ("game", "independent_contexts", True),
                ("game", "prompt_augmentation", False),
            ):
                config.set_temporary(section, key, value)
            desktop = OllamaConnector(typed_inference=True, capture_reasoning=True,
                                      capture_diagnostics=True)
            prompt = "Return exactly the single letter M, without explanation."
            # A single actual application attempt is observed; no response is replaced.
            with patch.object(desktop.client, "chat", wraps=desktop.client.chat) as observed:
                answer = desktop.send_prompt_to_llm_sync(1, user_text=prompt, game_state={})
                require(observed.call_count == 1, "desktop_retry_observed")
            verify_response(desktop.client.last_response, answer, model_name, trim=True)
            parsed = parse_model_response(answer)
            require(parsed.raw_response == answer, "desktop_parser_input_mismatch")
            require(desktop._get_history_ref(1)[-1]["content"] == answer, "desktop_history_mismatch")
            require(child.poll() is None, "runtime_not_running")
            require(runtime.list_models(timeout=10) == inventory, "model_changed")
            client = ModelitoChatClient(host="http://127.0.0.1", port=port,
                                       typed_inference=True, capture_reasoning=True,
                                       capture_diagnostics=True)
            research = MediatedGameRuntime(
                client=client, initial_state=initial_state(), rules=rules(),
                policy=InvocationPolicy(model=model_name, endpoint=runtime.endpoint + "/api/chat",
                                        options={"timeout": 180, "num_ctx": 2048, "num_predict": 1024}),
                prompt_augmentation=False,
            )
            play = research.play(bot_id=1, human_prompt=prompt)
            verify_response(client.last_response, play["response"]["text"], model_name, trim=False)
            require(play["attempts"] == 1, "research_retry_observed")
            require(play["normalized_command"] ==
                    parse_model_response(client.last_response.text).normalized_cmd,
                    "research_parser_mismatch")
            require(play["status"] in ("ok", "invalid-command"), "research_invocation_failed")
            require(verify_payload(research.session_payload()).valid, "v3_verification_failed")
            require(runtime.list_models(timeout=10) == inventory, "model_changed")
            upstream["verify_serving_store_manifest"](root / "models", manifest_digest)
            require(child.poll() is None, "runtime_not_running")
            report.update(desktop_typed_answer_and_parser=True, research_typed_play_and_v3=True,
                          reasoning_separate=True, desktop_attempts=1, research_attempts=1)
            # Launch each Kivy app in its own interpreter on the actual display.
            # The serving model and its private store were verified above.
            env = {**os.environ, **graphics, "KIVY_WINDOW": "sdl2", "KCFG_GRAPHICS_MULTISAMPLES": "0",
                   "BATLLM_WINDOW_TEST_SESSION": str(root / "native-game.json")}
            if windows:
                env["KIVY_GL_BACKEND"] = "angle_sdl2"
            # The frozen pair must share the ordinary platform-default profile.
            # Retain the original exchange copy only as an independent byte witness.
            profile = None
            switch_model = None
            if frozen_apps is not None:
                env = restricted_frozen_environment(env, root, windows=windows)
                helper = subprocess.run(
                    [frozen_executable(frozen_apps, "BatLLM-Helper", windows=windows), "--help"],
                    env=env, cwd=root / "tmp", capture_output=True, text=True, timeout=45, check=True,
                )
                require("inspect-installation" in helper.stdout, "frozen_helper_parser_missing")
                profile = root / "home" / ("BatLLM" if windows else ".local/share/BatLLM")
                require(not profile.exists() and profile.resolve() == profile,
                        "native_default_profile_not_fresh")
                ensure_native_cold_model(runtime, child, model)
                upstream["verify_serving_store_manifest"](root / "models", manifest_digest)
                env["BATLLM_WINDOW_TEST_DEFAULT_PROFILE"] = "1"
                env["BATLLM_WINDOW_TEST_MODEL_DIGEST"] = model.digest
                # The second small official model is only used on the explicitly
                # gated hosted private runtime. No additional user consent path
                # or production model catalogue is changed.
                from util.frozen_gui import NATIVE_SWITCH_MODEL, verify_native_switch_inventory

                with runtime.download(NATIVE_SWITCH_MODEL, timeout=180) as operation:
                    for _ in operation:
                        pass
                    completed = operation.result
                    require(completed is not None and operation.state == "completed",
                            "switch_model_download_unverified")
                switch_model = completed.installed_model
                require(switch_model.name == NATIVE_SWITCH_MODEL and switch_model.digest is not None
                        and switch_model.remote_model is None and switch_model.remote_host is None
                        and switch_model.digest != model.digest, "switch_model_identity_unverified")
                verify_switch_manifest(root / "models", switch_model.digest)
                upstream["verify_serving_store_manifest"](root / "models", manifest_digest)
                inventory = (model, switch_model)
                verify_native_switch_inventory(runtime, {model.name: model.digest,
                                                         switch_model.name: switch_model.digest}, None)
                require(child.poll() is None, "runtime_not_running")
                env["BATLLM_WINDOW_TEST_SWITCH_DIGEST"] = switch_model.digest
                report["switch_model_digest"] = switch_model.digest
            for app in ("game", "analyser"):
                if profile is not None and app == "analyser":
                    env.pop("BATLLM_WINDOW_TEST_SESSION")
                    env.pop("BATLLM_WINDOW_TEST_MODEL_DIGEST")
                    env.pop("BATLLM_WINDOW_TEST_SWITCH_DIGEST")
                if frozen_apps is None:
                    command = [
                        sys.executable, "-I", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); from util.frozen_gui import exercise_window; "
                        "raise SystemExit(exercise_window(sys.argv[2], int(sys.argv[3]), live_model=sys.argv[4]))",
                        str(repo / "src"), app, str(port), model_name,
                    ]
                else:
                    command = frozen_window_command(frozen_apps, app, port, model_name, windows=windows)
                    env["BATLLM_WINDOW_TEST_DIAGNOSTIC"] = str(root / (app + "-diagnostic.txt"))
                diagnostic = root / (app + "-diagnostic.txt")
                try:
                    subprocess.run(command, env=env, check=True, timeout=270,
                                   cwd=root / "tmp" if frozen_apps is not None else None)
                except subprocess.CalledProcessError:
                    raise AcceptanceFailure("native_" + app + "_window_failed:"
                                            + startup_diagnostic_code(diagnostic)) from None
                except subprocess.TimeoutExpired:
                    raise AcceptanceFailure("native_" + app + "_window_timeout") from None
                require(not diagnostic.exists(), "frozen_window_diagnostic")
                if profile is not None:
                    verify_native_prepared_preferences(profile / "config.yaml", model_name)
                    session = profile / "saved_sessions" / "window-check.json"
                    require(session.is_file() and session.resolve() == session,
                            "native_default_session_missing_or_redirected")
                    require(session.read_bytes() == (root / "native-game.json").read_bytes(),
                            "native_default_session_changed")
                require(child.poll() is None, "runtime_not_running_after_gui")
                verify_pair_inventory(runtime, inventory)
                upstream["verify_serving_store_manifest"](root / "models", manifest_digest)
                if switch_model is not None:
                    verify_switch_manifest(root / "models", switch_model.digest)
                    verify_native_switch_inventory(runtime, {model.name: model.digest,
                                                             switch_model.name: switch_model.digest}, model.name)
            require((root / "native-game.json").is_file(), "saved_game_missing")
            if frozen_apps is None:
                report["native_game_save_and_standalone_analyser"] = True
            else:
                report["frozen_native_game_save_and_standalone_analyser"] = True
                report["frozen_native_default_profile_recent_session"] = True
                report["frozen_native_local_model_selection_and_preferences"] = True
                report["frozen_native_cold_model_preparation"] = True
                report["frozen_native_two_model_switch_preparation"] = True
    require(child.poll() is not None, "owned_child_not_reaped")
    if frozen_apps is not None:
        report["frozen_native_extracted_distribution"] = True
        report["frozen_native_restricted_python_search_path"] = True
        report["frozen_native_helper_parser"] = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--modelito-source", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--frozen-apps", type=Path,
                        help="Exact verified extracted native archive directory in runner temp")
    parser.add_argument("--write-hosted-report", action="store_true",
                        help="Write the fixed content-free report in disposable runner temp")
    args = parser.parse_args()
    report = {}
    report_path = hosted_report_path() if args.write_hosted_report else None
    try:
        run(args, report)
    except AcceptanceFailure as exc:
        report["failure"] = str(exc)
    except Exception as exc:
        report["failure_type"] = type(exc).__name__
    encoded = json.dumps(report, sort_keys=True)
    if report_path is None:
        print(encoded)
    else:
        with report_path.open("x", encoding="utf-8") as handle:
            handle.write(encoded + "\n")
    return int("failure" in report or "failure_type" in report)


if __name__ == "__main__":
    raise SystemExit(main())
