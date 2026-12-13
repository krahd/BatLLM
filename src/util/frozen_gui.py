"""Exercise packaged Kivy windows against a fixture or an explicitly selected private Ollama runtime."""

from __future__ import annotations

import os
import re
from pathlib import Path
import tempfile
import traceback


def check_window(application: str, port: int, *, live_model: str | None = None,
                 startup_state: str | None = None) -> int:
    """Run an explicit packaged game, analyser or startup-decline check."""
    import sys
    if (not getattr(sys, "frozen", False) or not 1 <= port <= 65535
            or application not in ("game", "analyser")
            or live_model not in (None, "qwen3:0.6b")
            or startup_state not in (None, "missing", "stopped")
            or (startup_state is not None and (application != "game" or live_model is not None))):
        return 2
    try:
        return exercise_window(application, port, live_model=live_model, startup_state=startup_state)
    except BaseException:
        # Windowed executables can have no console or stderr. The driver creates
        # an unused path inside its own disposable directory for diagnostics.
        diagnostic = os.environ.get("BATLLM_WINDOW_TEST_DIAGNOSTIC")
        if diagnostic:
            with open(diagnostic, "x", encoding="utf-8") as handle:
                handle.write(traceback.format_exc())
            return 1
        raise


def verify_window_plays(plays, *, live_model: str | None = None) -> None:
    """Require two actual, valid commands without repairing a model's answer."""
    if (len(plays) != 2 or {play.get("bot_id") for play in plays} != {1, 2}
            or any(not isinstance(play.get("llm_response"), str)
                   or not play["llm_response"].strip() for play in plays)):
        raise RuntimeError("The game did not record two model answers.")
    if live_model is None:
        if any(play["cmd"] != "M" for play in plays):
            raise RuntimeError("Packaged game did not execute both fixture commands.")
        return
    from game.replay_engine import parse_model_response

    for play in plays:
        parsed = parse_model_response(play["llm_response"])
        if not parsed.valid or parsed.normalized_cmd != play["cmd"]:
            raise RuntimeError("Live game did not execute the recorded model command.")


def verify_window_replay(review, session: Path, *, live_model: str | None = None,
                         original_plays=None) -> None:
    """Require the saved turn and all three replay positions, not just a matching path."""
    from game.session_schema import load_session_payload

    model = review.model
    if model is None or model.source_path != session:
        raise RuntimeError("Analyser did not open the expected saved session.")
    saved = load_session_payload(session)
    if model.payload != saved:
        raise RuntimeError("Analyser payload differs from the saved session.")
    games = saved["games"]
    if (len(games) != 1 or len(games[0]["rounds"]) != 1
            or len(games[0]["rounds"][0]["turns"]) != 1):
        raise RuntimeError("Expected exactly one saved game, round and turn.")
    round_entry = games[0]["rounds"][0]
    if live_model is not None:
        if round_entry.get("inference") != {"provider": "ollama", "model": live_model}:
            raise RuntimeError("Saved round inference route differs from the selected model.")
        metadata = review.ids.model_metadata_text.text.splitlines()
        if ("[b]Recorded round provider[/b]: ollama" not in metadata
                or f"[b]Recorded round model[/b]: {live_model}" not in metadata):
            raise RuntimeError("Analyser did not display the recorded round inference route.")
    turn = round_entry["turns"][0]
    if not turn.get("end_time"):
        raise RuntimeError("The saved turn was not completed.")
    plays = turn["plays"]
    verify_window_plays(plays, live_model=live_model)
    if original_plays is not None:
        keys = ("bot_id", "llm_response", "cmd")
        recorded = [tuple(play[key] for key in keys) for play in plays]
        original = [tuple(play[key] for key in keys) for play in original_plays]
        if recorded != original:
            raise RuntimeError("Saved plays differ from the original game.")
    if model.step_count() != 3:
        raise RuntimeError("The analyser did not expose all three replay positions.")
    review.first_step()
    for index in range(3):
        entry = model.current_entry()
        replay = entry.get("turn_replay")
        expected_play = plays[index - 1] if index else None
        if (entry.get("step_index") != index or entry.get("turn_index") != 0
                or entry.get("play") != expected_play):
            raise RuntimeError("Analyser navigation did not reproduce the saved play.")
        if replay is None or replay.mismatch:
            raise RuntimeError("Saved game replay does not match the recorded state.")
        if index < 2:
            review.next_step()


def enabled_text_button(widgets, label, button_type):
    """Resolve exactly one enabled control, without guessing."""
    matches = [widget for widget in widgets
               if isinstance(widget, button_type) and widget.text == label]
    if len(matches) != 1 or matches[0].disabled:
        raise RuntimeError("Expected exactly one enabled button: " + label)
    return matches[0]


def verify_native_model_residency(runtime, model, digest, *, resident):
    """Observe the exact installed model and native running inventory, read-only."""
    installed = runtime.list_models(timeout=10)
    running = runtime.list_running_models(timeout=10)

    def exact(entries):
        return (len(entries) == 1 and entries[0].name == model
                and entries[0].digest == digest and entries[0].remote_model is None
                and entries[0].remote_host is None)

    if not exact(installed) or (not exact(running) if resident else bool(running)):
        raise RuntimeError("Native model residency differs from the expected state.")


def native_residency_check(port, model, digest):
    """Bind read-only residency observations to the explicit private endpoint."""
    from modelito.runtime import RuntimeManager

    if not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", digest):
        raise RuntimeError("Native model residency differs from the expected state.")
    runtime = RuntimeManager(endpoint=f"http://127.0.0.1:{port}",
                             application_id="batllm-native-window-acceptance")

    def check(resident):
        verify_native_model_residency(runtime, model, digest, resident=resident)

    return check


NATIVE_SWITCH_MODEL = "smollm2:135m-instruct-q4_0"


def verify_native_switch_inventory(runtime, expected, resident):
    """Require two exact local identities and the selected running model (or none)."""
    def exact(entries, identities):
        return (len(entries) == len(identities)
                and len({entry.name for entry in entries}) == len(entries)
                and all(entry.name in identities and entry.digest == identities[entry.name]
                        and entry.remote_model is None and entry.remote_host is None
                        for entry in entries))

    if (not exact(runtime.list_models(timeout=10), expected)
            or not exact(runtime.list_running_models(timeout=10),
                         {} if resident is None else {resident: expected[resident]})):
        raise RuntimeError("Native model residency differs from the expected state.")


def native_switch_residency_check(port, model, digest, alternate_digest):
    """Observe only the two fixed local models on the explicit private endpoint."""
    from modelito.runtime import RuntimeManager

    expected = {model: digest, NATIVE_SWITCH_MODEL: alternate_digest}
    if (model != "qwen3:0.6b" or any(not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", value)
                                     for value in expected.values())
            or digest.removeprefix("sha256:") == alternate_digest.removeprefix("sha256:")):
        raise RuntimeError("Native model residency differs from the expected state.")
    runtime = RuntimeManager(endpoint=f"http://127.0.0.1:{port}",
                             application_id="batllm-native-window-acceptance")

    def check(resident):
        verify_native_switch_inventory(runtime, expected, resident)

    return check


def verify_saved_native_selection(path, model):
    """Independently observe each completed switch in the ordinary saved profile."""
    import yaml

    if not path.is_file() or path.resolve() != path:
        raise RuntimeError("Native prepared-model preferences differ.")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    llm = data.get("llm") if isinstance(data, dict) else None
    if not isinstance(llm, dict) or llm.get("model") != model or llm.get("last_served_model") != model:
        raise RuntimeError("Native prepared-model preferences differ.")


def drive_native_model_selection(phase, root, popups, button_type, config, model, check_residency,
                                 *, inventory=None, previous_model=None, ready_before=0):
    """Exercise the real local inventory, picker and explicit preparation controls."""
    if phase not in range(8):
        raise RuntimeError("Unexpected native model-selection phase.")
    expected_inventory = [model] if inventory is None else inventory

    def inventory_matches(screen):
        return sorted(screen.local_models) == sorted(expected_inventory)
    if root.transition.is_active:
        return phase
    expected_screen = ("home", "settings", "ollama_config", "ollama_config",
                       "ollama_config", "ollama_config", "settings", "home")[phase]
    if root.current != expected_screen:
        raise RuntimeError("Unexpected native model-selection navigation.")
    if phase == 3:
        if not popups:
            return phase
        if len(popups) != 1 or popups[0].title != "Local Models":
            raise RuntimeError("Unexpected native local-model picker.")
        enabled_text_button(popups[0].content.walk(restrict=True), model, button_type).dispatch("on_release")
        return 4
    if phase == 4 and len(popups) == 1 and popups[0].title == "Local Models":
        return phase
    if popups:
        raise RuntimeError("Unexpected native model-selection modal.")
    screen = root.get_screen(expected_screen)
    if phase == 0:
        if previous_model is None:
            if config.get("llm", "last_served_model") == model:
                raise RuntimeError("Native model-selection readiness was already recorded.")
        elif (config.get("llm", "model") != previous_model
              or config.get("llm", "last_served_model") != previous_model):
            raise RuntimeError("Native prepared-model preferences differ.")
        screen.go_to_settings_screen()
    elif phase == 1:
        enabled_text_button(screen.walk(restrict=True), "Ollama Config", button_type).dispatch("on_release")
    elif phase == 2:
        if not screen.local_models:
            return phase
        if not inventory_matches(screen):
            raise RuntimeError("Native local-model inventory differs.")
        button = screen.ids.local_spinner
        if (not isinstance(button, button_type) or button.disabled
                or button.text != (previous_model or model)):
            raise RuntimeError("Unexpected native local-model control.")
        button.dispatch("on_press")
    elif phase == 4:
        if screen.selected_local_model != model or not inventory_matches(screen):
            raise RuntimeError("Native local-model selection differs.")
        if sum(line.endswith("] Model ready: " + model)
               for line in screen.output_log.splitlines()) != ready_before:
            raise RuntimeError("Native model-selection readiness was already recorded.")
        check_residency(False)
        enabled_text_button(screen.walk(restrict=True), "Use Selected", button_type).dispatch("on_press")
    elif phase == 5:
        ready_count = sum(line.endswith("] Model ready: " + model)
                          for line in screen.output_log.splitlines())
        if ready_count <= ready_before:
            return phase
        if ready_count != ready_before + 1:
            raise RuntimeError("Native model-selection readiness was already recorded.")
        if (screen.selected_local_model != model
                or config.get("llm", "model") != model
                or config.get("llm", "last_served_model") != model):
            raise RuntimeError("Native prepared-model preferences differ.")
        check_residency(True)
        screen.go_to_settings_screen()
    elif phase == 6:
        screen.go_to_home_screen()
    return phase + 1


def drive_native_final_results(phase, popups, post_state):
    """Observe the actual game-completion modal before opening the save dialog."""
    if phase not in (-2, -1):
        raise RuntimeError("Unexpected native final-results phase.")
    if not popups:
        return 0 if phase == -1 else phase
    expected = "Final Results:\n\n" + "".join(
        f"Bot {bot}'s health: {post_state[bot]['health']}\n" for bot in (1, 2))
    if (len(popups) != 1 or popups[0].title != "Game Over"
            or getattr(popups[0].content, "text", None) != expected):
        raise RuntimeError("Unexpected native final-results modal.")
    if phase == -2:
        popups[0].dismiss()
        return -1
    return phase


def drive_native_save_dialog(phase, popups, home, button_type, text_input_type, session):
    """Drive actual save controls; return 6 only after the named file exists."""
    if phase not in range(6):
        raise RuntimeError("Unexpected native save phase.")
    titles = [popup.title for popup in popups]
    allowed = {0: (), 1: ("Save Session",), 2: ("Save Session",),
               3: ("Save Session",), 4: ("Save Session", "Save as"),
               5: ("Save as",)}[phase]
    if len(set(titles)) != len(titles) or any(title not in allowed for title in titles):
        raise RuntimeError("Unexpected native save modal.")
    if phase in (0, 2):
        if popups:
            return phase
        if (session.parent.resolve() != session.parent or session.parent.is_symlink()
                or (session.parent.exists() and any(session.parent.iterdir()))):
            raise RuntimeError("Native save cancellation or fresh-path check failed.")
        enabled_text_button(home.walk(restrict=True), "Save Session", button_type).dispatch("on_press")
        return phase + 1
    if phase in (1, 3):
        if not popups:
            return phase
        widgets = list(popups[0].content.walk(restrict=True))
        if not any(getattr(widget, "text", None) == "Are you sure you want to save the session?"
                   for widget in widgets):
            raise RuntimeError("Unexpected native save confirmation.")
        yes = enabled_text_button(widgets, "Yes", button_type)
        no = enabled_text_button(widgets, "No", button_type)
        (no if phase == 1 else yes).dispatch("on_release")
        return phase + 1
    if phase == 4:
        if titles != ["Save as"]:
            return phase
        widgets = list(popups[0].content.walk(restrict=True))
        fields = [widget for widget in widgets if isinstance(widget, text_input_type)]
        if (len(fields) != 1 or fields[0].readonly or fields[0].disabled
                or not fields[0].text.startswith("session-") or not fields[0].text.endswith(".json")
                or not any(getattr(widget, "text", None) == "Please enter a filename:"
                           for widget in widgets)):
            raise RuntimeError("Unexpected native save filename dialog.")
        enabled_text_button(widgets, "Cancel", button_type)
        save = enabled_text_button(widgets, "Save", button_type)
        fields[0].text = session.name
        save.dispatch("on_release")
        return 5
    if popups:
        return phase
    if not session.is_file() or session.resolve() != session:
        raise RuntimeError("Native save dialog did not write the expected session.")
    return 6


def startup_decline_button(popup, state, endpoint, button_type):
    """Recognise the expected consent prompt before operating its No button."""
    if state == "missing":
        title = "Install Ollama"
        message = "Ollama is missing.\nOpen guided setup?\nNo install yet."
    elif state == "stopped":
        title = "Start Ollama"
        message = f"Ollama is unavailable at {endpoint}. Start it now?\n\nBatLLM will warm: smollm2:latest"
    else:
        raise RuntimeError("Unexpected startup acceptance state.")
    widgets = list(popup.content.walk(restrict=True))
    if popup.title != title or not any(getattr(widget, "text", None) == message for widget in widgets):
        raise RuntimeError("Unexpected startup consent prompt.")
    enabled_text_button(widgets, "Yes", button_type)
    return enabled_text_button(widgets, "No", button_type)


def missing_setup_controls(popup, button_type, text_input_type):
    """Require the actual missing-CLI dialog to offer discovery, not verification."""
    if popup.title != "Ollama setup":
        raise RuntimeError("Unexpected setup modal.")
    widgets = list(popup.content.walk(restrict=True))

    def field(hint):
        matches = [widget for widget in widgets
                   if isinstance(widget, text_input_type) and widget.hint_text == hint]
        if len(matches) != 1:
            raise RuntimeError("Unexpected setup fields.")
        return matches[0]

    path = field("Exact discovered CLI path")
    release = field("Exact stable release (x.y.z)")
    if not path.readonly or path.text or release.readonly or release.disabled:
        raise RuntimeError("Missing CLI setup fields are not safe.")
    for label in ("Verify CLI", "Confirm OS step & verify version"):
        buttons = [widget for widget in widgets
                   if isinstance(widget, button_type) and widget.text == label]
        if len(buttons) != 1 or not buttons[0].disabled:
            raise RuntimeError("Missing CLI setup permits verification.")
    return (release, enabled_text_button(widgets, "Reinspect CLI locations", button_type),
            enabled_text_button(widgets, "Cancel", button_type))


def found_setup_controls(popup, button_type, text_input_type, expected_cli, *, confirm_enabled):
    """Check exact discovered identity and require explicit verification."""
    if popup.title != "Ollama setup":
        raise RuntimeError("Unexpected setup modal.")
    widgets = list(popup.content.walk(restrict=True))
    fields = {}
    for hint in ("Exact discovered CLI path", "Exact stable release (x.y.z)"):
        matches = [widget for widget in widgets
                   if isinstance(widget, text_input_type) and widget.hint_text == hint]
        if len(matches) != 1:
            raise RuntimeError("Unexpected setup fields.")
        fields[hint] = matches[0]
    path, release = fields.values()
    if (not expected_cli or not Path(expected_cli).is_absolute()
            or not path.readonly or path.text != expected_cli or path.disabled
            or release.readonly or release.disabled):
        raise RuntimeError("Found CLI setup identity is not exact.")
    verify = enabled_text_button(widgets, "Verify CLI", button_type)
    confirm = [widget for widget in widgets if isinstance(widget, button_type)
               and widget.text == "Confirm OS step & verify version"]
    if len(confirm) != 1 or confirm[0].disabled == confirm_enabled:
        raise RuntimeError("Found CLI setup release control is incorrect.")
    return release, enabled_text_button(widgets, "Reinspect CLI locations", button_type), verify, confirm[0]


def native_default_profile(env, home, *, windows):
    """Identify only the disposable native driver's platform-default profile."""
    root = home.parent
    if (not home.is_absolute() or home.name != "home"
            or root.name != "batllm-native-pair"
            or root.resolve(strict=True) != root
            or env.get("HOME") != str(home)
            or env.get("TMPDIR") != str(root / "tmp")
            or env.get("BATLLM_HOME") != str(root / "app")):
        raise RuntimeError("Unexpected native default-profile scope.")
    for directory in (home, root / "tmp", root / "app"):
        if not directory.is_dir() or directory.resolve(strict=True) != directory:
            raise RuntimeError("Unexpected native default-profile scope.")
    if windows and (env.get("USERPROFILE") != str(home) or env.get("APPDATA") != str(home)):
        raise RuntimeError("Unexpected native default-profile scope.")
    profile = home / ("BatLLM" if windows else ".local/share/BatLLM")
    if profile.resolve() != profile:
        raise RuntimeError("Unexpected native default-profile scope.")
    return profile


def exercise_window(application: str, port: int, *, live_model: str | None = None,
                    startup_state: str | None = None) -> int:
    """Drive the application with either a local fixture or an explicitly selected real model."""
    import sys

    profile_mode = os.environ.get("BATLLM_WINDOW_TEST_DEFAULT_PROFILE", "")
    profile = None
    if profile_mode:
        if (profile_mode != "1" or not getattr(sys, "frozen", False)
                or live_model != "qwen3:0.6b" or startup_state is not None):
            raise RuntimeError("Unexpected native default-profile scope.")
        profile = native_default_profile(os.environ, Path.home(), windows=os.name == "nt")
        session = profile / "saved_sessions" / "window-check.json"
        if application == "game" and profile.exists():
            raise RuntimeError("Native default profile is not fresh.")
        if application == "analyser" and (not session.is_file() or session.resolve() != session):
            raise RuntimeError("Native default-profile session is missing or redirected.")

    with tempfile.TemporaryDirectory(prefix="batllm-window-") as area:
        # Set these before importing Kivy or BatLLM configuration.
        os.environ.update(KIVY_HOME=str(Path(area) / "kivy"), KIVY_NO_ARGS="1")
        if profile is None:
            os.environ["BATLLM_HOME"] = area
        else:
            # Exercise normal platform defaults, not a synthetic override.
            os.environ.pop("BATLLM_HOME")
            area = str(profile)
        from kivy.clock import Clock
        from kivy.core.window import Window
        from kivy.uix.button import Button
        from kivy.uix.popup import Popup
        from kivy.uix.textinput import TextInput
        from configs.app_config import config

        if profile is not None and config._path != profile / "config.yaml":
            raise RuntimeError("Native default configuration path differs.")
        if profile is not None and application == "game":
            digest = os.environ.get("BATLLM_WINDOW_TEST_MODEL_DIGEST", "")
            alternate_digest = os.environ.get("BATLLM_WINDOW_TEST_SWITCH_DIGEST")
            if alternate_digest is None:
                check_residency = native_residency_check(port, live_model, digest)
                selection_targets = (live_model,)
            else:
                check_switch_residency = native_switch_residency_check(
                    port, live_model, digest, alternate_digest)
                selection_targets = (live_model, NATIVE_SWITCH_MODEL, live_model)
        if application == "analyser":
            from analyzer_main import GameAnalyzerApp
            app = GameAnalyzerApp(initial_session=(
                None if profile is not None else os.environ.get("BATLLM_WINDOW_TEST_SESSION")))
        else:
            from main import BatLLM
            for section, key, value in (
                ("game", "turns_per_round", 1), ("game", "total_rounds", 1),
                ("llm", "url", "http://127.0.0.1"), ("llm", "port", port),
                ("llm", "model", live_model or "smollm2:latest"), ("llm", "timeout", 120 if live_model else 8),
                ("llm", "num_ctx", 2048), ("llm", "num_predict", 768),
                ("ui", "auto_start_ollama", False), ("ui", "stop_ollama_on_exit", False),
            ):
                config.set_temporary(section, key, value)
            app = BatLLM()

        submitted = False
        verified = False
        startup_phase = 0
        setup_probe = 0
        save_phase = -2
        selection_phase = 0
        selection_index = 0
        expected_cli = (os.environ.get("BATLLM_WINDOW_TEST_CLI")
                        if startup_state == "stopped" else None)
        if expected_cli:
            # The native driver provides a disposable verified private archive
            # path. Never turn this diagnostic into an arbitrary CLI launcher.
            home = Path(os.environ.get("HOME", ""))
            private_root = home.parent
            expected_path = (private_root / "install" / "ollama.exe" if os.name == "nt"
                             else private_root / "install" / "bin" / "ollama")
            if (not home.is_absolute() or home.name != "home"
                    or private_root.name != "batllm-native-pair"
                    or Path(expected_cli) != expected_path
                    or expected_path.resolve(strict=True) != expected_path):
                raise RuntimeError("Found CLI setup identity is not exact.")

        def observe(_dt):
            nonlocal submitted, verified, startup_phase, setup_probe, save_phase, selection_phase, selection_index
            if not Window or min(Window.size) <= 0 or not app.root.get_parent_window():
                return
            if startup_state is not None:
                root = app.root
                popups = [widget for widget in Window.children if isinstance(widget, Popup)]
                if startup_phase == 0:
                    if not popups:
                        return
                    if len(popups) != 1 or root.current != "home":
                        raise RuntimeError("Unexpected first-run modal state.")
                    no = startup_decline_button(
                        popups[0], startup_state, f"http://127.0.0.1:{port}", Button)
                    no.dispatch("on_release")
                    startup_phase = 1
                    return
                if startup_phase == 9:
                    if root.current != "ollama_config":
                        raise RuntimeError("Unexpected setup modal.")
                    if popups:
                        return
                    screen = root.get_screen("ollama_config")
                    expected_status = (
                        "The observed CLI version does not match the selected release. "
                        "Inspect the installation before explicitly resuming again."
                        if setup_probe == 1 else
                        "CLI client version verified: 0.40.18. Server readiness not tested."
                    )
                    if screen.status_text != expected_status:
                        return
                    if setup_probe < 2:
                        # Each explicit verification consumes its plan. Reopen setup
                        # for a fresh plan, never retry a consumed version probe.
                        setup_probe += 1
                        enabled_text_button(screen.walk(restrict=True), "Install Ollama", Button).dispatch("on_press")
                        startup_phase = 6
                        return
                    screen.go_to_settings_screen()
                    startup_phase = 4
                    return
                if startup_phase in (6, 7):
                    if root.current != "ollama_config" or len(popups) > 1:
                        raise RuntimeError("Unexpected setup modal.")
                    if not popups:
                        if startup_phase == 7:
                            raise RuntimeError("Setup closed during read-only discovery.")
                        return
                    popup = popups[0]
                    if popup.title != "Ollama setup":
                        raise RuntimeError("Unexpected setup modal.")
                    if startup_phase == 7:
                        # Only the actual completed reinspection label establishes
                        # evidence; the original detail is a longer paragraph.
                        widgets = list(popup.content.walk(restrict=True))
                        expected_message = ("CLI candidate found (not verified): " + expected_cli
                                            if expected_cli else
                                            "No CLI candidate found in the checked locations.")
                        if not any(getattr(widget, "text", None) == expected_message for widget in widgets):
                            return
                    if expected_cli:
                        selected_release = "0.40.19" if setup_probe == 1 else "0.40.18"
                        release, reinspect, verify, confirm = found_setup_controls(
                            popup, Button, TextInput, expected_cli, confirm_enabled=startup_phase == 7)
                        if startup_phase == 6:
                            release.text = "v0.40.18"
                            found_setup_controls(popup, Button, TextInput, expected_cli, confirm_enabled=False)
                            release.text = selected_release
                            found_setup_controls(popup, Button, TextInput, expected_cli, confirm_enabled=True)
                            reinspect.dispatch("on_release")
                            startup_phase = 7
                        else:
                            if release.text != selected_release:
                                raise RuntimeError("Setup reinspection lost the selected release.")
                            # The private archive installation has already completed.
                            # Exercise the actual scripted confirmation for a wrong,
                            # then matching release; no OS installer is invoked.
                            action = verify if setup_probe == 0 else confirm
                            action.dispatch("on_release")
                            startup_phase = 9
                        return
                    release, reinspect, cancel = missing_setup_controls(popup, Button, TextInput)
                    if startup_phase == 6:
                        release.text = "0.40.18"
                        # A syntactically valid version is insufficient without a discovered CLI.
                        missing_setup_controls(popup, Button, TextInput)
                        reinspect.dispatch("on_release")
                        startup_phase = 7
                    else:
                        if release.text != "0.40.18":
                            raise RuntimeError("Setup reinspection lost the selected release.")
                        cancel.dispatch("on_release")
                        startup_phase = 8
                    return
                if popups or root.transition.is_active:
                    return
                if startup_phase == 8:
                    if root.current != "ollama_config":
                        raise RuntimeError("Setup cancellation did not return to Ollama Config.")
                    root.get_screen("ollama_config").go_to_settings_screen()
                    startup_phase = 4
                    return
                if startup_phase == 1:
                    if root.current != "home":
                        raise RuntimeError("Declining startup did not leave the game open.")
                    root.get_screen("home").go_to_settings_screen()
                elif startup_phase == 2:
                    if root.current != "settings":
                        raise RuntimeError("Settings did not open after declining startup.")
                    settings = root.get_screen("settings")
                    button = enabled_text_button(settings.walk(restrict=True), "Ollama Config", Button)
                    button.dispatch("on_release")
                elif startup_phase == 3:
                    if root.current != "ollama_config":
                        raise RuntimeError("Ollama Config did not open after declining startup.")
                    screen = root.get_screen("ollama_config")
                    recovery = enabled_text_button(
                        screen.walk(restrict=True),
                        "Install Ollama" if startup_state == "missing" else "Start Ollama", Button)
                    if startup_state == "missing" or expected_cli:
                        # The Install Ollama KV control binds on_press, not on_release.
                        if expected_cli:
                            recovery = enabled_text_button(
                                screen.walk(restrict=True), "Install Ollama", Button)
                        recovery.dispatch("on_press")
                        startup_phase = 6
                        return
                    screen.go_to_settings_screen()
                elif startup_phase == 4:
                    if root.current != "settings":
                        raise RuntimeError("Ollama Config did not return to Settings.")
                    root.get_screen("settings").go_to_home_screen()
                elif startup_phase == 5:
                    if root.current != "home" or not root.get_screen("home").get_game_board():
                        raise RuntimeError("The game did not remain accessible after declining startup.")
                    verified = True
                    app.stop()
                    return False
                startup_phase += 1
                return
            if application == "analyser":
                path = os.environ.get("BATLLM_WINDOW_TEST_SESSION")
                review = app.root.get_screen("analyzer_review")
                if profile is not None:
                    path = str(profile / "saved_sessions" / "window-check.json")
                    if not submitted:
                        if app.root.current != "analyzer_load":
                            raise RuntimeError("Native default-profile analyser bypassed the load screen.")
                        load = app.root.get_screen("analyzer_load")
                        if load.default_saved_sessions_dir() != Path(path).parent:
                            raise RuntimeError("Native default saved-session path differs.")
                        # Use the actual recent-session control, not an injected startup path.
                        recent = enabled_text_button(
                            load.ids.recent_sessions_box.walk(restrict=True), Path(path).name, Button)
                        recent.dispatch("on_release")
                        if load.selected_path != path or load.status_text != "Compatibility: analyzer-compatible":
                            raise RuntimeError("Native default-profile session preview differs.")
                        enabled_text_button(load.walk(restrict=True), "Open Analyzer", Button).dispatch("on_press")
                        submitted = True
                        return
                if path:
                    if app.root.current != "analyzer_review":
                        return
                    verify_window_replay(review, Path(path), live_model=live_model)
                    verified = True
                else:
                    verified = app.root.current == "analyzer_load"
            else:
                if profile is not None and selection_index < len(selection_targets):
                    popups = [widget for widget in Window.children if isinstance(widget, Popup)]
                    target = selection_targets[selection_index]
                    if len(selection_targets) == 1:
                        selection_phase = drive_native_model_selection(
                            selection_phase, app.root, popups, Button, config, target, check_residency)
                    else:
                        previous = selection_targets[selection_index - 1] if selection_index else None

                        def observe_residency(resident):
                            check_switch_residency(target if resident else previous)

                        old_phase = selection_phase
                        selection_phase = drive_native_model_selection(
                            selection_phase, app.root, popups, Button, config, target, observe_residency,
                            inventory=[live_model, NATIVE_SWITCH_MODEL], previous_model=previous,
                            ready_before=selection_targets[:selection_index].count(target))
                        if old_phase == 5 and selection_phase == 6:
                            verify_saved_native_selection(config._path, target)
                    if selection_phase == 8:
                        selection_index += 1
                        selection_phase = 0
                    return
                home = app.root.get_screen("home")
                board = home.get_game_board()
                if not submitted:
                    if board.history_manager.current_game:
                        for bot in (1, 2):
                            home.ids[f"prompt_input_{bot}"].text = "Reply with exactly M"
                            home.submit_prompt_being_edited(bot)
                        submitted = True
                    return
                rounds = board.history_manager.games[0]["rounds"]
                if not rounds or not rounds[0]["turns"] or not rounds[0]["turns"][0].get("end_time"):
                    return
                if (live_model is not None and
                        rounds[0].get("inference") != {"provider": "ollama", "model": live_model}):
                    raise RuntimeError("Original round inference route differs from the selected model.")
                plays = rounds[0]["turns"][0]["plays"]
                verify_window_plays(plays, live_model=live_model)
                session = Path(area) / "saved_sessions" / "window-check.json"
                if profile is not None:
                    popups = [widget for widget in Window.children if isinstance(widget, Popup)]
                    if save_phase < 0:
                        if not board.history_manager.games[0].get("end_time"):
                            return
                        save_phase = drive_native_final_results(
                            save_phase, popups, rounds[0]["turns"][0]["post_state"])
                        return
                    save_phase = drive_native_save_dialog(
                        save_phase, popups, home, Button, TextInput, session)
                    if save_phase != 6:
                        return
                elif not home._save_session_file("window-check.json"):
                    raise RuntimeError("Packaged game could not save the session.")
                home.go_to_analyzer_load_screen()
                load = app.root.get_screen("analyzer_load")
                load.load_preview(session)
                load.open_selected_session()
                review = app.root.get_screen("analyzer_review")
                if app.root.current != "analyzer_review":
                    raise RuntimeError("The in-game analyser did not open.")
                verify_window_replay(review, session, live_model=live_model, original_plays=plays)
                verified = True
                exchange = os.environ.get("BATLLM_WINDOW_TEST_SESSION")
                if verified and exchange:
                    with open(exchange, "xb") as output:
                        output.write(session.read_bytes())
            app.stop()
            return False

        Clock.schedule_interval(observe, 0.2)
        Clock.schedule_once(lambda _dt: app.stop(), 245 if live_model else (95 if expected_cli else 45))
        app.run()
        return 0 if verified else 1
