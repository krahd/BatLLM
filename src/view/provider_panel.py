"""Desktop provider preferences and explicit credential actions."""
import sys
from threading import Thread

from kivy.clock import Clock
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout

from configs.app_config import config
from llm import desktop_provider, mac_keychain


class ProviderPanel(BoxLayout):
    """Edit provider preferences without binding credentials to configuration."""

    # Kivy populates ids from settings_screen.kv.
    # pylint: disable=no-member
    has_keychain = BooleanProperty(sys.platform == "darwin")
    busy = BooleanProperty(False)
    status = StringProperty("")
    _revision = 0

    def refresh(self):
        """Restore applied settings when the screen opens."""
        provider = config.get("llm", "provider")
        self.ids.provider.text = {"openai": "OpenAI", "ollama": "Ollama"}.get(provider, "Select provider")
        self.ids.model.text = str(config.get("llm", "openai_model") or "")
        self.ids.key.text = desktop_provider.credentials.api_key
        self.invalidate()

    def invalidate(self):
        """Discard status belonging to an earlier key, model or screen visit."""
        self._revision += 1
        self.status = ""
        self.busy = False

    def clear_draft(self):
        """Release the masked field and its undo history on leaving Settings."""
        self.ids.key.text = ""
        self.ids.key.reset_undo()
        self.invalidate()

    def apply(self, set_value):
        """Apply the preferences using the caller’s temporary or persistent setter."""
        selected = self.ids.provider.text
        if selected == "OpenAI":
            model, key = self.ids.model.text.strip(), self.ids.key.text
            try:
                desktop_provider.validate_fields(model, key)
            except ValueError as exc:
                self.status = str(exc)
                return False
            set_value("llm", "openai_model", model)
            desktop_provider.credentials.api_key = key
        elif selected == "Ollama":
            desktop_provider.credentials.api_key = ""
        else:
            self.status = "Choose a gameplay provider."
            return False
        set_value("llm", "provider", selected.lower())
        return True

    def test_connection(self):
        """Look up model access off the UI thread using the displayed credentials."""
        model, key = self.ids.model.text.strip(), self.ids.key.text
        try:
            desktop_provider.validate_fields(model, key)
        except ValueError as exc:
            self.status = str(exc)
            return
        self.busy = True
        self.status = "Checking model access…"
        revision = self._revision

        def work():
            message = desktop_provider.check_model_access(model, key)

            def finish(_dt):
                if self._revision == revision:
                    self.busy = False
                    self.status = message

            Clock.schedule_once(finish)

        Thread(target=work, daemon=True).start()

    def keychain(self, *, save):
        """Read or replace the named Keychain item after a player action."""
        try:
            if save:
                mac_keychain.save_key(self.ids.key.text)
                self.status = "Key saved in your Mac’s Keychain."
            else:
                self.ids.key.text = mac_keychain.load_key()
                self.status = "Key loaded from your Mac’s Keychain."
        except (ValueError, OSError):
            self.status = "Keychain could not save this key." if save else "No key could be loaded from Keychain."
