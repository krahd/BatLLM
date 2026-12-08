"""
This module defines the `Bot` class, a Kivy Widget subclass that encapsulates the state and behaviour of a game bot,
including graphical rendering, action execution, prompt history management, and LLM communication.
"""

import math
import json
import os
import random
from math import cos, sin
from typing import Any

from kivy.animation import Animation
from kivy.core.text import Label
from kivy.graphics import (
    Color,
    Ellipse,
    Line,
    PopMatrix,
    PushMatrix,
    Rectangle,
    Rotate,
    Translate,
)

from kivy.properties import NumericProperty, ObjectProperty
from kivy.uix.widget import Widget
from kivy.utils import escape_markup

from configs.app_config import config
from game.bullet import Bullet
from game.ollama_connector import LLMRequestError, LLMTimeoutError
from game.ollama_singleton import get_executor
from kivy.clock import Clock
from game.replay_engine import GameplaySettingsSnapshot, compute_move_target, parse_model_response
from util.utils import markup


class Bot(Widget):
    """
    A game bot.
    """

    id = NumericProperty(0)
    x = NumericProperty(0.0)
    y = NumericProperty(0.0)
    rot = NumericProperty(0.0)  # degrees
    shield = ObjectProperty(None)
    health = NumericProperty(0)
    board_widget = ObjectProperty(None)  # The game board where the bot lives
    default_step = NumericProperty(0)

    # Runtime state
    current_prompt: str | None = None
    ready_for_next_round: bool | None = None
    ready_for_next_turn: bool | None = None

    # LLM related
    last_llm_response: str | None = None



    def __init__(self, bot_id: int, board_widget, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.id = bot_id
        self.board_widget = board_widget

        self.ready_for_next_turn = False

        self.augmenting_prompt = bool(
            config.get("game", "prompt_augmentation"))

        self.independent_contexts = bool(
            config.get("game", "independent_contexts"))

        self.default_step = float(
            config.get("game", "bot_step_length"))

        # TODO colours load from theme properties
        if bot_id == 1:
            self.color = (0.8, 0.88, 1, 0.85)

        elif bot_id:
            self.color = (0.8, 0.65, 0.9, 0.85)

        else:
            self.color = (0, 1, 0, 1)

        # Bot properties from config
        self.diameter = float(config.get("game", "bot_diameter"))
        self.shield = bool(config.get("game", "shield_initial_state"))
        self.shield_range_deg = float(config.get("game", "shield_size"))
        self.health = int(config.get("game", "initial_health"))
        self.default_step = float(config.get("game", "bot_step_length"))

        # Random initial position and rotation
        self.x = random.uniform(self.diameter / 2, 1 - self.diameter / 2)
        self.y = random.uniform(self.diameter / 2, 1 - self.diameter / 2)
        self.rot = random.uniform(0, 359)  # degrees


    def rot_rad(self):
        """Returns the rotation in radians."""
        return math.radians(self.rot)



    def render(self):
        """
        Renders the bot on the screen and a little info box next to it using graphical primitives.
        """

        r = (self.diameter or 0.1) / 2
        d = self.diameter or 0.1

        PushMatrix()
        Translate(self.x, self.y)
        Rotate(self.rot, 0, 0, 1)  # Gentle reminder, rot is in degrees

        Color(*(self.color or (1, 1, 1, 1)))
        Ellipse(pos=(-r, -r), size=(d, d))

        Color(0, 0, 0, 0.7)
        Line(ellipse=(-r, -r, d, d), width=0.002)

        # pointing direction
        Line(points=(0, 0, r, 0), width=0.002)

        # shield
        if self.shield:
            Color(0.7, 0.5, 1, 1)
            Color(0.3, 0.3, 0.6, 1)
            Line(
                ellipse=(
                    -r,
                    -r,
                    d,
                    d,
                    90 - (self.shield_range_deg or 0),
                    90 + (self.shield_range_deg or 0),
                ),
                width=0.007,
            )

        PopMatrix()

        # info box
        PushMatrix()
        x = min(0.95 - 0.116, self.x + 0.01)
        y = min(0.97 - 0.101, self.y)
        sx = r
        sy = 0.005
        Translate(x, y)
        Color(0, 0, 0, 0.2)
        Line(rectangle=(sx, sy, 0.107, 0.116), width=0.001)
        Color(1, 1, 1, 0.6)
        Rectangle(pos=(sx, sy), size=(0.107, 0.116))

        t = (
            f"x: {self.x:.3f}\n"
            f"y: {self.y:.3f}\n"
            f"rot: {self.rot:3.0f}d\n"
            f"shield: {'ON' if self.shield else 'OFF'}\n"
            f"health: {self.health}"
        )

        Color(0, 0, 0, 0.7)
        mylabel = Label(text=t, font_size=24, color=(0, 0, 0, 0.7))
        mylabel.refresh()
        texture = mylabel.texture

        Rectangle(pos=(0.064, 0.109), texture=texture, size=(0.081, -0.101))
        PopMatrix()


    def move(self, distance: float = None, duration: float = 0.48, easing: str = "out_quad", on_complete=None):
        """ 
        Move forward in the facing direction (self.rot) by 'distance' (normalised units),
        animated over 'duration' seconds.
        """

        rules = getattr(self.board_widget, "current_round_settings",
                        None) or GameplaySettingsSnapshot.from_config()
        self.default_step = rules.bot_step_length
        nx, ny = compute_move_target(
            {"x": self.x, "y": self.y, "rot": self.rot},
            rules,
            distance if distance is not None else self.default_step,
        )

        # Logical state must be committed synchronously. Animating x/y directly
        # makes history snapshots and the next model request timing-dependent.
        Animation.cancel_all(self, 'x', 'y')
        self.x, self.y = nx, ny
        if on_complete:
            on_complete()





    def move_instantaneously(self, step: float | None = None):
        """
        One step for a bot...

        Returns:
            None
        """
        if step is None:
            step = float(self.default_step)
        rad = math.radians(self.rot)

        self.x += (step) * cos(rad)
        self.y += (step) * sin(rad)



    def rotate(self, angle: float, duration: float = 0.24, easing: str = "out_quad", on_complete=None):
        """
        Smoothly rotate by delta_deg over 'duration' seconds.
        """
        # Rotation is gameplay state, so commit it before returning.
        Animation.cancel_all(self, 'rot')
        self.rot = (self.rot + angle) % 360
        if on_complete:
            on_complete()


    def rotate_instantaneously(self, angle: float):
        """
        Rotates the object by a specified angle in degrees.

        Args:
            angle (float): The angle in degrees to rotate the object.
            Positive values rotate clockwise, negative values rotate counterclockwise.

        The rotation is normalised to stay within the range [0, 360) degrees.
        """
        self.rot = (self.rot + angle) % 360




    def damage(self, amount: int | None = None):
        """
        Bot hit by a bullet, loses health.
        """
        if amount is None:
            rules = getattr(self.board_widget, "current_round_settings",
                            None) or GameplaySettingsSnapshot.from_config()
            amount = rules.bullet_damage
        self.health -= int(amount)
        self.health = max(self.health, 0)



    def toggle_shield(self):
        """
        Toggles the state of the shield.
        """
        self.shield = not self.shield


    def create_bullet(self):
        """
        A bot's way of shooting is to create a bullet and give it to the world to deal with.

        Returns:
            Bullet: A new Bullet instance initialised with the bot's id, position (x, y), and rotation (rot) if the shield is inactive.
            None: If the shield is active, no bullet is created and None is returned.
        """

        return Bullet(self.id, self.x, self.y, self.rot) if not self.shield else None




    @property
    def shield_range(self):
        """
        Returns the shield range as a float value.

        If the attribute 'shield_range_deg' is set, its value is converted to a float and returned.
        If 'shield_range_deg' is None or evaluates to False, 0.0 is returned.
        #TODO throw an exception if the shield_range_deg is not set. It's a required config value.

        Returns:
            float: The shield range in degrees.
        """
        return float(self.shield_range_deg or 0)





    def prepare_prompt_submission(self, new_prompt: str):
        """
        Prepares the bot for submitting a new prompt.

        This method sets the current prompt to the provided `new_prompt`, resets the prompt history index,
        and marks the bot as ready for the next round.

        Args:
            new_prompt (str): The new prompt to be submitted.
        """
        self.current_prompt = new_prompt
        self.prompt_history_index = None
        self.ready_for_next_round = True




    def submit_prompt_to_llm(self, *, approved_client=None):
        """Submit inference off the Kivy thread and marshal completion through Clock."""
        board = self.board_widget
        token = board.current_callback_token()
        future = get_executor().submit(
            board.ollama_connector.send_prompt_to_llm_sync,
            self.id,
            game_state=self.get_game_state(),
            user_text=self.get_current_prompt(),
            approved_client=approved_client,
        )

        def completed(done):
            try:
                result = done.result()
            except LLMTimeoutError as exc:
                Clock.schedule_once(lambda _dt, error=exc: board.handle_bot_llm_timeout(self, error, token=token))
            except Exception as exc:
                error = exc if isinstance(exc, LLMRequestError) else LLMRequestError(str(exc), exc)
                Clock.schedule_once(lambda _dt, failure=error: board.handle_bot_llm_error(self, failure, token=token))
            else:
                Clock.schedule_once(
                    lambda _dt: self.process_llm_response(result) if board.callback_token_is_current(token) else None
                )

        future.add_done_callback(completed)




    def get_game_state(self) -> dict:
        return self.board_widget.get_game_state() if self.board_widget else {}



    def set_current_prompt(self, prompt: str):
        self.current_prompt = prompt



    def get_current_prompt(self):
        return self.current_prompt or ""


    def process_llm_response(self, res: str):
        """
        Handles the LLM response by parsing it, executing the command, recording history, and finishing the turn.

        Args:
            raw_response (str): The raw response from the LLM.

        """
        self.last_llm_response = res
        parsed = parse_model_response(res)
        self.last_cmd = parsed.normalized_cmd
        command_ok = parsed.valid

        if parsed.valid:
            match parsed.kind:
                case "move":
                    rules = self.board_widget.current_round_settings or GameplaySettingsSnapshot.from_config()
                    self.x, self.y = compute_move_target(
                        {"x": self.x, "y": self.y, "rot": self.rot}, rules, parsed.value
                    )
                case "rotate_cw":
                    self.rotate_instantaneously(parsed.value or 0.0)
                case "rotate_ccw":
                    self.rotate_instantaneously(-(parsed.value or 0.0))
                case "shoot":
                    self.board_widget.shoot(self.id)
                case "shield_toggle":
                    self.toggle_shield()
                case "shield_set":
                    self.shield = bool(parsed.value)
                case _:
                    command_ok = False
                    self.last_cmd = "ERR"

        if not command_ok:
            color = "#FF0000"
            bold = True

        else:
            color = "#000000"
            bold = False

        self.board_widget.add_cmd_to_home_screen_cmd_history(
            self.id, markup(self.last_cmd, color=color, bold=bold))

        self.ready_for_next_turn = True
        # Finish Play, let the board know we ready for the next turn.
        self.board_widget.on_bot_llm_interaction_complete(self)

    def finish_turn_with_error(self, raw_response: str, command: str = "ERR", *, show_detail: bool = False):
        """Finish a turn without executing gameplay when the model could not return a usable command."""
        self.last_llm_response = raw_response
        self.last_cmd = command
        self.board_widget.add_cmd_to_home_screen_cmd_history(
            self.id,
            markup(self.last_cmd, color="#FF0000", bold=True)
            + (f" {escape_markup(raw_response)}" if show_detail else ""),
        )
        self.ready_for_next_turn = True
        self.board_widget.on_bot_llm_interaction_complete(self)
