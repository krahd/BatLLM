"""Regression checks for gameplay layout constraints (not native rendering)."""
from pathlib import Path
from types import SimpleNamespace

import pytest


_ROOT = Path(__file__).resolve().parents[1]
_KV = (_ROOT / "view" / "home_screen.kv").read_text(encoding="utf-8")


def _properties(widget_id):
    lines = _KV.splitlines()
    index = next(i for i, line in enumerate(lines)
                 if line.strip() == f"id: {widget_id}")
    indent = len(lines[index]) - len(lines[index].lstrip())
    result = {}
    for line in lines[index + 1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        current = len(line) - len(line.lstrip())
        if current < indent:
            break
        if current == indent and ":" in stripped:
            key, value = stripped.split(":", 1)
            result[key] = value.strip()
    return result


def _value(widget_id, name, **context):
    # Evaluate only checked-in KV property expressions from this repository.
    return eval(_properties(widget_id)[name], {"__builtins__": {}, "dp": float,
                                               "max": max}, context)


@pytest.mark.parametrize("width,height", [(800, 600), (1024, 768), (1440, 900)])
def test_gameplay_width_constraints(width, height):
    root = SimpleNamespace(width=width)
    command = _value("command_column", "width", root=root)
    assert command >= 124
    assert width - command >= 676

    footer = SimpleNamespace(
        orientation=_value("game_footer", "orientation", root=root),
        height=_value("game_footer", "height", root=root),
    )
    if width < 1100:
        assert (footer.orientation, footer.height) == ("vertical", 72)
        assert _value("footer_metadata", "height", game_footer=footer) == 32
        assert _value("footer_actions", "size_hint_x", game_footer=footer) == 1
        action_width = width / 4
    else:
        assert (footer.orientation, footer.height) == ("horizontal", 40)
        action_width = width * _value(
            "footer_actions", "size_hint_x", game_footer=footer) / 4
    assert action_width >= 160
    assert height - footer.height >= 528


@pytest.mark.parametrize("width,orientation,expected_height", [
    (320, "vertical", 64), (448, "vertical", 64), (520, "horizontal", 48),
    (800, "horizontal", 48),
])
def test_board_title_adapts_to_available_width(width, orientation, expected_height):
    widget = SimpleNamespace(width=width)
    assert _value("game_header", "orientation", self=widget) == orientation
    assert _value("game_header", "height", self=widget) == expected_height
    header = SimpleNamespace(width=width, orientation=orientation)
    assert _value("header_label", "size_hint_x", game_header=header) == (
        1 if orientation == "vertical" else None)
    assert _value("header_label", "width", game_header=header) == (
        width - 16 if orientation == "vertical" else 100)
    source = (_ROOT / "game" / "game_board.py").read_text(encoding="utf-8")
    assert 'game_title_label.text = " > ".join(parts)' in source


def test_footer_and_history_actions_are_preserved():
    for callback in ("go_to_settings_screen()", "start_new_game()",
                     "go_to_analyzer_load_screen()", "save_session()",
                     "go_to_history_screen(1)", "go_to_history_screen(2)"):
        assert _KV.count(f"on_press: root.{callback}") == 1
    assert _KV.count("height: dp(32)") >= 2
    assert 'size_hint_y: ".026dp"' not in _KV


def test_kv_parses():
    from kivy.lang.parser import Parser
    Parser(content=_KV)
