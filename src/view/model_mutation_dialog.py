"""Shared confirmation flow for explicit installed-model mutations."""
from __future__ import annotations

import threading
import textwrap

from kivy.clock import Clock

from llm import model_operations
from util.utils import show_confirmation_dialog


def request_mutation(owner, *, operation, model, get_endpoint, set_status,
                     on_verified, context_current=lambda: True, run_worker=None):
    """Freeze a target before consent; retire stale dialogs and UI callbacks."""
    if getattr(owner, "_model_mutation_inflight", False):
        set_status("A model mutation is already awaiting verification.")
        return
    generation = getattr(owner, "_model_mutation_generation", 0) + 1
    owner._model_mutation_generation = generation
    try:
        if model_operations.model_operations_backend() != "modelito":
            raise ValueError("Modelito model operations were not explicitly selected.")
        endpoint = get_endpoint()
    except (ValueError, TypeError, RuntimeError) as exc:
        set_status(f"Unable to inspect model: {exc}")
        return

    def current():
        try:
            return (owner._model_mutation_generation == generation and context_current()
                    and model_operations.model_operations_backend() == "modelito"
                    and get_endpoint() == endpoint)
        except (ValueError, TypeError, RuntimeError, AttributeError):
            return False

    def worker(fn):
        if run_worker is not None:
            run_worker(fn)
        else:
            threading.Thread(target=fn, daemon=True).start()

    def publish(message):
        Clock.schedule_once(lambda *_: set_status(message) if current() else None, 0)

    def present(target):
        if not current():
            return
        if target.endpoint != endpoint:
            set_status("Confirmed endpoint differs from the selected endpoint.")
            return
        consumed = False

        def confirm():
            nonlocal consumed
            if consumed or not current():
                return
            consumed = True
            owner._model_mutation_inflight = True
            set_status(f"{operation.capitalize()} requested for {target.model} at {target.endpoint}.")

            def finish(result=None, error=None):
                owner._model_mutation_inflight = False
                if current():
                    if error is not None:
                        set_status(f"{operation.capitalize()} failed: {error}")
                    elif result is not None:
                        on_verified(result)

            def work():
                # A queued request superseded before delivery must not mutate.
                if not current():
                    Clock.schedule_once(lambda *_: finish(), 0)
                    return
                try:
                    result = model_operations.execute_mutation(
                        target, confirm_shared=True, backend="modelito")
                except Exception as exc:
                    Clock.schedule_once(lambda *_, message=str(exc): finish(error=message), 0)
                    return
                Clock.schedule_once(lambda *_: finish(result=result), 0)

            try:
                worker(work)
            except Exception as exc:
                finish(error=str(exc))

        def cancel():
            nonlocal consumed
            if not consumed:
                consumed = True
                if current():
                    set_status(f"{operation.capitalize()} cancelled.")

        warning = (
            "Permanently remove this installed tag from shared storage?\n"
            "Running models must be unloaded explicitly first."
            if operation == "delete" else
            "Unload this model from the shared Ollama runtime?\n"
            "Other clients may be affected; model files are retained."
        )
        details = f"{warning}\nModel: {target.model}\nEndpoint: {target.endpoint}\nDigest: {target.digest}"
        # The existing dialog sizes itself from the longest line. Wrap long
        # names/digests rather than creating an off-screen confirmation.
        message = "\n".join(textwrap.fill(line, width=32) for line in details.splitlines())
        show_confirmation_dialog(
            f"{operation.capitalize()} Model", message, confirm, cancel,
        )

    def inspect():
        if not current():
            return
        try:
            target = model_operations.prepare_mutation(
                model, operation=operation, endpoint=endpoint, backend="modelito")
        except Exception as exc:
            publish(f"Unable to inspect model: {exc}")
            return
        Clock.schedule_once(lambda *_: present(target), 0)

    set_status(f"Inspecting {model} at {endpoint}...")
    worker(inspect)
