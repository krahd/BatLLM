import os
import tempfile
import sys
from pathlib import Path
from kivy.lang import Builder
from kivy.uix.popup import Popup
from kivy.uix.label import Label
from kivy.properties import StringProperty
from util.paths import prompt_save_dir, view_path

# Load the KV file in the same folder
Builder.load_file(str(view_path("save_dialog.kv")))

class SaveDialog(Popup):
    """
    A Popup to choose a folder, enter a filename, and save `content_to_save` as a .txt file.
    
    You can control the initial folder via `start_folder`.
    """
    content_to_save = StringProperty('')
    start_folder    = StringProperty(str(prompt_save_dir()))

    def __init__(self, *, content_to_save: str, start_folder: str = None, **kwargs):
        super().__init__(**kwargs)
        self.content_to_save = content_to_save
        fallback = prompt_save_dir()
        if not fallback.is_dir() and getattr(sys, "frozen", False):
            try:
                fallback.mkdir(parents=True, exist_ok=True)
            except OSError:
                # The normal save error dialog remains available, and opening
                # the chooser should not crash on an inaccessible state root.
                pass
        fallback_path = str(fallback if fallback.is_dir() else Path.home())
        self.start_folder = (
            start_folder if start_folder and os.path.isdir(start_folder)
            else fallback_path
        )

    def _save(self):
        folder = self.ids.filechooser.path
        fn     = self.ids.filename.text.strip()
        if not fn:
            return  # optionally pop a warning

        if not fn.lower().endswith('.txt'):
            fn += '.txt'
        full_path = os.path.join(folder, fn)

        temporary = None
        try:
            fd, temporary = tempfile.mkstemp(prefix=".batllm-prompt-", suffix=".tmp", dir=folder)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(self.content_to_save)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, full_path)
        except Exception as e:
            if temporary:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
            Popup(
                title="Prompt save failed",
                content=Label(text=str(e)),
                size_hint=(None, None),
                size=(520, 240),
            ).open()
        else:
            self.dismiss()
