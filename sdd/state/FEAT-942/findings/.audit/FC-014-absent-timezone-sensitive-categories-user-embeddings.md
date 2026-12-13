---
id: FC-014
query_id: Q047
type: grep
intent: "Find any existing sensitive / special-category / PII filtering in memory."
executed_at: 2026-12-03T02:13:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-014 — Not present today: special-category filter, user timezone, user-atom embeddings, session column

## Summary

Four things the proposal assumes or needs do NOT exist in `packages/ai-parrot/src/parrot/memory/`:
(1) No special-category (art. 9) / sensitive / PII classifier: grep
`special.categor|sensitive|prohibit|forbidden_categor|\bpii\b` returns zero hits. The only privacy filters
are the dream distill prompt's `personal_data` flag and `redact_text` (FC-006). "Categorías prohibidas se
descartan antes del LLM" requires a new deterministic classifier with no precedent here.
(2) No user timezone: grep `ZoneInfo|timezone_name|user_timezone` returns zero hits; every `tzinfo` hit only
normalises to UTC. Trigger validation "en la zona horaria del scope" has no source of truth.
(3) No embeddings on user knowledge: `memory/user/*.py` never embeds; recall is lexical. Gate stages
"coseno ≥ τ_dup / τ_link / τ_attach" over atoms need a new embedding step and storage.
(4) No `session_id` or `created_at` column on `user_knowledge`: "≥s sesiones, ≥d días" support must be
derived by parsing `evidence_refs` (chatstorage refs carry the session; `event:` refs do not) and from the
JSON payload's `created_at`.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 59-74
  symbol: `_SCHEMA`
  excerpt: |
    CREATE TABLE IF NOT EXISTS user_knowledge (
        knowledge_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
        kind TEXT NOT NULL, normalized_key TEXT, context_key TEXT NOT NULL, provenance TEXT NOT NULL,
        status TEXT NOT NULL, updated_at TEXT NOT NULL, valid_from TEXT, expires_at TEXT,
        searchable_text TEXT NOT NULL, payload TEXT NOT NULL);

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 23-23
  symbol: `query_terms`
  excerpt: |
    from parrot.memory.lexical import query_terms

- path: `packages/ai-parrot/src/parrot/memory/user/models.py`
  lines: 61-68
  symbol: `_utc_exact`
  excerpt: |
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("timestamps must be aware UTC datetimes")

- path: `packages/ai-parrot/src/parrot/memory/user/extraction.py`
  lines: 132-132
  symbol: `extract_user_knowledge`
  excerpt: |
    evidence = event.evidence_refs or (f"event:{event.event_id}",)

- path: `packages/ai-parrot/src/parrot/memory/dream/runner.py`
  lines: 15-15
  symbol: `redact_text`
  excerpt: |
    from parrot.security.redaction import redact_text

## Notes

Absence claims — candidates for `absent` probe checks: pattern `ZoneInfo` and pattern `special.categor` under
`packages/ai-parrot/src/parrot/memory`. When evidence is only `event:<id>`, the session is recoverable via
`response_episode_id(event_id)` → episode namespace, i.e. only if episodic memory is also enabled.
`parrot.security.redaction.redact_text` was not read — it may offer reusable PII patterns.
[cross-lane: type=wiki_query, intent=Does parrot.security.redaction expose category-level detectors reusable as a forbidden-category gate?]
