"""Only a sibling bundled helper may serve frozen GUI operations."""
import sys

from util import paths


def test_frozen_helper_resolves_only_packaged_sibling(tmp_path, monkeypatch):
    for platform, executable in (
        ("linux", tmp_path / "apps/BatLLM/BatLLM"),
        ("win32", tmp_path / "apps/BatLLM/BatLLM.exe"),
        ("darwin", tmp_path / "apps/BatLLM.app/Contents/MacOS/BatLLM"),
    ):
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.touch()
        helper = tmp_path / "apps/BatLLM-Helper" / (
            "BatLLM-Helper.exe" if platform.startswith("win") else "BatLLM-Helper"
        )
        helper.parent.mkdir(parents=True, exist_ok=True)
        helper.touch()
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(sys, "executable", str(executable))
        assert paths.frozen_helper_executable() == helper.resolve()
        helper.unlink()
        assert paths.frozen_helper_executable() is None


def test_frozen_helper_rejects_other_executables_and_symlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "foreign/other"))
    assert paths.frozen_helper_executable() is None
    game = tmp_path / "apps/BatLLM/BatLLM"
    helper = tmp_path / "apps/BatLLM-Helper/BatLLM-Helper"
    game.parent.mkdir(parents=True)
    helper.parent.mkdir(parents=True)
    game.touch()
    helper.symlink_to(game)
    monkeypatch.setattr(sys, "executable", str(game))
    assert paths.frozen_helper_executable() is None


def test_frozen_helper_rejects_redirected_parent_directory(tmp_path, monkeypatch):
    game = tmp_path / "apps/BatLLM/BatLLM"
    game.parent.mkdir(parents=True)
    game.touch()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "BatLLM-Helper").touch()
    (game.parent.parent / "BatLLM-Helper").symlink_to(
        foreign, target_is_directory=True,
    )
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", str(game))
    assert paths.frozen_helper_executable() is None


def test_source_mode_does_not_require_frozen_helper(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert paths.frozen_helper_executable() is None



def test_frozen_screen_uses_console_helper_without_python_fallback(monkeypatch, tmp_path):
    import subprocess
    from view import ollama_config_screen
    from util import ollama_helper

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    helper = tmp_path / "BatLLM-Helper"
    helper.touch()
    monkeypatch.setattr(ollama_helper, "frozen_helper_executable", lambda: helper)
    observed = []

    def fake_run(command, **kwargs):
        observed.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr(ollama_helper.subprocess, "run", fake_run)
    monkeypatch.setenv("PYTHONPATH", "foreign")
    result = ollama_config_screen.OllamaConfigScreen._run_ollama_helper(
        None, "start", "--warmup-timeout", "12",
    )
    assert result.returncode == 0
    assert observed[0][0] == [str(helper), "start", "--warmup-timeout", "12"]
    assert "PYTHONPATH" not in observed[0][1]["env"]
    observed.clear()
    monkeypatch.setattr(ollama_helper, "frozen_helper_executable", lambda: None)
    failed = ollama_config_screen.OllamaConfigScreen._run_ollama_helper(None, "stop")
    assert failed.returncode != 0 and not observed


def test_source_screen_keeps_original_python_helper(monkeypatch):
    import subprocess
    from view import ollama_config_screen
    from util import ollama_helper

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    calls = []
    monkeypatch.setattr(
        ollama_helper.subprocess, "run",
        lambda command, **kwargs: calls.append(command) or
        subprocess.CompletedProcess(command, 0, "", ""),
    )
    ollama_config_screen.OllamaConfigScreen._run_ollama_helper(None, "start")
    assert calls == [[sys.executable, "-m", "llm.service", "start"]]
