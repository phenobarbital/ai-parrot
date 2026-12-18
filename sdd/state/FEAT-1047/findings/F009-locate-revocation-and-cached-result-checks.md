---
id: F009
query_id: Q009
type: grep
intent: "Locate revocation and cached result checks"
executed_at: 2026-12-18T23:30:12Z
duration_ms: 0
parent_id: null
depth: 0
---

# F009 — Locate revocation and cached result checks

## Summary

Subject identity is checked in semantic reads and source ownership. Resource revocation needs separate analysis.

## Citations

- path: `packages/ai-parrot-semantic/tests/test_handoff_contract.py`
  lines: 35
  excerpt: |
    subject_digest=subject_digest(identity.ctx),
- path: `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py`
  lines: 152
  excerpt: |
    await authorize_read(identity)
- path: `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py`
  lines: 187
  excerpt: |
    async def authorize_read(identity: SemanticRequestIdentity) -> None:
- path: `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py`
  lines: 206
  excerpt: |
    or snapshot.subject_digest != subject_digest(ctx)
- path: `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py`
  lines: 97
  excerpt: |
    def current_owner(self) -> str | None:

## Notes

Bounded search sample, up to 35 results.
