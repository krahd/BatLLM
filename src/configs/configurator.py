"""BatLLM Configuration GUI (Kivy) – Enhanced Usability Version.

Improvements:
  - Larger, consistent fonts & spacing.
  - Added llm.url and llm.port to editable core fields.
  - Graceful handling when Ollama is not running (no crashes; status + popup).
  - Central connection test button + live status.
  - Scrollable Raw YAML & Snapshot preview.
  - Connection auto‑refresh after saving LLM settings.
  - Unified error capture (no free variable lambda issues).
  - Friendlier instructions banner.
"""

from __future__ import annotations
import os
import re
import json
import shutil
import tempfile
import threading
from pathlib import Path
from functools import partial
from typing import Any, Dict, List, Optional
import yaml
from llm.chat import Client as ChatClient
from llm import service as ollama_service
from llm import model_guidance, model_operations
from view import installation_dialog, model_mutation_dialog
from llm.downloads import PreparedDownload
from llm.readiness import PreparedInventory
from util.utils import show_confirmation_dialog
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.tabbedpanel import TabbedPanel, TabbedPanelItem
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup
from configs.app_config import SHIPPED_CONFIG_PATH, load_config_data
from util.paths import resolve_config_path

FONT_BASE = 38
FONT_SMALL = 32
ROW_HEIGHT = 90
PAD_X = 40
PAD_Y = 30
Window.minimum_width = 1150
Window.minimum_height = 760

def info_popup(title: str, msg: str):
    Popup(title=title, content=Label(text=msg, font_size=FONT_BASE),
          size_hint=(0.55, 0.55)).open()

def ensure_dir(p: str): os.makedirs(p, exist_ok=True)

def safe_float(v: str) -> Optional[float]:
    v = v.strip()
    if not v or v.lower() == "none":
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None

def safe_int(v: str) -> Optional[int]:
    v = v.strip()
    if not v or v.lower() == "none":
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None

def safe_any(v: str) -> Optional[Any]:
    v = v.strip()
    if not v or v.lower() == "none":
        return None
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return v

SNAPSHOT_HTML_TMPL = (
    "<!doctype html><html><head><meta charset='utf-8'><title>BatLLM Config Snapshot: {name}</title>"
    "</head><body><h1>BatLLM Config Snapshot: {name}</h1><hr>"
    "<!-- CONFIG_SNAPSHOT_START --><pre>{yaml_text}</pre><!-- CONFIG_SNAPSHOT_END -->"
    "</body></html>"
)

class ConfigManager:
    def __init__(self, path: str):
        if Path(path).resolve() == SHIPPED_CONFIG_PATH.resolve():
            raise ValueError("Cannot edit shipped configuration defaults")
        self.path = path
        self.backup_path = os.path.join(os.path.dirname(path), 'config.yaml.bak')
    def load(self) -> Dict[str, Any]:
        return load_config_data(Path(self.path))
    def save(self, data: Dict[str, Any]):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.batllm-config-', suffix='.tmp', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                yaml.safe_dump(data, f, sort_keys=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, self.path)
        except Exception:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
    def backup(self):
        if os.path.exists(self.path):
            shutil.copy2(self.path, self.backup_path)
    def undo(self):
        if not os.path.exists(self.backup_path):
            raise FileNotFoundError('No backup to restore')
        shutil.copy2(self.backup_path, self.path)
    def save_snapshot_html(self, name: str, data: Dict[str, Any], directory: str) -> str:
        ensure_dir(directory)
        out = os.path.join(directory, f'config_{name}.html')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(SNAPSHOT_HTML_TMPL.format(name=name,
                                              yaml_text=yaml.safe_dump(data, sort_keys=False)))
        return out
    def list_snapshots(self, directory: str) -> List[str]:
        if not os.path.isdir(directory):
            return []
        return sorted([fn for fn in os.listdir(directory) if re.match(r'config_.+\.html$', fn)])
    def load_snapshot_yaml_from_html(self, path: str) -> Dict[str, Any]:
        with open(path, 'r', encoding='utf-8') as f:
            html = f.read()
        m = re.search(r'<!-- CONFIG_SNAPSHOT_START -->\s*<pre>(.*?)</pre>\s*<!-- CONFIG_SNAPSHOT_END -->',
                      html, flags=re.DOTALL) or re.search(r'<pre>(.*?)</pre>', html, flags=re.DOTALL)
        if not m:
            raise ValueError('No snapshot YAML in file')
        return yaml.safe_load(m.group(1)) or {}
    def activate_snapshot(self, path: str):
        data = self.load_snapshot_yaml_from_html(path)
        self.backup()
        self.save(data)

def _readiness_target_current(app, client, endpoint):
    try:
        return (app.ollama is client and ollama_service.readiness_backend() == "modelito"
                and client.readiness_target() == endpoint)
    except (TypeError, ValueError):
        return False


class OllamaClient:
    """Standalone-editor adapter using the application's endpoint and transport policy."""
    def __init__(self, base_url='http://localhost', port=11434, timeout=None, model_timeouts=None,
                 *, runtime_endpoint=None):
        self._runtime_endpoint = (base_url, port) if runtime_endpoint is None else runtime_endpoint
        self.base_url = base_url.rstrip('/')
        self.port = port
        self._runtime_endpoint_source = (self.base_url, self.port)
        self.timeout = timeout
        self.model_timeouts = model_timeouts or {}
        self.client = ChatClient(ollama_service.endpoint_url(self.base_url, port, ""))

    def _options(self, model, num_predict):
        settings = {"timeout": ollama_service.resolve_request_timeout(
            {"timeout": self.timeout, "model_timeouts": self.model_timeouts}, model=model)}
        if num_predict is not None:
            settings["num_predict"] = num_predict
        return settings

    def _u(self, path):
        return ollama_service.endpoint_url(self.base_url, self.port, path)

    def _candidate_endpoint_values(self):
        # The legacy editor normalises loaded preferences for display and SDK
        # compatibility. A strict operation must validate the original pair
        # unless the client endpoint has actually been changed.
        current = (self.base_url, self.port)
        source = self._runtime_endpoint_source
        unchanged = all(type(value) is type(saved) and value == saved
                        for value, saved in zip(current, source))
        return self._runtime_endpoint if unchanged else current

    def readiness_target(self):
        return ollama_service.candidate_readiness_endpoint(*self._candidate_endpoint_values())

    def list_local_models(self, *, backend=None, endpoint=None, timeout=5.0,
                          cancellation=None, runtime_factory=None):
        selected = ollama_service.readiness_backend(backend)
        if selected == "modelito":
            target = self.readiness_target() if endpoint is None else endpoint
            inventory = ollama_service.inspect_inventory(
                endpoint=target, timeout=timeout, backend=selected,
                cancellation=cancellation, runtime_factory=runtime_factory)
            return [{"name": name} for name in inventory.models]
        if cancellation is not None or runtime_factory is not None or endpoint is not None:
            raise ValueError("Runtime injection and cancellation require the Modelito readiness backend.")
        return [{"name": name} for name in ollama_service.list_local_models(
            url=self.base_url, port=self.port)]

    def run_once(self, model, prompt='test', num_predict=8):
        return self.client.chat(model=model, messages=[{"role": "user", "content": prompt}],
                                options=self._options(model, num_predict))["message"]["content"]

    def stream_generate(self, model, prompt, num_predict=None):
        return self.client.stream_text(model=model, messages=[{"role": "user", "content": prompt}],
                                       options=self._options(model, num_predict))

    def stop(self, model=None, *, backend=None, cancellation=None, runtime_factory=None):
        if model:
            if backend is not None or cancellation is not None or runtime_factory is not None:
                raise ValueError("Lifecycle selection and injection apply only to service shutdown.")
            ollama_service.stop_model(model, url=self.base_url, port=self.port)
            return {"ok": True}
        selected = ollama_service.lifecycle_backend(backend)
        if selected == "modelito":
            raw = self._candidate_endpoint_values()
            target = ollama_service.lifecycle_target(llm={}, url=raw[0], port=raw[1], backend=selected)
            result = ollama_service.stop_candidate_service(
                target, cancellation=cancellation, runtime_factory=runtime_factory)
            return {"ok": result.disposition == "already_stopped", "disposition": result.disposition,
                    "endpoint": result.endpoint, "message": ollama_service.lifecycle_stop_message(result)}
        if cancellation is not None or runtime_factory is not None:
            raise ValueError("Lifecycle cancellation and injection require the Modelito backend.")
        return {"ok": ollama_service.stop_service(url=self.base_url, port=self.port) == 0}

    def delete_model(self, name):
        return {"ok": ollama_service.delete_model(name, url=self.base_url, port=self.port)}

    def pull_model(self, name, stream_callback=None, *, backend=None, cancellation=None,
                   timeout=600.0, runtime_factory=None):
        selected = ollama_service.download_backend(backend)
        target = (self._candidate_endpoint_values() if selected == "modelito"
                  else (self.base_url, self.port))
        return self._pull_model_at_endpoint(
            *target, name, stream_callback=stream_callback,
            backend=selected, cancellation=cancellation, timeout=timeout,
            runtime_factory=runtime_factory,
        )

    def prepare_download(self):
        target = self._candidate_endpoint_values()
        return PreparedDownload(
            ollama_service.candidate_download_endpoint(*target),
            partial(OllamaClient._pull_model_at_endpoint, *target),
        )

    @staticmethod
    def _pull_model_at_endpoint(base_url, port, name, stream_callback=None, *, backend=None,
                                cancellation=None, timeout=600.0, runtime_factory=None):
        selected = ollama_service.download_backend(backend)
        last = {}
        for state in ollama_service.download_model_progress(
                name, timeout=timeout, url=base_url, port=port,
                backend=selected, cancellation=cancellation, runtime_factory=runtime_factory):
            last = ollama_service.download_state_event(state)
            if stream_callback:
                stream_callback(last)
        if selected == "modelito" and last.get("verified") is not True:
            raise RuntimeError("Download ended without verified completion.")
        return last

    @staticmethod
    def list_remote_models(*, url=None, port=None):
        return [{"name": entry.name, "installed": entry.installed}
                for entry in ollama_service.list_remote_model_catalog(url=url, port=port)]


LLM_FIELDS = [
    ('url', str), ('port', int), ('model', str),
    ('temperature', float), ('top_p', float), ('top_k', int),
    ('timeout', float), ('max_tokens', int), ('stop', Any), ('seed', int),
    ('num_thread', int), ('num_ctx', int), ('num_predict', int),
]

class OtherSettingsPanel(ScrollView):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.bar_width = 12
        self.grid = GridLayout(cols=2, size_hint_y=None, padding=16, spacing=16)
        self.grid.bind(minimum_height=self.grid.setter('height'))
        self.add_widget(self.grid)
        self.inputs: Dict[str, TextInput] = {}
    def load_from_config(self, cfg: Dict[str, Any]):
        self.grid.clear_widgets()
        self.inputs.clear()
        core = {k for k, _ in LLM_FIELDS}
        llm = cfg.get('llm', {}) if isinstance(cfg.get('llm'), dict) else {}
        flat: Dict[str, Any] = {}
        for sec, val in cfg.items():
            if sec == 'llm':
                continue
            if isinstance(val, dict):
                for k, v in val.items():
                    flat[f'{sec}.{k}'] = v
            else:
                flat[sec] = val
        for k, v in llm.items():
            if k not in core:
                flat[f'llm.{k}'] = v
        for key in sorted(flat):
            self.grid.add_widget(Label(text=key, size_hint_y=None, height=50, font_size=FONT_SMALL))
            v = flat[key]
            txt = json.dumps(v) if isinstance(v, (dict, list)) else ('' if v is None else str(v))
            ti = TextInput(text=txt, multiline=False, size_hint_y=None,
                           height=50, font_size=FONT_SMALL)
            self.inputs[key] = ti
            self.grid.add_widget(ti)
    def apply_to_config(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        for full, ti in self.inputs.items():
            raw = ti.text.strip()
            if '.' in full:
                sec, key = full.split('.', 1)
                if sec == 'llm' and key in {k for k, _ in LLM_FIELDS}:
                    continue
                sec_dict = cfg.get(sec, {}) if isinstance(cfg.get(sec), dict) else {}
                if raw.lower() in ('', 'none'):
                    val = None
                else:
                    try:
                        val = json.loads(raw)
                    except (ValueError, TypeError):
                        if re.fullmatch(r'-?\d+', raw):
                            val = int(raw)
                        else:
                            try:
                                val = float(raw)
                            except ValueError:
                                val = raw
                sec_dict[key] = val
                cfg[sec] = sec_dict
            else:
                cfg[full] = raw
        return cfg

class LLMPanel(ScrollView):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.bar_width = 12
        self.grid = GridLayout(cols=2, size_hint_y=None, padding=10, spacing=8)
        self.grid.bind(minimum_height=self.grid.setter('height'))
        self.add_widget(self.grid)
        self.inputs: Dict[str, TextInput] = {}
        title = Label(text='Core LLM Parameters', size_hint_y=None, height=36,
                      font_size=FONT_BASE + 2, bold=True)
        self.grid.add_widget(title)
        self.grid.add_widget(Label(text=''))
        for k, _ in LLM_FIELDS:
            self.grid.add_widget(Label(text=k, size_hint_y=None, height=50, font_size=FONT_SMALL))
            ti = TextInput(text='', multiline=False, size_hint_y=None,
                           height=50, font_size=FONT_SMALL)
            self.inputs[k] = ti
            self.grid.add_widget(ti)
    def load_from_config(self, cfg: Dict[str, Any]):
        llm = cfg.get('llm', {}) if isinstance(cfg.get('llm'), dict) else {}
        for k, _ in LLM_FIELDS:
            v = llm.get(k)
            self.inputs[k].text = '' if v is None else (
                json.dumps(v) if isinstance(v, (dict, list)) else str(v))
    def write_to_config(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        llm = cfg.get('llm', {}) if isinstance(cfg.get('llm'), dict) else {}
        for k, t in LLM_FIELDS:
            raw = self.inputs[k].text
            if t is float:
                llm[k] = safe_float(raw)
            elif t is int:
                llm[k] = safe_int(raw)
            elif t is Any:
                llm[k] = safe_any(raw)
            else:
                llm[k] = raw.strip() or None
        cfg['llm'] = llm
        return cfg

class RawYAMLPanel(BoxLayout):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.orientation = 'vertical'
        wrapper = ScrollView(size_hint=(1, 1), bar_width=12)
        self.editor = TextInput(text='', multiline=True, font_size=FONT_SMALL)
        wrapper.add_widget(self.editor)
        self.add_widget(wrapper)
    def load_from_config(self, cfg: Dict[str, Any]):
        self.editor.text = yaml.safe_dump(cfg, sort_keys=False)
    def read_yaml(self) -> Dict[str, Any]:
        return yaml.safe_load(self.editor.text) or {}

class SnapshotPanel(BoxLayout):
    def __init__(self, list_fn, activate_fn, save_fn, undo_fn, get_directory_fn, **kw):
        super().__init__(**kw)
        self.orientation = 'vertical'
        self.list_fn = list_fn
        self.activate_fn = activate_fn
        self.save_fn = save_fn
        self.undo_fn = undo_fn
        self.get_directory_fn = get_directory_fn
        r1 = BoxLayout(size_hint_y=None, height=ROW_HEIGHT - 4, spacing=6)
        self.snap_name = TextInput(hint_text='snapshot name', multiline=False, font_size=FONT_SMALL)
        r1.add_widget(self.snap_name)
        sb = Button(text='Save', size_hint_x=None, width=110, font_size=FONT_SMALL)
        sb.bind(on_release=lambda *_: self.save())
        r1.add_widget(sb)
        self.add_widget(r1)
        r2 = BoxLayout(size_hint_y=None, height=ROW_HEIGHT - 4, spacing=6)
        self.spinner = Spinner(text='(select)', values=[], size_hint_x=0.45, font_size=FONT_SMALL)
        r2.add_widget(self.spinner)
        for label, cb in [('Refresh', self.refresh), ('Activate', self.activate), ('Undo', self.undo)]:
            b = Button(text=label, size_hint_x=None, width=110, font_size=FONT_SMALL)
            b.bind(on_release=lambda *_, _cb=cb: _cb())
            r2.add_widget(b)
        self.add_widget(r2)
        pv_wrap = ScrollView(size_hint=(1, 1), bar_width=12)
        self.preview = TextInput(text='', readonly=True, font_size=FONT_SMALL)
        pv_wrap.add_widget(self.preview)
        self.add_widget(pv_wrap)
    def refresh(self):
        try:
            vals = self.list_fn()
            self.spinner.values = vals
            self.spinner.text = vals[0] if vals else '(select)'
            if vals:
                p = os.path.join(self.get_directory_fn(), self.spinner.text)
                try:
                    self.preview.text = open(p, 'r', encoding='utf-8').read()
                except Exception as e:
                    self.preview.text = f'(preview error: {e})'
        except Exception as e:
            info_popup('Error', f'Snapshot list failed: {e}')
    def activate(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Activate', 'Choose snapshot')
        try:
            self.activate_fn(os.path.join(self.get_directory_fn(), n))
            info_popup('Activated', n)
        except Exception as e:
            info_popup('Error', str(e))
    def save(self):
        n = self.snap_name.text.strip()
        if not n:
            return info_popup('Save', 'Enter name')
        try:
            out = self.save_fn(n)
            info_popup('Saved', out)
            self.refresh()
        except Exception as e:
            info_popup('Error', str(e))
    def undo(self):
        try:
            self.undo_fn()
            info_popup('Undo', 'Backup restored')
        except Exception as e:
            info_popup('Error', str(e))

class LocalModelsPanel(BoxLayout):
    def __init__(self, list_fn, run_fn, stop_fn, delete_fn, set_model_fn, set_and_snapshot_fn,
                 *, prepare_inventory_fn=None, mutation_client_fn=None, **kw):
        super().__init__(**kw)
        self.orientation = 'vertical'
        self.list_fn = list_fn
        self.run_fn = run_fn
        self.stop_fn = stop_fn
        self.delete_fn = delete_fn
        self.set_model_fn = set_model_fn
        self.set_and_snapshot_fn = set_and_snapshot_fn
        self.prepare_inventory_fn = prepare_inventory_fn
        self.mutation_client_fn = mutation_client_fn
        row = BoxLayout(size_hint_y=None, height=ROW_HEIGHT, spacing=6)
        self.spinner = Spinner(text='(refresh)', values=[], size_hint_x=0.35, font_size=FONT_SMALL)
        row.add_widget(self.spinner)
        for label, cb in [('Refresh', self.refresh), ('Run', self.run), ('Stop', self.stop),
                          ('Delete', self.delete), ('Set', self.set_model), ('Set+Snap', self.set_model_snapshot)]:
            b = Button(text=label, size_hint_x=None, width=100, font_size=FONT_SMALL)
            b.bind(on_release=lambda *_, _cb=cb: _cb())
            row.add_widget(b)
        self.add_widget(row)
        out_wrap = ScrollView(size_hint=(1, 1), bar_width=12)
        self.output = TextInput(text='', readonly=True, font_size=FONT_SMALL)
        out_wrap.add_widget(self.output)
        self.add_widget(out_wrap)
    def refresh(self):
        self._inventory_generation = getattr(self, "_inventory_generation", 0) + 1
        generation = self._inventory_generation
        try:
            prepare = getattr(self, "prepare_inventory_fn", None)
            prepared = prepare() if prepare is not None else None
        except Exception as exc:
            self._invalidate_inventory()
            info_popup('Error', f'List failed: {exc}')
            return
        if prepared is not None and getattr(self, "_inventory_endpoint", None) != prepared.endpoint:
            self._invalidate_inventory()
            self._inventory_endpoint = prepared.endpoint

        def current():
            if generation != self._inventory_generation:
                return False
            if prepared is not None and not prepared.is_current():
                self._invalidate_inventory()
                return False
            return True

        def failed(message):
            if current():
                if prepared is not None:
                    self._invalidate_inventory()
                info_popup('Error', f'List failed: {message}')

        def work():
            try:
                models = prepared.list_models() if prepared is not None else self.list_fn()
                names = [m.get('name', '') for m in models if m.get('name')]
                Clock.schedule_once(lambda *_: self._update(names) if current() else None)
            except Exception as e:
                Clock.schedule_once(lambda *_, message=str(e): failed(message))
        threading.Thread(target=work, daemon=True).start()
    def _invalidate_inventory(self):
        self._inventory_endpoint = None
        self.spinner.values = []
        self.spinner.text = '(refresh)'
        self.output.text = 'Model inventory unavailable. Refresh to inspect the endpoint.'
    def _update(self, names):
        self.spinner.values = names
        self.spinner.text = names[0] if names else '(refresh)'
        self.output.text = f'Found {len(names)} local models.'
    def run(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Run', 'Select model')
        def work():
            try:
                out = self.run_fn(n)
                Clock.schedule_once(lambda *_: setattr(self.output, 'text', f'Output:\n{out}'))
            except Exception as e:
                Clock.schedule_once(lambda *_, message=str(e): info_popup('Error', f'Run failed: {message}'))
        threading.Thread(target=work, daemon=True).start()
    def _request_candidate_mutation(self, operation, name):
        client = self.mutation_client_fn()
        def verified(result):
            self.output.text = (
                f"{operation.capitalize()} verified: {result.model} at {result.endpoint}")
            if operation == "delete":
                self.refresh()
        model_mutation_dialog.request_mutation(
            self, operation=operation, model=name, get_endpoint=client.readiness_target,
            set_status=lambda message: setattr(self.output, "text", message),
            on_verified=verified,
            context_current=lambda: self.mutation_client_fn() is client and self.spinner.text == name,
        )

    def stop(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Stop', 'Select a model to unload')
        try:
            if model_operations.model_operations_backend() == "modelito":
                self._request_candidate_mutation("unload", n)
                return
        except (ValueError, TypeError, RuntimeError, AttributeError) as exc:
            return info_popup('Error', str(exc))
        def confirmed():
            def work():
                try:
                    out = self.stop_fn(n)
                    Clock.schedule_once(lambda *_: setattr(self.output, 'text', f'Stop: {out}'))
                except Exception as exc:
                    Clock.schedule_once(lambda *_, message=str(exc): info_popup('Error', message))
            threading.Thread(target=work, daemon=True).start()
        show_confirmation_dialog('Unload Model', f"Unload '{n}' from the shared Ollama service?", confirmed)

    def delete(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Delete', 'Select model')
        try:
            if model_operations.model_operations_backend() == "modelito":
                self._request_candidate_mutation("delete", n)
                return
        except (ValueError, TypeError, RuntimeError, AttributeError) as exc:
            return info_popup('Error', str(exc))
        def confirmed():
            def work():
                try:
                    out = self.delete_fn(n)
                    Clock.schedule_once(lambda *_: setattr(self.output, 'text', f'Delete: {out}'))
                    Clock.schedule_once(lambda *_: self.refresh())
                except Exception as exc:
                    Clock.schedule_once(lambda *_, message=str(exc): info_popup('Error', message))
            threading.Thread(target=work, daemon=True).start()
        show_confirmation_dialog('Delete Model', f"Delete '{n}' from the configured Ollama service?", confirmed)

    def set_model(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Set', 'Select model')
        try:
            self.set_model_fn(n)
            info_popup('Updated', f'llm.model={n}')
        except Exception as e:
            info_popup('Error', str(e))
    def set_model_snapshot(self):
        n = self.spinner.text
        if not n or n.startswith('('):
            return info_popup('Set+Snap', 'Select model')
        try:
            snap = self.set_and_snapshot_fn(n)
            info_popup('Updated', f'Snapshot {snap}')
        except Exception as e:
            info_popup('Error', str(e))

class RemoteModelsPanel(BoxLayout):
    def __init__(self, list_fn, pull_fn, *, prepare_download_fn=None, **kw):
        super().__init__(**kw)
        self.orientation = 'vertical'
        self.list_fn = list_fn
        self.pull_fn = pull_fn
        self.prepare_download_fn = prepare_download_fn
        self._download_generation = 0
        self._download_cancellation = None
        row = BoxLayout(size_hint_y=None, height=ROW_HEIGHT, spacing=6)
        self.spinner = Spinner(text='(refresh)', values=[], size_hint_x=0.55, font_size=FONT_SMALL)
        row.add_widget(self.spinner)
        actions = [('Refresh', self.refresh), ('Pull', self.pull)]
        if model_guidance.has_model_guidance():
            actions.insert(1, ('Small models', self.show_small_models))
        for label, cb in actions:
            b = Button(text=label, size_hint_x=None, width=230 if label == 'Small models' else 170,
                       font_size=FONT_SMALL)
            b.bind(on_release=lambda *_, _cb=cb: _cb())
            if label == 'Pull':
                self.pull_button = b
            row.add_widget(b)
        self.add_widget(row)
        self.model_name = TextInput(hint_text='Model name from https://ollama.com/library',
                                    multiline=False, size_hint_y=None, height=ROW_HEIGHT,
                                    font_size=FONT_SMALL)
        self.add_widget(self.model_name)
        out_wrap = ScrollView(size_hint=(1, 1), bar_width=12)
        self.output = TextInput(text='', readonly=True, font_size=FONT_SMALL)
        out_wrap.add_widget(self.output)
        self.add_widget(out_wrap)
    def refresh(self):
        self._remote_catalogue_generation = getattr(self, '_remote_catalogue_generation', 0) + 1
        generation = self._remote_catalogue_generation

        def current():
            return generation == self._remote_catalogue_generation

        def work():
            try:
                models = self.list_fn()
                names = []
                for m in models:
                    nm = m.get('name') or m.get('id') or ''
                    if nm:
                        names.append(nm)
                Clock.schedule_once(lambda *_: self._update(names) if current() else None)
            except Exception as exc:
                def failed(*_, message=str(exc)):
                    if current():
                        info_popup('Error', f'Remote list failed: {message}')
                Clock.schedule_once(failed)
        threading.Thread(target=work, daemon=True).start()
    def _update(self, names):
        self.spinner.values = names
        self.spinner.text = names[0] if names else '(refresh)'
        self.output.text = f'Found {len(names)} remote models.'
    def show_small_models(self):
        """Display static exact-tag options without selecting or downloading one."""
        if getattr(self, '_download_cancellation', None) is not None:
            return
        choices = model_guidance.small_model_choices()
        if not choices:
            self.output.text = 'Small model guidance unavailable; enter a model name instead.'
            return
        self._remote_catalogue_generation = getattr(self, '_remote_catalogue_generation', 0) + 1
        self.spinner.values = [choice.name for choice in choices]
        self.spinner.text = '(select small model)'
        self.output.text = (
            model_guidance.guidance_note(choices)
            + '\nSelect a tag or enter a model name. Manual entry takes precedence.'
        )

    def pull(self):
        if getattr(self, '_download_cancellation', None) is not None:
            self.cancel_active_download()
            return
        raw = self.model_name.text.strip() or self.spinner.text
        try:
            name = ollama_service.validate_model_name(raw)
            backend = ollama_service.download_backend()
            prepared = None
            if backend == 'modelito':
                prepare = getattr(self, 'prepare_download_fn', None)
                if prepare is None:
                    raise ValueError('Candidate downloads require an explicitly bound endpoint.')
                prepared = prepare()
        except ValueError as exc:
            return info_popup('Pull', str(exc))
        def confirmed():
            if backend == 'modelito':
                return self._pull_candidate(name, backend, prepared)
            self.output.text = f'Pulling {name}...\n'
            def work():
                try:
                    last = self.pull_fn(name, backend=backend,
                                        stream_callback=lambda obj: Clock.schedule_once(
                                            lambda *_, event=obj: self._append(json.dumps(event))))
                    Clock.schedule_once(lambda *_: self._append(f'Done: {last}'))
                except Exception as exc:
                    Clock.schedule_once(lambda *_, message=str(exc): info_popup('Pull failed', message))
            threading.Thread(target=work, daemon=True).start()
        target = f" using Ollama at {prepared.endpoint}" if prepared is not None else ""
        show_confirmation_dialog('Download Model', f"Download model '{name}'{target} now?", confirmed)

    def _post_download_update(self, generation, action):
        def update(*_):
            if generation == self._download_generation:
                action()
        Clock.schedule_once(update)

    def _finish_candidate_download(self):
        self._download_cancellation = None
        self.pull_button.text = 'Pull'

    def cancel_active_download(self):
        token = self._download_cancellation
        if token is None:
            return False
        self._download_generation += 1
        self._finish_candidate_download()
        token.cancel()
        self._append('Download cancelled. Server download status is unknown.')
        return True

    def _pull_candidate(self, name, backend, prepared):
        if self._download_cancellation is not None:
            return
        try:
            cancellation = ollama_service.new_download_cancellation(backend)
        except Exception as exc:
            return info_popup('Pull failed', str(exc))
        self._download_generation += 1
        generation = self._download_generation
        self._download_cancellation = cancellation
        self.pull_button.text = 'Cancel'
        self.output.text = f'Pulling {name} at {prepared.endpoint}...\n'

        def progress(event):
            def update():
                self._append(json.dumps(event))
                if event.get('verified') is True:
                    self._finish_candidate_download()
            self._post_download_update(generation, update)

        def work():
            try:
                last = prepared.pull(name, stream_callback=progress,
                                     backend=backend, cancellation=cancellation)
                if not isinstance(last, dict) or last.get('verified') is not True:
                    raise RuntimeError('Download ended without verified completion.')
                self._post_download_update(generation, lambda: self._append(f'Done: {last}'))
            except ollama_service.DownloadCancelled as exc:
                self._post_download_update(generation, lambda message=str(exc): self._append(message))
            except Exception as exc:
                self._post_download_update(generation, lambda message=str(exc): info_popup('Pull failed', message))
            finally:
                self._post_download_update(generation, self._finish_candidate_download)
        threading.Thread(target=work, daemon=True).start()

    def _append(self, text): self.output.text += text + '\n'

class ConsolePanel(BoxLayout):
    def __init__(self, app_ref: 'BatLLMConfigApp', **kw):
        super().__init__(**kw)
        self.app_ref = app_ref
        self.orientation = 'vertical'
        top = BoxLayout(size_hint_y=None, height=ROW_HEIGHT, spacing=6)
        self.model_spinner = Spinner(text='(models)', values=[],
                                     size_hint_x=0.35, font_size=FONT_SMALL)
        btn_refresh = Button(text='Refresh', size_hint_x=None, width=110, font_size=FONT_SMALL)
        btn_run = Button(text='Generate', size_hint_x=None, width=110, font_size=FONT_SMALL)
        btn_stop = Button(text='Stop', size_hint_x=None, width=90, font_size=FONT_SMALL)
        btn_refresh.bind(on_release=lambda *_: self.refresh_models())
        btn_run.bind(on_release=lambda *_: self.generate())
        btn_stop.bind(on_release=lambda *_: self.stop())
        for w in [Label(text='Model:', size_hint_x=None, width=70, font_size=FONT_SMALL),
                  self.model_spinner, btn_refresh, btn_run, btn_stop]:
            top.add_widget(w)
        self.add_widget(top)
        self.prompt = TextInput(hint_text='Enter prompt', multiline=True,
                                size_hint_y=0.38, font_size=FONT_SMALL)
        self.add_widget(self.prompt)
        out_wrap = ScrollView(size_hint=(1, 1), bar_width=12)
        self.output = TextInput(text='', readonly=True, font_size=FONT_SMALL)
        out_wrap.add_widget(self.output)
        self.add_widget(out_wrap)
        self._gen_thread = None
        self._stop_flag = False
    def refresh_models(self):
        self._inventory_generation = getattr(self, "_inventory_generation", 0) + 1
        generation = self._inventory_generation
        try:
            prepared = (self.app_ref._prepare_inventory()
                        if ollama_service.readiness_backend() == "modelito" else None)
        except Exception as exc:
            self._invalidate_inventory()
            info_popup('Error', f'Model list failed: {exc}')
            return
        if prepared is not None and getattr(self, "_inventory_endpoint", None) != prepared.endpoint:
            self._invalidate_inventory()
            self._inventory_endpoint = prepared.endpoint

        def current():
            if generation != self._inventory_generation:
                return False
            if prepared is not None and not prepared.is_current():
                self._invalidate_inventory()
                return False
            return True

        def failed(message):
            if current():
                if prepared is not None:
                    self._invalidate_inventory()
                info_popup('Error', f'Model list failed: {message}')

        def work():
            try:
                models = prepared.list_models() if prepared is not None else self.app_ref._local_models()
                names = [m.get('name', '') for m in models if m.get('name')]
                Clock.schedule_once(lambda *_: self._set_models(names) if current() else None)
            except Exception as e:
                Clock.schedule_once(lambda *_, message=str(e): failed(message))
        threading.Thread(target=work, daemon=True).start()
    def _invalidate_inventory(self):
        self._inventory_endpoint = None
        self.model_spinner.values = []
        self.model_spinner.text = '(models)'
    def _set_models(self, names: List[str]):
        self.model_spinner.values = names
        self.model_spinner.text = names[0] if names else '(models)'
    def stop(self):
        # Cancel only this console's output. The worker closes its iterator on exit;
        # a pending transport read remains bounded by the request deadline.
        self._stop_flag = True
        cancelled = getattr(self, "_cancel_generation", None)
        if cancelled is not None:
            cancelled.set()

    def generate(self):
        if self._gen_thread and self._gen_thread.is_alive():
            return info_popup('Busy', 'Generation already running')
        model = self.model_spinner.text
        if not model or model.startswith('('):
            return info_popup('Generate', 'Select model')
        prompt = self.prompt.text.strip()
        if not prompt:
            return info_popup('Generate', 'Enter prompt')
        self.output.text = ''
        self._stop_flag = False
        cancelled = threading.Event()
        self._cancel_generation = cancelled
        def work():
            stream = None
            try:
                stream = self.app_ref.ollama.stream_generate(model, prompt)
                for fragment in stream:
                    if cancelled.is_set():
                        break
                    if fragment:
                        Clock.schedule_once(lambda _dt, text=str(fragment):
                                            self._append(text) if not cancelled.is_set() else None)
            except Exception as exc:
                if not cancelled.is_set():
                    Clock.schedule_once(lambda *_, message=str(exc): info_popup('Error', message)
                                        if not cancelled.is_set() else None)
            finally:
                if stream is not None and hasattr(stream, 'close'):
                    stream.close()
        self._gen_thread = threading.Thread(target=work, daemon=True)
        self._gen_thread.start()
    def _append(self, text: str): self.output.text += text

class BatLLMConfigApp(App):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.status: Label = Label()
        self.ollama = OllamaClient()
    def build(self):
        root = BoxLayout(orientation='vertical', padding=(PAD_X, PAD_Y), spacing=PAD_Y)
        banner = Label(text='BatLLM Configurator (use with care and make backups!)',
                       color=(.4, 1, .4, 1), size_hint_y=None, height=40,
                       font_size=FONT_BASE, bold=True, halign='left', valign='middle')
        root.add_widget(banner)
        path_row = BoxLayout(size_hint_y=None, height=ROW_HEIGHT, spacing=20)
        path_row.add_widget(Label(text='Config:', size_hint_x=None,
                            width=100, font_size=FONT_SMALL))
        default_cfg = self._default_config_path()
        self.cfg_path = TextInput(text=default_cfg, multiline=False, font_size=FONT_SMALL)
        path_row.add_widget(self.cfg_path)
        btn_load = Button(text='Load', size_hint_x=None, width=120, font_size=FONT_SMALL)
        btn_load.bind(on_release=lambda *_: self.load_config())
        btn_test = Button(text='Test Conn', size_hint_x=None, width=200, font_size=FONT_SMALL)
        btn_test.bind(on_release=lambda *_: self.test_connection())
        path_row.add_widget(btn_load)
        path_row.add_widget(btn_test)
        if os.environ.get("BATLLM_INSTALLATION_BACKEND", "legacy") != "legacy":
            setup = Button(text="Ollama setup", size_hint_x=None, width=220, font_size=FONT_SMALL)
            setup.bind(on_release=lambda *_: self.request_install_ollama())
            path_row.add_widget(setup)
        root.add_widget(path_row)
        save_row = BoxLayout(size_hint_y=None, height=ROW_HEIGHT - 4, spacing=1)
        for label, cb in [('Save LLM', self.save_llm), ('Save RAW', self.save_raw_yaml),
                          ('Save Other', self.save_other), ('Undo', self._snap_undo)]:
            b = Button(text=label, size_hint_x=None, width=200, font_size=FONT_SMALL)
            b.background_color = (0.7, 0.75, 0.85, 1) if label != 'Undo' else (0.9, 0.7, 0.7, 1)
            b.bind(on_release=lambda *_, _cb=cb: _cb())
            save_row.add_widget(b)
        root.add_widget(save_row)
        self.tabs = TabbedPanel(do_default_tab=False, tab_height=70)
        self.llm_panel = LLMPanel()
        self._add_tab(self.tabs, 'LLM', self.llm_panel)
        self.raw_panel = RawYAMLPanel()
        self._add_tab(self.tabs, 'YAML', self.raw_panel)
        self.snap_panel = SnapshotPanel(self._snap_list, self._snap_activate,
                                        self._snap_save, self._snap_undo, self._snapshot_dir)
        self._add_tab(self.tabs, 'Snapshots', self.snap_panel)
        self.other_panel = OtherSettingsPanel()
        self._add_tab(self.tabs, 'Other', self.other_panel)
        self.local_panel = LocalModelsPanel(self._local_models, self._run_model,
                                            self._stop_models, self._delete_model,
                                            self._set_llm_model, self._set_llm_model_and_snapshot,
                                            prepare_inventory_fn=self._prepare_inventory,
                                            mutation_client_fn=lambda: self.ollama)
        self._add_tab(self.tabs, 'Local Models', self.local_panel)
        self.remote_panel = RemoteModelsPanel(
            self._remote_models, self._pull_model, prepare_download_fn=self._prepare_download)
        self._add_tab(self.tabs, 'Remote Models', self.remote_panel)
        self.console_panel = ConsolePanel(self)
        self._add_tab(self.tabs, 'Console', self.console_panel)
        root.add_widget(self.tabs)
        self.status = Label(text='Ready.', size_hint_y=None, height=42,
                            font_size=FONT_SMALL, halign='left', valign='middle')
        self.status.bind(size=lambda *_: setattr(self.status, 'text_size', self.status.size))
        root.add_widget(self.status)
        Clock.schedule_once(lambda dt: self.load_config(), 0)
        Clock.schedule_once(lambda dt: self.console_panel.refresh_models(), 0.8)
        Clock.schedule_once(self._resize_tabs, 0.05)
        return root
    def _resize_tabs(self, *_):
        if not hasattr(self, 'tabs') or not self.tabs.tab_list:
            return
        for btn in self.tabs.tab_list:
            try:
                btn.font_size = FONT_SMALL
                btn.text_size = (None, None)
                btn.texture_update()
                req_w = btn.texture_size[0] + 50
                btn.size_hint_x = None
                btn.width = max(req_w, 140)
            except Exception:
                pass
        self.tabs.do_layout()
    def _ensure_config_file(self, path: str):
        """Prepare the user config location without writing any values.

        A missing user file means "use shipped defaults"; ``load_config_data``
        already handles that. Writing placeholder values here would override
        the shipped model, timeout and context defaults.
        """
        base = os.path.dirname(path)
        if base:
            os.makedirs(base, exist_ok=True)
    # Unified load/save methods (duplicates removed)
    def load_config(self):
        # Ensure cfg_path exists (can be called before build finishes)
        if not hasattr(self, 'cfg_path') or self.cfg_path is None:
            default_cfg = self._default_config_path()
            self.cfg_path = TextInput(text=default_cfg, multiline=False, font_size=FONT_SMALL)
        path = (self.cfg_path.text or '').strip()
        if not path:
            path = self._default_config_path()
            self.cfg_path.text = path
        try:
            self._ensure_config_file(path)
            cfg = self._read_cfg()
            self.llm_panel.load_from_config(cfg)
            self.raw_panel.load_from_config(cfg)
            self.other_panel.load_from_config(cfg)
            self._update_ollama_from_cfg(cfg)
            self.status.text = f'Loaded {path}'
            self.snap_panel.refresh()
        except Exception as e:
            info_popup('Error', f'Load failed: {e}')
            self.status.text = 'Load failed'
    def save_llm(self):
        try:
            cfg = self._read_cfg()
            cfg = self.llm_panel.write_to_config(cfg)
            self._mgr().backup()
            self._write_cfg(cfg)
            self.raw_panel.load_from_config(cfg)
            self.other_panel.load_from_config(cfg)
            self._update_ollama_from_cfg(cfg)
            self.status.text = 'LLM saved'
            Clock.schedule_once(lambda dt: self.console_panel.refresh_models(), 0.2)
        except Exception as e:
            info_popup('Error', f'Save LLM failed: {e}')
    def save_raw_yaml(self):
        try:
            cfg = self.raw_panel.read_yaml()
            self._mgr().backup()
            self._write_cfg(cfg)
            self.llm_panel.load_from_config(cfg)
            self.other_panel.load_from_config(cfg)
            self._update_ollama_from_cfg(cfg)
            self.status.text = 'Raw YAML saved'
            Clock.schedule_once(lambda dt: self.console_panel.refresh_models(), 0.2)
        except Exception as e:
            info_popup('Error', f'Save RAW failed: {e}')
    def save_other(self):
        try:
            cfg = self._read_cfg()
            cfg = self.other_panel.apply_to_config(cfg)
            self._mgr().backup()
            self._write_cfg(cfg)
            self.llm_panel.load_from_config(cfg)
            self.raw_panel.load_from_config(cfg)
            self.other_panel.load_from_config(cfg)
            self._update_ollama_from_cfg(cfg)
            self.status.text = 'Other settings saved'
        except Exception as e:
            info_popup('Error', f'Save Other failed: {e}')
    def _add_tab(self, tabs: TabbedPanel, name: str, widget):
        ti = TabbedPanelItem(text=name)
        ti.add_widget(widget)
        tabs.add_widget(ti)
    def _default_config_path(self) -> str:
        return str(resolve_config_path())
    def _mgr(self) -> ConfigManager: return ConfigManager(self.cfg_path.text.strip())
    def _snapshot_dir(self) -> str: return os.path.dirname(self.cfg_path.text.strip()) or '.'
    def _read_cfg(self) -> Dict[str, Any]: return self._mgr().load()
    def _write_cfg(self, cfg: Dict[str, Any]): self._mgr().save(cfg)
    def _update_ollama_from_cfg(self, cfg: Dict[str, Any]):
        llm = cfg.get('llm', {}) if isinstance(cfg.get('llm'), dict) else {}
        url = (llm.get('url') or 'http://localhost').rstrip('/')
        port = int(llm.get('port') or 11434)
        raw_url, raw_port = llm.get('url'), llm.get('port')
        installation_dialog.retire_setup(self)
        self.ollama = OllamaClient(
            url, port, llm.get('timeout'), llm.get('model_timeouts'),
            runtime_endpoint=("http://localhost" if raw_url is None else raw_url,
                              11434 if raw_port is None else raw_port))
        for name in ("local_panel", "console_panel"):
            panel = getattr(self, name, None)
            if panel is not None and getattr(panel, "_inventory_endpoint", None) is not None:
                panel._inventory_generation = getattr(panel, "_inventory_generation", 0) + 1
                panel._invalidate_inventory()
    def request_install_ollama(self):
        client = self.ollama
        installation_dialog.request_setup(
            self, get_endpoint=client.readiness_target, set_status=self._set_status,
            context_current=lambda: self.ollama is client)

    def test_connection(self):
        self._inspection_generation = getattr(self, "_inspection_generation", 0) + 1
        try:
            if ollama_service.readiness_backend() == "modelito":
                self._test_runtime_connection()
                return
        except Exception as exc:
            self._set_status('Ollama unavailable')
            info_popup('Ollama', f'Unavailable: {exc}')
            return
        def work():
            try:
                self.ollama.list_local_models()
                Clock.schedule_once(lambda *_: self._set_status('Ollama OK'))
            except Exception as e:
                msg = str(e)
                Clock.schedule_once(lambda *_: (self._set_status('Ollama unavailable'),
                                                info_popup('Ollama', f'Unavailable: {msg}')))
        threading.Thread(target=work, daemon=True).start()

    def _test_runtime_connection(self):
        self._inspection_generation = getattr(self, "_inspection_generation", 0) + 1
        generation = self._inspection_generation
        client = self.ollama
        endpoint = client.readiness_target()

        def update(inspection=None, error=None):
            if (generation != self._inspection_generation
                    or not _readiness_target_current(self, client, endpoint)):
                return
            if inspection is not None and inspection.failure is None and inspection.verified_runtime is True:
                self._set_status(f'Ollama protocol verified at {endpoint}; model readiness not tested')
                return
            self._set_status('Ollama unavailable')
            if inspection is not None and inspection.failure is not None:
                error = f'{inspection.failure.message} {inspection.failure.action}'
            info_popup('Ollama', f'Unavailable: {error or "Protocol not verified"}')

        def work():
            try:
                inspection = ollama_service.inspect_runtime(endpoint=endpoint, backend="modelito")
            except Exception as exc:
                Clock.schedule_once(lambda *_, message=str(exc): update(error=message))
                return
            Clock.schedule_once(lambda *_: update(inspection=inspection))

        threading.Thread(target=work, daemon=True).start()

    def _prepare_inventory(self):
        if ollama_service.readiness_backend() == "legacy":
            return None
        client = self.ollama
        endpoint = client.readiness_target()
        return PreparedInventory(
            endpoint, partial(client.list_local_models, backend="modelito", endpoint=endpoint),
            lambda: _readiness_target_current(self, client, endpoint),
        )
    def _set_status(self, msg: str): self.status.text = msg
    def _snap_list(self) -> List[str]: return self._mgr().list_snapshots(self._snapshot_dir())
    def _snap_activate(self, path: str):
        self._mgr().activate_snapshot(path)
        self.load_config()
    def _snap_save(self, name: str) -> str:
        return self._mgr().save_snapshot_html(name, self._read_cfg(), self._snapshot_dir())
    def _snap_undo(self):
        try:
            self._mgr().undo()
            self.load_config()
            self.status.text = 'Undo restored'
        except Exception as e:
            info_popup('Error', f'Undo failed: {e}')
    def _local_models(self) -> List[Dict[str, Any]]:
        return self.ollama.list_local_models()
    def _run_model(self, name: str) -> str:
        try:
            return self.ollama.run_once(model=name, prompt='ping', num_predict=8)
        except Exception as e:
            return f'Error: {e}'
    def _stop_models(self, name: Optional[str] = None) -> Dict[str, Any]:
        try:
            return self.ollama.stop(model=name)
        except Exception as e:
            return {'error': str(e)}
    def _delete_model(self, name: str) -> Dict[str, Any]:
        try:
            return self.ollama.delete_model(name)
        except Exception as e:
            return {'error': str(e)}
    def _set_llm_model(self, name: str):
        cfg = self._read_cfg()
        llm = cfg.get('llm', {}) or {}
        llm['model'] = name
        cfg['llm'] = llm
        self._mgr().backup()
        self._write_cfg(cfg)
        self.llm_panel.load_from_config(cfg)
        self.raw_panel.load_from_config(cfg)
        self.other_panel.load_from_config(cfg)
    def _set_llm_model_and_snapshot(self, name: str) -> str:
        self._set_llm_model(name)
        snap = name
        self._mgr().save_snapshot_html(snap, self._read_cfg(), self._snapshot_dir())
        self.snap_panel.refresh()
        return snap
    def _remote_models(self):
        return OllamaClient.list_remote_models(
            url=self.ollama.base_url, port=self.ollama.port)
    def _pull_model(self, name: str, stream_callback=None, **kwargs) -> Dict[str, Any]:
        return self.ollama.pull_model(name, stream_callback=stream_callback, **kwargs)
    def _prepare_download(self):
        return self.ollama.prepare_download()

if __name__ == '__main__':
    BatLLMConfigApp().run()
