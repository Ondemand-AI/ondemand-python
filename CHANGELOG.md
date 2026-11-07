# Changelog

## [1.20.1] - 2026-11-07

### Fixed

- `report.step_failed(step_id, error=...)` now sends the error. The argument was
  accepted and dropped: the STEP_REPORT payload had no field for it, so
  `step_runs.error_message` stayed empty and the portal showed a failed step with no
  reason. It goes out as `step_report.error_message` (stripped, cut at 4000
  characters, omitted when empty). Additive: an API that does not read the field
  ignores it.
- Python 3.9: `import ondemand.worker` raised TypeError, because
  `worker/reporter.py` still had a `str | None` annotation (1.20.0 fixed only
  `import ondemand`). Past that, `OndemandWorker()` crashed too, because
  `ondemand-obs` <= 0.1.14 raised TypeError on import. The `[worker]` extra now
  requires `ondemand-obs>=0.1.15`, the first that imports on 3.9. `bitwarden.py` and
  `webhook_auth.py` use `Optional` too, so `typing.get_type_hints` works on them on
  3.9. `tests/test_py39_compat.py` reads the source and fails on any PEP 604 / 585
  annotation, `match` or `isinstance(x, A | B)`, on any interpreter.
- Training retention (`_prune_old_versions`) could delete the live adapter's files.
  It listed `{manifest_prefix}/` recursively and took every `.json` for a version
  manifest, including the `adapter_config.json` and tokenizer JSON that
  `save_pretrained` writes inside each adapter folder; those have no
  `adapter_prefix` and were deleted outright. From the fourth training on, the live
  adapter lost `adapter_config.json` and could no longer be loaded. Now only
  `{manifest_prefix}/{workflow_id}.json` counts as a version, the newest three are
  kept, and an adapter folder is never deleted if it overlaps what `latest.json`
  points at, a kept version, or the manifest prefix itself.

### Docs

- `fact()`: `tone=None` renders neutral; the portal no longer infers a tone.
- `download_input_files()`: no copy to `artifacts/{workflow_id}/inputs/` (removed in
  1.4.14); `workflow_id` and `artifacts_prefix` are unused and kept for old calls.
- `ondemand.worker` and `worker/logging.py` module docstrings describe the real API
  (`register_workflow` / `register_activity` / `run`, `report`), and say the console
  log reaches R2 through the API (`artifacts/{workflow_id}/console.log`), not through
  an upload by the library.
- CLAUDE.md: real package layout (no `supervisor/`, `screen_recorder/`, `utils/`)
  and the `[worker]` floor.

## [1.20.0] - 2026-11-07

### Fixed

- `step_warning` and `step_skipped` now send the records buffered for the step, like
  `step_completed` and `step_failed` already did. A step that ended with warnings never
  sent its records, so the portal had no record list to open for exactly the steps that
  needed reading.

### Added

Notifications and e-mails are triggered from the robot's code; the portal only displays
them.

- `request_approval(..., notify=True, email=None)`: two keyword-only options. The
  webhook payload gains `"notify": {"portal": <bool>, "email": [<addresses>]}`, and the
  API creates an in-portal notification for the run's organization and e-mails each
  address an approval message with Aprovar / Rejeitar buttons. `email` takes one
  address or a list; addresses are stripped, validated (`ValueError` before any HTTP
  call) and de-duplicated. The return value is unchanged, so robots that deliver the
  URLs themselves keep working.
- **Default change:** `notify=True`, so every approval from a 1.20.0 robot creates a
  portal notification. Pass `notify=False` to opt out. An API that predates
  notifications ignores the extra key and behaves exactly as before.
- `notify(title, body=None, level="info", email=None, link=None) -> str`: posts the new
  `NOTIFY` action (same webhook, headers and retry policy as `request_approval`) and
  returns the `notification_id`. `level` is one of info, success, warning, error; the
  title is required, trimmed and at most 200 characters; `link` is an http(s) URL or a
  portal path. Raises the new `NotificationError` outside a run, after 3 failed
  attempts, or when the API answers without a `notification_id` (an API without
  `NOTIFY`).
- `ApprovalDecision.from_signal(data)`: a typed view of the `human_approval` signal,
  which now carries `{approved, comment, resolved_by}`. Fails closed (only
  `approved is True` approves) and accepts the old `{approved}` payload. Standard
  library only, importable inside the workflow sandbox from
  `ondemand.shared.approval_decision`.
- `notify`, `NotificationError` and `ApprovalDecision` are exported from `ondemand` and
  `ondemand.shared`.

### Changed

- The POST-with-retries logic moved from `request_approval` to
  `ondemand.shared.webhook_client.post_webhook_with_retries`, shared with `notify`. A
  200 whose body lacks what the caller needs (approval URLs, notification id) now
  fails at once instead of being retried: the API already acted on it, and a retry
  only created a duplicate approval record.

### Fixed

- `import ondemand` failed on Python 3.9 (`str | None` annotations in
  `webhook_auth.py` and `bitwarden.py`); both now use postponed annotations.

## [1.19.0] - 2026-11-05

### Added

GPU work on RunPod joins the robot's trace. The GPU images (`ondemand-gpu`) now report
as their own service, `ondemand-gpu`, and start their spans as children of the robot's:

- **serverless:** `serverless_run` opens a CLIENT span `runpod.serverless.job`
  (`peer.service=ondemand-gpu`, endpoint, prompt count, adapter, job id and status)
  and sends its W3C context in the job input as `_obs.traceparent` / `_obs.tracestate`.
- **dedicated pods** (training, serving): `provision_pod` adds `TRACEPARENT` /
  `TRACESTATE` to the pod env (an explicit caller env still wins). Serving requests
  already carry `traceparent` per HTTP call through the httpx instrumentation.

Best-effort and backward compatible: no OpenTelemetry or no current span means no
keys; old images ignore them, and new images start a root span without them.

## [1.18.1] - 2026-11-05

### Fixed

The portal console stream (`LOG_STREAM` webhook) flushed from a bare
`threading.Timer`, which starts with an empty context: its POST was an orphan span
(no parent, no `TemporalWorkflowID` / `OrganizationID`) and the webhook URL fell back
to the process-global env vars. The delayed flush now runs in a copy of the logging
code's context, so it joins the activity's trace and uses that run's webhook.

## [1.18.0] - 2026-11-05

### Added

Every span, log and error of a robot now says **whose run** it is, so one robot's
telemetry and its Better Stack Errors app can be filtered by client. `[worker]`
requires `ondemand-obs[temporal,llm]>=0.1.14`.

- `OrganizationID`: the activity interceptor reads `organization_id` from the
  activity's `WorkflowInput` (dataclass or dict) and binds it per activity task
  (a contextvar, so concurrent activities on one pod never mix them up).
- `TemporalNamespace`: added by ondemand-obs from Temporal's info. In production
  it is the organization's code; in development every organization shares `dev`.
- Also on `SENTRY_DSN_FALLBACK` (ondemand-obs 0.1.13): a robot reports to its own
  Errors app (`SENTRY_DSN`) or, without one, to the shared fallback app.

## [1.17.0] - 2026-11-05

### Added

Robot exceptions reach Better Stack **Error tracking**. `[worker]` now requires
`ondemand-obs[temporal,llm]>=0.1.12`, which brings `sentry-sdk` 2.x and starts it
when `SENTRY_DSN` is set (the robots' `ondemand-shared` secret carries it; no DSN,
no-op). Better Stack Errors only ingests Sentry-SDK events, so OTel span
exceptions and ERROR logs never showed up there.

- Temporal catches activity exceptions, so a new innermost activity interceptor
  reports each failed attempt (tags `TemporalWorkflowID`, `TemporalRunID`,
  `temporal.workflow_type`, `temporal.activity_type`, `temporal.attempt`) and
  re-raises it unchanged: retries and the workflow see exactly what they did
  before. Cancellation is not reported. The event links to the activity's OTel
  trace (trace_id/span_id).
- A worker crash (`Worker error`) is reported and flushed before `sys.exit(1)`;
  anything else unhandled goes through the Sentry excepthook. Error tracking
  starts in `OndemandWorker.__init__`, so startup failures are covered too.
- The same exception object is never reported twice. Sentry tracing is off;
  OpenTelemetry stays the telemetry pipeline.

## [1.16.8] - 2026-11-04

### Changed

`[worker]` now requires `ondemand-obs[temporal,llm]>=0.1.11`. Robots send telemetry
to the Ondemand hub, `https://otel.ondemand-ai.com.br`, which exports to both
hyperdx.io and our self-hosted HyperDX v2, instead of straight to hyperdx.io. The
hub endpoint is also published as `OTEL_EXPORTER_OTLP_ENDPOINT`, and the RunPod
client already forwards that to the GPU pods and serverless workers it launches,
so their logs follow. Robots pick this up through the container-start auto-upgrade.

## [1.16.7] - 2026-11-01

### Changed

`RunPodClient.serverless_run()` raises `ServerlessSubmitError` when RunPod refuses
the job at submit (`/run` returns 4xx/5xx). Its message carries RunPod's response
body, which the SDK's `409 Client Error: Conflict for url` dropped, so the reason
(e.g. the endpoint's max workers went to 0) shows up in the run's error. It also
exposes `status_code`, `body` and `retryable` (False for a 4xx other than
408/429), so a robot can stop a batch at the first refusal instead of submitting
every chunk into it. Still a `RuntimeError`, so existing `except` clauses keep
working.

## [1.16.6] - 2026-10-14

### Changed

`[worker]` now requires `ondemand-obs[temporal,llm]>=0.1.10`: robots record the
**full request body of every HTTP call**, on every host (bank portals,
government sites, client APIs, LLM APIs), up to 64 KB. A 4xx/5xx error log now
carries the request body that provoked it next to the response.

Our credentials stay out. `bw_get_item()` registers each item's password, TOTP
seed and custom field values with ondemand-obs, which scrubs them by value from
every recorded body, whatever the site calls the field. Secret-named env vars
(`BW_PASSWORD`, `ONDEMAND_WEBHOOK_SECRET`, `HYPERDX_API_KEY`, ...) are scrubbed
the same way, and nothing from the Bitwarden CLI server on localhost is recorded.

## [1.16.5] - 2026-10-05

### Changed

`[worker]` now requires `ondemand-obs[temporal,llm]>=0.1.9`. Robots pick it up on
their next container start (the boot-time upgrade only moves a dependency when
the floor demands it, which is why the floor moves here).

What a robot now sends to HyperDX:
- Webhooks to our API carry their request body (secret-looking keys redacted).
  Before, the body hook read a field httpx never had and captured nothing.
- Any 4xx/5xx response body, from any host, as a log in the same trace (never
  in the portal console). Third-party request bodies are still never recorded.
- OpenAI / Anthropic SDK calls as `gen_ai` spans: model, tokens, finish reason,
  tool calls, latency. Prompt and completion text are off.

## [1.16.4] - 2026-09-29

### Changed

`serverless_run` default timeout 600s → 1200s. The first job after a serverless
image is pushed waits a full cold image pull (multi-GB CUDA/vLLM, ~12min) before a
worker is ready; 600s expired while the job sat IN_QUEUE and sank the batch. A
warmed endpoint still answers in seconds, so the higher ceiling only bites on a
genuine cold pull. Callers that pass `timeout` explicitly are unaffected.

## [1.16.3] - 2026-09-29

### Changed

Serverless poll interval 1s → 5s. `serverless_run` polled the RunPod job status
every second; the Temporal heartbeat only needs a ping well inside its ~2min
timeout, so 5s cuts most of the status calls for at most a few seconds of extra
latency detecting completion.

## [1.16.2] - 2026-09-29

### Added

GPU logs to HyperDX, under the launching automation's service. The RunPod client
now injects the observability env (`HYPERDX_API_KEY`, `OTEL_SERVICE_NAME`,
`OTEL_EXPORTER_OTLP_ENDPOINT`, `DEPLOYMENT_ENVIRONMENT`) plus the run correlation
(`TEMPORAL_WORKFLOW_ID` / `TEMPORAL_RUN_ID`) into every GPU pod's container env
(`_create_pod`) and into the serverless job input (`serverless_run`, under `_obs`).
The `ondemand-gpu` images read these and stream their stdout to HyperDX, so a
single `TemporalWorkflowID` filter follows portal → api → robot → GPU. No-op when
`HYPERDX_API_KEY` is absent.

## [1.16.1] - 2026-09-28

### Added

Step duration at the source. `step_started` now records a monotonic start per
step and `step_completed`/`step_failed`/`step_warning` send `duration_in_ms`, so
`step_runs.duration_ms` is authoritative instead of the portal inferring it from
timestamps (which was off by pod↔DB clock skew and empty when a step reported no
start). This is what powers the agent's "Duração média por etapa" chart. The
backend keeps a timestamp-derived fallback for older robots and past runs.

## [1.16.0] - 2026-09-28

### Added

Run-level metrics. New `report.run_summary(records_processed=, kpis=, charts=)`
on the activity reporter sends a `RUN_REPORT` to the portal webhook, stored on
`process_runs.outputs.metrics`. It is the channel a robot uses to fill the run
screen's "Resumo do trabalho" panel (headline KPIs plus small donut/bar charts)
and to report an explicit `records_processed` count — the reliable source for
the portal's "registros processados", instead of inferring it from the number of
`record()` calls (which left it at 0 for robots that only send step summaries).

The metrics object is self-describing (`kpis` with `format`/`tone`, `charts` with
`type` `donut|bar`), so the portal renders whatever a robot sends without any
per-automation code. Validated JSON-serializable and capped at 16 KB; a no-op on
local runs like the other reporter methods.

## [1.15.0] - 2026-09-24

### Added

Adapter retention. `run_training_job` now prunes old adapter versions after
publishing a new one, keeping only the newest `_KEEP_VERSIONS` (3: current + the
last 2) per company. A "version" is a versioned manifest
`{manifest_prefix}/{workflow_id}.json` plus the adapter directory it points at;
both are deleted for stale versions, sorted by the manifest's publish time
(`LastModified`). Safety: `latest.json` is never touched, whatever `latest.json`
points at is protected even against clock skew, and a prune failure is logged and
swallowed so it can never fail a run whose adapter is already live.

New `R2StorageClient` methods backing it: `list_objects` (paginated), `get_json`,
and `delete_prefix` (batched, 1000 at a time). Reuses the existing `delete`.

## [1.14.1] - 2026-09-24

### Fixed

`run_training_job` cleared the `_SUCCESS`/`_FAILED` markers before every GPU
provision. The markers live under the `workflow_id`, which is shared across both
hardware retries (exclude-and-reprovision) and Temporal activity retries, so a
marker left by a previous pod made the poller "see" the next fresh pod finish in
~1 second — it was terminated before it ever ran, and only the first pod produced
a `gpu-logs/{pod_id}.log`. Now each provision starts from a clean slate and the
poller waits for that pod only. New `R2Client.delete(key)` (idempotent).

## [1.14.0] - 2026-09-24

### Added

GPU training failures are now legible and self-healing instead of a dead-end retry
on the same bad host:

- **Failure reason surfaced.** `run_training_job` reads the pod's `_FAILED` marker
  body (the training image now writes its error/traceback there) and raises
  `RuntimeError(f"Training failed: {reason}")` plus a `step_failed` with the first
  line, so the portal shows the real cause (e.g. "NVIDIA driver too old") instead of
  "_FAILED present in R2". Needs the paired `ondemand-gpu` training image that writes
  the reason into `_FAILED`. New `R2Client.get_text(key)` helper.
- **Exclude-and-reprovision.** A host-class failure (old/insufficient driver, no CUDA
  device, eviction) excludes that GPU type and re-provisions on a DIFFERENT one, up to
  `_MAX_HW_ATTEMPTS` (3). Plain Temporal retry re-picked the same cheapest bad host;
  this does not. A real training failure (bug/data) is surfaced and NOT retried on new
  hardware; OOM is treated as config, not a bad host. `_is_infra_failure` classifies.
  `PodHandle.gpu_type_id` now records the GPU type; `list_gpu_candidates` /
  `provision_cheapest` / `provision_with_wait` / `dedicated_pod` take `exclude_gpu_types`.
- **CUDA-version filter.** `dedicated_pod(..., allowed_cuda_versions=[...])` injects
  `allowedCudaVersions` into the create-pod mutation so the selector never lands on a
  host whose driver is too old for the image. `TrainingInput.allowed_cuda_versions`
  exposes it (empty = no filter). **VERIFY** the RunPod field + accepted version
  strings on a real run before defaulting it on.

## [1.13.0] - 2026-09-23

### Added

Serving helpers lifted from the classification robot into the lib (so every
classification automation reuses them, not just the demo):

- `RunPodClient.serverless_health(endpoint_id)` — preflight; raises loud on a
  missing/invalid/unreachable endpoint id instead of failing per-job.
- `RunPodClient.serverless_run(endpoint_id, payload, timeout, heartbeat=...)` —
  submits the job ASYNC and polls with a heartbeat, cancelling on timeout. Fixes
  the `run_sync` bug where a cold start blocked with no heartbeat, tripped the
  Temporal activity heartbeat timeout, and piled up orphan RunPod jobs on retry.
- `resolve_serverless_endpoint(base_model)` — endpoint id from the
  `RUNPOD_SERVERLESS_ENDPOINTS` JSON map (one endpoint per base, org-wide).
- `predictions_from_choices(choices, name_to_code)` — batch counterpart of
  `prediction_from_choice` (the worker returns `{"choices": [...]}` for a batched
  request).
- `precision_coverage_curve(scored)` and `threshold_for_target_precision(scored,
  target)` — empirical calibration (no sklearn): the auto-post precision/coverage
  operating-point view the spike derived, so a run can report the margin cutoff
  each precision target needs (and its coverage cost).


## [1.12.8] - 2026-09-23

### Added

`prediction_from_choice(choice, name_to_code)` in `ondemand.shared.llm_inference`:
builds a `Prediction` (raw text, mapped code, margin confidence) from a
vLLM/OpenAI `choices[0]` object. Shared by the dedicated HTTP path
(`LLMInferenceClient.classify` now delegates to it) and the RunPod **serverless**
path (the worker returns the same choice shape), so the confidence math is
identical wherever the model is served. Groundwork for moving classification
serving to RunPod Serverless (kills the cold image pull that hurt dedicated pods).

## [1.12.7] - 2026-09-23

### Added

GPU pod logs survive the pod's death, as a Run artifact. The training activity
now passes `GPU_LOG_R2_PREFIX = artifacts/{workflow_id}/gpu-logs/` to the pod;
the GPU image (ondemand-gpu) tees its full stdout/stderr to R2 under
`{prefix}{RUNPOD_POD_ID}.log`. The pod id is the GPU's identifier, so a retry (a
new pod) writes its own file instead of overwriting the last attempt. The exact
key is logged and shown in the `provision` step summary (`gpu_log_prefix()`
helper on `ondemand.worker.training.activities`). Once a RunPod pod is torn down
its own logs are gone, so this is the only durable record of what the GPU did.

## [1.12.6] - 2026-09-23

### Fixed

`RunPodClient.wait_pod_ready` and `LLMInferenceClient.wait_ready` accept a
`heartbeat` callback and ping it each poll. A serving cold start (vLLM image pull
+ loading a 7B fp16 base) exceeds a Temporal activity heartbeat timeout, and
these two long waits were previously silent — the classification activity died
with `TIMEOUT_TYPE_HEARTBEAT`. Callers pass `activity.heartbeat`.

## [1.12.5] - 2026-09-23

### Added

GPU capacity resilience in `RunPodClient` (GPU clouds run out of stock — this is
the #1 production failure mode):

- **Cheapest-available selector** — `list_gpu_candidates(min_vram_gb, cloud_types)`
  queries RunPod `gpuTypes` (price + VRAM + per-cloud availability), filters to
  cards meeting the VRAM floor, and ranks by on-demand price. `provision_cheapest`
  tries them cheapest-first, falling back on a no-capacity error.
- **Wait-out backoff** — `provision_with_wait` retries the whole ladder with
  backoff (30s → capped 60s) up to `max_wait_seconds` (default 30min) when every
  candidate is out; an opening is picked up on the next poll. `GpuCapacityUnavailable`
  is raised only after the deadline.
- **Pod liveness** — `pod_alive` lets a caller detect a pod that died without a
  completion marker (e.g. a Community-cloud eviction) and fail fast for a retry
  instead of hanging until timeout.
- `dedicated_pod` now takes `min_vram_gb` / `cloud_types` / `max_wait_seconds` /
  `heartbeat` and selects the cheapest GPU by default; pass `gpu_type` to pin one.

`TrainingInput` gains `min_vram_gb` (default 16 — a 7B-4bit LoRA fits), `cloud_types`
(default SECURE+COMMUNITY) and `max_provision_wait_seconds`; `gpu_type` is now an
optional pin. The training activity uses the selector and checks pod liveness while
polling for the adapter.

## [1.12.4] - 2026-09-23

### Fixed

`RunPodClient.provision_pod` now escapes env values before they go into the pod
GraphQL mutation. The SDK's mutation generator interpolates `value: "{v}"`
without escaping, so an env value containing a double quote — e.g. the
`HYPERPARAMS_JSON` blob, which is JSON — broke the query (`Syntax Error: Expected
":"`). Backslash, quote and newline are now escaped, so any env value survives.

## [1.12.3] - 2026-09-23

### Fixed

`RunPodClient.provision_pod` no longer passes `container_registry_auth_id` to the
SDK's `create_pod` (the 1.10.0 SDK rejects it: `TypeError: create_pod() got an
unexpected keyword argument`). Instead it builds the pod-deploy GraphQL mutation
via the SDK's own generator, injects `containerRegistryAuthId`, and runs it
through the SDK's GraphQL client — so a PRIVATE GHCR image can be pulled. This is
the first real end-to-end training path fix.

## [1.12.2] - 2026-09-23

### Changed

`TrainingInput.hyperparams` now exposes the full LoRA/SFT surface (the same dials
Valkyrie surfaces, same Unsloth method): LoRA (r, alpha, dropout, target_modules,
rslora), schedule (epochs, max_steps, lr, scheduler, warmup ratio/steps, weight
decay), batch (size, grad accumulation), and optim/seq_len/seed/logging/packing/
gradient_checkpointing. Every knob has the spike's default and is overridable via
`inputs["hyperparams"]`. The whole set travels to the training pod as a single
`HYPERPARAMS_JSON` env blob, so adding a knob never touches the passthrough. The
training image (`ondemand-gpu`) reads and applies all of them.

## [1.12.1] - 2026-09-23

### Added

- `RunPodClient.provision_pod` accepts `registry_auth_id` (defaults to the
  `RUNPOD_CONTAINER_REGISTRY_AUTH_ID` env var) so pods can pull a PRIVATE image
  from GHCR. VERIFY the `container_registry_auth_id` field name against the SDK.

## [1.12.0] - 2026-09-23

### Added

GPU fine-tuning + inference support, the first shared workflow in the library.

- `ondemand.shared.runpod.RunPodClient` — provisions RunPod GPUs in two lanes,
  dedicated (with a guaranteed-teardown context manager, `dedicated_pod`) and
  serverless, plus `ensure_volume` for the network-volume cache. The API key is
  read from the `RUNPOD_API_KEY` env var, injected as a per-automation Kubernetes
  secret (like R2 and the Bitwarden bootstrap creds). Calling a GPU function with
  no key raises a loud `RunPodKeyMissingError` explaining exactly how to fix it.
  Behind the new optional `[runpod]` extra so CPU robots never pull the SDK. The
  exact SDK calls are flagged VERIFY — confirm against the pinned `runpod`
  version before the first real run.
- `ondemand.shared.llm_inference.LLMInferenceClient` — OpenAI-compatible vLLM
  client with first-token **margin** confidence (the spike's strongest signal,
  AUC 0.88) and an optional `MarginCalibrator` (needs the `[calibration]` extra).
- `ondemand.worker.training.TrainingWorkflow` — generic LoRA fine-tune. Takes a
  job spec (`dataset_key`, `base_model`, `gpu_type`, hyperparameters), provisions
  a GPU, waits on an R2 `_SUCCESS` marker (authoritative, unlike pod progress %),
  publishes the adapter + a `latest.json` manifest, and always tears the GPU down.
- `R2StorageClient.object_exists` and `put_bytes` for marker polling and writing
  adapter manifests outside the artifacts tree.

## [1.11.0] - 2026-08-29

### Changed

Records are buffered per step and sent together, instead of one POST each.

Step transitions still fire immediately — those are what the portal shows live.
A record is an audit line for one processed item; nobody reads them one at a
time while the robot runs, and they were half the traffic. Measured on one demo
run: 55 STEP_REPORT posts, 28 step transitions and 27 individual records.

Flushed when the step reaches a terminal state, and every `RECORD_BATCH_SIZE`
(50) before that, so a worker killed mid-step loses at most that many rather
than all of them. `ActivityReporter.flush_records(step_id)` is public for
robots that want to force one.

Requires the ondemand-infra API from 2026-08-29, which accepts both `record`
(one) and `records` (a batch). Older robots keep working — the two shapes
coexist for as long as a warm pod stays on an older library.

## [1.10.2] - 2026-08-28

### Changed

`FLUSH_BATCH_SIZE` 3 → 50 in the log handler.

Two conditions send a batch: the line count or `FLUSH_INTERVAL_SECONDS`. At 3
the count always won — a robot writes far more than three lines in two seconds,
so the timer never counted and every third line became an HTTP request.
Measured 2026-08-28: one demo run produced 132 webhook POSTs in a minute, and
because the API resolves the run before dispatching on action, each cost a
SELECT it discarded. 172 of that minute's 445 queries were that lookup.

At 50 the interval fires instead, which is what it was for: the portal console
still trails by at most two seconds and the request count drops by roughly ten.

## [1.10.1] - 2026-08-28

### Changed

A failing Workflow Task now exports at ERROR instead of WARNING.

temporalio logs `Failed activation on workflow ...` at WARNING, tagged
`__temporal_error_identifier: WorkflowTaskFailure`. That level is defensible
from its side — the task is retried forever and a corrected deploy resolves it.
From ours it is not: the worker could not process the task at all (arguments
that will not deserialize, a crash before user code, a non-determinism error),
the workflow stays RUNNING, and the portal reads "executando" for a run that
never started — until the 31-day execution timeout.

Matched on the identifier rather than the message text, which is an f-string
that can change between SDK releases. `ActivityFailure` is deliberately left at
its own level: activities have a RetryPolicy, transient failures there are
normal, and promoting them would fill the error feed with noise that resolves
itself.

## [1.10.0] - 2026-08-28

### Added

`ondemand.worker.WorkflowInput` — the workflow input contract, in one place.

Every robot used to redeclare the portal's payload by hand, and they had
drifted: `ondemand-auto-demo` declared a `webhook_secret` the portal never sends
(`""` since day one, unnoticed) and ignored `process_code` and
`organization_id`, while `GSE1-conciliacao-de-contas` declared those two and not
the secret. Two robots, two contracts for the same payload.

The cost surfaced with the 1.9.0 rename: a change that belongs to the platform
had to be made in every automation repo. Now it does not — robots upgrade this
library at container start, so a future contract change reaches them without a
rebuild.

```python
from dataclasses import dataclass
from ondemand.worker import WorkflowInput

@dataclass
class MyInput(WorkflowInput):
    @property
    def period(self) -> str:
        return self.inputs.get("period", "")
```

Temporal needs a concrete type to deserialize into, so a robot still declares
and inherits. What goes away is the duplication of the platform's own fields.

Every field carries a default, `workflow_id` included: Python 3.9 has no
`kw_only` for dataclasses, and a field without a default cannot follow one that
has it. Give your own fields defaults too.

## [1.9.0] - 2026-08-28

### Changed — BREAKING

Adopted Temporal's vocabulary for the two identifiers of a Workflow Execution.
Temporal identifies one by a **pair**: the Workflow ID (the business identifier
the caller chooses — for us `process_runs.id`) and the Run ID (a
server-generated UUID for ONE execution of it, new on retry, continue-as-new,
cron tick or reset). The library called the first one "run id" and had no name
for the second, which collided with Temporal's own `TemporalWorkflowID` /
`TemporalRunID` span attributes and made a run impossible to follow in HyperDX.

- `current_run_id()` → `current_workflow_id()`
- `set_run_id()` / `get_run_id()` → `set_workflow_id()` / `get_workflow_id()`
- `ONDEMAND_RUN_ID` → `ONDEMAND_WORKFLOW_ID`
- `download_input_files(..., run_id=)` → `workflow_id=`
- Robot workflow input field `run_id` → `workflow_id`
- Log attributes exported to HyperDX are now `TemporalWorkflowID` and
  `TemporalRunID`, matching what Temporal's interceptor writes on spans

### Added

- `current_temporal_run_id()` — the Run ID of the current execution.
- R2 artifact keys are partitioned by attempt:
  `artifacts/{workflow_id}/{temporal_run_id}/…` when the Run ID is known. A
  workflow retry writes the same filenames, and without the segment the second
  attempt would overwrite the first one's artifacts. Listing is by prefix and
  therefore recursive, so the portal keeps seeing everything under a workflow;
  objects written before this change are unaffected.

### Migration

No fallback is provided — every robot must move together. Rename the workflow
input field in the robot's dataclass and any `input.run_id` reads. Requires
ondemand-obs >= 0.1.8 and the portal API from ondemand-infra 2026-08-28.

All notable changes to the `ondemand-ai` package will be documented in this file.

## [1.8.0] - 2026-08-21

### Added
- `ondemand.__version__`, read from installed distribution metadata rather than
  hardcoded, so it reflects a runtime upgrade rather than what was baked into the
  image at build time.
- The worker startup log now reports the library version actually loaded.
- Via `ondemand-obs>=0.1.7`, every span, metric and log carries
  `ondemand.ai.version` and `ondemand.obs.version` as resource attributes.

  This exists to support robots upgrading the library at container start: once
  that is enabled the image tag no longer implies which library version is
  running, and telemetry becomes the only reliable way to answer "which robots
  are on which version?".

## [1.7.0] - 2026-08-21

### Fixed
- **Concurrent runs on one pod could overwrite each other's run context.** The
  activity interceptor publishes `ONDEMAND_RUN_ID` / `ONDEMAND_WEBHOOK_URL` into
  `os.environ`, which is process-global, while a worker executes up to
  `MAX_CONCURRENT_ACTIVITIES` activities at once in a `ThreadPoolExecutor`. Two
  activities from different runs therefore raced, and whichever wrote last won for
  both — sending artifacts to `artifacts/{wrong_run_id}/` and posting step reports,
  approvals, artifact notifications and log streams against the wrong run.

  Every in-process consumer now resolves the run through the new
  `ondemand.shared.run_context`, which reads temporalio's per-task activity
  contextvar and falls back to the environment only outside an activity. Verified
  with two concurrent activities where the environment variable held the other
  run's id throughout.

  The interceptor still publishes both variables, for subprocesses that inherit
  the environment and for code running outside an activity, but they are no longer
  the in-process source of truth.

### Added
- `ondemand.shared.run_context` with `current_run_id()` and
  `current_webhook_url()`. Prefer these over reading the environment directly.
  `current_webhook_url()` composes the URL from `ONDEMAND_APP_URL` (static per
  deployment, so not subject to the race) plus the resolved run id.

## [1.6.0] - 2026-08-20

### Fixed
- **Log lines were attributed to the logging module, not the robot.** Every record
  emitted through `logger.success()`, `.section()`, `.step()`, `.divider()`,
  `.summary()` and `.timed()` reported `ondemand/shared/logging.py` as its source,
  because Python's `findCaller` stops at the first frame outside the *stdlib*
  logging module — which was our wrapper. Those helpers now pass an explicit
  `stacklevel`, so `code.file.path` / `code.line.number` / `code.function.name`
  (the `code.*` attributes OpenTelemetry exports to HyperDX) point at the robot.
  The required offset changed in Python 3.11, so it is resolved from
  `sys.version_info` and verified on 3.9, 3.13 and 3.14.

### Added
- Records exported to HyperDX are now tagged with the Temporal run context:
  `run_id`, `activity_name`, `attempt` and `task_queue`. HyperDX can filter a
  single execution with `run_id:"<uuid>"`. The run id is read from temporalio's
  activity contextvar rather than `ONDEMAND_RUN_ID`, because that env var is
  process-global while a worker runs up to `MAX_CONCURRENT_ACTIVITIES` activities
  in parallel threads — concurrent runs on one pod overwrite each other's value.
  The env var remains the fallback outside an activity.

### Changed
- `Logger.success()` had two independent definitions — `OndemandLogger.success` in
  `shared/logging.py` and a `logging.Logger` monkeypatch in `worker/logging.py` —
  both carrying the same attribution bug. There is now one definition, in
  `shared/logging.py`, patched onto the base `Logger` class so it remains available
  on loggers created before `OndemandLogger` was registered (the common
  `logging.getLogger("demo")` pattern in robots). `worker/logging.py` re-exports
  `SUCCESS` for compatibility.
- Requires `ondemand-obs>=0.1.6`, which exports SUCCESS records as OTel severity
  `INFO` plus an `ondemand.outcome=success` attribute, so HyperDX's level filter
  recognises them.

## [1.5.3] - 2026-08-20

### Security
- Every sender to the supervisor webhook now authenticates. `request_approval` was
  the only one sending `Authorization: Bearer`; step reports
  (`worker/activity_reporter.py`), log streaming (`worker/logging.py`) and artifact
  notifications (`shared/r2_storage.py`) sent no credentials at all, so the API
  could not enforce auth without breaking three of the four callers.
- Headers are now built in one place, `ondemand.shared.webhook_auth.webhook_headers()`,
  reading a single environment variable: `ONDEMAND_WEBHOOK_SECRET`.

### Changed
- **Renamed:** the worker previously read `SUPERVISOR_WEBHOOK_SECRET` into a config
  field that nothing ever used. That field is removed and the variable is gone; set
  `ONDEMAND_WEBHOOK_SECRET` instead. The differing names on each side of the wire are
  why the secret stayed unset everywhere.
- The Authorization header is omitted when no secret is set, so local runs and
  environments that have not yet enabled auth keep working.

## [1.5.2] - 2026-05-05

### Added
- `ondemand.shared.bitwarden` — `bw_connect()` and `bw_get_item()` wrapper over `t_vault`; robots should import from here instead of `t_vault` directly
- `bw_connect()` suppresses urllib3 connection-refused warnings during Bitwarden CLI server startup (transient retries that always resolve)

## [1.5.0] - 2026-04-28

### Added
- OpenTelemetry observability via `ondemand-obs` package — traces, metrics, and logs sent to HyperDX when `HYPERDX_API_KEY` is set
- `TracingInterceptor` automatically added to Temporal worker (Temporal workflow + activity spans)
- OTLP log handler attached to root logger as sibling to `OndemandLogHandler` (dual-emit — webhook path unchanged)
- All httpx and requests calls auto-instrumented; webhook `traceparent` headers propagate traces end-to-end into the API

## [1.4.9] - 2026-04-08

### Added
- `ActivityReporter` — sends step updates directly to portal via webhook (STEP_REPORT) from inside activities for real-time SSE updates
- `report` singleton: `report.step_started()`, `report.step_completed()`, `report.step_failed()`, `report.record()`

## [1.4.8] - 2026-04-07

### Fixed
- Log handler excludes `httpx`, `httpcore`, `urllib3`, `temporalio` loggers (prevents feedback loops)
- Idle watchdog checks if activities are running before shutting down worker

## [1.4.7] - 2026-04-07

### Added
- Activity interceptor auto-sets `ONDEMAND_RUN_ID` and `ONDEMAND_WEBHOOK_URL` before each activity — robots no longer need to set them manually
- `ONDEMAND_RUN_ID` derived from `activity.info().workflow_id`, `ONDEMAND_WEBHOOK_URL` derived from `ONDEMAND_APP_URL` env var

### Fixed
- `upload_content()` now logs a warning (not debug) when skipping due to missing run_id

## [1.4.6] - 2026-04-07

### Fixed
- Log handler flushes every 3 lines OR every 2 seconds (whichever comes first) — logs stream to portal even for small activities
- Timer-based flush ensures no log lines are stuck in the buffer

## [1.4.5] - 2026-04-07

### Changed
- Step lifecycle logs use custom levels: `STARTED`, `COMPLETED`, `FAILED`, `WARNING`, `SKIPPED` instead of generic `INFO`/`SUCCESS`/`ERROR`
- Step name is used as the module in lifecycle log lines (e.g. `Inicialização - STARTED -`)

## [1.4.4] - 2026-04-07

### Fixed
- `OndemandLogHandler` reads `ONDEMAND_WEBHOOK_URL` lazily on flush (not on init) since it's set by the first activity at runtime
- Added `SUCCESS` log level (`logger.success(...)`) — maps to `SUCCESS` in log format for portal green highlighting

## [1.4.3] - 2026-04-07

### Added
- `OndemandLogHandler` — Python logging handler that captures all log output for portal display (via LOG_STREAM webhook) and R2 upload
- `setup_logging()`, `get_collected_logs()`, `get_and_clear_logs()` — helper functions for log collection
- Auto-setup: `OndemandWorker` calls `setup_logging()` on startup — no manual setup needed

## [1.4.2] - 2026-04-07

### Changed
- `upload_content()` and `notify_artifacts_uploaded()`: `run_id` is read automatically from `ONDEMAND_RUN_ID` env var — developers never pass it
- Local runs (no `ONDEMAND_RUN_ID`) skip uploads silently instead of crashing

## [1.4.1] - 2026-04-07

### Fixed
- `upload_content()` and `notify_artifacts_uploaded()`: `run_id` is now a required parameter (not optional) — prevents uploading to wrong paths

## [1.4.0] - 2026-04-07

### Added
- `R2StorageClient.upload_content()` — upload raw bytes to R2 with optional webhook notification to the portal
- `notify_artifacts_uploaded()` — POST artifact metadata to the portal webhook (ARTIFACTS_UPLOADED action) so artifacts appear in the UI immediately via SSE
- `WorkflowReporter.apply_updates()` now supports `records` array embedded in step status updates (e.g. `{step_id, status, records: [...]}`)

### Changed
- Artifact uploads can now notify the portal directly instead of routing through the workflow reporter → temporalSync → DB pipeline
- The old `{"record": {...}}` format in `apply_updates()` still works (backward compatible)

## [1.3.1] - 2026-03-31

### Fixed
- `WorkflowReporter.apply_updates()` now preserves real timestamps from activity execution instead of overwriting with workflow-side timestamps

## [1.3.0] - 2026-03-31

### Added
- `WorkflowReporter` — Temporal-native step tree management replacing the old webhook-based reporting system
  - `add_step()`, `start_step()`, `complete_step()`, `fail_step()`, `warn_step()`, `skip_step()` for step lifecycle
  - `add_record()` for per-item results within steps
  - `log()` for structured log lines in standard format
  - `add_artifact()` for registering R2-uploaded files
  - `apply_updates()` for batch-applying updates returned by activities
  - `to_dict()` for exporting state to `@workflow.query`
- `WorkflowReporter` step tree supports nested steps via `parent` parameter
- Log format: `timestamp - module - LEVEL - message` (module defaults to current step title)

### Changed
- Step progress is now queryable via Temporal Query API instead of webhooks

## [1.2.0] - 2026-03-30

### Added
- `OndemandWorker` — base class for Cloud Run automation workers
  - Connects to Temporal, registers workflows/activities, polls task queue
  - `@worker.activity` and `@worker.workflow` decorators for registration
  - `register_activity()` and `register_workflow()` for explicit registration
  - `worker.run()` as the main entrypoint (blocking, runs asyncio loop)
  - Idle timeout: exits after configurable seconds with no work (saves Cloud Run costs)
  - Captures stdout/stderr via `TeeStream` for console log upload
  - Graceful shutdown on SIGINT/SIGTERM

### Changed
- Package now uses `[worker]` optional dependency for `temporalio` (not required for shared utilities)

## [1.1.0] - 2026-03-28

### Added
- `R2StorageClient.copy_object()` for copying objects within the same bucket
- `upload_root_artifacts()` for uploading shared files from the run's base output directory, with `skip_subdirs` parameter to avoid re-uploading task directories
- `download_input_files()` now copies downloaded files to `artifacts/{run_id}/inputs/` for portal visibility
- Support for `scheduled-inputs/` prefix in addition to `inputs/` for scheduled workflow file downloads
- `upload_task_artifacts()` `exclude` parameter to skip specific filenames (e.g., `console.txt`)

### Changed
- `download_input_files()` returns `Path` for single files and `List[Path]` for multi-file inputs

## [1.0.5] - 2026-03-24

### Fixed
- Step title mapping broken for nested manifest steps — `_build_title_map` referenced non-existent `OndemandConnector` instead of `OndemandStreamer`, causing a silent `NameError` that prevented child step titles from being cached

## [1.0.4] - 2026-03-24

### Added
- `get_run_info()` returns `RunInfo` dataclass with run_id, process_code, organization_id, started_at
- `ONDEMAND_ORGANIZATION_ID` env var support (set by worker)

## [1.0.3] - 2026-03-24

### Added
- Step reports now display manifest `title` instead of `step_id` when available
- Manifest title mapping cached on manifest send for O(1) lookup

### Fixed
- Step names in portal showing internal IDs (e.g., "BB Parsing") instead of user-friendly titles (e.g., "Extracao de Transacoes")

## [1.0.2] - 2026-03-23

### Fixed
- `shutil.move` race condition when concurrent RCC runs share the same holotree environment
- Patched globally at import time before `t_vault` loads, preventing `Bitwarden()` singleton crash

## [1.0.1] - 2026-03-20

### Fixed
- Attempted fix for `t_vault` Bitwarden CLI install race condition (incomplete — replaced by 1.0.2)

## [1.0.0] - 2026-03-17

### Added
- Initial PyPI release
- `@supervised_step` decorator for step tracking and reporting
- `step_scope` context manager for dynamic sub-steps
- `request_approval()` for HITL human-in-the-loop workflows
- `save_artifact` / `load_artifact` for inter-task state management
- `update_manifest` / `build_manifest_step` for dynamic workflow manifests
- R2 storage integration (`download_input_files`, `upload_task_artifacts`)
- `get_inputs()` CLI argument parser with `ONDEMAND_INPUTS` env var support
- Webhook-based step reporting to Ondemand portal
- Git version tracking in step reports
