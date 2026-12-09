"""Exercise packaged Kivy windows against a fixture or an explicitly selected private Ollama runtime."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import traceback


def check_window(application: str, port: int, *, live_model: str | None = None) -> int:
    """Run a packaged window test; live inference requires the explicit acceptance model."""
    import sys
    if (not getattr(sys, "frozen", False) or not 1 <= port <= 65535
            or live_model not in (None, "qwen3:0.6b")):
        return 2
    try:
        return exercise_window(application, port, live_model=live_model)
    except BaseException:
        # Windowed executables can have no console or stderr. The driver creates
        # an unused path inside its own disposable directory for diagnostics.
        diagnostic = os.environ.get("BATLLM_WINDOW_TEST_DIAGNOSTIC")
        if diagnostic:
            with open(diagnostic, "x", encoding="utf-8") as handle:
                handle.write(traceback.format_exc())
            return 1
        raise


def verify_window_plays(plays, *, live_model: str | None = None) -> None:
    """Require two actual, valid commands without repairing a model's answer."""
    if (len(plays) != 2 or {play.get("bot_id") for play in plays} != {1, 2}
            or any(not isinstance(play.get("llm_response"), str)
                   or not play["llm_response"].strip() for play in plays)):
        raise RuntimeError("The game did not record two model answers.")
    if live_model is None:
        if any(play["cmd"] != "M" for play in plays):
            raise RuntimeError("Packaged game did not execute both fixture commands.")
        return
    from game.replay_engine import parse_model_response

    for play in plays:
        parsed = parse_model_response(play["llm_response"])
        if not parsed.valid or parsed.normalized_cmd != play["cmd"]:
            raise RuntimeError("Live game did not execute the recorded model command.")


def verify_window_replay(review, session: Path, *, live_model: str | None = None,
                         original_plays=None) -> None:
    """Require the saved turn and all three replay positions, not just a matching path."""
    from game.session_schema import load_session_payload

    model = review.model
    if model is None or model.source_path != session:
        raise RuntimeError("Analyser did not open the expected saved session.")
    saved = load_session_payload(session)
    if model.payload != saved:
        raise RuntimeError("Analyser payload differs from the saved session.")
    games = saved["games"]
    if (len(games) != 1 or len(games[0]["rounds"]) != 1
            or len(games[0]["rounds"][0]["turns"]) != 1):
        raise RuntimeError("Expected exactly one saved game, round and turn.")
    turn = games[0]["rounds"][0]["turns"][0]
    if not turn.get("end_time"):
        raise RuntimeError("The saved turn was not completed.")
    plays = turn["plays"]
    verify_window_plays(plays, live_model=live_model)
    if original_plays is not None:
        keys = ("bot_id", "llm_response", "cmd")
        recorded = [tuple(play[key] for key in keys) for play in plays]
        original = [tuple(play[key] for key in keys) for play in original_plays]
        if recorded != original:
            raise RuntimeError("Saved plays differ from the original game.")
    if model.step_count() != 3:
        raise RuntimeError("The analyser did not expose all three replay positions.")
    review.first_step()
    for index in range(3):
        entry = model.current_entry()
        replay = entry.get("turn_replay")
        expected_play = plays[index - 1] if index else None
        if (entry.get("step_index") != index or entry.get("turn_index") != 0
                or entry.get("play") != expected_play):
            raise RuntimeError("Analyser navigation did not reproduce the saved play.")
        if replay is None or replay.mismatch:
            raise RuntimeError("Saved game replay does not match the recorded state.")
        if index < 2:
            review.next_step()


def exercise_window(application: str, port: int, *, live_model: str | None = None) -> int:
    """Drive the application with either a local fixture or an explicitly selected real model."""
    with tempfile.TemporaryDirectory(prefix="batllm-window-") as area:
        # Set these before importing Kivy or BatLLM configuration.
        os.environ.update(BATLLM_HOME=area, KIVY_HOME=str(Path(area) / "kivy"), KIVY_NO_ARGS="1")
        from kivy.clock import Clock
        from kivy.core.window import Window
        from configs.app_config import config

        if application == "analyser":
            from analyzer_main import GameAnalyzerApp
            app = GameAnalyzerApp(initial_session=os.environ.get("BATLLM_WINDOW_TEST_SESSION"))
        else:
            from main import BatLLM
            for section, key, value in (
                ("game", "turns_per_round", 1), ("game", "total_rounds", 1),
                ("llm", "url", "http://127.0.0.1"), ("llm", "port", port),
                ("llm", "model", live_model or "smollm2:latest"), ("llm", "timeout", 120 if live_model else 8),
                ("llm", "num_ctx", 2048), ("llm", "num_predict", 768),
                ("ui", "auto_start_ollama", False), ("ui", "stop_ollama_on_exit", False),
            ):
                config.set_temporary(section, key, value)
            app = BatLLM()

        submitted = False
        verified = False

        def observe(_dt):
            nonlocal submitted, verified
            if not Window or min(Window.size) <= 0 or not app.root.get_parent_window():
                return
            if application == "analyser":
                path = os.environ.get("BATLLM_WINDOW_TEST_SESSION")
                review = app.root.get_screen("analyzer_review")
                if path:
                    if app.root.current != "analyzer_review":
                        return
                    verify_window_replay(review, Path(path), live_model=live_model)
                    verified = True
                else:
                    verified = app.root.current == "analyzer_load"
            else:
                home = app.root.get_screen("home")
                board = home.get_game_board()
                if not submitted:
                    if board.history_manager.current_game:
                        for bot in (1, 2):
                            home.ids[f"prompt_input_{bot}"].text = "Reply with exactly M"
                            home.submit_prompt_being_edited(bot)
                        submitted = True
                    return
                rounds = board.history_manager.games[0]["rounds"]
                if not rounds or not rounds[0]["turns"] or not rounds[0]["turns"][0].get("end_time"):
                    return
                plays = rounds[0]["turns"][0]["plays"]
                verify_window_plays(plays, live_model=live_model)
                if not home._save_session_file("window-check.json"):
                    raise RuntimeError("Packaged game could not save the session.")
                session = Path(area) / "saved_sessions" / "window-check.json"
                home.go_to_analyzer_load_screen()
                load = app.root.get_screen("analyzer_load")
                load.load_preview(session)
                load.open_selected_session()
                review = app.root.get_screen("analyzer_review")
                if app.root.current != "analyzer_review":
                    raise RuntimeError("The in-game analyser did not open.")
                verify_window_replay(review, session, live_model=live_model, original_plays=plays)
                verified = True
                exchange = os.environ.get("BATLLM_WINDOW_TEST_SESSION")
                if verified and exchange:
                    with open(exchange, "xb") as output:
                        output.write(session.read_bytes())
            app.stop()
            return False

        Clock.schedule_interval(observe, 0.2)
        Clock.schedule_once(lambda _dt: app.stop(), 245 if live_model else 45)
        app.run()
        return 0 if verified else 1
