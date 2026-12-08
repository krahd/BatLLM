from view.settings_screen import SettingsScreen
from view.ollama_config_screen import OllamaConfigScreen
from view.home_screen import HomeScreen
from view.history_screen import HistoryScreen
from view.analyzer_review_screen import AnalyzerReviewScreen
from view.analyzer_load_screen import AnalyzerLoadScreen
from util.version import current_app_version
from util.utils import show_confirmation_dialog, show_fading_alert, switch_screen
from llm import installation
from view import installation_dialog
from util.paths import asset_path, register_kivy_resource_paths, repo_path, theme_colors_path, view_path
from configs.app_config import config
import os
import sys
import threading
import logging
from urllib.parse import urlsplit

from kivy.config import Config
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.properties import DictProperty, StringProperty
from kivy.uix.screenmanager import ScreenManager, SlideTransition
from kivy.utils import get_color_from_hex
from kivymd.app import MDApp

from llm import service as ollama_service

os.environ["KIVY_NO_CONSOLELOG"] = "1"



register_kivy_resource_paths()

Builder.load_file(str(view_path("settings_screen.kv")))
Builder.load_file(str(view_path("home_screen.kv")))
Builder.load_file(str(view_path("history_screen.kv")))
Builder.load_file(str(view_path("ollama_config_screen.kv")))
Builder.load_file(str(view_path("analyzer_load_screen.kv")))
Builder.load_file(str(view_path("analyzer_review_screen.kv")))


class BatLLM(MDApp):
    """This is the main application class for BattLLM.
    Using Kivy, it initialises the screen manager and sets up the application's windows

    Args:
        App (_type_): Kivy's base application class.

    Attributes:
        theme_colors (DictProperty): A dictionary to hold theme colours loaded from a properties file.
    """

    theme_colors = DictProperty({})  # Expose to KV
    app_version = StringProperty(current_app_version())

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._startup_ollama_flow_completed = False
        self._lifecycle_generation = 0
        self._lifecycle_cancellation = None
        self._lifecycle_closing = False
        self._lifecycle_workers = []

    def build(self):
        sm = ScreenManager(transition=SlideTransition(direction="left"))

        home = HomeScreen(name="home")

        sm.add_widget(home)
        sm.add_widget(SettingsScreen(name="settings"))
        sm.add_widget(HistoryScreen(name="history"))
        sm.add_widget(OllamaConfigScreen(name="ollama_config"))
        sm.add_widget(AnalyzerLoadScreen(name="analyzer_load"))
        sm.add_widget(AnalyzerReviewScreen(name="analyzer_review"))

        icon_candidates = (
            asset_path("images", "logo_small.png"),
            repo_path("docs", "images", "logo-small.png"),
        )
        for icon_path in icon_candidates:
            if icon_path.exists():
                self.icon = str(icon_path)
                break
        self.title = config.get("ui", "title")

        Window.bind(on_request_close=home.on_request_close)

        return sm

    def _refresh_ollama_screen(self) -> None:
        root = getattr(self, "root", None)
        if root is None:
            return

        try:
            screen = root.get_screen("ollama_config")
        except Exception:
            return

        if hasattr(screen, "refresh_ollama_status"):
            screen.refresh_ollama_status()
        if hasattr(screen, "refresh_local_models"):
            screen.refresh_local_models()

    def _run_in_thread(self, fn):
        worker = threading.Thread(target=fn, daemon=True)
        worker.start()
        return worker

    def _queue_candidate_lifecycle(self, fn):
        self._lifecycle_workers = [worker for worker in self._lifecycle_workers if worker.is_alive()]
        worker = self._run_in_thread(fn)
        if hasattr(worker, "join") and hasattr(worker, "is_alive"):
            self._lifecycle_workers.append(worker)

    def _cancel_candidate_lifecycle(self):
        self._lifecycle_generation += 1
        if self._lifecycle_cancellation is not None:
            self._lifecycle_cancellation.cancel()
        self._lifecycle_cancellation = None

    def _begin_candidate_lifecycle(self):
        self._cancel_candidate_lifecycle()
        token = ollama_service.new_lifecycle_cancellation("modelito")
        self._lifecycle_cancellation = token
        return self._lifecycle_generation, token

    def _candidate_start_request(self):
        return ollama_service.lifecycle_start_request(
            config._path, llm=config.as_dict().get("llm", {}), backend="modelito")

    def _candidate_lifecycle_current(self, request, generation, token):
        return (not self._lifecycle_closing and generation == self._lifecycle_generation
                and not token.cancelled and ollama_service.lifecycle_request_current(
                    request, llm=config.as_dict().get("llm", {}), config_path=config._path))

    @staticmethod
    def _lifecycle_alert(message, title="Ollama lifecycle"):
        show_fading_alert(title, message, duration=3.0, fade_duration=1.0)

    def _start_candidate_ollama_in_background(self, request=None):
        try:
            generation, token = self._begin_candidate_lifecycle()
            request = request or self._candidate_start_request()
        except Exception as exc:
            self._lifecycle_alert(str(exc), "Start Ollama")
            return

        def work():
            try:
                outcome = ollama_service.start_candidate_service(request, cancellation=token)
                logging.getLogger(__name__).log(
                    logging.WARNING if outcome.runtime.cleanup == "unknown" else logging.INFO,
                    "Lifecycle start at %s: %s", request.target.endpoint, outcome.message)
                error = None
            except Exception as exc:
                outcome, error = None, str(exc)

            def finish(*_args):
                if not self._candidate_lifecycle_current(request, generation, token):
                    return
                if outcome is not None and outcome.ok and ollama_service.persist_lifecycle_start(
                        request, outcome, preferences=config, cancellation=token):
                    self._refresh_ollama_screen()
                    return
                message = outcome.message if outcome is not None else error or "Ollama startup failed."
                self._lifecycle_alert(message, "Start Ollama")

            Clock.schedule_once(finish, 0)

        self._queue_candidate_lifecycle(work)

    def _install_candidate_ollama_in_background(self, request):
        """Keep installer consent separate from the selected lifecycle operation."""
        try:
            generation, token = self._begin_candidate_lifecycle()
        except Exception as exc:
            self._lifecycle_alert(str(exc), "Install Ollama")
            return

        def work():
            if not self._candidate_lifecycle_current(request, generation, token):
                return
            try:
                code, message = ollama_service.install_service()
                state = ollama_service.inspect_lifecycle(request.target, cancellation=token) if code == 0 else None
            except Exception as exc:
                code, message, state = 1, str(exc), None

            def finish(*_args):
                if not self._candidate_lifecycle_current(request, generation, token):
                    return
                available = state is not None and state.inspection.verified_runtime is True
                if code == 0 and state is not None and (state.installed is True or available):
                    self._refresh_ollama_screen()
                    self._handle_candidate_startup_state(request, state, generation, token)
                    return
                self._lifecycle_alert(message or "Complete the Ollama installer, then refresh BatLLM.",
                                      "Install Ollama")

            Clock.schedule_once(finish, 0)

        self._queue_candidate_lifecycle(work)

    def _handle_candidate_startup_state(self, request, state, generation, token):
        if not self._candidate_lifecycle_current(request, generation, token):
            return
        if state.inspection.verified_runtime is True and state.inspection.failure is None:
            return  # Existing startup policy: an already-running service is not warmed.
        if state.ownership.failure is not None:
            self._lifecycle_alert(ollama_service.lifecycle_failure_message(state.ownership.failure))
            return
        if state.inspection.reachable is not False or state.installed is None:
            self._lifecycle_alert(ollama_service.lifecycle_failure_message(state.inspection.failure))
            return

        def current():
            return self._candidate_lifecycle_current(request, generation, token)

        if not self._local_startup_endpoint(request.target.endpoint):
            self._lifecycle_alert("The selected endpoint is not a local HTTP Ollama endpoint.")
            return
        if state.installed is False:
            self._offer_startup_installation(
                lambda: self._install_candidate_ollama_in_background(request), current=current,
                expected_endpoint=request.target.endpoint,
            )
            return
        if config.get("ui", "auto_start_ollama"):
            self._start_candidate_ollama_in_background(request)
            return
        suffix = f"\n\nBatLLM will warm: {request.model}" if request.model else ""
        show_confirmation_dialog(
            "Start Ollama", f"Ollama is unavailable at {request.target.endpoint}. Start it now?" + suffix,
            lambda: self._start_candidate_ollama_in_background(request) if current() else None,
        )

    def _run_candidate_startup_flow(self):
        try:
            generation, token = self._begin_candidate_lifecycle()
            request = self._candidate_start_request()
        except Exception as exc:
            self._lifecycle_alert(str(exc))
            return

        def work():
            try:
                state = ollama_service.inspect_lifecycle(request.target, cancellation=token)
                error = None
            except Exception as exc:
                state, error = None, str(exc)

            def finish(*_args):
                if not self._candidate_lifecycle_current(request, generation, token):
                    return
                if error is not None:
                    self._lifecycle_alert(error)
                    return
                self._handle_candidate_startup_state(request, state, generation, token)

            Clock.schedule_once(finish, 0)

        self._queue_candidate_lifecycle(work)

    def _start_ollama_in_background(self) -> None:
        try:
            if ollama_service.lifecycle_backend() == "modelito":
                self._start_candidate_ollama_in_background()
                return
        except Exception as exc:
            self._lifecycle_alert(str(exc), "Start Ollama")
            return
        try:
            context = self._startup_context()
            if not self._local_startup_endpoint(context[0]):
                raise ValueError("Local Ollama start requires a local HTTP endpoint.")
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc), "Start Ollama")
            return

        def work():
            if not self._startup_context_current(context):
                return
            try:
                rc = ollama_service.start_service()
            except Exception:
                rc = 1

            def finish(*_args):
                if not self._startup_context_current(context):
                    return
                if rc == 0:
                    self._refresh_ollama_screen()
                    return

                show_fading_alert(
                    "Start Ollama",
                    "BatLLM could not start Ollama. Open the Ollama screen for details.",
                    duration=2.5,
                    fade_duration=1.0,
                )

            Clock.schedule_once(finish, 0)

        self._run_in_thread(work)

    def _install_ollama_in_background(self) -> None:
        try:
            context = self._startup_context()
            if not self._local_startup_endpoint(context[0]):
                raise ValueError("Local Ollama setup requires a local HTTP endpoint.")
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc), "Install Ollama")
            return

        def work():
            if not self._startup_context_current(context):
                return
            rc, message = ollama_service.install_service()
            state = ollama_service.inspect_service_state()

            def finish(*_args):
                if not self._startup_context_current(context):
                    return
                if rc == 0 and state.get("installed"):
                    if message:
                        show_fading_alert(
                            "Install Ollama",
                            message,
                            duration=2.5,
                            fade_duration=1.0,
                        )
                    self._refresh_ollama_screen()
                    self._handle_startup_ollama_state(state)
                    return

                show_fading_alert(
                    "Install Ollama",
                    message
                    or (
                        "Complete the Ollama installer, then return to BatLLM "
                        "and refresh the Ollama screen or restart the app."
                        if rc == 0
                        else "BatLLM could not launch the Ollama installer."
                    ),
                    duration=3.0,
                    fade_duration=1.0,
                )
                if rc == 0:
                    self._refresh_ollama_screen()

            Clock.schedule_once(finish, 0)

        self._run_in_thread(work)

    @staticmethod
    def _startup_context():
        """Capture validated endpoint, configuration destination and selections."""
        return (installation.installation_target(config.as_dict().get("llm", {})),
                config._path, ollama_service.lifecycle_backend(),
                installation.installation_backend())

    def _startup_context_current(self, context):
        try:
            return not self._lifecycle_closing and self._startup_context() == context
        except (TypeError, ValueError, RuntimeError):
            return False

    @staticmethod
    def _local_startup_endpoint(endpoint):
        parsed = urlsplit(endpoint)
        return (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment)

    def _offer_startup_installation(self, legacy_action, *, current=lambda: True,
                                    expected_endpoint=None):
        """Compose the independent lifecycle and installation selections at consent."""
        def endpoint_now():
            return installation.installation_target(config.as_dict().get("llm", {}))

        try:
            context = self._startup_context()
            endpoint, _, _, selected = context
            if expected_endpoint is not None and endpoint != expected_endpoint:
                raise ValueError("The configured installation endpoint changed.")
            if not self._local_startup_endpoint(endpoint):
                raise ValueError("Local Ollama setup requires a local HTTP endpoint.")
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc), "Install Ollama")
            return

        consumed = False

        def still_current():
            return self._startup_context_current(context) and current()

        def confirmed():
            nonlocal consumed
            if consumed or not still_current():
                return
            consumed = True
            if selected == "legacy":
                legacy_action()
                return
            root = self.root
            try:
                screen = root.get_screen("ollama_config")
            except (AttributeError, KeyError):
                self._lifecycle_alert("Open Ollama Config to continue setup.", "Install Ollama")
                return
            switch_screen(root, "ollama_config", direction="left")
            # Use the existing screen owner so leaving the screen retires its plan.
            # This opens only the read-only setup; download and handoff retain
            # their separate exact-release consent in the shared dialog.
            installation_dialog.request_setup(
                screen, get_endpoint=endpoint_now,
                set_status=lambda message: setattr(screen, "status_text", message),
                context_current=lambda: still_current() and root.current == "ollama_config",
                run_worker=screen._run_in_thread,
            )

        # The existing confirmation helper sizes to the longest line.
        # Keep the new prompt within the 800x600 gameplay layout.
        message = ("Ollama is missing.\nOpen guided setup?\nNo install yet."
                   if selected == "modelito" else
                   "Ollama is missing.\nOpen official download page?")
        show_confirmation_dialog("Install Ollama", message, confirmed)

    def _prompt_to_install_ollama(self) -> None:
        self._offer_startup_installation(self._install_ollama_in_background)

    def _prompt_to_start_ollama(self, startup_model: str | None = None) -> None:
        startup_model = (startup_model or "").strip()
        model_suffix = f"\n\nBatLLM will warm: {startup_model}" if startup_model else ""
        try:
            context = self._startup_context()
            if not self._local_startup_endpoint(context[0]):
                raise ValueError("Local Ollama start requires a local HTTP endpoint.")
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc), "Start Ollama")
            return
        consumed = False

        def confirmed():
            nonlocal consumed
            if consumed or not self._startup_context_current(context):
                return
            consumed = True
            self._start_ollama_in_background()

        show_confirmation_dialog(
            "Start Ollama",
            "Ollama is installed but not running. Start it now?" + model_suffix,
            confirmed,
        )

    def _handle_startup_ollama_state(self, state: dict[str, object]) -> None:
        if self._lifecycle_closing or state.get("running"):
            return
        try:
            context = self._startup_context()
            if not self._local_startup_endpoint(context[0]):
                self._lifecycle_alert("The selected endpoint is unavailable; local setup cannot repair it.")
                return
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc))
            return

        if not state.get("installed"):
            self._prompt_to_install_ollama()
            return

        if config.get("ui", "auto_start_ollama"):
            self._start_ollama_in_background()
            return

        self._prompt_to_start_ollama(str(state.get("startup_model") or ""))

    def _run_startup_ollama_flow(self, *_args) -> None:
        if self._startup_ollama_flow_completed:
            return
        self._startup_ollama_flow_completed = True
        try:
            if ollama_service.lifecycle_backend() == "modelito":
                self._run_candidate_startup_flow()
                return
        except Exception as exc:
            self._lifecycle_alert(str(exc))
            return
        try:
            context = self._startup_context()
        except (TypeError, ValueError, RuntimeError) as exc:
            self._lifecycle_alert(str(exc))
            return

        def inspect():
            if not self._startup_context_current(context):
                return
            try:
                state = ollama_service.inspect_service_state()
            except Exception as exc:
                Clock.schedule_once(lambda _dt, message=str(exc): self._lifecycle_alert(
                    message, "Ollama status") if self._startup_context_current(context) else None, 0)
                return
            Clock.schedule_once(lambda _dt: self._handle_startup_ollama_state(state)
                                if self._startup_context_current(context) else None, 0)
        self._run_in_thread(inspect)

    def on_start(self):
        Clock.schedule_once(self._run_startup_ollama_flow, 0)

    def on_stop(self):
        self._lifecycle_closing = True
        self._cancel_candidate_lifecycle()
        pending = list(self._lifecycle_workers)
        root = getattr(self, "root", None)
        if root is not None:
            try:
                screen = root.get_screen("ollama_config")
                installation_dialog.retire_setup(screen)
                screen.cancel_lifecycle_operation()
                pending.extend(screen.pending_lifecycle_workers())
            except (AttributeError, KeyError):
                pass
        if not ollama_service.wait_for_lifecycle_workers(pending):
            logging.getLogger(__name__).warning(
                "Lifecycle cleanup did not finish within the exit budget. Child and server state remain unverified.")
        should_stop = bool(
            config.get("ui", "stop_ollama_on_exit")
            or config.get("ui", "auto_stop_ollama")
        )
        if not should_stop:
            return
        try:
            if ollama_service.lifecycle_backend() == "modelito":
                target = ollama_service.lifecycle_target(
                    config._path, llm=config.as_dict().get("llm", {}), backend="modelito")
                result = ollama_service.stop_candidate_service(target)
                logging.getLogger(__name__).info(ollama_service.lifecycle_stop_message(result))
                return
            ollama_service.stop_service(verbose=False)
        except Exception as exc:
            logging.getLogger(__name__).warning("Ollama shutdown was not completed: %s", exc)
            return

    def load_theme_colors(self):
        """
        Loads theme colour definitions from a properties file and stores them in the `theme_colors` attribute.

        Reads the "theme_colors.properties" file line by line, ignoring empty lines and comments.
        For each valid line containing a key-value pair separated by '=', it parses the key and value,
        converts the value from a hex colour string to a colour object using `get_color_from_hex`, and
        stores the result in the `theme_colors` dictionary.

        Raises:
            FileNotFoundError: If the "theme_colors.properties" file does not exist.
            ValueError: If a line contains an invalid hex colour value.
        """
        self.theme_colors = {}
        with theme_colors_path().open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, value = line.split("=", 1)
                    self.theme_colors[key.strip()] = get_color_from_hex(value.strip())

    def on_request_close(self, *args, **kwargs):
        """Handles the request to close the application.
        Prompts the user to confirm if they want to exit.
        """

        def on_confirm():
            self.stop()
            sys.exit()

        def on_cancel():
            pass

        show_confirmation_dialog(
            "Exit Application", "Are you sure you want to exit?", on_confirm, on_cancel
        )
        return True


def main() -> int:
    Config.set("graphics", "window_state", "maximized")
    Config.set("kivy", "log_level", "error")
    Config.write()
    if hasattr(Window, "maximize"):
        Window.maximize()
    BatLLM().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
