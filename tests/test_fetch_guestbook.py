"""Dataverse guestbook identity comes from the environment, never from committed source.

The repository is intended to go public, so neither fetch script may carry a personal name or e-mail.
These tests load both scripts as modules (they are not importable as a package) and exercise the payload
builder directly. No network, no raw data, no environment leakage into committed files.
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"fetch_{name}", SCRIPTS / f"fetch_{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=["emarc", "esmi"])
def fetch_module(request):
    return _load(request.param)


def _clear(monkeypatch):
    for var in (
        "DTG_GUESTBOOK_NAME",
        "DTG_GUESTBOOK_EMAIL",
        "DTG_GUESTBOOK_INSTITUTION",
        "DTG_GUESTBOOK_POSITION",
    ):
        monkeypatch.delenv(var, raising=False)


def test_missing_name_fails_with_a_clear_message_and_no_request(monkeypatch, fetch_module):
    _clear(monkeypatch)
    with pytest.raises(RuntimeError, match="DTG_GUESTBOOK_NAME"):
        fetch_module.guestbook_response()


def test_blank_name_is_rejected_like_missing(monkeypatch, fetch_module):
    _clear(monkeypatch)
    monkeypatch.setenv("DTG_GUESTBOOK_NAME", "   ")
    with pytest.raises(RuntimeError, match="DTG_GUESTBOOK_NAME"):
        fetch_module.guestbook_response()


def test_identity_comes_from_the_environment(monkeypatch, fetch_module):
    _clear(monkeypatch)
    monkeypatch.setenv("DTG_GUESTBOOK_NAME", "A Person")
    monkeypatch.setenv("DTG_GUESTBOOK_EMAIL", "person@example.org")
    payload = fetch_module.guestbook_response()["guestbookResponse"]
    assert payload["name"] == "A Person"
    assert payload["email"] == "person@example.org"
    assert payload["institution"] == fetch_module.DEFAULT_INSTITUTION
    assert payload["position"] == fetch_module.DEFAULT_POSITION


def test_email_is_optional(monkeypatch, fetch_module):
    _clear(monkeypatch)
    monkeypatch.setenv("DTG_GUESTBOOK_NAME", "A Person")
    assert fetch_module.guestbook_response()["guestbookResponse"]["email"] == ""


def test_institution_and_position_can_be_overridden(monkeypatch, fetch_module):
    _clear(monkeypatch)
    monkeypatch.setenv("DTG_GUESTBOOK_NAME", "A Person")
    monkeypatch.setenv("DTG_GUESTBOOK_INSTITUTION", "Some Institution")
    monkeypatch.setenv("DTG_GUESTBOOK_POSITION", "Researcher")
    payload = fetch_module.guestbook_response()["guestbookResponse"]
    assert payload["institution"] == "Some Institution"
    assert payload["position"] == "Researcher"


def test_guestbook_answer_ids_match_each_dataverse_guestbook():
    # eMARC guestbook 420 uses custom question 371; the ESMI guestbook 251 uses question 182.
    assert _load("emarc").GUESTBOOK_QUESTION_ID == 371
    assert _load("esmi").GUESTBOOK_QUESTION_ID == 182


def test_the_payload_answers_the_custom_question(monkeypatch, fetch_module):
    _clear(monkeypatch)
    monkeypatch.setenv("DTG_GUESTBOOK_NAME", "A Person")
    answers = fetch_module.guestbook_response()["guestbookResponse"]["answers"]
    assert len(answers) == 1
    assert answers[0]["id"] == fetch_module.GUESTBOOK_QUESTION_ID
    assert answers[0]["value"].strip()


def test_no_personal_address_is_committed_in_either_script():
    """The regression this guards: a real address must never come back into tracked source."""
    for name in ("fetch_emarc.py", "fetch_esmi.py"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "@gmail.com" not in text.lower()
        assert "DTG_GUESTBOOK_NAME" in text
