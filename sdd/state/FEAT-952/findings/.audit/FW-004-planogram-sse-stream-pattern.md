---
id: FW-004
query_id: Q004
type: wiki_page
intent: "Read the second SSE implementation (job-status stream) as a pattern reference."
executed_at: 2026-12-04T00:12:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-004 — Planogram job-status SSE uses named events and a poll loop

## Summary

`PlanogramComplianceHandler._sse_stream(job_id)` is a small polling SSE stream: minimal headers (`Content-Type`, `Cache-Control`, `X-Accel-Buffering`), named events (`event: status`, `event: error`), swallows `asyncio.CancelledError` on client disconnect and always `write_eof()` in `finally`. It is the only in-repo use of the SSE `event:` field; it sends no `id:`/`retry:` fields and no keep-alive comments.

## Citations

- path: `packages/ai-parrot-pipelines/src/parrot_pipelines/handlers/planogram_compliance.py`
  lines: 261-296
  symbol: `PlanogramComplianceHandler._sse_stream`
  excerpt: |
    response = web.StreamResponse(
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )
    await response.prepare(self.request)
    ...
    await response.write(f"event: status\ndata: {event_data}\n\n".encode())

## Notes

Wiki id: `sym:packages/ai-parrot-pipelines/src/parrot_pipelines/handlers/planogram_compliance.py#PlanogramComplianceHandler._sse_stream` (score 1.00). Pattern reference only — unrelated to bot streaming.
