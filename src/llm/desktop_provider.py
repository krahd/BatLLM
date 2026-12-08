"""OpenAI settings for the desktop process. Only the model and provider are preferences."""
from dataclasses import dataclass, field
import re
from urllib.parse import quote

import requests

from llm.chat import Client


@dataclass
class DesktopCredentials:
    """Private in-memory credential entered or explicitly loaded by the player."""

    api_key: str = field(default="", repr=False)


credentials = DesktopCredentials()
OUTPUT_TOKENS = 256
TIMEOUT = 45


def validate_fields(model: str, api_key: str) -> None:
    """Validate input before using a credential or persisting a model ID."""
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", model):
        raise ValueError("Enter an OpenAI model ID.")
    if not api_key or any(not 33 <= ord(c) <= 126 for c in api_key):
        raise ValueError("Enter a valid API key or load it from Keychain.")
    if model == api_key or model.startswith("sk-"):
        raise ValueError("Enter the model ID in the model field and the key in the masked field.")


def gameplay_client(model: str, api_key: str, *, consent: bool) -> Client:
    """Prepare the fixed hosted policy for a confirmed desktop move."""
    validate_fields(model, api_key)
    return Client.for_openai_responses(model=model, api_key=api_key, timeout=TIMEOUT,
                                       max_output_tokens=OUTPUT_TOKENS, consent=consent)


def check_model_access(model: str, api_key: str) -> str:
    """Check model metadata at the official origin without generating a response."""
    validate_fields(model, api_key)
    url = "https://api.openai.com/v1/models/" + quote(model, safe="")
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(url, headers={"Authorization": "Bearer " + api_key},
                             allow_redirects=False, timeout=10) as response:
                if response.status_code == 200 and response.json().get("id") == model:
                    return "Connected. Your key can access this model."
                if response.status_code in (401, 403):
                    return "Access denied. Check the API key and its model permissions."
                if response.status_code == 404:
                    return "Model unavailable. Check the model ID and your account access."
                return f"Model access could not be verified (HTTP {response.status_code})."
    except (requests.RequestException, ValueError, AttributeError):
        return "Could not verify model access. Check your connection and try again."
