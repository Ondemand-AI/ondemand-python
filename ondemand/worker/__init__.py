"""
Ondemand Worker SDK: the Temporal worker every robot runs on GKE.

Usage:
    from temporalio import activity, workflow
    from ondemand.worker import OndemandWorker, WorkflowInput, report

    @activity.defn
    def extract(input: WorkflowInput) -> dict:
        report.step_started("extract", "Extrair Dados")
        ...  # do the work; logging.getLogger(...) lines reach the portal console
        report.step_completed("extract", summary="3 notas")
        return {"count": 3}

    @workflow.defn
    class MyWorkflow:
        @workflow.run
        async def run(self, input: WorkflowInput) -> dict:
            ...  # workflow.execute_activity(extract, input, ...)

    if __name__ == "__main__":
        worker = OndemandWorker()
        worker.register_workflow(MyWorkflow)
        worker.register_activity(extract)
        worker.run()

Step progress goes to the portal through ``report`` (activity_reporter.py),
files through ``ondemand.shared.artifacts`` / ``r2_storage``.

Environment variables:
    TEMPORAL_ADDRESS: Temporal server address (e.g., temporal.ondemand-ai.com.br:7233)
    TEMPORAL_NAMESPACE: Temporal namespace (org code, e.g., "gse")
    TEMPORAL_QUEUE: Task queue name (process code, e.g., "conciliacao")
    ONDEMAND_APP_URL: API base URL for webhook callbacks
    ONDEMAND_WEBHOOK_SECRET: shared secret for webhook auth, sent by every
        sender as `Authorization: Bearer`. Omitted when unset, so local runs work.
"""

from .base import OndemandWorker
from .reporter import WorkflowReporter
from .logging import setup_logging, get_collected_logs, get_and_clear_logs
from .activity_reporter import report, ActivityReporter

from ondemand.worker.input import WorkflowInput
from ondemand.worker.training import (
    TrainingWorkflow,
    TrainingInput,
    TrainingResult,
    run_training_job,
    training_activities,
)

__all__ = [
    "OndemandWorker",
    "WorkflowInput",
    "WorkflowReporter",
    "setup_logging",
    "get_collected_logs",
    "get_and_clear_logs",
    "report",
    "ActivityReporter",
    # Generic training workflow (shared)
    "TrainingWorkflow",
    "TrainingInput",
    "TrainingResult",
    "run_training_job",
    "training_activities",
]
