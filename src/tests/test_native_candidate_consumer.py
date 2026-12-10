"""Offline rejection checks for the explicitly gated native pair harness."""
from pathlib import Path
import runpy
from types import SimpleNamespace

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
