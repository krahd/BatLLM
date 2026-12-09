"""OpenAI settings for the desktop process. Only the model and provider are preferences."""
from dataclasses import dataclass, field
import re
from urllib.parse import quote

import requests
from modelito.openai_responses import responses_http_error_code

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
                                       max_output_tokens=OUTPUT_TOKENS, consent=consent,
                                       single_request=True)


_CODE_DETAILS = {
    "rate_limit_exceeded": "Temporary rate limit. Wait before sending another request.",
    "rate_limit_error": "Temporary rate limit. Wait before sending another request.",
    "slow_down": "Requests are arriving too quickly. Reduce the request rate.",
    "insufficient_quota": "Quota exhausted. Check available credits and spending limits.",
    "credit_balance_exhausted": "Prepaid credits are exhausted. Check your credit balance.",
    "billing_hard_limit_reached": "The billing spending limit was reached.",
    "organization_spend_limit_exceeded": "The organisation spending limit was reached.",
    "project_spend_limit_exceeded": "The project spending limit was reached.",
    "api_key_spend_limit_exceeded": "The API key spending limit was reached.",
    "organization_usage_limit_exceeded": "The organisation usage limit was reached.",
    "invalid_api_key": "Access denied. Check your API key.",
    "insufficient_permissions": "Access denied. Check this key’s permissions.",
    "model_not_found": "Check the model ID and your project’s access.",
    "invalid_request_error": "OpenAI rejected the request parameters.",
    "context_length_exceeded": "The conversation exceeded this model’s context limit.",
    "server_error": "OpenAI reported a server error.",
    "server_is_overloaded": "OpenAI is temporarily overloaded. Try again later.",
}
_STATUS_DETAILS = {
    401: "Access denied. Check your API key.",
    402: "Check billing for your OpenAI project.",
    403: "Access denied. Check this key’s permissions.",
    404: "Check the model ID and your project’s access.",
    429: "OpenAI did not identify which limit was reached.",
}


def openai_error_message(status: int | None, code: str | None) -> str:
    """Format observed status and recognised categories for display and session history."""
    parts = []
    if type(status) is int and 100 <= status <= 599:
        parts.append(f"HTTP {status}")
    else:
        status = None
    if isinstance(code, str) and code in _CODE_DETAILS:
        parts.append(code)
        detail = _CODE_DETAILS[code]
    else:
        detail = _STATUS_DETAILS.get(status, "The request failed.")
    context = f" ({', '.join(parts)})" if parts else ""
    return f"OpenAI{context}. {detail}"


def _model_access_error(response) -> str:
    body = bytearray()
    try:
        for chunk in response.iter_content(chunk_size=4096):
            if len(body) + len(chunk) > 8192:
                break
            body.extend(chunk)
        else:
            return openai_error_message(response.status_code, responses_http_error_code(bytes(body)))
    except requests.RequestException:
        pass
    return openai_error_message(response.status_code, None)


def check_model_access(model: str, api_key: str) -> str:
    """Check model metadata at the official origin without generating a response."""
    validate_fields(model, api_key)
    url = "https://api.openai.com/v1/models/" + quote(model, safe="")
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(url, headers={"Authorization": "Bearer " + api_key},
                             allow_redirects=False, timeout=10, stream=True) as response:
                if response.status_code != 200:
                    return _model_access_error(response)
                if response.json().get("id") == model:
                    return "Connected. Your key can access this model."
                return "OpenAI returned a different model ID. Check the model field."
    except (requests.RequestException, ValueError, AttributeError):
        return "Could not verify model access. Check your connection and try again."
