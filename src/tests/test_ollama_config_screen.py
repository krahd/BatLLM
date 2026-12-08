from __future__ import annotations

from typing import Callable

import pytest

from configs.app_config import config
from view.history_screen import HistoryScreen
from view.ollama_config_screen import OllamaConfigScreen
from view.settings_screen import SettingsScreen


class DummyProc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class DummyTransition:
    def __init__(self, direction: str = "left"):
        self.direction = direction


class DummyManager:
    def __init__(self, current: str = "settings"):
        self.current = current
        self.transition = DummyTransition()


def _run_sync(screen: OllamaConfigScreen):
    setattr(screen, "_run_in_thread", lambda fn: fn())


def _run_clock_now(monkeypatch) -> None:
    monkeypatch.setattr("view.ollama_config_screen.Clock.schedule_once",
                        lambda callback, _dt=0: callback(0))


def test_settings_navigates_to_ollama_screen() -> None:
    screen = SettingsScreen()
    screen.manager = DummyManager(current="settings")

    screen.go_to_ollama_config_screen()

    assert screen.manager.current == "ollama_config"
    assert screen.manager.transition.direction == "left"


def test_ollama_screen_navigates_back_to_settings() -> None:
    screen = OllamaConfigScreen()
    screen.manager = DummyManager(current="ollama_config")

    screen.go_to_settings_screen()

    assert screen.manager.current == "settings"
    assert screen.manager.transition.direction == "right"


def test_ollama_screen_escape_returns_to_settings() -> None:
    screen = OllamaConfigScreen()
    screen.manager = DummyManager(current="ollama_config")

    assert screen.handle_window_key_down(None, 27) is True
    assert screen.manager.current == "settings"
    assert screen.manager.transition.direction == "right"


def test_ollama_screen_escape_dismisses_model_picker_before_navigating() -> None:
    screen = OllamaConfigScreen()
    screen.manager = DummyManager(current="ollama_config")
    dismissed = {"value": False}

    class DummyPopup:
        def dismiss(self):
            dismissed["value"] = True

    screen._model_picker_popup = DummyPopup()

    assert screen.handle_window_key_down(None, 27) is True
    assert dismissed["value"] is True
    assert screen.manager.current == "ollama_config"


def test_history_screen_back_navigates_right() -> None:
    screen = HistoryScreen()
    screen.manager = DummyManager(current="history")

    screen.go_back_home()

    assert screen.manager.current == "home"
    assert screen.manager.transition.direction == "right"


def test_history_screen_escape_returns_home() -> None:
    screen = HistoryScreen()
    screen.manager = DummyManager(current="history")

    assert screen.handle_window_key_down(None, 27) is True
    assert screen.manager.current == "home"
    assert screen.manager.transition.direction == "right"


def test_history_screen_non_escape_key_is_ignored() -> None:
    screen = HistoryScreen()
    screen.manager = DummyManager(current="history")

    assert screen.handle_window_key_down(None, 13) is False
    assert screen.manager.current == "history"


def test_pull_requires_confirmation(monkeypatch) -> None:
    screen = OllamaConfigScreen()
    called = {"pull": False}

    def fake_pull(_name: str, **_kwargs):
        called["pull"] = True

    def fake_confirm(_title: str, _msg: str, _on_confirm: Callable | None = None, on_cancel=None, **_kwargs):
        if on_cancel:
            on_cancel()

    monkeypatch.setattr(screen, "_pull_model", fake_pull)
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog", fake_confirm)

    screen.selected_remote_model = "llama3.2:latest"
    screen.request_pull_selected_model()

    assert called["pull"] is False


def test_pull_runs_when_confirmed(monkeypatch) -> None:
    screen = OllamaConfigScreen()
    _run_sync(screen)
    called = {"pull": False}

    def fake_pull(_name: str, **_kwargs):
        called["pull"] = True

    def fake_confirm(_title: str, _msg: str, on_confirm: Callable | None = None, _on_cancel=None, **_kwargs):
        on_confirm()

    monkeypatch.setattr(screen, "_pull_model", fake_pull)
    monkeypatch.setattr(screen, "refresh_local_models", lambda: None)
    monkeypatch.setattr("view.ollama_config_screen.show_confirmation_dialog", fake_confirm)

    screen.selected_remote_model = "llama3.2:latest"
    screen.request_pull_selected_model()

    assert called["pull"] is True


def test_show_model_picker_uses_touching_rows_with_white_text(monkeypatch) -> None:
    screen = OllamaConfigScreen()
    monkeypatch.setattr("view.ollama_config_screen.dp", lambda value: value)

    class FakeContainer:
        def __init__(self, **kwargs):
            self.children = []
            for key, value in kwargs.items():
                if key == "spacing" and not isinstance(value, (list, tuple)):
                    value = (value, value)
                setattr(self, key, value)

        def add_widget(self, widget):
            self.children.append(widget)

        def bind(self, **_kwargs):
            return None

        def setter(self, name):
            return lambda _instance, value: setattr(self, name, value)

    class FakeButton(FakeContainer):
        pass

    class FakePopup:
        def __init__(self, **kwargs):
            self.title = kwargs["title"]
            self.content = kwargs["content"]
            self.size_hint = kwargs["size_hint"]
            self.auto_dismiss = kwargs["auto_dismiss"]
            self._bindings = {}

        def bind(self, **kwargs):
            self._bindings.update(kwargs)

        def dismiss(self):
            callback = self._bindings.get("on_dismiss")
            if callback is not None:
                callback(self)

        def open(self):
            return None

    monkeypatch.setattr("view.ollama_config_screen.BoxLayout", FakeContainer)
    monkeypatch.setattr("view.ollama_config_screen.ScrollView", FakeContainer)
    monkeypatch.setattr("view.ollama_config_screen.GridLayout", FakeContainer)
    monkeypatch.setattr("view.ollama_config_screen.Button", FakeButton)
    monkeypatch.setattr("view.ollama_config_screen.Popup", FakePopup)

    screen._show_model_picker(
        title="Remote Models",
        entries=[
            {"name": "all-minilm", "display": "all-minilm (22m)", "size": "22m"},
            {"name": "smollm2", "display": "smollm2 (135m)", "size": "135m"},
        ],
        selected_value="all-minilm",
        on_select=lambda _model: None,
    )

    popup = screen._model_picker_popup
    assert popup is not None
    assert popup.auto_dismiss is True  # pylint: disable=no-member

    layout = popup.content  # pylint: disable=no-member
    scroll = next(child for child in layout.children if isinstance(
        child, FakeContainer) and hasattr(child, "do_scroll_x"))
    items = scroll.children[0]
    buttons = {button.text: button for button in items.children}

    assert tuple(items.spacing) == (0, 0)
    assert tuple(buttons["all-minilm (22m)"].color) == (1, 1, 1, 1)
    assert tuple(buttons["smollm2 (135m)"].color) == (1, 1, 1, 1)
