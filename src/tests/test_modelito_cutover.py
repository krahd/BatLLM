"""Check ordinary local entry points and prevent removed runtime paths returning."""
import ast
from pathlib import Path

import pytest

from llm import service
from llm.endpoint import runtime_backend


@pytest.mark.parametrize("component", [
    "INFERENCE", "DOWNLOAD", "READINESS", "LIFECYCLE", "INSTALLATION", "MODEL_OPERATIONS",
])
def test_no_selector_is_needed_and_obsolete_selection_fails(monkeypatch, component):
    name = f"BATLLM_{component}_BACKEND"
    monkeypatch.delenv(name, raising=False)
    assert runtime_backend(name) == "modelito"
    with pytest.raises(ValueError, match=name):
        runtime_backend(name, "legacy")
    monkeypatch.setenv(name, "legacy")
    with pytest.raises(ValueError, match=name):
        runtime_backend(name, "modelito")


@pytest.mark.parametrize("model,size,seconds", [
    ("smollm2:latest", "1.7B", 50), ("llama-2-70b", "70B", 210), ("qwen3:30b", "30B", 150),
])
def test_application_catalogue_preserves_historical_timeouts(model, size, seconds):
    assert service.estimate_remote_model_timeout_details(model, size_label=size)[0] == seconds


def test_production_imports_and_calls_exclude_retired_paths():
    root = Path(__file__).resolve().parents[2]
    paths = [path for path in (root / "src").rglob("*.py") if "tests" not in path.relative_to(root).parts]
    paths += list(root.glob("run_*.py"))
    paths.append(root / "src/tests/conversation_cli.py")  # compatibility import
    retired_calls = {
        "summarize", "stream_text", "inspect_service_state", "_management_client",
        "_legacy_download_model_progress", "preload_model", "list_local_models",
    }
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                assert all(name.split(".")[0] not in {"ollama", "httpx", "httpcore"} for name in names), path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "list_local_models" and path.name == "configurator.py":
                    continue  # Application facade returns only inspected local-eligible models.
                assert node.func.attr not in retired_calls, (path, node.lineno, node.func.attr)
