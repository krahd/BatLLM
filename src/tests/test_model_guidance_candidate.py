"""Read-only resource evidence through the two management interfaces."""
from importlib import import_module
from types import MethodType, SimpleNamespace

import pytest

from llm import model_guidance
from view.ollama_config_screen import OllamaConfigScreen


@pytest.fixture
def resources_api():
    if not model_guidance.has_model_guidance():
        pytest.skip("Requires the Modelito resource-guidance candidate")
    return import_module("modelito.resources")


def test_published_dependency_without_guidance_keeps_manual_selection(monkeypatch):
    monkeypatch.setattr(model_guidance, "_resource_api", lambda: None)
    assert not model_guidance.has_model_guidance()
    assert not OllamaConfigScreen.has_small_model_choices()
    assert model_guidance.small_model_choices() == ()
    assert "unknown" in model_guidance.host_resource_note()


def test_exact_tags_and_dated_estimates_are_projected_without_probing(resources_api, monkeypatch):
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: pytest.fail("implicit host probe"))
    choices = model_guidance.small_model_choices()
    variants = resources_api.portable_model_variants()
    assert [choice.name for choice in choices] == [variant.name for variant in variants]
    for choice, variant in zip(choices, variants):
        assert "approx." in choice.display
        assert variant.observed_on in choice.evidence
        assert variant.source_url in choice.evidence
        assert "installed" not in choice.display


def test_host_evidence_does_not_guess_serving_store(resources_api, monkeypatch):
    calls = []

    def probe(**kwargs):
        calls.append(kwargs)
        return resources_api.ResourceSnapshot("test", "test", 3_000_000_000, 8_000_000_000)

    monkeypatch.setattr(resources_api, "probe_local_resources", probe)
    note = model_guidance.host_resource_note()
    assert calls == [{}]
    assert "3 GB" in note and "8 GB" in note
    assert "serving host may differ" in note.lower()
    assert "model-store space is unknown" in note


def test_unknown_host_memory_is_not_fabricated(resources_api, monkeypatch):
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: resources_api.ResourceSnapshot("test", "test"))
    assert "unknown memory available; unknown total" in model_guidance.host_resource_note()


def test_main_guidance_requires_explicit_tag_choice(resources_api, monkeypatch):
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: resources_api.ResourceSnapshot("test", "test"))
    log, statuses, pickers, selected = [], [], [], []
    screen = SimpleNamespace(
        selected_remote_model="existing",
        _append_log=log.append,
        _show_model_picker=lambda **kwargs: pickers.append(kwargs),
        _select_remote_model=selected.append,
        _set_status=statuses.append,
    )
    screen._select_small_model = MethodType(OllamaConfigScreen._select_small_model, screen)
    OllamaConfigScreen.open_small_model_selector(screen)
    assert len(pickers) == 1 and selected == []
    assert screen.selected_remote_model == "existing"
    assert "not verified availability" in log[0]
    assert "not a RAM requirement" in log[0]
    first = pickers[0]["entries"][0]
    pickers[0]["on_select"](first["name"])
    assert selected == [first["name"]]
    assert "asks for confirmation" in statuses[-1]


def test_main_missing_capability_has_no_implicit_action(monkeypatch):
    monkeypatch.setattr(model_guidance, "_resource_api", lambda: None)
    statuses = []
    screen = SimpleNamespace(_set_status=statuses.append,
                             _show_model_picker=lambda **kw: pytest.fail("picker opened"))
    OllamaConfigScreen.open_small_model_selector(screen)
    assert "unavailable" in statuses[0]


def test_standalone_guidance_preserves_manual_entry_and_does_not_pull(resources_api, monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    editor = import_module("configs.configurator")
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: resources_api.ResourceSnapshot("test", "test"))
    panel = SimpleNamespace(
        spinner=SimpleNamespace(values=["old"], text="old"),
        output=SimpleNamespace(text=""),
        model_name=SimpleNamespace(text="custom:tag"),
        pull_fn=lambda *a, **kw: pytest.fail("implicit pull"),
    )
    editor.RemoteModelsPanel.show_small_models(panel)
    assert panel.spinner.values == [v.name for v in resources_api.portable_model_variants()]
    assert panel.spinner.text == "(select small model)"
    assert panel.model_name.text == "custom:tag"
    assert "Manual entry takes precedence" in panel.output.text
    assert "not a RAM requirement" in panel.output.text



def test_main_guidance_retires_pending_live_catalogue(resources_api, monkeypatch):
    module = import_module("view.ollama_config_screen")
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: resources_api.ResourceSnapshot("test", "test"))
    callbacks, picks, completed = [], [], []
    monkeypatch.setattr(module.Clock, "schedule_once", lambda fn, *args: callbacks.append(fn))
    monkeypatch.setattr(module.ollama_service, "list_remote_model_catalog",
                        lambda: [SimpleNamespace(raw={}, name="live", installed=False)])
    screen = SimpleNamespace(
        selected_remote_model="existing",
        _remote_model_entries=[],
        _run_in_thread=lambda fn: fn(),
        _set_status=lambda text: None,
        _append_log=lambda text: None,
        _show_model_picker=lambda **kwargs: picks.append(kwargs),
        _select_small_model=lambda name: None,
        _set_remote_selection=lambda name: pytest.fail("obsolete selection"),
        _schedule_ui_callback=lambda callback: callback(),
    )
    OllamaConfigScreen.refresh_remote_models(screen, lambda: completed.append(True))
    assert len(callbacks) == 1
    OllamaConfigScreen.open_small_model_selector(screen)
    callbacks[0](0)
    assert len(picks) == 1 and completed == []
    assert screen._remote_model_entries == []


def test_standalone_guidance_retires_pending_live_catalogue(resources_api, monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    editor = import_module("configs.configurator")
    monkeypatch.setattr(resources_api, "probe_local_resources",
                        lambda: resources_api.ResourceSnapshot("test", "test"))
    callbacks = []
    monkeypatch.setattr(editor.threading, "Thread",
                        lambda *, target, **kw: SimpleNamespace(start=target))
    monkeypatch.setattr(editor.Clock, "schedule_once", lambda fn, *args: callbacks.append(fn))
    panel = SimpleNamespace(
        list_fn=lambda: [{"name": "obsolete"}],
        spinner=SimpleNamespace(values=[], text=""),
        output=SimpleNamespace(text=""),
        _update=lambda names: pytest.fail("obsolete catalogue applied"),
    )
    editor.RemoteModelsPanel.refresh(panel)
    editor.RemoteModelsPanel.show_small_models(panel)
    callbacks[0](0)
    assert panel.spinner.text == "(select small model)"
    assert "not verified availability" in panel.output.text


def test_standalone_guidance_does_not_replace_active_download_progress(monkeypatch):
    monkeypatch.setattr("kivy.core.window.Window", SimpleNamespace(), raising=False)
    editor = import_module("configs.configurator")
    monkeypatch.setattr(model_guidance, "small_model_choices", lambda: pytest.fail("implicit refresh"))
    panel = SimpleNamespace(_download_cancellation=object(), output=SimpleNamespace(text="Pulling..."))
    editor.RemoteModelsPanel.show_small_models(panel)
    assert panel.output.text == "Pulling..."
