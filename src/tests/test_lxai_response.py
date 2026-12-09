"""The canonical LXAI runner accepts the native Ollama reply used by the study."""

import io
from pathlib import Path


def test_direct_ollama_trial_preserves_text_and_metadata(monkeypatch):
    study = Path(__file__).resolve().parents[2] / "research" / "lxai2026"
    monkeypatch.syspath_prepend(str(study))
    import direct_ollama_client
    import run_experiment

    reply = b'{"done":true,"message":{"role":"assistant","content":" M "},"eval_count":2}'
    monkeypatch.setattr(direct_ollama_client, "urlopen", lambda *_args, **_kwargs: io.BytesIO(reply))
    client = direct_ollama_client.DirectOllamaChatClient()
    _, cases = run_experiment.load_suite(study / "suite_decision_complexity.json")
    answer, _, error = run_experiment.invoke(client, "fixture", cases[0], "en", {})
    assert error is None
    assert answer == " M "
    native = client.chat(model="fixture", messages=[], options={})
    assert native["eval_count"] == 2
