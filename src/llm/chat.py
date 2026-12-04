"""Application configuration for Modelito inference in gameplay and research.

The typed path is an explicit candidate opt-in until its Modelito release is
published. The legacy path preserves the ordinary 1.4.9 installation contract.
"""
from __future__ import annotations

import math
from urllib.parse import urlsplit

from modelito import Client as ModelitoClient, Message, OllamaProvider, Response


class ModelResponseNotExecutable(RuntimeError):
    """A typed provider result does not contain an eligible completed answer."""

    def __init__(self, status: str):
        self.status = status
        super().__init__(f"Model response is not a completed answer (status={status}).")


def completed_answer_text(response: Response) -> str:
    """Apply BatLLM's command eligibility policy without changing answer text."""
    status = getattr(response, "status", "unknown")
    if status != "completed":
        raise ModelResponseNotExecutable(status)
    text = response.text
    if not isinstance(text, str) or not text.strip():
        raise ModelResponseNotExecutable("no_answer")
    return text


class Client:
    """Compose application settings with Modelito's explicit inference contract."""

    def __init__(
        self, host: str, timeout: float | None = None, *,
        typed_inference: bool = False, capture_reasoning: bool = False,
        capture_diagnostics: bool = False, port: int | None = None,
    ):
        for name, value in (
            ("typed_inference", typed_inference),
            ("capture_reasoning", capture_reasoning),
            ("capture_diagnostics", capture_diagnostics),
        ):
            if type(value) is not bool:
                raise ValueError(f"{name} must be a boolean")
        if port is not None:
            if not typed_inference:
                raise ValueError("A separate endpoint port requires typed inference")
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError("Typed inference endpoint port must be an integer from 1 to 65535")
        self.host = host.rstrip("/")
        self._port = port
        self.timeout = (
            120.0 if timeout is None else timeout if typed_inference else float(timeout)
        )
        self._typed_inference = typed_inference
        self._capture_diagnostics = capture_diagnostics
        self._last_response: Response | None = None
        self._chat_options = None
        if not typed_inference and (capture_reasoning or capture_diagnostics):
            raise ValueError("Reasoning and diagnostic capture require typed inference")
        if typed_inference:
            try:
                from modelito import ChatOptions
            except ImportError as exc:
                raise RuntimeError(
                    "Typed inference requires a Modelito build with ChatOptions; "
                    "no legacy fallback is used."
                ) from exc
            self._chat_options = ChatOptions(capture_reasoning=capture_reasoning)

    @property
    def typed_inference(self) -> bool:
        """Whether the explicit typed contract was selected at construction."""
        return self._typed_inference

    @property
    def capture_reasoning(self) -> bool:
        """Whether typed results expose provider-declared readable reasoning."""
        return self._chat_options is not None and self._chat_options.capture_reasoning

    @property
    def capture_diagnostics(self) -> bool:
        """Whether the most recent typed response is retained in memory."""
        return self._capture_diagnostics

    @property
    def last_response(self) -> Response | None:
        """The opted-in diagnostic result, cleared before each new request."""
        return self._last_response

    def _prepare(self, model, messages, options):
        if self.typed_inference and options is not None and not isinstance(options, dict):
            raise ValueError("Typed inference options must be a dictionary")
        settings = dict(options or {})
        if self.typed_inference:
            # Preserve the original value for Modelito's strict preflight;
            # native transport settings never enter generation options.
            settings.setdefault("timeout", self.timeout)
        else:
            timeout = float(settings.pop("timeout", self.timeout))
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("Request timeout must be finite and positive")
        parsed = urlsplit(self.host if "://" in self.host else f"http://{self.host}")
        if self.typed_inference:
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError("Typed inference requires an HTTP endpoint")
            if (
                parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment
            ):
                raise ValueError(
                    "Typed inference endpoint cannot contain credentials, query or fragment"
                )
            if parsed.port is not None and parsed.port <= 0:
                raise ValueError("Typed inference endpoint port must be positive")
            if self._port is not None and parsed.port not in (None, self._port):
                raise ValueError("Typed inference endpoint contains conflicting ports")
        hostname = parsed.hostname or "localhost"
        if ":" in hostname:
            hostname = f"[{hostname}]"
        provider_options = {
            "host": f"{parsed.scheme}://{hostname}",
            "port": parsed.port or self._port or 11434, "model": model, "strict": True,
        }
        if self.typed_inference:
            provider_options["host"] += parsed.path.rstrip("/")
        else:
            provider_options["timeout"] = timeout
        provider = OllamaProvider(**provider_options)
        # The typed validator must see every original field before inference.
        # Legacy conversion remains isolated for the published 1.4.9 path.
        converted = (messages if self.typed_inference else
                     [Message(role=m["role"], content=m["content"]) for m in messages])
        return provider, converted, settings

    def stream_text(self, *, model, messages, options=None):
        """Yield strict native fragments; close the provider iterator on cancellation."""
        if self.typed_inference:
            raise NotImplementedError("Typed streaming is not enabled in this integration")
        provider, converted, settings = self._prepare(model, messages, options)
        yield from provider.stream(converted, settings=settings)

    def chat(self, *, model, messages, options=None, stream=False):
        """Return typed metadata when selected; legacy callers retain dictionaries."""
        self._last_response = None
        if self.typed_inference:
            if stream:
                raise NotImplementedError("Typed streaming is not enabled in this integration")
            provider, converted, settings = self._prepare(model, messages, options)
            response = ModelitoClient(provider=provider).chat(
                converted, settings=settings, options=self._chat_options,
            )
            if not isinstance(response, Response):
                raise TypeError("Typed Modelito inference did not return a Response")
            if self.capture_diagnostics:
                self._last_response = response
            return response
        if stream:
            text = "".join(self.stream_text(model=model, messages=messages, options=options))
        else:
            provider, converted, settings = self._prepare(model, messages, options)
            text = provider.summarize(converted, settings=settings)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Ollama returned no textual completion")
        return {"message": {"content": text}, "response": text}
