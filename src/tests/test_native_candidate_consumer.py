"""Offline rejection checks for the explicitly gated native pair harness."""
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HARNESS = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                              "tools" / "check_native_candidate_consumer.py"))
verify_response = HARNESS["verify_response"]
AcceptanceFailure = HARNESS["AcceptanceFailure"]


def response(**changes):
    fields = dict(status="completed", model="test:latest", text=" M ",
                  answer_parts=(SimpleNamespace(text=" M "),),
                  reasoning_status="available", reasoning_text="B",
                  raw=None, continuation=None)
    fields.update(changes)
    return SimpleNamespace(**fields)


def test_native_pair_compares_exact_research_and_trimmed_desktop():
    verify_response(response(), "M", "test:latest", trim=True)
    verify_response(response(), " M ", "test:latest", trim=False)
    with pytest.raises(AcceptanceFailure, match="consumer_answer_mismatch"):
        verify_response(response(), "M", "test:latest", trim=False)
    with pytest.raises(AcceptanceFailure, match="consumer_answer_mismatch"):
        verify_response(response(), "B", "test:latest", trim=True)


@pytest.mark.parametrize("changes,code", [
    ({"status": "incomplete"}, "response_not_completed"),
    ({"model": "other"}, "wrong_response_model"),
    ({"reasoning_status": "not_returned"}, "reasoning_not_observed"),
    ({"reasoning_text": ""}, "reasoning_not_observed"),
    ({"answer_parts": ()}, "answer_parts_mismatch"),
    ({"raw": {}}, "unexpected_retention"),
    ({"continuation": "opaque"}, "unexpected_retention"),
])
def test_native_pair_refuses_unverified_response(changes, code):
    with pytest.raises(AcceptanceFailure, match=code):
        verify_response(response(**changes), "M", "test:latest", trim=True)


def test_native_pair_requires_exact_extracted_distribution(tmp_path):
    temp = tmp_path.resolve()
    expected = temp / "extracted native candidate" / "BatLLM-frozen-candidate"
    raw = temp / "batllm-native-frozen" / "apps"
    raw.mkdir(parents=True)
    check = HARNESS["verified_extracted_apps"]
    with pytest.raises(AcceptanceFailure, match="unexpected_frozen_apps_directory"):
        check(expected, temp)
    expected.mkdir(parents=True)
    assert check(expected, temp) == expected
    for invalid in (raw, Path(expected.name), expected.parent):
        with pytest.raises(AcceptanceFailure, match="unexpected_frozen_apps_directory"):
            check(invalid, temp)


def test_native_pair_rejects_redirected_extracted_distribution(tmp_path):
    temp = tmp_path.resolve()
    expected = temp / "extracted native candidate" / "BatLLM-frozen-candidate"
    expected.parent.mkdir()
    other = temp / "other"
    other.mkdir()
    try:
        expected.symlink_to(other, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(AcceptanceFailure, match="unexpected_frozen_apps_directory"):
        HARNESS["verified_extracted_apps"](expected, temp)


def test_frozen_search_path_excludes_ambient_interpreters(tmp_path):
    import os
    import shutil

    root = tmp_path.resolve()
    windows = os.name == "nt"
    private = root / "install" if windows else root / "install" / "bin"
    private.mkdir(parents=True)
    ambient = root / "ambient"
    ambient.mkdir()
    binary = ambient / ("python.exe" if windows else "python")
    binary.write_bytes(b"not executed")
    binary.chmod(0o755)
    env = {"PATH": str(ambient), "PYTHONHOME": str(ambient),
           "PYTHONPATH": str(ambient), "VIRTUAL_ENV": str(ambient), "HOME": str(root)}
    if windows:
        env["SystemRoot"] = os.environ["SystemRoot"]
    assert shutil.which("python", path=env["PATH"]) is not None
    isolated = HARNESS["restricted_frozen_environment"](env, root, windows=windows)
    assert isolated["PATH"].split(os.pathsep)[0] == str(private)
    assert str(ambient) not in isolated["PATH"]
    assert shutil.which("python", path=isolated["PATH"]) is None
    assert all(key not in isolated for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"))
    assert isolated["HOME"] == str(root)
    assert env["PATH"] == str(ambient)


def test_frozen_search_path_refuses_interpreter_in_private_runtime(tmp_path):
    import os

    root = tmp_path.resolve()
    windows = os.name == "nt"
    private = root / "install" if windows else root / "install" / "bin"
    private.mkdir(parents=True)
    binary = private / ("python.exe" if windows else "python")
    binary.write_bytes(b"not executed")
    binary.chmod(0o755)
    env = {"SystemRoot": os.environ["SystemRoot"]} if windows else {}
    with pytest.raises(AcceptanceFailure, match="ambient_python_in_frozen_search_path"):
        HARNESS["restricted_frozen_environment"](env, root, windows=windows)


@pytest.mark.parametrize("root_key,path_key", [("SYSTEMROOT", "PATH"), ("SystemRoot", "Path")])
def test_frozen_windows_environment_normalises_keys(tmp_path, root_key, path_key):
    import os

    root = tmp_path.resolve()
    private = root / "install"
    private.mkdir()
    system = root / "windows" / "System32"
    system.mkdir(parents=True)
    env = {root_key: str(system.parent), path_key: "ambient", "PythonPath": "ambient",
           "NoDefaultCurrentDirectoryInExePath": "0", "HOME": str(root)}
    isolated = HARNESS["restricted_frozen_environment"](env, root, windows=True)
    assert isolated["SYSTEMROOT"] == str(system.parent)
    assert isolated["PATH"].split(os.pathsep) == [str(private), str(system)]
    assert isolated["NODEFAULTCURRENTDIRECTORYINEXEPATH"] == "1"
    assert all(key == key.upper() for key in isolated)
    assert "PYTHONPATH" not in isolated
    assert isolated["HOME"] == str(root)
    assert env[path_key] == "ambient"


@pytest.mark.parametrize("env", [{}, {"SYSTEMROOT": "relative"}])
def test_frozen_windows_environment_requires_system_root(tmp_path, env):
    with pytest.raises(AcceptanceFailure, match="missing_windows_system_path"):
        HARNESS["restricted_frozen_environment"](env, tmp_path.resolve(), windows=True)


def test_frozen_helper_requires_exact_sibling_binary(tmp_path):
    import os

    windows = os.name == "nt"
    app = tmp_path.resolve() / "BatLLM-Helper"
    app.mkdir()
    binary = app / ("BatLLM-Helper.exe" if windows else "BatLLM-Helper")
    check = HARNESS["frozen_executable"]
    with pytest.raises(AcceptanceFailure, match="missing_or_redirected_frozen_executable"):
        check(app.parent, app.name, windows=windows)
    binary.write_bytes(b"not executed")
    assert check(app.parent, app.name, windows=windows) == str(binary)


def test_native_pair_requires_fresh_exact_archive_destination(tmp_path):
    destination = tmp_path / "ollama-linux-amd64.tar.zst"
    check = HARNESS["fresh_archive_destination"]
    assert check(destination, tmp_path) == destination
    for invalid in (Path(destination.name), tmp_path / "other.tar.zst",
                    tmp_path.parent / destination.name):
        with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
            check(invalid, tmp_path)
    destination.write_bytes(b"existing")
    with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
        check(destination, tmp_path)


def test_native_pair_refuses_dangling_archive_symlink(tmp_path):
    destination = tmp_path / "ollama-linux-amd64.tar.zst"
    try:
        destination.symlink_to(tmp_path / "missing")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
        HARNESS["fresh_archive_destination"](destination, tmp_path)


@pytest.mark.parametrize("code,expected", [
    ("release_metadata", "release_metadata"),
    ("distribution_digest", "distribution_digest"),
    ("timeout", "timeout"),
    ("cancelled", "cancelled"),
    ("unrecognised private content", "unknown"),
    (["unhashable"], "unknown"),
    (None, "unknown"),
])
def test_distribution_diagnostic_contains_only_allowlisted_code(code, expected):
    error = SimpleNamespace(code=code, message="private response body")
    assert HARNESS["distribution_failure_code"](error) == expected


@pytest.mark.parametrize("windows,app,name", [
    (False, "game", "BatLLM"), (True, "analyser", "BatLLM-Analyzer"),
])
def test_frozen_native_command_selects_exact_built_binary(tmp_path, windows, app, name):
    binary = tmp_path / name / (name + ".exe" if windows else name)
    binary.parent.mkdir()
    binary.touch()
    assert HARNESS["frozen_window_command"](
        tmp_path, app, 12345, "qwen3:0.6b", windows=windows,
    ) == [str(binary), "--packaging-window-test", "12345", "qwen3:0.6b"]
    binary.unlink()
    with pytest.raises(AcceptanceFailure, match="missing_or_redirected_frozen_executable"):
        HARNESS["frozen_window_command"](
            tmp_path, app, 12345, "qwen3:0.6b", windows=windows,
        )


def test_frozen_native_window_requires_explicit_supported_model(monkeypatch):
    import sys
    from util import frozen_gui

    calls = []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(frozen_gui, "exercise_window",
                        lambda app, port, **kwargs: calls.append((app, port, kwargs)) or 0)
    assert frozen_gui.check_window("game", 12345) == 0
    assert frozen_gui.check_window("game", 12345, live_model="qwen3:0.6b") == 0
    assert frozen_gui.check_window("game", 12345, live_model="unknown:cloud") == 2
    assert frozen_gui.check_window("game", 0, live_model="qwen3:0.6b") == 2
    monkeypatch.setattr(sys, "frozen", False)
    assert frozen_gui.check_window("game", 12345, live_model="qwen3:0.6b") == 2
    assert calls == [
        ("game", 12345, {"live_model": None, "startup_state": None}),
        ("game", 12345, {"live_model": "qwen3:0.6b", "startup_state": None}),
    ]


@pytest.mark.parametrize("response,command", [
    ("not a command", "ERR"), ("M", "S"), ("", "M"),
])
def test_live_window_rejects_invalid_or_repaired_answers(response, command):
    from util.frozen_gui import verify_window_plays

    plays = [{"bot_id": 1, "llm_response": "M", "cmd": "M"},
             {"bot_id": 2, "llm_response": response, "cmd": command}]
    with pytest.raises(RuntimeError):
        verify_window_plays(plays, live_model="qwen3:0.6b")


def test_live_window_accepts_two_unmodified_valid_commands():
    from util.frozen_gui import verify_window_plays

    verify_window_plays([{"bot_id": 1, "llm_response": "M", "cmd": "M"},
                         {"bot_id": 2, "llm_response": "M0.3", "cmd": "M0.3"}],
                        live_model="qwen3:0.6b")


@pytest.mark.parametrize("state", ["missing", "stopped"])
def test_startup_native_command_is_explicit_game_only(tmp_path, state):
    binary = tmp_path / "BatLLM" / "BatLLM"
    binary.parent.mkdir()
    binary.touch()
    command = HARNESS["frozen_window_command"]
    assert command(tmp_path, "game", 12345, None, windows=False, startup_state=state) == [
        str(binary), "--packaging-startup-test", "12345", state]
    with pytest.raises(AcceptanceFailure, match="unexpected_startup_acceptance"):
        command(tmp_path, "game", 12345, "qwen3:0.6b", windows=False, startup_state=state)


def test_startup_window_rejects_invalid_scope(monkeypatch):
    import sys
    from util import frozen_gui

    calls = []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(frozen_gui, "exercise_window",
                        lambda *args, **kwargs: calls.append(kwargs) or 0)
    assert frozen_gui.check_window("game", 12345, startup_state="missing") == 0
    assert frozen_gui.check_window("game", 12345, startup_state="stopped") == 0
    assert frozen_gui.check_window("game", 12345, startup_state="unknown") == 2
    assert frozen_gui.check_window("analyser", 12345, startup_state="missing") == 2
    assert frozen_gui.check_window("game", 12345, live_model="qwen3:0.6b",
                                   startup_state="stopped") == 2
    assert calls == [{"live_model": None, "startup_state": "missing"},
                     {"live_model": None, "startup_state": "stopped"}]


class StartupButton:
    def __init__(self, text, disabled=False):
        self.text = text
        self.disabled = disabled


@pytest.mark.parametrize("state", ["missing", "stopped"])
@pytest.mark.parametrize("defect", [None, "title", "message", "missing_no", "duplicate_no", "disabled_no", "missing_yes"])
def test_startup_decline_recognises_exact_consent_controls(state, defect):
    from util.frozen_gui import startup_decline_button

    endpoint = "http://127.0.0.1:12345"
    title, message = (
        ("Install Ollama", "Ollama is missing.\nOpen guided setup?\nNo install yet.")
        if state == "missing" else
        ("Start Ollama", f"Ollama is unavailable at {endpoint}. Start it now?\n\nBatLLM will warm: smollm2:latest"))
    no = StartupButton("No", disabled=defect == "disabled_no")
    widgets = [SimpleNamespace(text="wrong" if defect == "message" else message)]
    if defect != "missing_yes":
        widgets.append(StartupButton("Yes"))
    if defect != "missing_no":
        widgets.append(no)
    if defect == "duplicate_no":
        widgets.append(StartupButton("No"))
    popup = SimpleNamespace(title="Unexpected" if defect == "title" else title,
                            content=SimpleNamespace(walk=lambda **kwargs: iter(widgets)))
    if defect is None:
        assert startup_decline_button(popup, state, endpoint, StartupButton) is no
    else:
        with pytest.raises(RuntimeError):
            startup_decline_button(popup, state, endpoint, StartupButton)


class SetupField:
    def __init__(self, hint_text, *, readonly=False, text="", disabled=False):
        self.hint_text = hint_text
        self.readonly = readonly
        self.text = text
        self.disabled = disabled


@pytest.mark.parametrize("defect", [
    None, "title", "path_missing", "path_duplicate", "path_editable", "path_found",
    "version_readonly", "version_disabled", "verify_enabled", "resume_enabled",
    "resume_missing", "reinspect_disabled", "cancel_missing",
])
def test_missing_setup_requires_actual_discovery_and_disabled_verification(defect):
    from util.frozen_gui import missing_setup_controls

    path = SetupField("Exact discovered CLI path", readonly=defect != "path_editable",
                      text="/fixture/ollama" if defect == "path_found" else "")
    release = SetupField("Exact stable release (x.y.z)", text="0.40.18",
                         readonly=defect == "version_readonly", disabled=defect == "version_disabled")
    verify = StartupButton("Verify CLI", disabled=defect != "verify_enabled")
    resume = StartupButton("Confirm OS step & verify version", disabled=defect != "resume_enabled")
    reinspect = StartupButton("Reinspect CLI locations", disabled=defect == "reinspect_disabled")
    cancel = StartupButton("Cancel")
    widgets = [release, verify, reinspect]
    if defect != "path_missing":
        widgets.append(path)
    if defect == "path_duplicate":
        widgets.append(path)
    if defect != "resume_missing":
        widgets.append(resume)
    if defect != "cancel_missing":
        widgets.append(cancel)
    popup = SimpleNamespace(title="Unexpected" if defect == "title" else "Ollama setup",
                            content=SimpleNamespace(walk=lambda **kwargs: iter(widgets)))
    if defect is None:
        assert missing_setup_controls(popup, StartupButton, SetupField) == (release, reinspect, cancel)
    else:
        with pytest.raises(RuntimeError):
            missing_setup_controls(popup, StartupButton, SetupField)


@pytest.mark.parametrize("release,confirm_enabled", [
    ("", False), ("v0.40.18", False), ("0.40.18", True), ("0.40.19", True),
])
@pytest.mark.parametrize("defect", [None, "path_mismatch", "path_editable",
                                    "path_disabled", "verify_disabled", "resume_inverted"])
def test_found_setup_requires_exact_cli_and_release_controls(tmp_path, release, confirm_enabled, defect):
    from util.frozen_gui import found_setup_controls

    expected = str(tmp_path / "ollama")
    path = SetupField("Exact discovered CLI path", readonly=defect != "path_editable",
                      text=expected if defect != "path_mismatch" else expected + "-other",
                      disabled=defect == "path_disabled")
    version = SetupField("Exact stable release (x.y.z)", text=release)
    verify = StartupButton("Verify CLI", disabled=defect == "verify_disabled")
    disabled = not confirm_enabled
    if defect == "resume_inverted":
        disabled = not disabled
    resume = StartupButton("Confirm OS step & verify version", disabled=disabled)
    reinspect = StartupButton("Reinspect CLI locations")
    popup = SimpleNamespace(title="Ollama setup", content=SimpleNamespace(
        walk=lambda **kwargs: iter([path, version, verify, resume, reinspect])))
    if defect is None:
        assert found_setup_controls(
            popup, StartupButton, SetupField, expected, confirm_enabled=confirm_enabled,
        ) == (version, reinspect, verify, resume)
    else:
        with pytest.raises(RuntimeError):
            found_setup_controls(popup, StartupButton, SetupField, expected, confirm_enabled=confirm_enabled)


@pytest.mark.parametrize("error,expected", [
    (ConnectionRefusedError(), None),
    (TimeoutError(), "startup_endpoint_probe_timeout"),
    (OSError(), "startup_endpoint_probe_failed"),
])
def test_startup_probe_requires_refusal(monkeypatch, error, expected):
    import socket

    check = HARNESS["require_stopped_endpoint"]

    def fail(address, *, timeout):
        assert address == ("127.0.0.1", 12345) and timeout == 10
        raise error

    monkeypatch.setattr(socket, "create_connection", fail)
    if expected is None:
        check(12345)
    else:
        with pytest.raises(AcceptanceFailure, match=expected):
            check(12345)


def test_startup_accepts_released_loopback_port():
    import socket

    check = HARNESS["require_stopped_endpoint"]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    check(port)


def test_startup_rejects_listening_endpoint():
    import socket

    check = HARNESS["require_stopped_endpoint"]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        with pytest.raises(AcceptanceFailure, match="startup_endpoint_not_refused"):
            check(listener.getsockname()[1])


@pytest.mark.parametrize("last,expected", [
    ("RuntimeError: Unexpected startup consent prompt.", "unexpected_prompt"),
    ("RuntimeError: Expected exactly one enabled button: Start Ollama", "start_control"),
    ("RuntimeError: Settings did not open after declining startup.", "settings_navigation"),
    ("RuntimeError: Missing CLI setup permits verification.", "setup_verification_enabled"),
    ("RuntimeError: Setup reinspection lost the selected release.", "setup_release_lost"),
    ("RuntimeError: private response content", "unknown"),
    ("ValueError: Unexpected startup consent prompt.", "unknown"),
])
def test_startup_diagnostic_is_bounded_and_allowlisted(tmp_path, last, expected):
    path = tmp_path / "diagnostic.txt"
    path.write_bytes(b"x" * 100000 + b"\n" + last.encode() + b"\r\n")
    assert HARNESS["startup_diagnostic_code"](path) == expected


def test_hosted_report_destination_requires_scope_and_fresh_path(monkeypatch, tmp_path):
    check = HARNESS["hosted_report_path"]
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", "krahd/BatLLM")
    monkeypatch.setenv("BATLLM_NATIVE_PAIR", "self-hosted")
    with pytest.raises(AcceptanceFailure, match="explicit_standard_hosted_only"):
        check()
    monkeypatch.setenv("BATLLM_NATIVE_PAIR", "github-hosted")
    path = check()
    assert path == tmp_path / "batllm-native-pair-report.json"
    path.write_text("existing")
    with pytest.raises(AcceptanceFailure, match="report_destination_exists"):
        check()


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("defect", [None, "home", "tmp", "app", "root", "missing_directory",
                                    "relative", "redirect", "appdata"])
def test_native_default_profile_is_disposable(tmp_path, windows, defect):
    from util.frozen_gui import native_default_profile

    root = tmp_path / ("other" if defect == "root" else "batllm-native-pair")
    home = root / "home"
    for name in ("home", "tmp", "app"):
        if defect != "missing_directory" or name != "tmp":
            (root / name).mkdir(parents=True)
    env = {"HOME": str(home), "TMPDIR": str(root / "tmp"), "BATLLM_HOME": str(root / "app"),
           "USERPROFILE": str(home), "APPDATA": str(home)}
    if defect in ("home", "tmp", "app", "appdata"):
        key = {"home": "HOME", "tmp": "TMPDIR", "app": "BATLLM_HOME", "appdata": "APPDATA"}[defect]
        env[key] = str(tmp_path)
    profile = home / ("BatLLM" if windows else ".local/share/BatLLM")
    if defect == "redirect":
        profile.parent.mkdir(parents=True, exist_ok=True)
        try:
            profile.symlink_to(tmp_path, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
    if defect == "relative":
        home = Path("home")
    if defect is None or (defect == "appdata" and not windows):
        assert native_default_profile(env, home, windows=windows) == profile
    else:
        with pytest.raises(RuntimeError, match="Unexpected native default-profile scope"):
            native_default_profile(env, home, windows=windows)

class SaveButton:
    def __init__(self, text, disabled=False):
        self.text, self.disabled, self.events = text, disabled, []

    def dispatch(self, event):
        self.events.append(event)


class SaveField:
    text = "session-2026-12-10-12-00-00.json"
    readonly = False
    disabled = False


def save_widgets(*widgets):
    return SimpleNamespace(walk=lambda **_kwargs: iter(widgets))


def save_popup(title, *widgets):
    return SimpleNamespace(title=title, content=save_widgets(*widgets))


def test_native_save_dialog_actual_control_sequence(tmp_path):
    from util.frozen_gui import drive_native_save_dialog
    session = tmp_path / "saved_sessions" / "window-check.json"
    session.parent.mkdir()
    launch, yes, no = map(SaveButton, ("Save Session", "Yes", "No"))
    save, cancel = map(SaveButton, ("Save", "Cancel"))
    home = save_widgets(launch)
    confirm = save_popup("Save Session", SimpleNamespace(text="Are you sure you want to save the session?"), yes, no)
    field = SaveField()
    filename = save_popup("Save as", SimpleNamespace(text="Please enter a filename:"), field, save, cancel)

    def drive(phase, *popups):
        return drive_native_save_dialog(phase, list(popups), home, SaveButton, SaveField, session)

    assert drive(0) == 1
    assert drive(1) == 1
    assert drive(1, confirm) == 2
    assert no.events == ["on_release"] and not yes.events
    assert drive(2, confirm) == 2
    assert drive(2) == 3
    assert launch.events == ["on_press", "on_press"]
    assert drive(3, confirm) == 4
    assert yes.events == ["on_release"]
    assert drive(4, filename, confirm) == 4
    assert drive(4, filename) == 5
    assert field.text == session.name and save.events == ["on_release"]
    assert not cancel.events
    assert drive(5, filename) == 5
    session.write_text("saved")
    assert drive(5) == 6


@pytest.mark.parametrize("phase,title", [(0, "Save as"), (1, "Other"), (3, "Save as"), (5, "Replace Session")])
def test_native_save_dialog_rejects_unexpected_modal(tmp_path, phase, title):
    from util.frozen_gui import drive_native_save_dialog
    with pytest.raises(RuntimeError, match="Unexpected native save modal"):
        drive_native_save_dialog(phase, [save_popup(title)], save_widgets(), SaveButton,
                                 SaveField, tmp_path / "window-check.json")


@pytest.mark.parametrize("phase,exists", [(0, True), (2, True), (5, False)])
def test_native_save_dialog_requires_fresh_path_and_completed_write(tmp_path, phase, exists):
    from util.frozen_gui import drive_native_save_dialog
    session = tmp_path / "saved_sessions" / "window-check.json"
    session.parent.mkdir()
    if exists:
        session.touch()
    with pytest.raises(RuntimeError, match="Native save"):
        drive_native_save_dialog(phase, [], save_widgets(), SaveButton, SaveField, session)


@pytest.mark.parametrize("defect", ["message", "missing_field", "readonly", "disabled", "default", "save_disabled"])
def test_native_save_dialog_rejects_malformed_filename_modal(tmp_path, defect):
    from util.frozen_gui import drive_native_save_dialog
    field = SaveField()
    if defect == "readonly":
        field.readonly = True
    elif defect == "disabled":
        field.disabled = True
    elif defect == "default":
        field.text = "wrong.json"
    label = SimpleNamespace(text="wrong" if defect == "message" else "Please enter a filename:")
    widgets = [label, SaveButton("Save", disabled=defect == "save_disabled"), SaveButton("Cancel")]
    if defect != "missing_field":
        widgets.append(field)
    with pytest.raises(RuntimeError, match="Unexpected native save filename dialog|Expected exactly one enabled button"):
        drive_native_save_dialog(4, [save_popup("Save as", *widgets)], save_widgets(),
                                 SaveButton, SaveField, tmp_path / "window-check.json")


def test_native_save_dialog_rejects_unexpected_cancelled_save(tmp_path):
    from util.frozen_gui import drive_native_save_dialog
    (tmp_path / "session-unexpected.json").touch()
    with pytest.raises(RuntimeError, match="Native save cancellation"):
        drive_native_save_dialog(2, [], save_widgets(), SaveButton, SaveField,
                                 tmp_path / "window-check.json")


def test_native_final_results_waits_for_actual_game_over_and_dismissal():
    from util.frozen_gui import drive_native_final_results
    state = {1: {"health": 100}, 2: {"health": 97.5}}
    calls = []
    popup = SimpleNamespace(
        title="Game Over",
        content=SimpleNamespace(text="Final Results:\n\nBot 1's health: 100\nBot 2's health: 97.5\n"),
        dismiss=lambda: calls.append("dismiss"))
    assert drive_native_final_results(-2, [], state) == -2
    assert drive_native_final_results(-2, [popup], state) == -1
    assert drive_native_final_results(-1, [popup], state) == -1
    assert calls == ["dismiss"]
    assert drive_native_final_results(-1, [], state) == 0


@pytest.mark.parametrize("defect", ["title", "results", "multiple"])
def test_native_final_results_refuses_unrelated_or_incorrect_modal(defect):
    from util.frozen_gui import drive_native_final_results
    state = {1: {"health": 100}, 2: {"health": 100}}
    calls = []
    popup = SimpleNamespace(
        title="Other" if defect == "title" else "Game Over",
        content=SimpleNamespace(text="incorrect" if defect == "results" else
                                "Final Results:\n\nBot 1's health: 100\nBot 2's health: 100\n"),
        dismiss=lambda: calls.append("dismiss"))
    with pytest.raises(RuntimeError, match="Unexpected native final-results modal"):
        drive_native_final_results(-2, [popup, popup] if defect == "multiple" else [popup], state)
    assert not calls


@pytest.mark.parametrize("message,expected", [
    ("Unexpected native final-results modal.", "final_results_modal"),
    ("Unexpected native save modal.", "save_modal"),
    ("Native save dialog did not write the expected session.", "save_file_missing"),
    ("private response body", "unknown"),
])
def test_native_window_failure_diagnostic_is_content_free(tmp_path, message, expected):
    path = tmp_path / "diagnostic.txt"
    path.write_text("Traceback:\nRuntimeError: " + message + "\n", encoding="utf-8")
    assert HARNESS["startup_diagnostic_code"](path) == expected


def native_selection_fixture():
    model = "qwen3:0.6b"
    values = {"model": model, "last_served_model": ""}
    config = SimpleNamespace(get=lambda _section, key: values[key])
    calls = []
    config_button, spinner, picker, use = map(SaveButton, ("Ollama Config", model, model, "Use Selected"))
    home = SimpleNamespace(go_to_settings_screen=lambda: calls.append("home_settings"))
    settings = save_widgets(config_button)
    settings.go_to_home_screen = lambda: calls.append("settings_home")
    local = save_widgets(use)
    local.ids = SimpleNamespace(local_spinner=spinner)
    local.local_models = []
    local.selected_local_model = model
    local.output_log = ""
    local.go_to_settings_screen = lambda: calls.append("config_settings")
    screens = {"home": home, "settings": settings, "ollama_config": local}
    root = SimpleNamespace(current="home", transition=SimpleNamespace(is_active=False), get_screen=screens.__getitem__)
    return SimpleNamespace(model=model, values=values, config=config, calls=calls, root=root,
                           local=local, config_button=config_button, spinner=spinner, picker=picker, use=use)


def test_native_model_selection_uses_real_control_sequence():
    from util.frozen_gui import drive_native_model_selection

    f = native_selection_fixture()

    checks = []

    def drive(phase, *popups):
        return drive_native_model_selection(phase, f.root, popups, SaveButton, f.config, f.model, checks.append)

    assert drive(0) == 1
    f.root.current = "settings"
    assert drive(1) == 2
    assert f.config_button.events == ["on_release"]
    f.root.current = "ollama_config"
    assert drive(2) == 2
    f.local.local_models = [f.model]
    assert drive(2) == 3
    assert f.spinner.events == ["on_press"]
    assert drive(3) == 3
    popup = save_popup("Local Models", f.picker)
    assert drive(3, popup) == 4
    assert f.picker.events == ["on_release"]
    assert drive(4, popup) == 4
    assert drive(4) == 5
    assert f.use.events == ["on_press"]
    assert drive(5) == 5
    f.values["last_served_model"] = f.model
    assert drive(5) == 5  # preferences alone do not prove readiness
    f.local.output_log = "[12:00:00] Model ready: " + f.model
    assert drive(5) == 6
    f.root.current = "settings"
    assert drive(6) == 7
    f.root.current = "home"
    assert drive(7) == 8
    assert f.calls == ["home_settings", "config_settings", "settings_home"]
    assert checks == [False, True]


@pytest.mark.parametrize("defect", ["preexisting", "inventory", "spinner", "picker", "disabled",
                                     "selection", "last_served", "model", "navigation", "modal"])
def test_native_model_selection_rejects_unverified_controls_or_state(defect):
    from util.frozen_gui import drive_native_model_selection

    f = native_selection_fixture()
    f.local.local_models = [f.model]
    f.root.current = "ollama_config"
    phase, popups = 2, []
    if defect == "preexisting":
        phase, f.root.current = 0, "home"
        f.values["last_served_model"] = f.model
    elif defect == "inventory":
        f.local.local_models.append("unexpected:latest")
    elif defect == "spinner":
        f.spinner.disabled = True
    elif defect in ("picker", "disabled"):
        phase = 3
        f.picker.disabled = defect == "disabled"
        popups = [save_popup("Other" if defect == "picker" else "Local Models", f.picker)]
    elif defect == "selection":
        phase = 4
        f.local.selected_local_model = "unexpected:latest"
    elif defect in ("last_served", "model"):
        phase = 5
        f.local.output_log = "[12:00:00] Model ready: " + f.model
        if defect == "model":
            f.values.update(model="unexpected:latest", last_served_model=f.model)
    elif defect == "navigation":
        f.root.current = "home"
    else:
        popups = [save_popup("Other")]
    with pytest.raises(RuntimeError, match="Native|native|Expected exactly one enabled button"):
        drive_native_model_selection(phase, f.root, popups, SaveButton, f.config, f.model,
                                     lambda resident: pytest.fail("unexpected residency check"))
    assert not f.use.events


@pytest.mark.parametrize("content,code", [
    ("llm: {model: 'qwen3:0.6b', last_served_model: 'qwen3:0.6b'}", None),
    ("llm: {model: 'qwen3:0.6b'}", "native_model_preferences_mismatch"),
    ("llm: {model: 'other', last_served_model: 'qwen3:0.6b'}", "native_model_preferences_mismatch"),
    ("llm: []", "native_model_preferences_mismatch"),
    ("llm: [", "native_model_preferences_unreadable"),
    (None, "native_model_preferences_missing_or_redirected"),
])
def test_native_model_selection_requires_saved_preferences(tmp_path, content, code):
    path = tmp_path / "config.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    verify = HARNESS["verify_native_prepared_preferences"]
    if code is None:
        verify(path, "qwen3:0.6b")
    else:
        with pytest.raises(AcceptanceFailure, match=code):
            verify(path, "qwen3:0.6b")


def cold_fixture():
    model = SimpleNamespace(name="qwen3:0.6b", digest="abc", remote_model=None, remote_host=None)
    child = SimpleNamespace(pid=123, poll=Mock(return_value=None))
    runtime = Mock(endpoint="http://127.0.0.1:12345")
    runtime.inspect_lifecycle.return_value = SimpleNamespace(
        inspection=SimpleNamespace(verified_runtime=True),
        ownership=SimpleNamespace(receipt_status="matched", listener_matches=True,
                                  receipt=SimpleNamespace(pid=123)))
    runtime.list_models.return_value = (model,)
    runtime.list_running_models.side_effect = [(model,), ()]
    runtime.unload.return_value = SimpleNamespace(disposition="unloaded", model=model.name,
                                                  digest=model.digest, endpoint=runtime.endpoint)
    return runtime, child, model


@pytest.mark.parametrize("resident", [True, False])
def test_cold_preparation_requires_exact_unload_only_if_resident(resident):
    runtime, child, model = cold_fixture()
    if not resident:
        runtime.list_running_models.side_effect = [(), ()]
    HARNESS["ensure_native_cold_model"](runtime, child, model)
    if resident:
        runtime.unload.assert_called_once_with(model.name, expected_digest=model.digest,
                                               confirm_shared=True, timeout=30)
    else:
        runtime.unload.assert_not_called()


@pytest.mark.parametrize("defect,code", [
    ("child", "native_cold_child_exited"),
    ("owner", "native_cold_ownership_unverified"),
    ("inventory", "native_cold_inventory_changed"),
    ("running", "native_cold_running_identity_changed"),
    ("ack", "native_cold_unload_unverified"),
    ("still_running", "native_cold_state_unverified"),
    ("removed", "native_cold_state_unverified"),
])
def test_cold_preparation_rejects_changed_identity_or_state(defect, code):
    runtime, child, model = cold_fixture()
    if defect == "child":
        child.poll.return_value = 1
    elif defect == "owner":
        runtime.inspect_lifecycle.return_value.ownership.receipt.pid = 456
    elif defect == "inventory":
        runtime.list_models.return_value = ()
    elif defect == "running":
        runtime.list_running_models.side_effect = [(SimpleNamespace(name="other", digest="bad"),)]
    elif defect == "ack":
        runtime.unload.return_value.disposition = "already_absent"
    elif defect == "still_running":
        runtime.list_running_models.side_effect = [(model,), (model,)]
    else:
        runtime.list_models.side_effect = [(model,), ()]
    with pytest.raises(AcceptanceFailure, match=code):
        HARNESS["ensure_native_cold_model"](runtime, child, model)
    if defect in ("child", "owner", "inventory", "running"):
        runtime.unload.assert_not_called()


@pytest.mark.parametrize("resident,defect", [(False, None), (True, None),
    (False, "unexpected_running"), (True, "missing"), (True, "digest"),
    (True, "remote"), (False, "installed"), (True, "additional")])
def test_native_residency_requires_exact_inventory(resident, defect):
    from util.frozen_gui import verify_native_model_residency

    runtime, _, model = cold_fixture()
    runtime.list_running_models.side_effect = None
    runtime.list_running_models.return_value = (model,) if resident else ()
    if defect == "unexpected_running":
        runtime.list_running_models.return_value = (model,)
    elif defect == "missing":
        runtime.list_running_models.return_value = ()
    elif defect in ("digest", "remote"):
        changed = SimpleNamespace(**vars(model))
        if defect == "digest":
            changed.digest = "bad"
        else:
            changed.remote_host = "other"
        runtime.list_running_models.return_value = (changed,)
    elif defect == "installed":
        runtime.list_models.return_value = ()
    elif defect == "additional":
        runtime.list_running_models.return_value = (model, model)
    if defect:
        with pytest.raises(RuntimeError, match="Native model residency differs"):
            verify_native_model_residency(runtime, model.name, model.digest, resident=resident)
    else:
        verify_native_model_residency(runtime, model.name, model.digest, resident=resident)
    runtime.unload.assert_not_called()


@pytest.mark.parametrize("phase", [4, 5])
def test_native_selection_stops_on_residency_failure(phase):
    from util.frozen_gui import drive_native_model_selection

    f = native_selection_fixture()
    f.root.current = "ollama_config"
    f.local.local_models = [f.model]
    if phase == 5:
        f.local.output_log = "[12:00:00] Model ready: " + f.model
        f.values["last_served_model"] = f.model

    def reject(resident):
        assert resident is (phase == 5)
        raise RuntimeError("Native model residency differs from the expected state.")

    with pytest.raises(RuntimeError, match="Native model residency differs"):
        drive_native_model_selection(phase, f.root, [], SaveButton, f.config, f.model, reject)
    assert not f.use.events and not f.calls


@pytest.mark.parametrize("digest", ["a" * 64, "sha256:" + "b" * 64])
def test_native_residency_check_constructs_real_pinned_manager(monkeypatch, digest):
    from modelito.runtime import RuntimeManager
    from util import frozen_gui

    observations = []

    def observe(runtime, model, expected_digest, *, resident):
        assert isinstance(runtime, RuntimeManager)
        assert runtime.endpoint == "http://127.0.0.1:12345"
        assert runtime.application_id == "batllm-native-window-acceptance"
        assert model == "qwen3:0.6b" and expected_digest == digest
        observations.append((runtime, resident))

    monkeypatch.setattr(frozen_gui, "verify_native_model_residency", observe)
    check = frozen_gui.native_residency_check(12345, "qwen3:0.6b", digest)
    check(False)
    check(True)
    assert [resident for _, resident in observations] == [False, True]
    assert observations[0][0] is observations[1][0]


@pytest.mark.parametrize("digest", ["", "a" * 63, "g" * 64])
def test_native_residency_check_rejects_invalid_digest(digest):
    from util.frozen_gui import native_residency_check

    with pytest.raises(RuntimeError, match="Native model residency differs"):
        native_residency_check(12345, "qwen3:0.6b", digest)


@pytest.mark.parametrize("defect", [None, "missing", "extra", "remote", "digest", "duplicate",
                                     "wrong_resident", "two_resident", "stale_resident"])
def test_native_switch_requires_both_exact_local_models_and_selected_residency(defect):
    from util.frozen_gui import NATIVE_SWITCH_MODEL, verify_native_switch_inventory

    primary = SimpleNamespace(name="qwen3:0.6b", digest="a" * 64,
                              remote_model=None, remote_host=None)
    alternate = SimpleNamespace(name=NATIVE_SWITCH_MODEL, digest="b" * 64,
                                remote_model=None, remote_host=None)
    expected = {primary.name: primary.digest, alternate.name: alternate.digest}
    installed, running, target = [primary, alternate], [alternate], alternate.name
    if defect == "missing":
        installed = [primary]
    elif defect == "extra":
        installed.append(SimpleNamespace(name="extra"))
    elif defect == "remote":
        alternate.remote_host = "remote"
    elif defect == "digest":
        alternate.digest = "c" * 64
    elif defect == "duplicate":
        installed = [primary, primary]
    elif defect == "wrong_resident":
        running = [primary]
    elif defect == "two_resident":
        running = [primary, alternate]
    elif defect == "stale_resident":
        target = None
    runtime = SimpleNamespace(list_models=lambda **_: installed,
                              list_running_models=lambda **_: running)
    if defect is None:
        verify_native_switch_inventory(runtime, expected, target)
        runtime.list_running_models = lambda **_: []
        verify_native_switch_inventory(runtime, expected, None)
    else:
        with pytest.raises(RuntimeError, match="Native model residency"):
            verify_native_switch_inventory(runtime, expected, target)


def test_native_switch_requires_fresh_readiness_on_return_to_original_model():
    from util.frozen_gui import NATIVE_SWITCH_MODEL, drive_native_model_selection

    f = native_selection_fixture()
    f.root.current = "ollama_config"
    f.local.local_models = [NATIVE_SWITCH_MODEL, f.model]
    f.values.update(model=NATIVE_SWITCH_MODEL, last_served_model=NATIVE_SWITCH_MODEL)
    f.local.output_log = "[12:00:00] Model ready: " + f.model
    checks = []

    def drive(phase):
        return drive_native_model_selection(
            phase, f.root, [], SaveButton, f.config, f.model, checks.append,
            inventory=[f.model, NATIVE_SWITCH_MODEL], previous_model=NATIVE_SWITCH_MODEL,
            ready_before=1)

    assert drive(4) == 5
    assert checks == [False]
    assert drive(5) == 5
    f.values.update(model=f.model, last_served_model=f.model)
    assert drive(5) == 5
    f.local.output_log += "\n[12:00:01] Model ready: " + f.model
    assert drive(5) == 6
    assert checks == [False, True]


@pytest.mark.parametrize("digest", ["", "a" * 64, "dbc9f6c89cb0" + "g" * 52])
def test_switch_manifest_refuses_unpinned_or_malformed_digest(tmp_path, digest):
    with pytest.raises(AcceptanceFailure, match="switch_model_digest_changed"):
        HARNESS["verify_switch_manifest"](tmp_path, digest)


def test_native_switch_completes_all_three_actual_control_sequences():
    from util.frozen_gui import NATIVE_SWITCH_MODEL, drive_native_model_selection

    f = native_selection_fixture()
    targets = (f.model, NATIVE_SWITCH_MODEL, f.model)
    checks = []
    for index, target in enumerate(targets):
        previous = targets[index - 1] if index else None

        def drive(phase, *popups):
            return drive_native_model_selection(
                phase, f.root, popups, SaveButton, f.config, target,
                lambda resident: checks.append(target if resident else previous),
                inventory=[f.model, NATIVE_SWITCH_MODEL], previous_model=previous,
                ready_before=targets[:index].count(target))

        f.root.current = "home"
        assert drive(0) == 1
        f.root.current = "settings"
        assert drive(1) == 2
        f.root.current = "ollama_config"
        f.local.local_models = [NATIVE_SWITCH_MODEL, f.model]
        f.spinner.text = previous or target
        assert drive(2) == 3
        assert drive(3) == 3
        item = SaveButton(target)
        popup = save_popup("Local Models", item)
        assert drive(3, popup) == 4
        assert item.events == ["on_release"]
        assert drive(4, popup) == 4
        f.local.selected_local_model = target
        assert drive(4) == 5
        assert drive(5) == 5
        f.values.update(model=target, last_served_model=target)
        assert drive(5) == 5
        f.local.output_log += "\n[12:00:00] Model ready: " + target
        assert drive(5) == 6
        f.root.current = "settings"
        assert drive(6) == 7
        f.root.current = "home"
        assert drive(7) == 8
    assert checks == [None, f.model, f.model, NATIVE_SWITCH_MODEL, NATIVE_SWITCH_MODEL, f.model]
    assert f.use.events == ["on_press"] * 3


@pytest.mark.parametrize("content", [None,
    "llm: {model: other, last_served_model: qwen3:0.6b}",
    "llm: {model: qwen3:0.6b, last_served_model: qwen3:0.6b}"])
def test_switch_preference_witness_reads_saved_bytes(tmp_path, content):
    from util.frozen_gui import verify_saved_native_selection

    path = tmp_path / "config.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    if content is not None and "other" not in content:
        verify_saved_native_selection(path, "qwen3:0.6b")
    else:
        with pytest.raises(RuntimeError, match="Native prepared-model preferences differ"):
            verify_saved_native_selection(path, "qwen3:0.6b")
