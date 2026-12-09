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
        ("game", 12345, {"live_model": None}),
        ("game", 12345, {"live_model": "qwen3:0.6b"}),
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
