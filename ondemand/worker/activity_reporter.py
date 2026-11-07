"""
Activity Reporter — sends step updates directly to the portal via webhook.

Unlike WorkflowReporter (which stores state for Temporal queries), this
sends each update immediately to the portal webhook. The portal writes
to DB and broadcasts via SSE — no polling needed.

Usage inside an activity:

    from ondemand.worker.activity_reporter import report

    @activity.defn
    async def my_activity():
        report.step_started("extract", "Extrair Dados", parent="process")
        # ... do work ...
        report.record("extract", "INV-001", "success", "Extracted OK")
        report.step_completed("extract")

All methods are no-ops when there is no run context (local runs).
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from enum import Enum
import atexit
import threading
from typing import Any, Dict, List, Optional
from ondemand.shared.run_context import current_webhook_url


class StepStatus(str, Enum):
    """Step statuses accepted by the STEP_REPORT webhook."""
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    WARNING = "WARNING"
    SKIPPED = "SKIPPED"

logger = logging.getLogger("ondemand.worker.activity_reporter")

_WEBHOOK_TIMEOUT = 5.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# One client for the process, not one per call.
#
# This used to open `httpx.Client()` inside every _post(), which means a fresh
# TCP connection and a full TLS handshake for every single step transition and
# every record. A demo run posts ~55 of them (9 step calls per company plus one
# record per invoice per substep), so it was paying ~55 handshakes to reach the
# same host. Keep-alive collapses that to one.
#
# httpx.Client is safe to share across threads, which matters because sync
# activities run in the worker's thread pool.
_client_lock = threading.Lock()
_client: "Optional[Any]" = None


def _get_client():
    """Lazily build the shared client. Returns None if httpx is unavailable."""
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            try:
                import httpx
            except Exception as e:  # pragma: no cover
                logger.debug(f"httpx unavailable, step reports disabled: {e}")
                return None
            _client = httpx.Client(
                timeout=_WEBHOOK_TIMEOUT,
                # Small pool: a worker talks to exactly one API host.
                limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
            )
            atexit.register(_close_client)
    return _client


def _close_client() -> None:
    """Release the pool at interpreter exit so sockets are not left dangling."""
    global _client
    with _client_lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:
                pass
            _client = None


def _post(payload: dict) -> bool:
    """POST to the webhook. Returns True on success, False on failure."""
    webhook_url = current_webhook_url()
    if not webhook_url:
        return False

    client = _get_client()
    if client is None:
        return False

    try:
        from ondemand.shared.webhook_auth import webhook_headers
        response = client.post(webhook_url, json=payload, headers=webhook_headers())
        return response.status_code == 200
    except Exception as e:
        # A dropped keep-alive connection surfaces here. httpx re-dials on the
        # next call, so one lost report does not poison the rest of the run.
        logger.debug(f"Webhook POST failed: {e}")
        return False


#: Upper bound on a step's error message, in characters.
_MAX_ERROR_CHARS = 4000


def _step_report(
    step_id: str,
    step_name: str,
    status: str,
    parent_step_id: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    duration_ms: Optional[int] = None,
    record: Optional[dict] = None,
    records: Optional[list] = None,
    summary: Optional[str] = None,
    error_message: Optional[str] = None,
) -> bool:
    """Send a STEP_REPORT to the webhook."""
    step_report: Dict[str, Any] = {
        "step_id": step_id,
        "step_name": step_name,
        "step_status": status,
    }

    if parent_step_id:
        step_report["parent_step_id"] = parent_step_id
    if start_time:
        step_report["start_time"] = start_time
    if end_time:
        step_report["end_time"] = end_time
    if duration_ms is not None:
        step_report["duration_in_ms"] = duration_ms
    if record:
        step_report["record"] = record
    if records:
        # Plural: a whole step's worth of records in one request. The API
        # accepts either; `record` stays for older robots.
        step_report["records"] = records
    if summary:
        # One line the portal shows beside the step, in place of its generic
        # "N registro(s)" fallback.
        step_report["summary"] = summary
    if error_message:
        # Why the step failed. Named after the column it fills,
        # step_runs.error_message, which the portal shows on the failed step.
        # Capped: a robot passing a whole traceback should not ship megabytes
        # per report, and the head of it is the part anyone reads.
        error_message = str(error_message).strip()
        if len(error_message) > _MAX_ERROR_CHARS:
            error_message = error_message[: _MAX_ERROR_CHARS - 1] + "\u2026"
        if error_message:
            step_report["error_message"] = error_message

    return _post({
        "client": "ondemand-python",
        "version": "2.0.0",
        "action": "STEP_REPORT",
        "payload": {
            "step_report": step_report,
        },
    })


#: Upper bound on the serialized metrics object. The portal renders it as a
#: small panel, not a data warehouse; a robot pushing more than this is almost
#: certainly leaking raw rows into what should be an aggregate.
_MAX_METRICS_BYTES = 16 * 1024


def _run_report(
    records_processed: Optional[int] = None,
    metrics: Optional[Dict[str, Any]] = None,
) -> bool:
    """Send a RUN_REPORT (run-level result) to the webhook.

    The portal stores this on ``process_runs.outputs.metrics`` and renders it
    generically — it never hardcodes anything per automation. Keyed to the run
    automatically via the workflow-id-scoped webhook URL.
    """
    run_report: Dict[str, Any] = {}
    if records_processed is not None:
        run_report["records_processed"] = int(records_processed)

    if metrics:
        # Validate here rather than let a bad blob fail silently at the webhook.
        try:
            encoded = json.dumps(metrics, ensure_ascii=False)
        except (TypeError, ValueError) as e:
            logger.warning(f"run_summary metrics not JSON-serializable, dropped: {e}")
            metrics = None
        else:
            if len(encoded.encode("utf-8")) > _MAX_METRICS_BYTES:
                logger.warning(
                    "run_summary metrics over %d bytes, dropped — send an "
                    "aggregate, not raw rows.", _MAX_METRICS_BYTES
                )
                metrics = None
        if metrics:
            run_report["metrics"] = metrics

    if not run_report:
        return False

    return _post({
        "client": "ondemand-python",
        "version": "2.0.0",
        "action": "RUN_REPORT",
        "payload": {
            "run_report": run_report,
        },
    })


class ActivityReporter:
    """
    Sends step updates directly to the portal via webhook.

    Step transitions fire immediately — they are what the portal shows live.
    Records are buffered per step and sent together, because they are not.

    Why the split: a step going running -> completed is progress somebody is
    watching. A record is an audit line for one processed item; nobody reads
    them one at a time while the robot runs, and they were half the traffic.
    Measured 2026-08-29 on one demo run: 55 STEP_REPORT posts, of which 28 were
    step transitions and 27 were individual records.

    Records flush when the step reaches a terminal state, and every
    RECORD_BATCH_SIZE before that so a worker killed mid-step loses at most
    that many rather than all of them.
    """

    #: Records held before forcing a send. Bounds what a killed pod can lose.
    RECORD_BATCH_SIZE = 50

    def __init__(self) -> None:
        # step_id -> records awaiting a send. Process-local, which is correct:
        # one worker owns a step for its duration.
        self._records: Dict[str, list] = {}
        # step_id -> monotonic start, so a step reports its own duration_in_ms
        # instead of the portal inferring it from timestamps (which is off by the
        # clock skew between the pod and the DB, and empty when a step reports no
        # start). Monotonic, so it is immune to wall-clock adjustments mid-run.
        self._step_starts: Dict[str, float] = {}

    def _pop_duration_ms(self, step_id: str) -> Optional[int]:
        """Elapsed ms since step_started for this step, if we saw its start."""
        start = self._step_starts.pop(step_id, None)
        if start is None:
            return None
        return max(0, int((time.monotonic() - start) * 1000))

    def step_started(
        self,
        step_id: str,
        name: str,
        parent: Optional[str] = None,
    ) -> None:
        """Report a step as started (running)."""
        self._step_starts[step_id] = time.monotonic()
        _step_report(
            step_id=step_id,
            step_name=name,
            status=StepStatus.RUNNING,
            parent_step_id=parent,
            start_time=_now(),
        )

    def step_completed(
        self,
        step_id: str,
        name: str = "",
        parent: Optional[str] = None,
        summary: Optional[str] = None,
    ) -> None:
        """
        Report a step as completed.

        Args:
            summary: Optional one-line result shown beside the step in the
                portal, e.g. "3 notas · R$ 4.500,00" or "1 nota com alertas".
                Without it the portal can only show "N registro(s)", since a
                record count is all it actually knows. Keep it short — it sits
                on a single row next to the duration.
        """
        # Before the transition, so the API has every record by the time the
        # step is marked done: the portal reads them together.
        self.flush_records(step_id)
        _step_report(
            step_id=step_id,
            step_name=name or step_id,
            status=StepStatus.SUCCEEDED,
            parent_step_id=parent,
            end_time=_now(),
            duration_ms=self._pop_duration_ms(step_id),
            summary=summary,
        )

    def step_failed(
        self,
        step_id: str,
        name: str = "",
        error: str = "",
        parent: Optional[str] = None,
    ) -> None:
        """
        Report a step as failed.

        Args:
            error: Why it failed, shown on the failed step in the portal
                (sent as ``error_message``, stored in
                ``step_runs.error_message``). Up to 1.20.0 this argument was
                accepted and never sent. Long messages are cut at 4000
                characters.
        """
        # Flushed on failure too: the records processed before the error are
        # exactly what someone debugging it needs.
        self.flush_records(step_id)
        _step_report(
            step_id=step_id,
            step_name=name or step_id,
            status=StepStatus.FAILED,
            parent_step_id=parent,
            end_time=_now(),
            duration_ms=self._pop_duration_ms(step_id),
            error_message=error or None,
        )

    def step_warning(
        self,
        step_id: str,
        name: str = "",
        parent: Optional[str] = None,
        summary: Optional[str] = None,
    ) -> None:
        """
        Report a step as completed with warnings.

        Args:
            summary: Optional one-line result shown beside the step, e.g.
                "1 nota com alertas". See step_completed.
        """
        # Flushed like completed and failed. Without it a step that ended with
        # warnings never sent its records, so the portal had no list to open for
        # exactly the steps whose records someone needs to read.
        self.flush_records(step_id)
        _step_report(
            step_id=step_id,
            step_name=name or step_id,
            status=StepStatus.WARNING,
            parent_step_id=parent,
            end_time=_now(),
            duration_ms=self._pop_duration_ms(step_id),
            summary=summary,
        )

    def step_skipped(
        self,
        step_id: str,
        name: str = "",
        parent: Optional[str] = None,
    ) -> None:
        """Report a step as skipped."""
        self.flush_records(step_id)
        _step_report(
            step_id=step_id,
            step_name=name or step_id,
            status=StepStatus.SKIPPED,
            parent_step_id=parent,
        )

    def record(
        self,
        step_id: str,
        record_id: str,
        status: str,
        message: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Buffer a record for a step. Sent when the step ends, or every
        RECORD_BATCH_SIZE, whichever comes first."""
        buffered = self._records.setdefault(step_id, [])
        buffered.append(
            {
                "id": record_id,
                "status": status,
                "message": message,
                "metadata": metadata or {},
            }
        )
        if len(buffered) >= self.RECORD_BATCH_SIZE:
            self.flush_records(step_id)

    def flush_records(self, step_id: str) -> None:
        """Send everything buffered for a step, if anything is."""
        buffered = self._records.pop(step_id, None)
        if not buffered:
            return
        _step_report(
            step_id=step_id,
            step_name=step_id,
            status=StepStatus.RUNNING,  # the step's own transition is a separate report
            records=buffered,
        )

    def run_summary(
        self,
        *,
        records_processed: Optional[int] = None,
        kpis: Optional[List[Dict[str, Any]]] = None,
        charts: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Report the run's aggregate result to the portal.

        This is what fills the "Resumo do trabalho" panel on the run screen and
        feeds the agent's fleet numbers. The robot decides what is meaningful for
        its automation; the portal draws whatever it is sent, so nothing here is
        specific to one robot.

        Args:
            records_processed: The count of business items this run handled
                (e.g. transactions, documents). This is the reliable source for
                the portal's "registros processados" — set it explicitly rather
                than relying on the count of ``record()`` calls.
            kpis: Headline numbers, each a dict::

                    {"key": "conciliados", "label": "Conciliados",
                     "value": 183, "format": "count", "tone": "ok"}

                ``format`` is one of ``count|percent|currency|duration``;
                ``tone`` (optional) is ``ok|warn|danger|info|pending``.
            charts: Small charts, each a dict::

                    {"key": "confianca", "label": "Confiança da classificação",
                     "type": "donut",
                     "series": [{"label": "Alta", "value": 183, "tone": "ok"},
                                {"label": "Baixa", "value": 15, "tone": "danger"}]}

                ``type`` is one of ``donut|bar``.

        Call once, typically at the end of the run. A no-op on local runs.
        """
        metrics: Dict[str, Any] = {}
        if kpis:
            metrics["kpis"] = kpis
        if charts:
            metrics["charts"] = charts
        _run_report(
            records_processed=records_processed,
            metrics=metrics or None,
        )


# Singleton instance — import and use directly
report = ActivityReporter()
