"""Shared application setup controls, not an installer."""
from __future__ import annotations

import threading
import webbrowser

from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView

from llm import installation


def _show_setup(evidence, plan, on_open, on_verify):
    layout = BoxLayout(orientation="vertical", padding=12, spacing=12)
    scroll = ScrollView()
    detail = Label(
        text="\n\n".join((
            installation.installation_message(evidence), plan.instructions,
            plan.instructions_url or "",
            "Verify CLI runs the displayed executable's version command once. "
            "It does not establish server readiness or binary authenticity.",
        )), size_hint_y=None, halign="left", valign="top",
    )
    detail.bind(width=lambda obj, width: setattr(obj, "text_size", (width, None)))
    detail.bind(texture_size=lambda obj, size: setattr(obj, "height", size[1]))
    scroll.add_widget(detail)
    layout.add_widget(scroll)
    buttons = BoxLayout(size_hint_y=None, height=48, spacing=8)
    popup = Popup(title="Ollama setup", content=layout, size_hint=(0.82, 0.65))
    open_button = Button(text="Official instructions", disabled=plan.status != "awaiting_user")
    verify_button = Button(text="Verify CLI", disabled=evidence.status != "candidate_found")
    close = Button(text="Cancel")

    def choose(callback):
        popup.dismiss()
        callback()

    open_button.bind(on_release=lambda *_: choose(on_open))
    verify_button.bind(on_release=lambda *_: choose(on_verify))
    close.bind(on_release=lambda *_: popup.dismiss())
    for button in (open_button, verify_button, close):
        buttons.add_widget(button)
    layout.add_widget(buttons)
    popup.open()


def request_setup(owner, *, get_endpoint, set_status, context_current=lambda: True,
                  run_worker=None):
    """Freeze target and retire stale actions and results."""
    generation = getattr(owner, "_installation_generation", 0) + 1
    owner._installation_generation = generation
    try:
        if installation.installation_backend() != "modelito":
            raise ValueError("Modelito installation was not explicitly selected.")
        endpoint = get_endpoint()
    except (ValueError, TypeError, RuntimeError) as exc:
        set_status(f"Unable to inspect installation: {exc}")
        return

    def current():
        try:
            return (generation == owner._installation_generation and context_current()
                    and installation.installation_backend() == "modelito"
                    and get_endpoint() == endpoint)
        except (ValueError, TypeError, RuntimeError):
            return False

    def worker(fn):
        if run_worker is not None:
            run_worker(fn)
        else:
            threading.Thread(target=fn, daemon=True).start()

    def publish(message):
        Clock.schedule_once(lambda *_: set_status(message) if current() else None, 0)

    def present(evidence, plan):
        if not current():
            return
        set_status(installation.installation_message(evidence))
        consumed = False

        def take():
            nonlocal consumed
            if consumed or not current():
                return False
            consumed = True
            return True

        def open_guide():
            if plan.status != "awaiting_user" or not plan.instructions_url or not take():
                return

            def work():
                if not current():
                    return
                try:
                    opened = webbrowser.open(plan.instructions_url)
                except Exception:
                    opened = False
                publish(
                    "Official instructions opened. Complete installation, then use Setup to verify the CLI."
                    if opened else f"Open {plan.instructions_url} manually. Installation is not verified."
                )
            worker(work)

        def verify():
            if evidence.status != "candidate_found" or not evidence.executable or not take():
                return
            executable = evidence.executable

            def work():
                if not current():
                    return
                try:
                    result = installation.verify_installation(
                        endpoint=endpoint, executable=executable, backend="modelito")
                    message = installation.installation_message(result)
                except (ValueError, TypeError, RuntimeError, OSError) as exc:
                    message = f"Unable to verify CLI: {exc}"
                publish(message)
            set_status("Verifying the selected CLI version...")
            worker(work)

        _show_setup(evidence, plan, open_guide, verify)

    def discover():
        if not current():
            return
        try:
            evidence = installation.inspect_installation(endpoint=endpoint, backend="modelito")
            action = "update" if evidence.status == "candidate_found" else "install"
            plan = installation.plan_installation(endpoint=endpoint, action=action, backend="modelito")
        except (ValueError, TypeError, RuntimeError, OSError) as exc:
            publish(f"Unable to inspect installation: {exc}")
            return
        Clock.schedule_once(lambda *_: present(evidence, plan), 0)

    set_status("Inspecting local CLI locations...")
    worker(discover)
