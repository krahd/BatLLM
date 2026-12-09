"""Application inference policy for gameplay, research and the configurator."""
from __future__ import annotations

import threading
from urllib.parse import urlsplit

from modelito import ChatOptions, Client as ModelitoClient, OllamaProvider, Response

from llm.endpoint import runtime_backend, runtime_endpoint


class ModelResponseNotExecutable(RuntimeError):
    """A typed provider result does not contain an eligible completed answer."""

    def __init__(self, status: str):
        self.status = status
        super().__init__(f"Model response is not a completed answer (status={status}).")


def completed_answer_text(response: Response) -> str:
    """Apply BatLLM's command eligibility policy without changing answer text."""
    if not isinstance(response, Response):
        raise ModelResponseNotExecutable("invalid_response")
    status = response.status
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
        typed_inference: bool = True, capture_reasoning: bool = False,
        capture_diagnostics: bool = False, port: int | None = None,
    ):
        for name, value in (
            ("typed_inference", typed_inference),
            ("capture_reasoning", capture_reasoning),
            ("capture_diagnostics", capture_diagnostics),
        ):
            if type(value) is not bool:
                raise ValueError(f"{name} must be a boolean")
        runtime_backend("BATLLM_INFERENCE_BACKEND")
        if not typed_inference:
            raise ValueError("BatLLM requires typed Modelito inference.")
        self.host = host
        if port is not None and (type(port) is not int or not 1 <= port <= 65535):
            raise ValueError("Inference endpoint port must be an integer from 1 to 65535.")
        self._port = port
        self.timeout = 120.0 if timeout is None else timeout
        self._capture_diagnostics = capture_diagnostics
        self._last_response: Response | None = None
        self._chat_options = ChatOptions(capture_reasoning=capture_reasoning)
        self._hosted_client = None
        self._hosted_model = None
        self._hosted_budget = None
        self._hosted_timeout = None
        self._hosted_request_lock = None
        self._hosted_request_used = False

    @classmethod
    def for_openai_responses(
        cls, *, model: str, api_key: str, timeout: float,
        max_output_tokens: int, consent: bool, single_request: bool = False,
        capture_reasoning: bool = False, capture_diagnostics: bool = False,
    ) -> Client:
        """Explicit hosted Responses client; consent is never read from preferences.

        Consent covers sending the supplied conversation/game state to OpenAI,
        potential input/output charges, and provider retention despite store=False.
        Desktop callers select single_request for one approval per provider attempt;
        research callers retain their explicitly consented multi-play policy.
        """
        if type(single_request) is not bool:
            raise ValueError("single_request must be a boolean")
        if consent is not True:
            raise ValueError("Explicit hosted transmission and cost consent is required")
        if not isinstance(model, str) or not model or model != model.strip():
            raise ValueError("An explicit hosted model is required")
        if (not isinstance(api_key, str) or not api_key
                or any(not 33 <= ord(c) <= 126 for c in api_key)):
            raise ValueError("An explicit valid hosted API key is required")
        if (type(timeout) not in (int, float)
                or not 0 < timeout <= threading.TIMEOUT_MAX):
            raise ValueError("Hosted timeout must be finite and positive")
        if type(max_output_tokens) is not int or max_output_tokens <= 0:
            raise ValueError("An explicit positive output-token budget is required")
        try:
            from modelito import get_provider_capabilities
            if "typed_chat" not in get_provider_capabilities("openai-responses"):
                raise RuntimeError("Hosted typed Modelito capability unavailable")
        except (ImportError, KeyError, ValueError) as exc:
            raise RuntimeError("Hosted typed Modelito capability unavailable; no fallback") from exc
        client = cls(
            "https://api.openai.com", timeout=timeout, typed_inference=True,
            capture_reasoning=capture_reasoning, capture_diagnostics=capture_diagnostics,
        )
        client._hosted_client = ModelitoClient(
            "openai-responses", model=model, api_key=api_key, timeout=timeout,
        )
        client._hosted_model = model
        client._hosted_budget = max_output_tokens
        client._hosted_timeout = timeout
        if single_request:
            client._hosted_request_lock = threading.Lock()
        return client

    @property
    def hosted_invocation(self):
        """Fresh public provenance for the explicitly selected hosted route."""
        if self._hosted_client is None:
            return None
        return {
            "provider": "openai-responses",
            "endpoint": "https://api.openai.com/v1/responses",
            "model": self._hosted_model,
            "options": {"max_output_tokens": self._hosted_budget, "store": False,
                        "timeout": self._hosted_timeout},
            "max_attempts": 1,
        }

    def _hosted_chat(self, model, messages, options):
        expected = self.hosted_invocation["options"]
        if (model != self._hosted_model or not isinstance(options, dict)
                or options.keys() != expected.keys()
                or any(type(options[k]) is not type(v) or options[k] != v
                       for k, v in expected.items())):
            raise ValueError("Hosted invocation must match the explicitly consented model and settings")
        if self._hosted_request_lock is not None:
            with self._hosted_request_lock:
                if self._hosted_request_used:
                    raise RuntimeError("This OpenAI move approval has already been used.")
                # Consume before dispatch, including failures with ambiguous billing.
                self._hosted_request_used = True
        return self._hosted_client.chat(
            messages, settings={"max_output_tokens": self._hosted_budget, "store": False},
            options=self._chat_options,
        )

    @property
    def typed_inference(self) -> bool:
        """Whether the explicit typed contract was selected at construction."""
        return True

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
        if options is not None and not isinstance(options, dict):
            raise ValueError("Typed inference options must be a dictionary")
        settings = dict(options or {})
        settings.setdefault("timeout", self.timeout)
        port = self._port
        if port is None:
            # Direct clients may supply an endpoint with an embedded port.
            if not isinstance(self.host, str):
                raise ValueError("Invalid inference endpoint")
            parsed = urlsplit(self.host if "://" in self.host else f"http://{self.host}")
            port = parsed.port if parsed.port is not None else 11434
        endpoint = urlsplit(runtime_endpoint(self.host, port))
        hostname = endpoint.hostname
        if ":" in hostname:
            hostname = f"[{hostname}]"
        provider = OllamaProvider(host=f"{endpoint.scheme}://{hostname}{endpoint.path}",
                                  port=endpoint.port, model=model, strict=True)
        return provider, messages, settings

    def stream_events(self, *, model, messages, options=None):
        """Open a closeable local stream with separate provisional and terminal events."""
        self._last_response = None
        if self._hosted_client is not None:
            raise ValueError("Streaming requires a local provider.")
        provider, messages, settings = self._prepare(model, messages, options)
        return ModelitoClient(provider=provider).stream_events(
            messages, settings=settings, options=self._chat_options)

    def chat(self, *, model, messages, options=None, stream=False):
        """Return the typed response from one provider attempt."""
        self._last_response = None
        if stream:
            raise ValueError("Use stream_events for streamed inference.")
        if self._hosted_client is not None:
            response = self._hosted_chat(model, messages, options)
        else:
            provider, messages, settings = self._prepare(model, messages, options)
            response = ModelitoClient(provider=provider).chat(
                messages, settings=settings, options=self._chat_options)
        if not isinstance(response, Response):
            raise TypeError("Modelito inference did not return a Response")
        if self.capture_diagnostics:
            self._last_response = response
        return response
