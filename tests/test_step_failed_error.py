"""step_failed(error=...) sends the error to the API.

Up to 1.20.0 the argument was accepted and dropped: _step_report had no field
for it, so step_runs.error_message stayed empty and the portal showed a failed
step with no reason.
"""

import pytest

from ondemand.worker import activity_reporter as ar


@pytest.fixture
def posted(monkeypatch):
    calls = []
    monkeypatch.setattr(ar, "_post", lambda payload: calls.append(payload) or True)
    return calls


def _step_reports(posted):
    return [p["payload"]["step_report"] for p in posted if p["action"] == "STEP_REPORT"]


def test_step_failed_sends_error_message(posted):
    r = ar.ActivityReporter()
    r.step_started("extract", "Extrair Dados")
    r.step_failed("extract", "Extrair Dados", error="Portal da prefeitura fora do ar (HTTP 503)")

    failed = _step_reports(posted)[-1]
    assert failed["step_status"] == "FAILED"
    assert failed["error_message"] == "Portal da prefeitura fora do ar (HTTP 503)"


def test_step_failed_without_error_sends_no_field(posted):
    r = ar.ActivityReporter()
    r.step_failed("extract", error="   ")

    failed = _step_reports(posted)[-1]
    assert failed["step_status"] == "FAILED"
    assert "error_message" not in failed


def test_long_error_is_capped(posted):
    r = ar.ActivityReporter()
    r.step_failed("extract", error="x" * 10_000)

    msg = _step_reports(posted)[-1]["error_message"]
    assert len(msg) == ar._MAX_ERROR_CHARS
    assert msg.endswith("…")


@pytest.mark.parametrize("end", ["step_completed", "step_warning", "step_skipped"])
def test_other_endings_send_no_error(posted, end):
    r = ar.ActivityReporter()
    getattr(r, end)("extract", "Extrair Dados")
    assert "error_message" not in _step_reports(posted)[-1]
