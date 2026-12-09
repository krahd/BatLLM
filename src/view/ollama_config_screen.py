"""Ollama configuration and model-management screen."""

from __future__ import annotations

from datetime import datetime
import json
import math
import logging
import subprocess
import threading
from typing import Any

from llm import service as ollama_service
from llm import model_guidance, installation, model_operations
from view import installation_dialog, model_mutation_dialog
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.properties import BooleanProperty, ListProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.screenmanager import Screen

from configs.app_config import config
from util.ollama_helper import run_ollama_helper
from util.utils import (
    show_confirmation_dialog,
    show_fading_alert,
    show_text_input_dialog,
    switch_screen,
)


def _local_model_name(value: str) -> str:
    """Extract the name from a modelito name or an Ollama CLI table row."""
    fields = value.split()
    return fields[0] if fields else ""


class OllamaConfigScreen(Screen):
    """Manage the local Ollama service and BatLLM model selection."""

    status_text = StringProperty("Idle")
    status_details = StringProperty("Ollama status has not been checked yet.")
    output_log = StringProperty("")
    local_models = ListProperty([])
    remote_models = ListProperty([])
    selected_local_model = StringProperty("")
    selected_remote_model = StringProperty("")
    selected_local_model_label = StringProperty("Select local model")
    selected_local_timeout_text = StringProperty("")
    selected_local_timeout_details = StringProperty("Select a local model to edit its timeout.")
    warmup_timeout_text = StringProperty("")
    warmup_timeout_details = StringProperty(
        "Configure how long BatLLM waits for Ollama to finish starting.")
    selected_remote_model_label = StringProperty("Select remote model")
    selected_remote_timeout_details = StringProperty(
        "Select a remote model to see its estimated timeout."
    )
    download_in_progress = BooleanProperty(False)
    download_cancellable = BooleanProperty(False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._local_model_entries: list[dict[str, str]] = []
        self._remote_model_entries: list[dict[str, str]] = []
        self._remote_model_display_map: dict[str, str] = {}
        self._model_picker_popup = None
        self._managed_model_name: str | None = None
        self._selection_generation = 0
        self._selection_cancellation = None
        self._runtime_status_generation = 0
        self._runtime_inventory_generation = 0
        self._runtime_inventory_endpoint = None
        self._download_generation = 0
        self._download_cancellation = None
        self._lifecycle_generation = 0
        self._lifecycle_cancellation = None
        self._lifecycle_workers = []

    def on_pre_enter(self, *_args):
        Window.unbind(on_key_down=self.handle_window_key_down)
        Window.bind(on_key_down=self.handle_window_key_down)
        self._refresh_warmup_timeout()
        self.refresh_ollama_status()
        self.refresh_local_models()

    def on_pre_leave(self, *_args):
        installation_dialog.retire_setup(self)
        self._model_mutation_generation = getattr(self, "_model_mutation_generation", 0) + 1
        Window.unbind(on_key_down=self.handle_window_key_down)

    def handle_window_key_down(self, _window, key, *_args):
        """Handle Escape by dismissing the model picker or returning to Settings."""
        if key != 27:
            return False

        if self._dismiss_model_picker():
            return True

        self.go_to_settings_screen()
        return True

    def go_to_settings_screen(self):
        switch_screen(self.manager, "settings", direction="right")

    def _llm_endpoint(self) -> tuple[str, int]:
        url = config.get("llm", "url")
        port = config.get("llm", "port")
        return ("http://localhost" if url is None else url, 11434 if port is None else port)

    def _download_target(self, backend):
        ollama_service.download_backend(backend)
        raw = self._llm_endpoint()
        return raw, ollama_service.candidate_download_endpoint(*raw)

    def _readiness_target(self):
        return ollama_service.candidate_readiness_endpoint(*self._llm_endpoint())

    def _readiness_target_current(self, endpoint):
        try:
            return (ollama_service.readiness_backend() == "modelito"
                    and self._readiness_target() == endpoint)
        except (TypeError, ValueError):
            return False

    def _chat_path(self) -> str:
        return str(config.get("llm", "path") or "/api/chat")

    def _llm_timeout_config(self, model_name: str | None = None) -> dict[str, Any]:
        selected_model = str(model_name or config.get("llm", "model") or "").strip()
        model_timeouts = config.get("llm", "model_timeouts")
        if not isinstance(model_timeouts, dict):
            model_timeouts = {}
        return {
            "model": selected_model,
            "model_timeouts": dict(model_timeouts),
            "timeout": config.get("llm", "timeout"),
        }

    def _warmup_timeout_config(self) -> dict[str, Any]:
        return {"warmup_timeout": config.get("llm", "warmup_timeout")}

    @staticmethod
    def _format_timeout_seconds(timeout_seconds: float) -> str:
        return f"{float(timeout_seconds):g}"

    @staticmethod
    def _timeout_source_text(source: str) -> str:
        return {
            "model_override": "saved per-model override",
            "global_override": "global timeout setting",
            "model_default": "BatLLM's common-model default",
            "fallback_default": "BatLLM's generic fallback",
        }.get(source, "BatLLM timeout settings")

    def _model_timeout_overrides(self) -> dict[str, Any]:
        model_timeouts = config.get("llm", "model_timeouts")
        return dict(model_timeouts) if isinstance(model_timeouts, dict) else {}

    def _save_model_timeout_overrides(self, overrides: dict[str, Any]):
        config.set("llm", "model_timeouts", overrides)
        config.save()

    def _remove_model_timeout_override(self, model_name: str) -> bool:
        overrides = self._model_timeout_overrides()
        if model_name not in overrides:
            return False
        del overrides[model_name]
        self._save_model_timeout_overrides(overrides)
        return True

    def _refresh_selected_local_timeout(self):
        model_name = self.selected_local_model.strip()
        if not model_name:
            self.selected_local_timeout_text = ""
            self.selected_local_timeout_details = "Select a local model to edit its timeout."
            return

        timeout_seconds, source = ollama_service.resolve_request_timeout_details(
            self._llm_timeout_config(model_name),
            model=model_name,
        )
        formatted = self._format_timeout_seconds(timeout_seconds)
        self.selected_local_timeout_text = formatted
        self.selected_local_timeout_details = (
            f"Effective timeout for {model_name}: {formatted}s from "
            f"{self._timeout_source_text(source)}."
        )

    def _set_local_selection(self, model_name: str):
        model_name = model_name.strip()
        self.selected_local_model = model_name
        self.selected_local_model_label = model_name or "Select local model"
        self._refresh_selected_local_timeout()

    def _refresh_warmup_timeout(self):
        timeout_seconds = ollama_service.resolve_warmup_timeout(self._warmup_timeout_config())
        configured = config.get("llm", "warmup_timeout")
        self.warmup_timeout_text = self._format_timeout_seconds(timeout_seconds)
        source = "saved warmup timeout override" if configured not in (
            None, "") else "BatLLM/modelito default"
        self.warmup_timeout_details = (
            f"Service warmup timeout: {self._format_timeout_seconds(timeout_seconds)}s from {source}."
        )

    def _set_remote_selection(self, model_name: str):
        model_name = model_name.strip()
        self.selected_remote_model = model_name
        self.selected_remote_model_label = (
            self._remote_model_display_map.get(model_name, model_name) or "Select remote model"
        )
        self._refresh_selected_remote_timeout()

    def _selected_remote_entry(self) -> dict[str, str] | None:
        model_name = self.selected_remote_model.strip()
        if not model_name:
            return None

        for entry in self._remote_model_entries:
            if entry.get("name") == model_name:
                return entry
        return None

    def _refresh_selected_remote_timeout(self):
        entry = self._selected_remote_entry()
        if entry is None:
            self.selected_remote_timeout_details = (
                "Select a remote model to see its estimated timeout."
            )
            return

        timeout_seconds, source = ollama_service.estimate_remote_model_timeout_details(
            entry.get("name", ""),
            size_label=entry.get("size", ""),
        )
        formatted = self._format_timeout_seconds(timeout_seconds)
        self.selected_remote_timeout_details = (
            f"Estimated timeout for {entry.get('display') or entry.get('name')}: "
            f"{formatted}s from {source}."
        )

    def _set_status(self, text: str):
        Clock.schedule_once(lambda *_: setattr(self, "status_text", text), 0)

    def _set_status_details(self, text: str):
        Clock.schedule_once(lambda *_: setattr(self, "status_details", text), 0)

    def _append_log(self, text: str):
        clean = text.strip()
        if not clean:
            return

        timestamp = datetime.now().strftime("%H:%M:%S")

        def update(*_):
            entry = f"[{timestamp}] {clean}"
            self.output_log = f"{self.output_log}\n\n{entry}" if self.output_log else entry

        Clock.schedule_once(update, 0)

    def _run_in_thread(self, fn):
        def guarded_work():
            try:
                fn()
            except Exception as exc:
                self._set_status(f"Ollama operation failed: {exc}")
                self._append_log(f"Ollama operation failed: {exc}")
        worker = threading.Thread(target=guarded_work, daemon=True)
        worker.start()
        return worker

    def _schedule_ui_callback(self, callback):
        if callback is None:
            return

        Clock.schedule_once(lambda *_: callback(), 0)

    def _dismiss_model_picker(self) -> bool:
        """Dismiss the active model picker popup, if one is open."""
        if self._model_picker_popup is None:
            return False

        self._model_picker_popup.dismiss()
        return True

    def _show_model_picker(
        self,
        *,
        title: str,
        entries: list[dict[str, str]],
        selected_value: str,
        on_select,
    ):
        """Show a modal list of selectable models."""
        if self._model_picker_popup is not None:
            self._model_picker_popup.dismiss()
            self._model_picker_popup = None

        if not entries:
            show_fading_alert(title, "No models available.", duration=1.5, fade_duration=1.0)
            return

        layout = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))
        scroll = ScrollView(
            do_scroll_x=False,
            scroll_type=["bars", "content"],
            bar_width=dp(10),
        )
        items = GridLayout(cols=1, spacing=0, size_hint_y=None)
        items.bind(minimum_height=items.setter("height"))

        popup = Popup(
            title=title,
            content=layout,
            size_hint=(0.82, 0.82),
            auto_dismiss=True,
        )

        def choose(model_name: str):
            popup.dismiss()
            on_select(model_name)

        for entry in entries:
            button = Button(
                text=entry["display"],
                size_hint_y=None,
                height=dp(46),
                halign="left",
                valign="middle",
                background_normal="",
                background_down="",
                shorten=True,
                background_color=(0.22, 0.38, 0.56, 1)
                if entry["name"] == selected_value
                else (0.12, 0.12, 0.12, 1),
                color=(1, 1, 1, 1),
            )
            button.bind(size=lambda inst, *_: setattr(inst,
                        "text_size", (inst.width - dp(16), None)))
            button.bind(on_release=lambda *_args, value=entry["name"]: choose(value))
            items.add_widget(button)

        scroll.add_widget(items)
        layout.add_widget(scroll)

        close_button = Button(
            text="Close",
            size_hint_y=None,
            height=dp(44),
            background_color=(0.85, 0.85, 0.85, 1),
            color=(0, 0, 0, 1),
        )
        close_button.bind(on_release=lambda *_: popup.dismiss())
        layout.add_widget(close_button)

        popup.bind(on_dismiss=lambda *_: setattr(self, "_model_picker_popup", None))
        self._model_picker_popup = popup
        popup.open()

    def _run_ollama_helper(self, action: str, *args: str) -> subprocess.CompletedProcess:
        return run_ollama_helper(action, *args)


    def _remember_served_model(self, model_name: str):
        model_name = model_name.strip()
        if not model_name:
            return
        if str(config.get("llm", "last_served_model") or "").strip() == model_name:
            return
        config.set("llm", "last_served_model", model_name)
        config.save()


    def refresh_ollama_status(self):
        try:
            ollama_service.readiness_backend()
            self._refresh_runtime_status()
            return
        except Exception as exc:
            self._runtime_status_generation += 1
            self.status_details = "Runtime inspection unavailable."
            self._set_status(f"Unable to inspect runtime: {exc}")
            return

    def _refresh_runtime_status(self):
        endpoint = self._readiness_target()
        operations_backend = model_operations.model_operations_backend()
        model = str(config.get("llm", "model") or "").strip() or None
        self._runtime_status_generation += 1
        generation = self._runtime_status_generation
        self._set_status("Inspecting Ollama protocol...")

        def update(inspection=None, error=None, running=None, running_error=None):
            try:
                operations_current = model_operations.model_operations_backend() == operations_backend
            except ValueError:
                operations_current = False
            if (generation != self._runtime_status_generation
                    or not self._readiness_target_current(endpoint) or not operations_current
                    or (str(config.get("llm", "model") or "").strip() or None) != model):
                return
            if error is not None:
                self.status_text = f"Unable to inspect runtime: {error}"
                self.status_details = f"Endpoint: {endpoint}\nRuntime inspection unavailable."
                return
            verified = inspection.verified_runtime is True
            lines = [f"Endpoint: {endpoint}",
                     f"Ollama protocol: {'verified' if verified else 'unverified'}",
                     f"Server version: {inspection.version or 'unknown'}",
                     "Installation: not inspected", "Ownership: unknown",
                     "Model readiness: not tested"]
            if running is None:
                lines.append("Running models: unknown" + (f" ({running_error})" if running_error else ""))
            elif running:
                lines.append("Running models: " + ", ".join(entry.name for entry in running))
            else:
                lines.append("Running models: none reported")
            if model:
                presence = {True: "present", False: "absent", None: "unknown"}[inspection.model_present]
                lines.append(f"BatLLM model: {model} ({presence})")
                entry = inspection.installed_model
                if entry and (entry.remote_model is not None or entry.remote_host is not None):
                    lines.append("Remote model alias: unavailable in this local preparation flow")
            if inspection.failure is not None:
                lines.extend([inspection.failure.message, inspection.failure.action])
                self.status_text = "Runtime inspection did not complete."
            else:
                self.status_text = "Ollama protocol verified." if verified else "Ollama protocol unverified."
            self.status_details = "\n".join(lines)

        def work():
            try:
                result = ollama_service.inspect_runtime(model, endpoint=endpoint, backend="modelito")
            except Exception as exc:
                Clock.schedule_once(lambda *_, message=str(exc): update(error=message), 0)
                return
            running, running_error = None, None
            if result.verified_runtime is True:
                try:
                    running = model_operations.running_models(endpoint=endpoint, backend="modelito")
                except Exception as exc:
                    running_error = str(exc)
            Clock.schedule_once(
                lambda *_: update(inspection=result, running=running, running_error=running_error), 0)

        self._run_in_thread(work)

    def request_install_ollama(self):
        try:
            installation.installation_backend()
            installation_dialog.request_setup(
                self, get_endpoint=self._readiness_target,
                set_status=lambda message: setattr(self, "status_text", message),
                run_worker=self._run_in_thread)
            return
        except (TypeError, ValueError, RuntimeError) as exc:
            self._set_status(str(exc))
            return

    def cancel_lifecycle_operation(self):
        """Retire callbacks and request bounded cleanup of a pending new child."""
        self._lifecycle_generation += 1
        if self._lifecycle_cancellation is not None:
            self._lifecycle_cancellation.cancel()
        self._lifecycle_cancellation = None

    def pending_lifecycle_workers(self):
        self._lifecycle_workers = [worker for worker in self._lifecycle_workers if worker.is_alive()]
        return tuple(self._lifecycle_workers)

    def _run_candidate_lifecycle(self, action):
        self.cancel_lifecycle_operation()
        try:
            settings = config.as_dict().get("llm", {})
            request = (ollama_service.lifecycle_start_request(config._path, llm=settings, backend="modelito")
                       if action == "start" else None)
            target = request.target if request is not None else ollama_service.lifecycle_target(
                config._path, llm=settings, backend="modelito")
            token = ollama_service.new_lifecycle_cancellation("modelito")
        except Exception as exc:
            self._set_status(f"Unable to {action} Ollama: {exc}")
            return
        self._lifecycle_cancellation = token
        generation = self._lifecycle_generation
        self._set_status(f"{'Starting' if action == 'start' else 'Assessing shutdown of'} Ollama at {target.endpoint}...")

        def current():
            settings = config.as_dict().get("llm", {})
            if request is not None:
                return ollama_service.lifecycle_request_current(request, llm=settings, config_path=config._path)
            return ollama_service.lifecycle_target_current(target, llm=settings, config_path=config._path)

        def finish(result=None, error=None):
            if generation != self._lifecycle_generation or token.cancelled:
                return
            if not current():
                self._set_status(f"Lifecycle result belongs to {target.endpoint}; configuration changed. "
                                 "The selection was not saved.")
                return
            if error is not None:
                self._set_status(f"Unable to {action} Ollama: {error}")
                show_fading_alert(f"{action.title()} Ollama", error, duration=3.0)
                return
            self._managed_model_name = None
            if action == "stop":
                message = ollama_service.lifecycle_stop_message(result)
                self._set_status(message)
                receipt = result.ownership.receipt_status if result.ownership is not None else "unknown"
                self._set_status_details(f"Endpoint: {target.endpoint}\n{message}\nReceipt: {receipt}")
                return
            if result.ok:
                if not ollama_service.persist_lifecycle_start(request, result, preferences=config, cancellation=token):
                    self._set_status("Startup completed, but the selection was not saved because configuration changed.")
                    return
                self._set_status(result.message)
                self.refresh_ollama_status()
                self.refresh_local_models()
                return
            self._set_status(result.message)
            show_fading_alert("Start Ollama", result.message, duration=3.0)
            if result.runtime.failure is not None and result.runtime.failure.code == "not_installed":
                self.request_install_ollama()

        def work():
            try:
                if request is not None:
                    result = ollama_service.start_candidate_service(request, cancellation=token)
                    message = result.message
                else:
                    result = ollama_service.stop_candidate_service(target, cancellation=token)
                    message = ollama_service.lifecycle_stop_message(result)
                self._append_log(f"Lifecycle {action} at {target.endpoint}: {message}")
                uncertain = request is not None and result.runtime.cleanup == "unknown"
                logging.getLogger(__name__).log(logging.WARNING if uncertain else logging.INFO,
                                               "Lifecycle %s at %s: %s", action, target.endpoint, message)
            except Exception as exc:
                Clock.schedule_once(lambda *_, message=str(exc): finish(error=message), 0)
                return
            Clock.schedule_once(lambda *_: finish(result=result), 0)

        self.pending_lifecycle_workers()
        worker = self._run_in_thread(work)
        if hasattr(worker, "join") and hasattr(worker, "is_alive"):
            self._lifecycle_workers.append(worker)

    def start_ollama(self):
        try:
            ollama_service.lifecycle_backend()
            self._run_candidate_lifecycle("start")
            return
        except Exception as exc:
            self._set_status(f"Unable to start Ollama: {exc}")
            return

    def stop_ollama(self):
        try:
            ollama_service.lifecycle_backend()
            self._run_candidate_lifecycle("stop")
            return
        except Exception as exc:
            self._set_status(f"Unable to stop Ollama: {exc}")
            return

    def _current_model_entries(self, entries: list[dict[str, str]], model_names: list[str]):
        return entries if entries else [{"name": name, "display": name} for name in model_names]

    def _select_local_model(self, model_name: str):
        self._set_local_selection(model_name)
        self._append_log(f"Selected local model: {model_name}")

    def _select_remote_model(self, model_name: str):
        self._set_remote_selection(model_name)
        self._append_log(f"Selected remote model: {self.selected_remote_model_label}")

    def refresh_all(self):
        self._append_log("Refreshing...")
        self.refresh_ollama_status()
        self.refresh_local_models()
        self.refresh_remote_models()

    def open_local_model_selector(self):
        self._append_log("Refreshing local models...")

        self.refresh_local_models(
            on_complete=lambda: self._show_model_picker(
                title="Local Models",
                entries=self._current_model_entries(self._local_model_entries, self.local_models),
                selected_value=self.selected_local_model,
                on_select=self._select_local_model,
            )
        )

    def open_remote_model_selector(self):
        self._append_log("Refreshing remote models...")

        self.refresh_remote_models(
            on_complete=lambda: self._show_model_picker(
                title="Remote Models",
                entries=self._current_model_entries(self._remote_model_entries, self.remote_models),
                selected_value=self.selected_remote_model,
                on_select=self._select_remote_model,
            ) if self._remote_model_entries else self.enter_remote_model_name()
        )

    def refresh_local_models(self, on_complete=None):
        try:
            ollama_service.readiness_backend()
            self._refresh_runtime_inventory(on_complete)
            return
        except Exception as exc:
            self._runtime_inventory_generation += 1
            self._clear_runtime_inventory()
            self._set_status(f"Unable to list local models: {exc}")
            return

    def _clear_runtime_inventory(self):
        self._runtime_inventory_endpoint = None
        self._local_model_entries = []
        self.local_models = []
        self._set_local_selection("")

    def _refresh_runtime_inventory(self, on_complete=None):
        self._runtime_inventory_generation += 1
        generation = self._runtime_inventory_generation
        endpoint = self._readiness_target()
        if self._runtime_inventory_endpoint != endpoint:
            self._clear_runtime_inventory()
        self._runtime_inventory_endpoint = endpoint
        self._set_status("Refreshing local models...")

        def update(inventory=None, error=None):
            if generation != self._runtime_inventory_generation:
                return
            if not self._readiness_target_current(endpoint):
                self._clear_runtime_inventory()
                return
            if error is not None:
                self._clear_runtime_inventory()
                self.status_text = f"Unable to list local models: {error}"
                return
            else:
                names = list(inventory.models)
                self._local_model_entries = [{"name": name, "display": name} for name in names]
                self.local_models = names
                current = _local_model_name(
                    self.selected_local_model or str(config.get("llm", "model") or ""))
                self._set_local_selection(current if current in names else (names[0] if names else ""))
                self.status_text = f"Loaded {len(names)} local model(s) at {endpoint}."
                if inventory.remote_models:
                    self.status_text += f" Excluded {len(inventory.remote_models)} remote alias(es)."
            if on_complete is not None:
                on_complete()

        def work():
            try:
                result = ollama_service.inspect_inventory(endpoint=endpoint, backend="modelito")
            except Exception as exc:
                Clock.schedule_once(lambda *_, message=str(exc): update(error=message), 0)
                return
            Clock.schedule_once(lambda *_: update(inventory=result), 0)

        self._run_in_thread(work)

    def refresh_remote_models(self, on_complete=None):
        self._remote_catalogue_generation = getattr(self, "_remote_catalogue_generation", 0) + 1
        generation = self._remote_catalogue_generation
        self._set_status("Refreshing remote model list...")

        def current():
            return generation == self._remote_catalogue_generation

        def complete():
            if current() and on_complete is not None:
                on_complete()

        def work():
            try:
                entries: list[dict[str, str]] = []
                for entry in ollama_service.list_remote_model_catalog():
                    raw = entry.raw if isinstance(entry.raw, dict) else {}
                    size = str(
                        raw.get("parameter_size")
                        or raw.get("size")
                        or raw.get("size_label")
                        or ""
                    ).strip()
                    display = entry.name
                    if size:
                        display = f"{display} ({size})"
                    if entry.installed:
                        display = f"{display} [installed]"
                    entries.append({"name": entry.name, "display": display, "size": size})
                names = [entry["name"] for entry in entries]

                def update(*_):
                    if not current():
                        return
                    self._remote_model_entries = entries
                    self._remote_model_display_map = {
                        entry["name"]: entry["display"] for entry in entries
                    }
                    self.remote_models = names
                    selected = self.selected_remote_model if self.selected_remote_model in names else (
                        names[0] if names else ""
                    )
                    self._set_remote_selection(selected)
                    self._set_status(f"Loaded {len(names)} remote model(s).")
                    self._append_log(
                        f"modelito list_remote_model_catalog\nLoaded {len(names)} remote models"
                    )
                    self._schedule_ui_callback(complete)

                Clock.schedule_once(update, 0)
            except Exception as exc:
                def failed(*_, message=str(exc)):
                    if current():
                        self._set_status(f"Unable to load remote models: {message}")
                        self._append_log(f"Remote model refresh failed\n{message}")
                        self._schedule_ui_callback(complete)
                Clock.schedule_once(failed, 0)

        self._run_in_thread(work)


    def set_model_from_selection(self):
        model = _local_model_name(self.selected_local_model)
        if not model:
            show_fading_alert("Model Selection", "Select a local model first.",
                              duration=1.5, fade_duration=1.0)
            return

        self._selection_generation = getattr(self, "_selection_generation", 0) + 1
        generation = self._selection_generation
        previous = getattr(self, "_selection_cancellation", None)
        if previous is not None:
            previous.cancel()
        self._selection_cancellation = None
        target = cancellation = request_timeout = None
        try:
            ollama_service.readiness_backend()
            target = self._readiness_target()
            request_timeout = ollama_service.resolve_request_timeout(
                self._llm_timeout_config(model), model=model)
            cancellation = ollama_service.new_readiness_cancellation("modelito")
            self._selection_cancellation = cancellation
        except Exception as exc:
            self._set_status(f"Unable to prepare model: {exc}")
            show_fading_alert("Use Selected", str(exc), duration=2.0, fade_duration=1.0)
            return
        self._set_status(f"Loading model: {model}" + (f" at {target}" if target is not None else ""))
        self._append_log(f"Selected BatLLM model: {model}")

        def finish(*_args):
            if generation != self._selection_generation:
                return
            self._selection_cancellation = None
            if target is not None and not self._readiness_target_current(target):
                self._set_status("Prepared the previous endpoint; model selection was not saved.")
                return
            try:
                config.set("llm", "model", model)
                config.save()
                self._remember_served_model(model)
                self._managed_model_name = None
                self._set_status(f"Model ready: {model}")
                self._append_log(f"Model ready: {model}")
                self.refresh_ollama_status()
                self.refresh_local_models()
            except Exception as exc:
                failed(str(exc))

        def failed(message):
            if generation != self._selection_generation:
                return
            self._selection_cancellation = None
            if target is not None and not self._readiness_target_current(target):
                return
            self._set_status(f"Failed to serve model: {model}")
            self._append_log(f"Failed to serve model {model}: {message}")
            show_fading_alert("Use Selected", message, duration=2.0, fade_duration=1.0)

        def work():
            if generation != self._selection_generation:
                return
            try:
                ollama_service.prepare_model(
                    model, endpoint=target, timeout=request_timeout,
                    backend="modelito", cancellation=cancellation)
            except Exception as exc:
                Clock.schedule_once(lambda *_, message=str(exc): failed(message), 0)
                return
            Clock.schedule_once(finish, 0)

        self._run_in_thread(work)


    def open_small_model_selector(self):
        """Offer exact tags without claiming live availability or changing gameplay."""
        choices = model_guidance.small_model_choices()
        if not choices:
            self._set_status("Small model guidance unavailable; enter a model name instead.")
            return
        # A previously queued discovery must not reopen a different picker.
        self._remote_catalogue_generation = getattr(self, "_remote_catalogue_generation", 0) + 1
        self._append_log(model_guidance.guidance_note(choices))
        self._show_model_picker(
            title="Small model options (estimates only)",
            entries=[{"name": choice.name, "display": choice.display} for choice in choices],
            selected_value=self.selected_remote_model,
            on_select=self._select_small_model,
        )

    def _select_small_model(self, model_name):
        self._remote_catalogue_generation = getattr(self, "_remote_catalogue_generation", 0) + 1
        self._select_remote_model(model_name)
        self._set_status("Model tag selected for download. Download Selected asks for confirmation.")

    def enter_remote_model_name(self):
        """Make confirmed downloads available when catalogue discovery is unsupported."""
        def choose(value):
            try:
                model = ollama_service.validate_model_name(value)
            except ValueError as exc:
                show_fading_alert("Model name", str(exc), duration=2.0)
                return
            self._remote_catalogue_generation = getattr(self, "_remote_catalogue_generation", 0) + 1
            self._set_remote_selection(model)
            self._set_status("Model name entered. Download Selected asks for confirmation.")
        show_text_input_dialog(on_confirm=choose, title="Download model by name",
                               message="Find names at https://ollama.com/library",
                               default_text=self.selected_remote_model, confirm_text="Select",
                               input_hint="registry/model:tag")

    def save_selected_model_timeout(self):
        model = self.selected_local_model.strip()
        if not model:
            show_fading_alert(
                "Model Timeout",
                "Select a local model first.",
                duration=1.5,
                fade_duration=1.0,
            )
            return

        raw_value = self.selected_local_timeout_text.strip()
        try:
            timeout_seconds = float(raw_value)
        except ValueError:
            show_fading_alert(
                "Model Timeout",
                "Enter a positive timeout in seconds.",
                duration=1.7,
                fade_duration=1.0,
            )
            return

        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            show_fading_alert(
                "Model Timeout",
                "Enter a positive timeout in seconds.",
                duration=1.7,
                fade_duration=1.0,
            )
            return

        overrides = self._model_timeout_overrides()
        overrides[model] = timeout_seconds
        self._save_model_timeout_overrides(overrides)
        self._refresh_selected_local_timeout()
        self._set_status(f"Saved timeout for {model}.")
        self._append_log(
            f"Saved model timeout override: {model} -> "
            f"{self._format_timeout_seconds(timeout_seconds)}s"
        )

    def save_warmup_timeout(self):
        raw_value = self.warmup_timeout_text.strip()
        try:
            timeout_seconds = float(raw_value)
        except ValueError:
            show_fading_alert(
                "Warmup Timeout",
                "Enter a positive warmup timeout in seconds.",
                duration=1.7,
                fade_duration=1.0,
            )
            return

        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            show_fading_alert(
                "Warmup Timeout",
                "Enter a positive warmup timeout in seconds.",
                duration=1.7,
                fade_duration=1.0,
            )
            return

        config.set("llm", "warmup_timeout", timeout_seconds)
        config.save()
        self._refresh_warmup_timeout()
        self._set_status("Saved warmup timeout.")
        self._append_log(
            f"Saved warmup timeout override -> {self._format_timeout_seconds(timeout_seconds)}s"
        )

    def reset_warmup_timeout(self):
        config.set("llm", "warmup_timeout", None)
        config.save()
        self._refresh_warmup_timeout()
        self._set_status("Using default warmup timeout.")
        self._append_log("Cleared warmup timeout override.")

    def reset_selected_model_timeout(self):
        model = self.selected_local_model.strip()
        if not model:
            show_fading_alert(
                "Model Timeout",
                "Select a local model first.",
                duration=1.5,
                fade_duration=1.0,
            )
            return

        removed = self._remove_model_timeout_override(model)
        self._refresh_selected_local_timeout()
        if removed:
            self._set_status(f"Using default timeout for {model}.")
            self._append_log(f"Cleared model timeout override: {model}")
        else:
            self._set_status(f"No saved timeout override for {model}.")
            self._append_log(f"No model timeout override to clear: {model}")

    def _post_download_update(self, generation, *, status=None, log=None, finished=False,
                              completed=False, refresh=False, refresh_endpoint=None):
        """Retire queued updates when cancellation supersedes their operation."""
        def update(*_):
            if generation != self._download_generation:
                return
            if status is not None:
                self.status_text = status
            if log:
                entry = f"[{datetime.now().strftime('%H:%M:%S')}] {log.strip()}"
                self.output_log = f"{self.output_log}\n\n{entry}" if self.output_log else entry
            if completed or finished:
                self.download_cancellable = False
                self._download_cancellation = None
            if finished:
                self.download_in_progress = False
            if refresh and (refresh_endpoint is None or self._llm_endpoint() == refresh_endpoint):
                self.refresh_local_models()
        Clock.schedule_once(update, 0)

    def cancel_active_download(self):
        """Stop the candidate client operation without claiming server cancellation."""
        token = self._download_cancellation
        if token is None:
            return False
        self._download_generation += 1
        self._download_cancellation = None
        self.download_in_progress = False
        self.download_cancellable = False
        token.cancel()
        message = "Download cancelled. Server download status is unknown."
        self.status_text = message
        self._append_log(message)
        return True

    def _pull_model(self, model_name: str, *, backend=None, cancellation=None, generation=None,
                    timeout=600.0, endpoint=None):
        backend = ollama_service.download_backend(backend)
        (base_url, port) = self._download_target(backend)[0] if endpoint is None else endpoint
        last = {}
        for state in ollama_service.download_model_progress(
                model_name, timeout=timeout, url=base_url, port=port,
                backend=backend, cancellation=cancellation):
            status = state.message or state.phase or state.error or "working"
            last = ollama_service.download_state_event(state)
            log = f"download_model_progress\n{json.dumps(last)}"
            if generation is None:
                self._set_status(f"Pull {model_name}: {status}")
                self._append_log(log)
            else:
                self._post_download_update(
                    generation, status=f"Pull {model_name}: {status}", log=log,
                    completed=last.get("verified") is True,
                )
        return last

    def request_pull_selected_model(self):
        model = self.selected_remote_model.strip()
        if not model:
            show_fading_alert("Pull Model", "Select a remote model first.",
                              duration=1.5, fade_duration=1.0)
            return
        try:
            backend = ollama_service.download_backend()
            endpoint, endpoint_label = self._download_target(backend)
        except ValueError as exc:
            self._set_status(f"Download failed: {exc}")
            return

        def on_confirm():
            if self.download_in_progress:
                return
            try:
                cancellation = ollama_service.new_download_cancellation(backend)
            except Exception as exc:
                self._set_status(f"Download failed: {exc}")
                self._append_log(f"Download failed for {model}: {exc}")
                return
            self._download_generation += 1
            generation = self._download_generation
            self._download_cancellation = cancellation
            self.download_in_progress = True
            self.download_cancellable = cancellation is not None
            self._post_download_update(
                generation, status=f"Downloading model: {model}",
                log=f"Confirmed download for model: {model} at {endpoint_label}",
            )

            def work():
                try:
                    result = self._pull_model(model, backend=backend,
                                              cancellation=cancellation, generation=generation,
                                              endpoint=endpoint)
                    if result.get("verified") is not True:
                        raise RuntimeError("Download ended without verified completion.")
                    message = f"Model downloaded: {model}"
                    message += f" at {endpoint_label}"
                    self._post_download_update(generation, status=message, log=message,
                                               finished=True, refresh=True, refresh_endpoint=endpoint)
                except ollama_service.DownloadCancelled as exc:
                    self._post_download_update(generation, status=str(exc), log=str(exc), finished=True)
                except Exception as exc:
                    self._post_download_update(
                        generation, status=f"Download failed: {exc}",
                        log=f"Download failed for {model}: {exc}", finished=True,
                    )

            self._run_in_thread(work)

        show_confirmation_dialog(
            "Download Model",
            f"Download model '{model}' using Ollama at {endpoint_label} now?",
            on_confirm=on_confirm,
            on_cancel=lambda: (self._set_status("Download canceled."),
                               self._append_log(f"Download canceled: {model}")),
        )


    def request_delete_selected_model(self):
        model = self.selected_local_model.strip()
        if not model:
            show_fading_alert("Delete Model", "Select a local model first.",
                              duration=1.5, fade_duration=1.0)
            return

        try:
            model_operations.model_operations_backend()
        except ValueError as exc:
            self._set_status(str(exc))
            return
        def verified(result):
            message = f"Model tag absent: {result.model} at {result.endpoint}"
            try:
                if model == self._managed_model_name:
                    self._managed_model_name = None
                if self._remove_model_timeout_override(model):
                    self._append_log(f"Removed timeout override for deleted model: {model}")
            except Exception as exc:
                self._append_log(f"{message}; preference cleanup failed: {exc}")
                self._set_status(f"{message}; preference cleanup failed.")
                return
            self._set_status(message)
            self.refresh_local_models()
        model_mutation_dialog.request_mutation(
            self, operation="delete", model=model, get_endpoint=self._readiness_target,
            set_status=self._set_status, on_verified=verified,
            context_current=lambda: self.selected_local_model.strip() == model,
            run_worker=self._run_in_thread,
        )
        return
