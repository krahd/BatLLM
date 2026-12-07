"""Offline rejection checks for the explicitly gated native pair harness."""
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

HARNESS = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                              "tools" / "check_native_candidate_consumer.py"))
verify_response = HARNESS["verify_response"]
AcceptanceFailure = HARNESS["AcceptanceFailure"]


def response(**changes):
    fields = dict(status="completed", model="test:latest", text=" M ",
                  answer_parts=(SimpleNamespace(text=" M "),),
                  reasoning_status="available", reasoning_text="B",
                  raw=None, continuation=None)
    fields.update(changes)
    return SimpleNamespace(**fields)


def test_native_pair_compares_exact_research_and_trimmed_desktop():
    verify_response(response(), "M", "test:latest", trim=True)
    verify_response(response(), " M ", "test:latest", trim=False)
    with pytest.raises(AcceptanceFailure, match="consumer_answer_mismatch"):
        verify_response(response(), "M", "test:latest", trim=False)
    with pytest.raises(AcceptanceFailure, match="consumer_answer_mismatch"):
        verify_response(response(), "B", "test:latest", trim=True)


@pytest.mark.parametrize("changes,code", [
    ({"status": "incomplete"}, "response_not_completed"),
    ({"model": "other"}, "wrong_response_model"),
    ({"reasoning_status": "not_returned"}, "reasoning_not_observed"),
    ({"reasoning_text": ""}, "reasoning_not_observed"),
    ({"answer_parts": ()}, "answer_parts_mismatch"),
    ({"raw": {}}, "unexpected_retention"),
    ({"continuation": "opaque"}, "unexpected_retention"),
])
def test_native_pair_refuses_unverified_response(changes, code):
    with pytest.raises(AcceptanceFailure, match=code):
        verify_response(response(**changes), "M", "test:latest", trim=True)


def test_native_pair_requires_fresh_exact_archive_destination(tmp_path):
    destination = tmp_path / "ollama-linux-amd64.tar.zst"
    check = HARNESS["fresh_archive_destination"]
    assert check(destination, tmp_path) == destination
    for invalid in (Path(destination.name), tmp_path / "other.tar.zst",
                    tmp_path.parent / destination.name):
        with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
            check(invalid, tmp_path)
    destination.write_bytes(b"existing")
    with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
        check(destination, tmp_path)


def test_native_pair_refuses_dangling_archive_symlink(tmp_path):
    destination = tmp_path / "ollama-linux-amd64.tar.zst"
    try:
        destination.symlink_to(tmp_path / "missing")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(AcceptanceFailure, match="unexpected_archive_destination"):
        HARNESS["fresh_archive_destination"](destination, tmp_path)


@pytest.mark.parametrize("code,expected", [
    ("release_metadata", "release_metadata"),
    ("distribution_digest", "distribution_digest"),
    ("timeout", "timeout"),
    ("cancelled", "cancelled"),
    ("unrecognised private content", "unknown"),
    (["unhashable"], "unknown"),
    (None, "unknown"),
])
def test_distribution_diagnostic_contains_only_allowlisted_code(code, expected):
    error = SimpleNamespace(code=code, message="private response body")
    assert HARNESS["distribution_failure_code"](error) == expected
