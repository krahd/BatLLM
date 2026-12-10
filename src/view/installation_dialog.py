"""Shared application setup controls, not an installer."""
from __future__ import annotations

import re
import threading
import webbrowser

from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from llm import installation


def _exact_release(value):
    """UI preflight matching Modelito's exact stable release syntax; never coerce."""
    return isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) is not None


def _matches_discovered_cli(evidence, executable):
    """Only a displayed discovery candidate can authorise a version probe."""
    return (evidence is not None and evidence.status == "candidate_found"
            and bool(evidence.executable) and executable == evidence.executable)


def _show_setup(evidence, plan, on_open, on_verify, on_resume=None, on_cancel=None,
                on_distribution=None, on_reinspect=None):
    layout = BoxLayout(orientation="vertical", padding=12, spacing=12)
    scroll = ScrollView()
    body = BoxLayout(orientation="vertical", size_hint_y=None, spacing=8)
    body.bind(minimum_height=body.setter("height"))
    can_download = on_distribution is not None
    can_handoff = can_download and plan.platform.startswith("win")
    def detail_text(observed):
        return "\n\n".join((
            (installation.installation_message(observed) if observed is not None
             else "Local CLI inspection did not complete."), plan.instructions,
            plan.instructions_url or "",
            "Verify CLI runs the displayed executable's version command once "
            f"(timeout {installation.CLI_VERIFICATION_TIMEOUT:g} seconds). "
            "It does not establish server readiness or binary authenticity.",
            ("Optional: complete the OS step yourself, then reinspect the local CLI locations "
             "and enter the stable release version (x.y.z, without a v prefix) to confirm and verify the original plan. "
             "The discovered path is read-only. Reinspection does not run the CLI." if on_resume else ""),
            ("To download, enter an unused full official asset filename in an existing folder, "
             "the exact release and your maximum download size in MiB. "
             "The download button approves that transfer only, not installation." if can_download else ""),
            ("Windows only: separately check or download the exact asset, then explicitly approve "
             "opening its signed installer. Closing setup requests cancellation but cannot undo an "
             "OS step that has already begun." if can_handoff else ""),
        ))

    detail = Label(text=detail_text(evidence), size_hint_y=None, halign="left", valign="top")
    detail.bind(width=lambda obj, width: setattr(obj, "text_size", (width, None)))
    detail.bind(texture_size=lambda obj, size: setattr(obj, "height", size[1]))
    body.add_widget(detail)
    scroll.add_widget(body)
    layout.add_widget(scroll)
    buttons = BoxLayout(size_hint_y=None, height=48, spacing=8)
    popup_height = 0.96 if can_download else (0.82 if on_resume else 0.65)
    popup = Popup(title="Ollama setup", content=layout, size_hint=(0.82, popup_height))
    open_button = Button(text="Official instructions", disabled=plan.status != "awaiting_user")
    verify_button = Button(text="Verify CLI", disabled=evidence.status != "candidate_found")
    close = Button(text="Cancel")

    committed = False

    def choose(callback):
        nonlocal committed
        committed = True
        popup.dismiss()
        callback()

    def dismissed(*_):
        if not committed and on_cancel is not None:
            on_cancel()

    popup.bind(on_dismiss=dismissed)

    def open_instructions(*_):
        if on_resume is None:
            choose(on_open)
        else:
            # Keep the original plan available during the user-mediated OS step.
            open_button.disabled = True
            on_open()

    open_button.bind(on_release=open_instructions)
    verify_button.bind(on_release=lambda *_: choose(on_verify))
    close.bind(on_release=lambda *_: popup.dismiss())
    for button in (open_button, verify_button, close):
        buttons.add_widget(button)
    layout.add_widget(buttons)
    if on_resume is not None:
        advanced = BoxLayout(orientation="vertical", size_hint_y=None,
                             height=(384 if can_download else 152)
                             + (64 if can_handoff else 0)
                             + (92 if on_reinspect is not None else 0), spacing=4)
        advanced.add_widget(Label(
            text="Optional exact-release check",
            size_hint_y=None, height=32,
        ))
        executable = TextInput(text=evidence.executable or "", hint_text="Exact discovered CLI path",
                               multiline=False, readonly=True)
        version = TextInput(hint_text="Exact stable release (x.y.z)", multiline=False)
        confirm = Button(text="Confirm OS step & verify version", disabled=True)

        advanced.add_widget(executable)
        advanced.add_widget(version)
        checking = False
        handoff_started = False
        observed_selection = None

        def refresh(*_):
            verify_button.disabled = (checking or handoff_started or evidence is None
                                      or evidence.status != "candidate_found")
            executable.disabled = checking
            if on_reinspect is not None:
                reinspect_button.disabled = checking
            valid_release = _exact_release(version.text)
            confirm.disabled = (checking or not valid_release
                                or not _matches_discovered_cli(evidence, executable.text))
            if on_distribution is not None:
                check.disabled = checking or handoff_started or not bool(artifact.text and valid_release)
                artifact.disabled = checking or handoff_started
                version.disabled = checking or handoff_started
            if can_handoff:
                handoff_button.disabled = (checking or handoff_started
                                           or not valid_release
                                           or observed_selection != (artifact.text, version.text))
            if can_download:
                download.disabled = (checking or handoff_started
                                     or not bool(artifact.text and valid_release and ceiling.text))
                ceiling.disabled = checking or handoff_started

        if on_distribution is not None:
            artifact = TextInput(hint_text="Official asset: absolute file path",
                                 multiline=False)
            check = Button(text="Check file against official GitHub metadata", disabled=True)
            distribution_result = Label(text="File check does not verify OS signature or installed CLI.",
                                        size_hint_y=None, height=56, halign="left", valign="middle")
            distribution_result.bind(size=lambda obj, size: setattr(obj, "text_size", size))

            def finish_check(message):
                nonlocal checking
                checking = False
                distribution_result.text = message
                refresh()

            def mark_observed(selected):
                nonlocal observed_selection
                if selected == (artifact.text, version.text):
                    observed_selection = selected

            def check_file(*_):
                nonlocal checking, observed_selection
                if checking or handoff_started or not artifact.text or not _exact_release(version.text):
                    return
                checking = True
                observed_selection = None
                verify_button.disabled = True
                distribution_result.text = "Checking selected file and official release metadata..."
                refresh()
                selected = (artifact.text, version.text)
                if not on_distribution(*selected, finish_check,
                                       on_observed=lambda: mark_observed(selected)):
                    finish_check("File check not started; use the current setup plan.")

            if can_download:
                ceiling = TextInput(hint_text="Maximum download size (whole MiB)", multiline=False)
                download = Button(text="Download exact release (no install)", disabled=True)

                def download_file(*_):
                    nonlocal checking, observed_selection
                    raw = ceiling.text.strip()
                    if checking or handoff_started or not artifact.text or not _exact_release(version.text):
                        return
                    if not raw.isascii() or not raw.isdecimal() or len(raw) > 9 or int(raw) <= 0:
                        distribution_result.text = "Enter a positive whole MiB download ceiling."
                        return
                    checking = True
                    observed_selection = None
                    verify_button.disabled = True
                    distribution_result.text = "Requesting official release metadata..."
                    refresh()
                    selected = (artifact.text, version.text)
                    if not on_distribution(*selected, finish_check,
                                           max_bytes=int(raw) * 1024 * 1024,
                                           on_observed=lambda: mark_observed(selected),
                                           on_progress=lambda message: setattr(distribution_result, "text", message)):
                        finish_check("Download not started; use the current setup plan.")

                ceiling.bind(text=refresh)
                download.bind(on_release=download_file)

            if can_handoff:
                handoff_button = Button(text="Verify & open signed Windows installer", disabled=True)

                def open_installer(*_):
                    nonlocal checking, handoff_started
                    if (checking or handoff_started or not _exact_release(version.text)
                            or observed_selection != (artifact.text, version.text)):
                        return
                    checking = True
                    verify_button.disabled = True
                    distribution_result.text = "Rechecking the exact asset for native handoff..."
                    refresh()
                    if on_distribution(artifact.text, version.text, finish_check, handoff=True):
                        handoff_started = True
                        verify_button.disabled = True
                        refresh()
                    else:
                        finish_check("Check or download this exact file and release first. "
                                     "No installer handoff started.")

                handoff_button.bind(on_release=open_installer)

            def selection_changed(*_):
                nonlocal observed_selection
                observed_selection = None
                distribution_result.text = "Selected file or release changed; check again."
                refresh()

            artifact.bind(text=selection_changed)
            version.bind(text=selection_changed)
            check.bind(on_release=check_file)
            advanced.add_widget(artifact)
            advanced.add_widget(check)
            if can_download:
                advanced.add_widget(ceiling)
                advanced.add_widget(download)
            if can_handoff:
                advanced.add_widget(handoff_button)
            advanced.add_widget(distribution_result)

        if on_reinspect is not None:
            reinspect_button = Button(text="Reinspect CLI locations", disabled=False)
            inspection_result = Label(text="Read-only discovery; version not verified.",
                                      size_hint_y=None, height=48, halign="left", valign="middle")
            inspection_result.bind(size=lambda obj, size: setattr(obj, "text_size", size))

            def finish_reinspection(result, message):
                nonlocal checking, evidence
                evidence = result
                detail.text = detail_text(result)
                executable.text = (result.executable or ""
                                   if result is not None and result.status == "candidate_found" else "")
                inspection_result.text = message
                checking = False
                refresh()

            def reinspect(*_):
                nonlocal checking
                if checking:
                    return
                checking = True
                inspection_result.text = "Inspecting local CLI locations..."
                refresh()
                if not on_reinspect(finish_reinspection):
                    finish_reinspection(None, "Inspection not started; use the current setup plan.")

            reinspect_button.bind(on_release=reinspect)
            advanced.add_widget(reinspect_button)
            advanced.add_widget(inspection_result)

        executable.bind(text=refresh)
        if on_distribution is None:
            version.bind(text=refresh)
        def confirm_release(*_):
            if (checking or confirm.disabled or not _exact_release(version.text)
                    or not _matches_discovered_cli(evidence, executable.text)):
                return
            path, selected_version = executable.text, version.text
            choose(lambda: on_resume(path, selected_version))

        confirm.bind(on_release=confirm_release)
        advanced.add_widget(confirm)
        body.add_widget(advanced)
    popup.open()


def retire_setup(owner):
    """Invalidate the current plan and cancel its active distribution operation."""
    owner._installation_generation = getattr(owner, "_installation_generation", 0) + 1
    token = getattr(owner, "_installation_distribution_token", None)
    if token is not None:
        token.cancel()


def request_setup(owner, *, get_endpoint, set_status, context_current=lambda: True,
                  run_worker=None):
    """Freeze target and retire stale actions and results."""
    retire_setup(owner)
    generation = owner._installation_generation
    try:
        installation.installation_backend()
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
        cancelled = False
        guide_opened = False
        distribution_token = None
        inspection_pending = False
        verified_selection = None
        handoff_selection = None
        awaiting_user = plan.status == "awaiting_user"

        def cancel_dialog():
            nonlocal cancelled
            cancelled = True
            if distribution_token is not None:
                distribution_token.cancel()

        def active():
            return not cancelled and current()

        def take():
            nonlocal consumed
            if consumed or inspection_pending or distribution_token is not None or not active():
                return False
            consumed = True
            return True

        def open_guide():
            nonlocal guide_opened
            if (plan.status != "awaiting_user" or not plan.instructions_url
                    or guide_opened or consumed or not active()):
                return
            guide_opened = True

            def work():
                if not active() or consumed:
                    return
                try:
                    opened = webbrowser.open(plan.instructions_url)
                except Exception:
                    opened = False
                message = (
                    "Official instructions opened. Complete the OS step, then confirm the exact version here."
                    if opened else f"Open {plan.instructions_url} manually. Installation is not verified."
                )
                Clock.schedule_once(
                    lambda *_: set_status(message) if active() and not consumed else None, 0
                )
            worker(work)

        def verify():
            if (handoff_selection is not None or evidence is None or evidence.status != "candidate_found"
                    or not evidence.executable or not take()):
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

        def resume(executable, release_version):
            if (not awaiting_user or not _matches_discovered_cli(evidence, executable)
                    or not _exact_release(release_version)
                    or (handoff_selection is not None and handoff_selection[1] != release_version)
                    or not take()):
                return

            def work():
                if not current():
                    return
                try:
                    result = installation.resume_installation(
                        endpoint=endpoint, plan=plan, executable=executable, release_version=release_version,
                        user_step_completed=True, backend="modelito")
                    message = installation.installation_message(result)
                except (ValueError, TypeError, RuntimeError, OSError) as exc:
                    message = f"Unable to resume installation: {exc}"
                publish(message)

            set_status("Verifying the explicitly selected CLI release...")
            worker(work)

        def reinspect(done):
            nonlocal inspection_pending
            if (not awaiting_user or consumed or inspection_pending
                    or distribution_token is not None or not active()):
                return False
            inspection_pending = True

            def finish(result, message):
                nonlocal inspection_pending, evidence
                inspection_pending = False
                if active() and not consumed:
                    evidence = result
                    set_status(message)
                    done(result, message)

            def work():
                if not active() or consumed:
                    return
                result = None
                try:
                    result = installation.inspect_installation(endpoint=endpoint, backend="modelito")
                    message = installation.installation_message(result)
                except (ValueError, TypeError, RuntimeError, OSError) as exc:
                    message = f"Unable to inspect installation: {exc}"
                    result = None
                Clock.schedule_once(lambda *_: finish(result, message), 0)

            worker(work)
            return True

        def verify_distribution(artifact, release_version, done, *, max_bytes=None,
                                on_progress=None, on_observed=None, handoff=False):
            nonlocal distribution_token, verified_selection, handoff_selection
            if (not awaiting_user or not artifact or not _exact_release(release_version) or consumed
                    or inspection_pending or distribution_token is not None
                    or handoff_selection is not None or not active()):
                return False
            if handoff:
                if (max_bytes is not None or not plan.platform.startswith("win")
                        or verified_selection != (artifact, release_version)):
                    return False
                # A failure after an OS launch boundary is ambiguous; no second
                # handoff in this dialog, even when the first call raises.
                handoff_selection = (artifact, release_version)
            else:
                verified_selection = None
            token = installation.distribution_cancellation()
            distribution_token = token
            owner._installation_distribution_token = token
            last_percent = -1

            def check_context(_dt):
                # Metadata and file verification may stall without progress.
                # Observe UI context changes independently of worker callbacks.
                if distribution_token is not token:
                    return False
                if not active():
                    cancel_dialog()
                    return False
                return True

            watch = Clock.schedule_interval(check_context, 0.1)

            def progress(received, total):
                nonlocal last_percent
                if not active():
                    cancel_dialog()
                    return
                if on_progress is None or total <= 0:
                    return
                percent = min(100, received * 100 // total)
                if percent == last_percent:
                    return
                last_percent = percent
                message = f"Receiving official asset: {percent}% ({received:,} / {total:,} bytes)."
                Clock.schedule_once(
                    lambda *_: on_progress(message)
                    if active() and distribution_token is token else None, 0)

            def finish(message, observed=False):
                nonlocal distribution_token, verified_selection
                watch.cancel()
                if distribution_token is token:
                    distribution_token = None
                    if getattr(owner, "_installation_distribution_token", None) is token:
                        owner._installation_distribution_token = None
                    if active():
                        if observed and not handoff:
                            verified_selection = (artifact, release_version)
                            if on_observed is not None:
                                on_observed()
                        done(message)

            def work():
                if not active():
                    token.cancel()
                    Clock.schedule_once(lambda *_: finish(""), 0)
                    return
                observed = False
                try:
                    if handoff:
                        installation.handoff_distribution(
                            endpoint=endpoint, plan=plan, artifact=artifact,
                            release_version=release_version, confirmed=True,
                            cancellation=token, backend="modelito")
                        message = ("Installer handoff returned awaiting user. Complete the OS step, "
                                   "then explicitly verify the exact CLI release; installation and "
                                   "server readiness are not verified.")
                    elif max_bytes is None:
                        digest = installation.validate_distribution(
                            endpoint=endpoint, plan=plan, artifact=artifact,
                            release_version=release_version, confirmed=True,
                            cancellation=token, backend="modelito")
                        message = (f"Release {release_version}: SHA-256 {digest}. "
                                   "Observed file only; OS signature and installed CLI unverified.")
                        observed = True
                    else:
                        digest = installation.download_distribution(
                            endpoint=endpoint, plan=plan, destination=artifact,
                            release_version=release_version, max_bytes=max_bytes,
                            confirmed=True, cancellation=token, on_progress=progress,
                            backend="modelito")
                        message = (f"Release {release_version} staged: SHA-256 {digest}. "
                                   "No installation performed; complete the official OS step yourself.")
                        observed = True
                except (ValueError, TypeError, RuntimeError, OSError) as exc:
                    prefix = ("Installer handoff failed" if handoff else
                              ("File check failed" if max_bytes is None else "Download failed"))
                    message = f"{prefix}: {exc}"
                    if handoff:
                        message += " Inspect the OS before opening a new setup; no automatic retry."

                Clock.schedule_once(lambda *_: finish(message, observed), 0)

            worker(work)
            return True

        _show_setup(evidence, plan, open_guide, verify, resume if awaiting_user else None,
                    cancel_dialog, verify_distribution if awaiting_user else None,
                    reinspect if awaiting_user else None)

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
