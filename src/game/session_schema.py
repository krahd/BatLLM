"""Saved-session schema helpers for BatLLM and the analyzer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import Any

from game.replay_engine import GameplaySettingsSnapshot, validate_state_map

SESSION_SCHEMA_VERSION = 2
SESSION_TYPE = "batllm_saved_session"


class SessionFormatError(ValueError):
    """Raised when a session file cannot be understood."""


class UnsupportedLegacySession(SessionFormatError):
    """Raised when a legacy session is loaded into the analyzer."""


def build_session_payload(
    *,
    games: list[dict[str, Any]],
    app_version: str,
    saved_at: str,
    llm_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the current saved-session envelope."""
    payload = {
        "schema_version": SESSION_SCHEMA_VERSION,
        "session_type": SESSION_TYPE,
        "app_version": app_version,
        "saved_at": saved_at,
        "games": games,
    }
    if isinstance(llm_metadata, dict) and llm_metadata:
        payload["llm_metadata"] = llm_metadata
    return payload


def _ensure(condition: bool, message: str) -> None:
    if not condition:
        raise SessionFormatError(message)


def validate_session_payload(payload: Any) -> dict[str, Any]:
    """Validate and return a v2 BatLLM saved-session payload."""
    if isinstance(payload, list):
        raise UnsupportedLegacySession(
            "This saved session uses the legacy BatLLM format. Save a new session to use Game Analyzer."
        )

    _ensure(isinstance(payload, dict), "Saved session must be a JSON object.")
    _ensure(payload.get("schema_version") == SESSION_SCHEMA_VERSION, "Unsupported schema_version.")
    _ensure(payload.get("session_type") == SESSION_TYPE, "Unsupported session_type.")

    games = payload.get("games")
    _ensure(isinstance(games, list) and bool(games), "Saved session must contain at least one game.")

    for game_index, game in enumerate(games, start=1):
        _ensure(isinstance(game, dict), f"Game {game_index} must be an object.")
        rounds = game.get("rounds")
        _ensure(isinstance(rounds, list) and bool(rounds), f"Game {game_index} must contain at least one round.")
        for round_index, round_entry in enumerate(rounds, start=1):
            _ensure(isinstance(round_entry, dict),
                    f"Game {game_index} round {round_index} must be an object.")
            _ensure(
                isinstance(round_entry.get("gameplay_settings_snapshot"), dict),
                f"Game {game_index} round {round_index} is missing gameplay_settings_snapshot.",
            )
            _ensure(
                isinstance(round_entry.get("initial_state"), dict),
                f"Game {game_index} round {round_index} is missing initial_state.",
            )
            try:
                GameplaySettingsSnapshot.from_snapshot(
                    round_entry["gameplay_settings_snapshot"]
                )
                validate_state_map(
                    round_entry["initial_state"],
                    f"Game {game_index} round {round_index} initial_state",
                    require_id=True,
                )
            except (OverflowError, TypeError, ValueError) as exc:
                raise SessionFormatError(str(exc)) from exc
            prompts = round_entry.get("prompts", [])
            _ensure(isinstance(prompts, list), "Round prompts must be a list.")
            for prompt in prompts:
                _ensure(isinstance(prompt, dict) and type(prompt.get("bot_id")) is int
                        and isinstance(prompt.get("prompt"), str), "Malformed round prompt.")
            turns = round_entry.get("turns")
            _ensure(isinstance(turns, list) and bool(turns),
                    f"Game {game_index} round {round_index} must contain at least one turn.")
            for turn_index, turn in enumerate(turns, start=1):
                _ensure(isinstance(turn, dict), f"Turn {turn_index} must be an object.")
                _ensure(isinstance(turn.get("pre_state"), dict),
                        f"Turn {turn_index} missing pre_state.")
                _ensure(isinstance(turn.get("post_state"), dict),
                        f"Turn {turn_index} missing post_state.")
                _ensure(isinstance(turn.get("plays"), list), f"Turn {turn_index} missing plays.")
                bot_ids = {int(key) for key in round_entry["initial_state"]}
                for play_index, play in enumerate(turn["plays"], start=1):
                    label = f"Turn {turn_index} play {play_index}"
                    _ensure(isinstance(play, dict), f"{label} must be an object.")
                    _ensure(type(play.get("bot_id")) is int and play["bot_id"] in bot_ids,
                            f"{label} has an invalid bot_id.")
                    _ensure(isinstance(play.get("llm_response"), str),
                            f"{label} must retain a textual llm_response.")
                    _ensure(isinstance(play.get("cmd"), str) and bool(play["cmd"]),
                            f"{label} must contain a textual cmd.")
                try:
                    validate_state_map(
                        turn["pre_state"],
                        f"Game {game_index} round {round_index} turn {turn_index} pre_state",
                        require_id=True,
                    )
                    validate_state_map(
                        turn["post_state"],
                        f"Game {game_index} round {round_index} turn {turn_index} post_state",
                        require_id=True,
                    )
                except (OverflowError, TypeError, ValueError) as exc:
                    raise SessionFormatError(str(exc)) from exc

    return payload


def recent_session_paths(folder: Path) -> list[Path]:
    """List regular JSON files, newest first; tolerate individual stale entries."""
    observed = []
    for path in folder.iterdir():
        if not path.match("*.json"):
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            observed.append((info.st_mtime_ns, path))
    observed.sort(key=lambda entry: (-entry[0], entry[1].name))
    return [path for _, path in observed]


def _open_session_file(path: Path) -> Any:
    """Reject non-regular files; avoid blocking on a raced POSIX FIFO."""
    if not stat.S_ISREG(path.stat().st_mode):
        raise SessionFormatError("Select a regular JSON session file.")

    def opener(name, flags):
        return os.open(name, flags | getattr(os, "O_NONBLOCK", 0))

    with open(path, "r", encoding="utf-8", opener=opener) as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise SessionFormatError("Select a regular JSON session file.")
        return json.load(handle)


def load_session_payload(path: str | Path) -> dict[str, Any]:
    """Read and validate a saved-session payload."""
    path = Path(path)
    try:
        payload = _open_session_file(path)
    except json.JSONDecodeError as exc:
        raise SessionFormatError(f"Invalid JSON: {exc.msg}") from exc
    except (OSError, UnicodeError) as exc:
        raise SessionFormatError(str(exc)) from exc

    return validate_session_payload(payload)


def summarize_session_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a small preview summary for analyzer UIs."""
    games = payload.get("games", [])
    round_count = sum(len((game or {}).get("rounds", [])) for game in games)
    turn_count = sum(
        len((round_entry or {}).get("turns", []))
        for game in games
        for round_entry in (game or {}).get("rounds", [])
    )
    return {
        "schema_version": payload.get("schema_version"),
        "session_type": payload.get("session_type"),
        "app_version": payload.get("app_version"),
        "saved_at": payload.get("saved_at"),
        "configured_model": ((payload.get("llm_metadata") or {}).get("configured_model") if isinstance(payload.get("llm_metadata"), dict) else None),
        "game_count": len(games),
        "round_count": round_count,
        "turn_count": turn_count,
    }
