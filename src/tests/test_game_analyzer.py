from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from analyzer_model import AnalyzerSessionModel
from game.session_schema import (
    SessionFormatError,
    UnsupportedLegacySession,
    build_session_payload,
    load_session_payload,
    recent_session_paths,
    validate_session_payload,
)
from util.version import current_app_version
from view.analyzer_load_screen import AnalyzerLoadScreen
from view.analyzer_review_screen import AnalyzerReviewScreen


def _sample_payload() -> dict:
    games = [
        {
            "game_id": 1,
            "start_time": "2026-04-04T10:00:00",
            "end_time": "2026-04-04T10:05:00",
            "winner": 1,
            "rounds": [
                {
                    "round": 1,
                    "start_time": "2026-04-04T10:00:00",
                    "end_time": "2026-04-04T10:01:00",
                    "gameplay_settings_snapshot": {
                        "bot_diameter": 0.1,
                        "bot_step_length": 0.03,
                        "bullet_damage": 5,
                        "bullet_diameter": 0.02,
                        "bullet_step_length": 0.01,
                        "shield_size": 70,
                        "shield_initial_state": True,
                        "initial_health": 30,
                        "turns_per_round": 2,
                        "total_rounds": 2,
                    },
                    "initial_state": {
                        "1": {"id": 1, "health": 30, "x": 0.2, "y": 0.5, "rot": 0, "shield": False},
                        "2": {"id": 2, "health": 30, "x": 0.4, "y": 0.5, "rot": 180, "shield": False},
                    },
                    "prompts": [
                        {"bot_id": 1, "prompt": "Reply with exactly B"},
                        {"bot_id": 2, "prompt": "Reply with exactly S1"},
                    ],
                    "turns": [
                        {
                            "turn": 1,
                            "start_time": "2026-04-04T10:00:01",
                            "end_time": "2026-04-04T10:00:05",
                            "pre_state": {
                                "1": {"id": 1, "health": 30, "x": 0.2, "y": 0.5, "rot": 0, "shield": False},
                                "2": {"id": 2, "health": 30, "x": 0.4, "y": 0.5, "rot": 180, "shield": False},
                            },
                            "post_state": {
                                "1": {"id": 1, "health": 30, "x": 0.2, "y": 0.5, "rot": 0, "shield": False},
                                "2": {"id": 2, "health": 25, "x": 0.4, "y": 0.5, "rot": 180, "shield": True},
                            },
                            "plays": [
                                {"bot_id": 1, "llm_response": "B", "cmd": "B"},
                                {"bot_id": 2, "llm_response": "S1", "cmd": "S1"},
                            ],
                        }
                    ],
                }
            ],
        }
    ]
    return build_session_payload(
        games=deepcopy(games),
        app_version=current_app_version(),
        saved_at="2026-04-04T10:06:00",
        llm_metadata={
            "configured_model": "smollm2",
            "last_served_model": "smollm2",
            "request_timeout": 35.0,
            "warmup_timeout": 45.0,
            "url": "http://localhost",
            "port": 11434,
            "config_snapshot": {"num_ctx": 4096, "temperature": 0.2},
            "provider_metadata": {"context_window": 4096, "model": "smollm2"},
        },
    )


def _load_module(module_name: str, monkeypatch):
    fake_window = SimpleNamespace(
        size=(1280, 720),
        bind=lambda *args, **kwargs: None,
        unbind=lambda *args, **kwargs: None,
        maximize=lambda *args, **kwargs: None,
    )
    monkeypatch.setattr("kivy.lang.Builder.load_file", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("util.paths.register_kivy_resource_paths", lambda: None)
    monkeypatch.setattr("kivy.core.window.Window", fake_window, raising=False)
    monkeypatch.setattr("kivymd.theming.Window", fake_window, raising=False)
    if module_name in sys.modules:
        return importlib.reload(sys.modules[module_name])
    return importlib.import_module(module_name)


class _FakeScreenManager:
    def __init__(self, *args, **kwargs):
        self.transition = kwargs.get("transition")
        self._screens = {}

    def add_widget(self, widget) -> None:
        self._screens[widget.name] = widget

    def has_screen(self, name: str) -> bool:
        return name in self._screens


class _FakeScreen:
    def __init__(self, name: str):
        self.name = name
        self.on_request_close = lambda *args, **kwargs: True


def test_validate_session_payload_rejects_legacy_list() -> None:
    legacy = [{"game_id": 1, "rounds": []}]

    try:
        validate_session_payload(legacy)
    except UnsupportedLegacySession as exc:
        assert "legacy BatLLM format" in str(exc)
    else:
        raise AssertionError("Legacy list payload should be rejected")


def test_v2_validation_rejects_non_mapping_nested_bot_state() -> None:
    payload = _sample_payload()
    payload["games"][0]["rounds"][0]["turns"][0]["pre_state"]["1"] = "invalid"

    with pytest.raises(SessionFormatError, match="must be a mapping"):
        validate_session_payload(payload)


def test_load_session_payload_reports_invalid_json(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")

    try:
        load_session_payload(broken)
    except SessionFormatError as exc:
        assert "Invalid JSON" in str(exc)
    else:
        raise AssertionError("Broken JSON should raise SessionFormatError")


def test_analyzer_model_replays_turns_and_preserves_selection_state() -> None:
    model = AnalyzerSessionModel(_sample_payload(), "session.json")
    model.set_game_index(0)
    model.set_round_index(0)
    model.set_flat_index(1)

    rows = model.session_tree_rows()

    assert model.game_index == 0
    assert model.round_index == 0
    assert model.flat_index == 1
    assert any(row.kind == "turn" and "damage" in row.badge_tokens for row in rows)
    assert "bullet_diameter" in model.format_round_settings()
    assert "bullet_damage" in model.format_round_settings()
    assert "Bot 2 took 5 damage" in model.format_insights()
    assert model.current_turn_replay() is not None
    assert model.current_turn_replay().mismatch is False
    metadata = model.format_model_metadata()
    assert "Configured model" in metadata
    assert "Warmup timeout" in metadata
    assert "context_window" in metadata


def test_analyzer_model_metadata_tracks_round_not_current_configuration():
    payload = _sample_payload()
    first = payload["games"][0]["rounds"][0]
    first["inference"] = {"provider": "ollama", "model": "qwen3:0.6b"}
    second = deepcopy(first)
    second["round"] = 2
    second["inference"] = {"provider": "ollama", "model": "smollm2:135m-instruct-q4_0"}
    payload["games"][0]["rounds"].append(second)
    payload["llm_metadata"]["configured_model"] = "different-at-save"
    model = AnalyzerSessionModel(validate_session_payload(payload), "session.json")

    assert "[b]Recorded round model[/b]: qwen3:0.6b" in model.format_model_metadata()
    assert "[b]Configured model[/b]: different-at-save" in model.format_model_metadata()
    model.set_round_index(1)
    text = model.format_model_metadata()
    assert "[b]Recorded round model[/b]: smollm2:135m-instruct-q4_0" in text
    assert "qwen3:0.6b" not in text
    model.set_round_index(0)
    assert "[b]Recorded round model[/b]: qwen3:0.6b" in model.format_model_metadata()


@pytest.mark.parametrize("route", [None, {}, [], {"provider": "ollama"},
                                    {"provider": "ollama", "model": 7},
                                    {"provider": "", "model": "qwen3"},
                                    {"provider": "ollama", "model": " "}])
def test_analyzer_model_metadata_does_not_infer_missing_round_route(route):
    payload = _sample_payload()
    payload["games"][0]["rounds"][0]["inference"] = route
    text = AnalyzerSessionModel(validate_session_payload(payload), "session.json").format_model_metadata()
    assert "No inference route was recorded for this round." in text
    assert "Recorded round model" not in text
    assert "[b]Configured model[/b]: smollm2" in text


def test_analyzer_model_metadata_escapes_route_without_session_metadata():
    payload = _sample_payload()
    payload.pop("llm_metadata")
    payload["games"][0]["rounds"][0]["inference"] = {
        "provider": "[ref=attack]ollama[/ref]", "model": "[b]model[/b]",
    }
    text = AnalyzerSessionModel(validate_session_payload(payload), "session.json").format_model_metadata()
    assert "&bl;ref=attack&br;ollama&bl;/ref&br;" in text
    assert "&bl;b&br;model&bl;/b&br;" in text
    assert "No saved model metadata was recorded for this session." in text


def test_analyzer_load_screen_opens_valid_session(tmp_path: Path) -> None:
    payload = _sample_payload()
    session_path = tmp_path / "session.json"
    session_path.write_text(json.dumps(payload), encoding="utf-8")

    review_screen = SimpleNamespace(model=None)
    review_screen.load_session = lambda model: setattr(review_screen, "model", model)

    manager = SimpleNamespace(
        current="analyzer_load",
        get_screen=lambda name: review_screen if name == "analyzer_review" else None,
    )
    load_screen = SimpleNamespace(
        selected_path=str(session_path),
        status_text="",
        manager=manager,
    )

    AnalyzerLoadScreen.open_selected_session(load_screen)

    assert manager.current == "analyzer_review"
    assert review_screen.model is not None
    assert review_screen.model.source_name == "session.json"


def test_analyzer_load_screen_escape_goes_back(monkeypatch) -> None:
    screen = AnalyzerLoadScreen()
    go_back_called = {"value": False}

    monkeypatch.setattr(
        screen,
        "go_back",
        lambda: go_back_called.__setitem__("value", True),
    )

    assert screen.handle_window_key_down(None, 27) is True
    assert go_back_called["value"] is True


@pytest.mark.parametrize("browse_elsewhere", [False, True])
def test_refresh_rescans_directory_and_preserves_selection(tmp_path, monkeypatch,
                                                         browse_elsewhere) -> None:
    from kivy.clock import Clock
    from kivy.uix.filechooser import FileChooserController

    saved_dir = tmp_path / "saved"
    saved_dir.mkdir()
    browsed_dir = tmp_path / "elsewhere" if browse_elsewhere else saved_dir
    browsed_dir.mkdir(exist_ok=True)
    selected = browsed_dir / "selected.json"
    selected.write_text(json.dumps(_sample_payload()), encoding="utf-8")
    chooser = FileChooserController(path=str(browsed_dir), filters=["*.json"])
    # Exercise Kivy's real directory scan and refresh trigger without rendering entries.
    monkeypatch.setattr(chooser, "_create_entry_widget", lambda ctx: SimpleNamespace(
        path=ctx["path"], selected=False))
    screen = AnalyzerLoadScreen()
    screen.ids["filechooser"] = chooser
    monkeypatch.setattr(screen, "default_saved_sessions_dir", lambda: saved_dir)
    chooser.bind(selection=lambda _chooser, selection: screen.on_file_selection(selection))
    Clock.tick()
    chooser.selection = [str(selected)]
    assert "Games: 1" in screen.summary_text

    added = browsed_dir / "new.json"
    added.write_text(json.dumps(_sample_payload()), encoding="utf-8")
    recent = saved_dir / "recent.json"
    recent.write_text(json.dumps(_sample_payload()), encoding="utf-8")
    # A selected file can also change in place; its preview must be revalidated.
    selected.write_text("[]", encoding="utf-8")
    assert str(added) not in chooser.files

    screen.refresh_recent_sessions()
    Clock.tick()

    assert str(added) in chooser.files
    assert "recent.json" in screen.recent_sessions_text
    assert chooser.path == str(browsed_dir)
    assert chooser.selection == [str(selected)]
    assert screen.selected_path == str(selected)
    assert "legacy BatLLM format" in screen.status_text

    selected.unlink()
    added.unlink()
    screen.refresh_recent_sessions()
    Clock.tick()

    assert str(selected) not in chooser.files
    assert str(added) not in chooser.files
    assert chooser.selection == []
    assert screen.selected_path == ""
    assert screen.status_text == "Awaiting selection."
    chooser._update_files_ev.cancel()


def test_analyzer_review_screen_escape_goes_back(monkeypatch) -> None:
    screen = AnalyzerReviewScreen()
    go_back_called = {"value": False}

    monkeypatch.setattr(
        screen,
        "go_back",
        lambda: go_back_called.__setitem__("value", True),
    )

    assert screen.handle_window_key_down(None, 27) is True
    assert go_back_called["value"] is True


def test_main_app_build_includes_analyzer_screens(monkeypatch) -> None:
    main_module = _load_module("main", monkeypatch)
    monkeypatch.setattr(main_module, "ScreenManager", _FakeScreenManager)
    monkeypatch.setattr(main_module, "HomeScreen", _FakeScreen)
    monkeypatch.setattr(main_module, "SettingsScreen", _FakeScreen)
    monkeypatch.setattr(main_module, "HistoryScreen", _FakeScreen)
    monkeypatch.setattr(main_module, "OllamaConfigScreen", _FakeScreen)
    monkeypatch.setattr(main_module, "AnalyzerLoadScreen", _FakeScreen)
    monkeypatch.setattr(main_module, "AnalyzerReviewScreen", _FakeScreen)
    app = main_module.BatLLM()

    root = app.build()

    assert root.has_screen("analyzer_load")
    assert root.has_screen("analyzer_review")


def test_standalone_analyzer_builds_without_ollama(monkeypatch) -> None:
    analyzer_module = _load_module("analyzer_main", monkeypatch)
    monkeypatch.setattr(analyzer_module, "ScreenManager", _FakeScreenManager)
    monkeypatch.setattr(analyzer_module, "AnalyzerLoadScreen", _FakeScreen)
    monkeypatch.setattr(analyzer_module, "AnalyzerReviewScreen", _FakeScreen)
    app = analyzer_module.GameAnalyzerApp()

    root = app.build()

    assert root.has_screen("analyzer_load")
    assert root.has_screen("analyzer_review")


def test_analyzer_kv_files_load_with_registered_widgets() -> None:
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["KIVY_NO_FILELOG"] = "1"
    env["KIVY_NO_ARGS"] = "1"

    script = """
import sys
sys.path.insert(0, "src")
from kivy.lang import Builder
from kivy.factory import Factory
from unittest.mock import Mock
import view.analyzer_load_screen
import view.analyzer_review_screen
Builder.load_file("src/view/analyzer_load_screen.kv")
Builder.load_file("src/view/analyzer_review_screen.kv")

def descendants(rule):
    for child in rule.children:
        yield child
        yield from descendants(child)

# Resolve inherited KV rules as Kivy does: an extra layout can intercept
# touches even though the file entries remain visible underneath it.
for widget_name, child_name in (
    ("AnalyzerFileChooserListView", "AnalyzerFileChooserListLayout"),
    ("AnalyzerFileChooserListLayout", "TreeView"),
):
    target = Mock(spec=Factory.get(widget_name))
    target.cls = []
    children = [child for rule in Builder.match(target) for child in descendants(rule)]
    if child_name.endswith("Layout"):
        matching = [child for child in children if child.name.endswith("FileChooserListLayout")]
    else:
        matching = [child for child in children if child.name == child_name]
    assert len(matching) == 1, (widget_name, [child.name for child in matching])
print("kv-ok")
"""

    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "kv-ok" in proc.stdout

def test_recent_sessions_skip_stale_and_non_regular_entries(tmp_path, monkeypatch):
    older = tmp_path / "older.json"
    newer = tmp_path / "newer.json"
    stale = tmp_path / "stale.json"
    for path in (older, newer, stale):
        path.write_text("{}", encoding="utf-8")
    os.utime(older, (1, 1))
    os.utime(newer, (2, 2))
    (tmp_path / "directory.json").mkdir()
    original_stat = Path.stat

    def stat_entry(path, *args, **kwargs):
        if path == stale:
            raise FileNotFoundError("entry disappeared")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat_entry)
    assert recent_session_paths(tmp_path) == [newer, older]


def test_recent_sessions_report_unavailable_folder_and_recover(tmp_path, monkeypatch):
    screen = AnalyzerLoadScreen()
    folder = tmp_path / "saved"
    selected = tmp_path / "selected.json"
    selected.write_text(json.dumps(_sample_payload()), encoding="utf-8")
    rescans = []
    chooser = SimpleNamespace(path=str(tmp_path), selection=[str(selected)],
                              _trigger_update=lambda: rescans.append(True))
    screen.ids["filechooser"] = chooser
    monkeypatch.setattr(screen, "default_saved_sessions_dir", lambda: folder)
    screen.on_pre_enter()
    assert "unavailable" in screen.recent_sessions_text
    assert chooser.path == str(tmp_path)
    assert rescans == [True]
    assert "Games: 1" in screen.summary_text
    selected.unlink()
    screen.refresh_recent_sessions()
    assert rescans == [True, True]
    assert chooser.selection == []
    assert screen.selected_path == ""

    folder.mkdir()
    (folder / "recovered.json").write_text("{}", encoding="utf-8")
    screen.refresh_recent_sessions()
    assert "recovered.json" in screen.recent_sessions_text
    assert chooser.path == str(tmp_path)
    screen.on_pre_enter()
    assert chooser.path == str(folder)


def test_session_loader_rejects_directory(tmp_path):
    with pytest.raises(SessionFormatError, match="regular JSON"):
        load_session_payload(tmp_path)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO required")
def test_session_loader_rejects_fifo_before_read_and_after_open_race(tmp_path, monkeypatch):
    selected = tmp_path / "selected.json"
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    # Check no open is attempted for an observed FIFO.
    original_open = os.open

    def refuse_fifo(name, flags, *args, **kwargs):
        assert Path(name) != fifo
        return original_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", refuse_fifo)
    with pytest.raises(SessionFormatError, match="regular JSON"):
        load_session_payload(fifo)
    assert recent_session_paths(tmp_path) == []

    selected.write_text("{}", encoding="utf-8")

    def replace_then_open(name, flags, *args, **kwargs):
        if Path(name) == selected:
            assert flags & os.O_NONBLOCK
            selected.unlink()
            os.mkfifo(selected)
        return original_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_then_open)
    with pytest.raises(SessionFormatError, match="regular JSON"):
        load_session_payload(selected)

def test_preview_reports_inaccessible_file(tmp_path, monkeypatch):
    selected = tmp_path / "selected.json"
    selected.write_text("{}", encoding="utf-8")
    original_stat = Path.stat

    def inaccessible(path, *args, **kwargs):
        if path == selected:
            raise PermissionError("session access denied")
        return original_stat(path, *args, **kwargs)

    screen = AnalyzerLoadScreen()
    monkeypatch.setattr(Path, "stat", inaccessible)
    screen.load_preview(selected)
    assert "session access denied" in screen.status_text
    assert "incompatible" in screen.summary_text


@pytest.mark.parametrize("defect", [None, "path", "payload", "command", "original",
                                   "state", "unfinished", "navigation", "missing_turn",
                                   "route", "route_display"])
def test_frozen_window_requires_saved_payload_and_replay_navigation(tmp_path, defect):
    """The real analyser model must reproduce the saved state, not just load a path."""
    from util.frozen_gui import verify_window_replay

    payload = _sample_payload()
    round_entry = payload["games"][0]["rounds"][0]
    round_entry["inference"] = {"provider": "ollama", "model": "qwen3:0.6b"}
    if defect == "route":
        round_entry["inference"]["model"] = "wrong-model"
    turn = round_entry["turns"][0]
    original = deepcopy(turn["plays"])
    if defect == "command":
        turn["plays"][0]["llm_response"] = "S1"
    elif defect == "state":
        turn["post_state"]["2"]["health"] = 30
    elif defect == "unfinished":
        turn["end_time"] = None
    elif defect == "missing_turn":
        payload["games"][0]["rounds"][0]["turns"].append(deepcopy(turn))
    elif defect == "original":
        original[0]["llm_response"] = "S1"

    session = tmp_path / "session.json"
    session.write_text(json.dumps(payload), encoding="utf-8")
    model_payload = deepcopy(payload)
    if defect == "payload":
        model_payload["saved_at"] = "different"
    model = AnalyzerSessionModel(model_payload, tmp_path / "other.json" if defect == "path" else session)
    review = SimpleNamespace(
        model=model, first_step=lambda: model.set_flat_index(0),
        next_step=lambda: model.set_flat_index(model.flat_index + (0 if defect == "navigation" else 1)),
        ids=SimpleNamespace(model_metadata_text=SimpleNamespace(
            text="" if defect == "route_display" else model.format_model_metadata())),
    )
    if defect is None:
        verify_window_replay(review, session, live_model="qwen3:0.6b", original_plays=original)
        assert model.flat_index == 2
    else:
        with pytest.raises(RuntimeError):
            verify_window_replay(review, session, live_model="qwen3:0.6b", original_plays=original)
