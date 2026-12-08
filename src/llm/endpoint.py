"""Translate BatLLM's separate raw URL and port preferences for Modelito."""
import os
from urllib.parse import urlsplit

from modelito.ollama_service import endpoint_url


def runtime_backend(variable, explicit=None):
    """Reject retired backend selections before executing an operation."""
    configured = os.environ.get(variable, "modelito")
    if configured != "modelito" or explicit is not None and explicit != "modelito":
        raise ValueError(f"{variable} only supports 'modelito'. Remove the obsolete selection.")
    return "modelito"


def runtime_endpoint(url, port):
    """Validate the original components before URL parsing can discard evidence."""
    if (not isinstance(url, str) or not url or any(
            char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)):
        raise ValueError("Invalid endpoint URL or whitespace.")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Endpoint port must be an integer from 1 to 65535.")
    parsed = urlsplit(url if "://" in url else f"http://{url}")
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or "?" in url or "#" in url or "\\" in url or parsed.netloc.endswith(":")):
        raise ValueError("Invalid HTTP(S) endpoint, credentials, path or port.")
    if parsed.port not in (None, port):
        raise ValueError("Endpoint contains conflicting ports.")
    return endpoint_url(url, port, "")
