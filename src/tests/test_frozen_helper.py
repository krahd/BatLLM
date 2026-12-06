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


def test_source_mode_does_not_require_frozen_helper(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert paths.frozen_helper_executable() is None
