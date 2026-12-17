# 10. Observability — OpenLIT + OpenTelemetry

> Part of the [Exposure, Interoperability & Hardening](README.md) set.
> Previous: [Ontologic RAG](09-ontologic-rag.md)

AI-Parrot ships a first-class observability subsystem that turns every LLM
request into OpenTelemetry traces + metrics and an itemised USD cost, with an
optional [OpenLIT](https://openlit.io) backend for ready-made dashboards. It is
**opt-in, env-driven, and zero-code**: nothing imports the OpenTelemetry SDK
until you enable it, and once enabled it auto-boots the first time any
bot/client/tool is constructed.

Implementation: `parrot.observability` (package `ai-parrot`). Full reference:
[`packages/ai-parrot/src/parrot/observability/README.md`](https://github.com/phenobarbital/ai-parrot/blob/main/packages/ai-parrot/src/parrot/observability/README.md).

## 10.1 How it wires in

```
bot/client/tool construction
   └─ EventEmitterMixin._init_events
        └─ ensure_observability_bootstrapped()   ← reads OBSERVABILITY_* env
             ├─ backend=logging     → one structured line per LLM call (no infra)
             ├─ backend=prometheus  → counters/histograms on :9464/metrics
             └─ backend=otel        → setup_telemetry(): OTLP traces + metrics,
                                       one BatchSpanProcessor per otlp_targets entry
```

**FEAT-462 — Unified Telemetry Bus.** OpenLIT and OpenLLMetry (Traceloop) used
to be monkey-patching SDKs that auto-instrumented the provider SDKs and were
mutually exclusive. Both SDK dependencies are gone: `openlit`/`traceloop-sdk`
pinned conflicting `openai` version ranges, which is exactly the conflict this
feature eliminates. OpenLIT (and any other OTLP-compatible backend — Tempo,
SigNoz, …) is now a **pure deployment-time OTLP endpoint** you point
`otlp_endpoint`/`otlp_targets` at — no SDK, no install-time conflict.
`usage_backend="traceloop"` is remapped to `"otel"` with a deprecation log; the
`enable_openlit`/`enable_traceloop` config flags remain for backward compat but
are now no-ops that only emit a `DeprecationWarning`.

For a **cost-only** OpenLIT dashboard without the full trace pipeline, use the
additive `OpenLitUsageRecorder` (`OBSERVABILITY_OPENLIT_RECORDER=true`) — it
pushes `UsageRecord`s as GenAI SemConv spans via its own private
`TracerProvider`, independent of `usage_backend`.

Lifecycle events (FEAT-176) — `BeforeClientCallEvent` / `AfterClientCallEvent` /
`ClientCallFailedEvent`, tool events, invoke events — are the instrumentation
seam. Subscribers (`GenAIOpenTelemetrySubscriber`, `MetricsSubscriber`,
`UsageRecordingSubscriber`) convert them into GenAI SemConv spans, OTel metrics,
and cost records. Sensitive data is hashed; prompts/completions are **not**
captured by default (PII guard).

## 10.2 Get a dashboard of LLM requests (Prometheus + Grafana)

```bash
# 1. Install the extra (aiohttp-only helper — no monkey-patching SDK)
pip install 'ai-parrot[observability]'

# 2. The local stack (already running for most dev setups):
docker compose -f docker/prometheus/docker-compose.yml up -d
docker compose -f docker/grafana/docker-compose.yml up -d --build

# 3. Point AI-Parrot at the Prometheus OTLP write receiver (.env)
OBSERVABILITY_ENABLED=true
OBSERVABILITY_BACKEND=otel
OBSERVABILITY_SERVICE_NAME=my-agent
# Metrics -> the local Prometheus OTLP write receiver. BASE URL ONLY: the
# exporter appends /v1/metrics itself (exporters.py:152).
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:9090/api/v1/otlp
# Prometheus 2.x serves no /v1/traces, so switch the trace subscriber off.
OBSERVABILITY_TRACES=false
# Optional: OBSERVABILITY_METRIC_EXPORT_INTERVAL_MS=10000 to see metrics sooner than 60 s.
```

A ready-to-copy, secret-free block lives at `env/.env.observability.example`.
Build/use any bot → open the **AI-Parrot — LLM Usage & Cost** dashboard,
provisioned automatically into Grafana's **AI-Parrot** folder from
`docker/grafana/provisioning/dashboards-parrot/` (deep link and empty-dashboard
diagnostics: `docker/grafana/README.md`) — see each LLM request with tokens, USD
cost, latency, model, provider and, since FEAT-228, **agent**.

For **traces**, OpenLIT remains a supported destination (the
`ai-parrot-openlit-bridge` distribution and its collector are unchanged): set
`OBSERVABILITY_TRACES=true` and either point `OTEL_EXPORTER_OTLP_ENDPOINT` at
OpenLIT's receiver, or list OpenLIT in `OTLP_TARGETS` (a JSON list of
`{"name","endpoint","headers"}`). Either choice sends metrics there too; one
`BatchSpanProcessor` and one `PeriodicExportingMetricReader` are attached per
target. `parrot-openlit-check http://localhost:4318` verifies OpenLIT's own
receiver is reachable before pointing signals at it.

### Migrating split routing (FEAT-705)

| Previous routing | FEAT-705 result |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` points to Prometheus and `OTLP_TARGETS` lists OpenLIT | OpenLIT receives both traces and metrics; Prometheus receives neither. |

To keep metrics in Prometheus and traces in OpenLIT, run an OTLP collector with
separate signal pipelines. Point `OTEL_EXPORTER_OTLP_ENDPOINT` at that collector,
leave `OTLP_TARGETS` unset, and set both signal switches to `true` with nonzero
sampling. Listing Prometheus and OpenLIT together is not equivalent: Prometheus
rejects `/v1/traces`.

`OBSERVABILITY_BACKEND=prometheus` is a *different*, non-OTel path: it exposes
`parrot_llm_*` counters via `prometheus_client` on `:9464` for Prometheus to
scrape, carries only `(provider, model)` labels, and cannot answer "cost by
agent". Use it only if you specifically want that.

## 10.3 Configuration reference

| Env var | Field | Default |
|---|---|---|
| `OBSERVABILITY_ENABLED` | master switch | `false` |
| `OBSERVABILITY_BACKEND` | `none`·`logging`·`prometheus`·`otel` | `none` → `logging` when enabled |
| `OTLP_TARGETS` | multi-endpoint OTLP export of traces **and** metrics (JSON list); replaces `OTEL_EXPORTER_OTLP_ENDPOINT` when nonempty | `[]` |
| `OBSERVABILITY_OPENLIT_RECORDER` / `_ENDPOINT` | additive `OpenLitUsageRecorder` (usage-only spans) | `false` / unset |
| `OBSERVABILITY_OPENLIT` / `OBSERVABILITY_TRACELOOP` | **deprecated** — no-op, `DeprecationWarning` | `false` |
| `OBSERVABILITY_CAPTURE_CONTENT` | capture prompts/completions (PII; dev only) | `false` |
| `OBSERVABILITY_SERVICE_NAME` | `service.name` | `ai-parrot` |
| `OBSERVABILITY_COST` | USD cost tracking | `true` |
| `OBSERVABILITY_SAMPLING` | trace sampling ratio (0.0–1.0) | `1.0` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP **base** URL; the single implicit target for both signals when `OTLP_TARGETS` is empty; ignored when it is set | `http://localhost:4318` |
| `OBSERVABILITY_TRACES` | trace subscriber switch | `true` |
| `OBSERVABILITY_METRICS` | metrics subscriber switch | `true` |
| `OBSERVABILITY_METRIC_EXPORT_INTERVAL_MS` | metric export interval in milliseconds | `60000` |
| `OBSERVABILITY_PROM_PORT` / `_ADDR` | Prometheus exposition | `9464` / `0.0.0.0` |
| `PARROT_PRICING_PATH` | custom pricing dir | bundled tables |

> Expect up to `OBSERVABILITY_METRIC_EXPORT_INTERVAL_MS` (60 s by default) before the first metrics appear.
>
> A ready-to-copy block lives at `env/.env.observability.example`.

## 10.4 Lifecycle & graceful flush

The batch span/metric exporters must flush on shutdown or the last requests are
lost. AI-Parrot handles this automatically:

- An **`atexit`** hook (registered on first boot) flushes on process exit for any
  entrypoint — CLI, scripts, gunicorn workers.
- The autonomous server flushes **deterministically** in
  `AutonomousOrchestrator.stop()` before the worker exits.
- If you own the lifecycle, call `shutdown_observability()` yourself (aggregates
  the OTel and lightweight teardown paths; idempotent and safe when disabled).

> **Short-lived callers (scripts/CLIs/one-shot lambdas).**
> `_emit_after_call` and `_emit_failed_call` now **await** the global
> forwarding directly (since the post-FEAT-548 fix), so the end-of-call
> events — which carry all the metrics data — land before the caller's next
> line executes. The earlier fire-and-forget race (FEAT-548 Finding #2) is
> fixed for these events.
>
> `_emit_before_call` remains fire-and-forget (it is synchronous and
> carries no metrics data — the `gen_ai.client.request.count` counter is
> purely informational). If you need the request counter to land reliably
> in a short-lived script, call `await drain_lifecycle_events()` (from
> `parrot.observability.setup`) before `shutdown_telemetry()`:
>
> ```python
> from parrot.observability.setup import drain_lifecycle_events, shutdown_telemetry
>
> result = await client.ask("hello", model="gpt-4o")
> await drain_lifecycle_events()   # drains fire-and-forget Before events
> shutdown_telemetry()
> ```
>
> Long-running processes (servers, the autonomous orchestrator) are
> unaffected — they naturally yield between calls.

## 10.5 Invoke events carry the turn (question, response, turn id)

An in-process subscriber can write a complete turn log (prompt and reply) from the lifecycle events an
agent already emits, without coupling to agent code. Two events gained fields:

| Event | New fields |
|---|---|
| `AfterInvokeEvent` | `question`, `response`, `turn_id` |
| `InvokeFailedEvent` | `question`, `turn_id` (no `response`: a failed turn has none) |

All are `Optional[str]` with `None` defaults. `BeforeInvokeEvent.question` is unchanged (still cut to 512
characters); the full question travels on the two events above.

### Values

| Field | Value |
|---|---|
| `question` | the complete `question` argument of the invocation |
| `response` | the **persisted** answer text: after the OUTPUT guardrails in `ask` / `conversation` (an empty persisted string stays `""`); the streamed text in `ask_stream`. `None` when the client returned only structured output (a dict, a DataFrame, ...) — structured output is never stringified onto the event |
| `turn_id` | the bot's own turn id, the one persisted. `ask_stream` stamps it on the final `AIMessage` as well, whatever id the client minted. On `InvokeFailedEvent` it is `None` when the failure precedes its assignment |

Extraction never fails a turn: any attribute that cannot be read yields `None` for that field.

### Where the content does and does not travel

`question` and `response` are conversation content and stay in-process. They are named in
`INVOKE_CONTENT_FIELDS` (and the events they are dropped from in `INVOKE_CONTENT_EVENTS`), both in
`parrot.core.events.lifecycle.events.invoke`. Every exporter ai-parrot ships drops them and keeps `turn_id`:

| Exporter | Behaviour |
|---|---|
| Usage fan-out to the EventBus (`observability/fanout.py`) | `question` and `response` are in the forward denylist |
| Autonomous ledger (`LedgerEvent.from_lifecycle`) | removed from `event_data` for `AfterInvokeEvent` / `InvokeFailedEvent` only; `BeforeInvokeEvent.question` is still stored as before |
| `parrot.core.events.lifecycle.WebhookSubscriber` | posts them as `null` (same body shape, signature and retry behaviour) |

Import `WebhookSubscriber` from `parrot.core.events.lifecycle`, not from `navigator_eventbus`: the
upstream class posts `event.to_dict()` verbatim. A host that imports the upstream class, or that serializes
whole events with its own subscriber, must drop `INVOKE_CONTENT_FIELDS` itself or accept storing the
conversation content.

### Terminal-event rule

Each LLM invocation of `ask`, `ask_stream` and `conversation` emits exactly one of `AfterInvokeEvent` /
`InvokeFailedEvent`, and every subscriber receives it even if the calling task is cancelled meanwhile.

- `AfterInvokeEvent` is emitted last, once the turn is final: guardrails ran, the turn was persisted and every
  step whose failure reaches the caller (LLM close, context-manager exits, inline suggestions) completed.
- An exception that propagates out of the method, or a cancellation before that point, emits
  `InvokeFailedEvent` (`error_type="CancelledError"` for a cancellation).
- A stream closed by the caller emits `InvokeFailedEvent(error_type="GeneratorExit", error_message="Closed by caller")`.
- An LLM error absorbed by `ask_stream` into a fallback message is a completed turn and emits `AfterInvokeEvent`.
- An INPUT-guardrail-blocked request, and deterministic slash-command / direct-skill replies (`/skills`), make no
  LLM call and emit no invoke event at all.

### Writing a turn log

```python
from parrot.core.events.lifecycle.events import AfterInvokeEvent, InvokeFailedEvent


async def log_turn(event: AfterInvokeEvent | InvokeFailedEvent) -> None:
    ok = isinstance(event, AfterInvokeEvent)
    await turn_store.write(
        turn_id=event.turn_id,
        user_id=event.user_id,
        session_id=event.session_id,
        question=event.question,
        response=event.response if ok else None,
        status="ok" if ok else event.error_type,
    )


bot.events.subscribe(AfterInvokeEvent, log_turn)
bot.events.subscribe(InvokeFailedEvent, log_turn)
```

`TurnCompletedEvent` (FEAT-886) carries the saved turn too, but it is published to the turn bus only, never
to the lifecycle `EventRegistry`, and it is not emitted for failed turns; it is not the audit event.

## 10.6 Per-turn performance summary (FEAT-1037)

### Purpose

Investigating a Verizon chat 504 required instrumenting the client, tools and scoped setup separately. Ten main calls fell to three, while a parallel auxiliary call was visible on a repeat. Two subsequent sessions with warm datasets and encoder took 5.68 and 5.57 seconds through the calculation, including about 4.6 seconds resolving the view. Those sessions excluded LLM and HTTP time. A timeout alone cannot identify resource exhaustion.

To address this, AI-Parrot exposes one opt-in, privacy-preserving performance summary per logical turn across direct calls and AgentTalk, including cold setup, model rounds, tools, datasets and embedding reuse. The feature is **opt-in** via `AbstractBot.collect_turn_performance=True` (default off) and records only numeric, bounded fields — never prompts, payloads, identities or dataset names. When enabled, the system emits a `TurnPerformanceEvent` lifecycle event, logs a local `performance` entry, and invokes the overridable `on_turn_performance` hook.

### Public API

- [`TurnPerformanceMetrics`](ref:parrot.observability.turn) — frozen per-turn summary with bounded fields
- [`capture_turn_performance`](ref:parrot.observability.turn) — context manager for direct callers to own or borrow a turn measurement
- [`AbstractBot.collect_turn_performance`](ref:parrot.bots.abstract) — opt-in flag (default `False`)
- [`AbstractBot.on_turn_performance`](ref:parrot.bots.abstract) — hook to receive the sanitized terminal value
- [`AgentTalk`](ref:parrot.handlers.agent) — `agent_talk` boundary and `Server-Timing` header

### Configuration & Parameters

**Opt-in flag**

| Setting | Type | Default | Description |
|---|---|---|---|
| `collect_turn_performance` | `bool` | `False` | Enable per-turn performance collection on the bot |

**Metrics fields**

| Field | Unit | Meaning | Null vs zero |
|---|---|---|---|
| `boundary` | — | `direct` or `agent_talk` | — |
| `streaming` | — | `True` for streaming responses | — |
| `status` | — | `success`, `failed`, `paused`, `cancelled`, `closed` | — |
| `coverage` | — | `complete` or `partial` | `partial` when observations are lost |
| `total_ms` | ms | Wall-clock duration of the turn | — |
| `scoped_setup_ms` | ms | Scoped agent construction time | `None` = not measured |
| `catalog_resolution_ms` | ms | Catalog view resolution time | `None` = not measured |
| `dataset_fetch_ms` | ms | Dataset snapshot fetch time | `None` = not measured |
| `snapshot_wait_ms` | ms | Time waiting for a snapshot lock | `None` = not measured |
| `embedding_acquisition_ms` | ms | Encoder lease or load time | `None` = not measured |
| `llm_duration_ms` | ms | Total LLM API call time | `None` = not measured |
| `tool_duration_ms` | ms | Total tool body execution time | `None` = not measured |
| `first_chunk_ms` | ms | Time to first nonempty output | `None` = not measured |
| `llm_rounds` | count | Primary generations (including final response) | `None` = unknown |
| `tool_rounds` | count | Primary responses requesting tools | `None` = unknown |
| `provider_attempts` | count | Actual SDK send attempts | `None` = unknown |
| `retries` | count | Retries of the same logical generation | `None` = unknown |
| `auxiliary_calls` | count | Non-primary LLM calls | `None` = unknown |
| `repair_calls` | count | LLM calls for reformatting | `None` = unknown |
| `tool_dispatches` | count | Tool dispatch attempts | `None` = unknown |
| `tool_calls` | count | Actual tool body starts | `None` = unknown |
| `tool_failures` | count | Failed tool executions | `None` = unknown |
| `dataset_cache_hits` | count | Catalog snapshot cache hits | `None` = unknown |
| `dataset_cache_misses` | count | Catalog snapshot cache misses | `None` = unknown |
| `embedding_model_reused` | — | `True` on reuse, `False` on cold load | `None` = unavailable |

**Boundaries**

- `direct`: Starts at entry to `ask` or consumption of `ask_stream`; ends on terminal response, error, pause, cancellation or explicit close.
- `agent_talk`: Starts just before leasing the scoped agent (includes queueing and cold construction); ends on terminal response.

Phase totals may overlap (e.g., `llm_duration_ms` and `tool_duration_ms` run concurrently). `total_ms` is wall time.

### Usage Examples

**Enabling on an agent**

```python
from parrot.bots.abstract import AbstractBot

bot = MyAgent(name="my-agent", collect_turn_performance=True)
result = await bot.ask("hello")
```

**Overriding `on_turn_performance`**

```python
from parrot.observability.turn import TurnPerformanceMetrics

class MyAgent(AbstractBot):
    async def on_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
        # Custom handling: send to external system, enrich with business context, etc.
        self.logger.info("turn performance", extra={"performance": performance.model_dump()})
```

**Direct caller with `capture_turn_performance`**

```python
from parrot.observability.turn import capture_turn_performance

async def my_function():
    with capture_turn_performance(boundary="direct", streaming=False) as recorder:
        # ... do work ...
        recorder.add("llm_duration_ms", 123.4)
        recorder.add("tool_calls", 1)
    # `recorder.summary` is available after the context exits
```

**Sample sanitized summary**

The two-call fixture (primary calculation + formatting) yields:

```json
{"llm_rounds":2,"tool_rounds":1,"tool_calls":1,"provider_attempts":2}
```

**Sample `Server-Timing` header**

Non-streaming AgentTalk responses include a header listing measured, non-null durations:

```
Server-Timing: app;dur=5680.2, setup;dur=12.0, catalog;dur=4600.5, llm;dur=830.1, tool;dur=210.4
```

**PromQL for turn duration**

```promql
histogram_quantile(0.95, sum(rate(parrot_agent_turn_duration_bucket{agent_name="my-agent"}[5m])) by (le))
```

### Gotchas

- **Phase overlap**: Phase totals (`llm_duration_ms`, `tool_duration_ms`, etc.) may overlap because they measure wall time, not CPU time.
- **504 never carries the header**: A gateway-replaced 504 response never reaches the client, so the `Server-Timing` header is absent; use the log/metric for timeouts.
- **Streams carry no header**: Streaming responses send headers before the turn ends and never include `Server-Timing`.
- **Provider coverage**: Google provides exact generation accounting (Known Shortcut); other providers may report partial totals, in which case `coverage` becomes `partial`.
- **M4 fields need FEAT-1034/1035**: `dataset_cache_hits`, `dataset_cache_misses`, `snapshot_wait_ms` and `embedding_model_reused` require FEAT-1034 (dataset snapshots) and FEAT-1035 (shared encoder) to be merged.
- **No identifiers anywhere**: The `TurnPerformanceEvent` carries no user, session, tenant, prompt, dataset or model identifiers — only `agent_name` and the frozen summary.
- **Unknown vs zero**: `None` denotes an unknown or unmeasured value; `0` denotes an observed absence (e.g., `tool_calls=0` means no tools were executed).

### Related

- [10.5 Invoke events](#105-invoke-events-carry-the-turn-question-response-turn-id)
