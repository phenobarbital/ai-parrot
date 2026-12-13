# TASK-5784: Glossary view (layer composition) and block rendering

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5781, TASK-5782
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5. `GlossaryView` composes up to four plane banks (agent-tenant > agent > shared-tenant >
shared) into one merged bank and keeps a matcher over it, refreshing when a bank file changes.
`render_glossary_block` turns matches into the text block injected into a prompt, within a budget. Bots
(TASK-5796), the `wiki_query` preamble (TASK-5787) and the prompt hook (TASK-5790) all render through it.

---

## Scope

- Create `glossary/render.py` (stdlib only): `render_glossary_block` and `LAYER_ORDER`.
- Create `glossary/view.py`: `GlossaryView` with `resolve`, `render`, `lookup`, `bank`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py`.

**NOT in scope**: deciding which layer directories apply (`locations.layer_dirs`, TASK-5782); bot wiring.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/render.py` | CREATE | Block rendering with budget |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/view.py` | CREATE | Layer composition + cached matcher |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher, normalize_text   # TASK-5781
from parrot.knowledge.wiki.glossary.bank import load_bank, merge_banks               # TASK-5782
```

### Existing Signatures to Use
```python
# glossary/matcher.py (TASK-5781)
class GlossaryMatcher:
    def __init__(self, bank: Mapping[str, Any], *, fuzzy: bool = True) -> None
    def match(self, text: str) -> list[dict[str, Any]]   # dicts: surface, alias, lane, confidence, senses
# glossary/bank.py (TASK-5782)
def load_bank(plane_dir: Path) -> dict[str, Any] | None
def merge_banks(banks: Sequence[Mapping[str, Any]]) -> dict[str, Any]   # highest precedence first
BANK_NAME = "bank.json"
```

### Does NOT Exist
- ~~`GlossaryView`, `render_glossary_block`~~ — created here.
- ~~`GlossaryBudget` import in `render.py`~~ — `render.py` takes plain ints (stdlib-only, hook path);
  `view.render` unpacks the `GlossaryBudget` model.
- ~~`parrot.knowledge.wiki.store.estimate_tokens` in `render.py`~~ — not importable on the hook path; use the
  `len(text) // 4` heuristic (the same fallback `estimate_tokens` uses without tiktoken).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/render.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/view.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Block format (spec §3 Module 5 — fixed)
```
<glossary>
Internal terms used in this request. Apply these meanings.
- <name> (also: <alias>, <alias>): <definition>
- <name> — <N> senses, pick the one that fits:
  1. <definition>
  2. <definition>
- <name> (possible match for "<surface>"): <definition>
- <name> (deprecated, use <replacement name>): <definition>
Also known, not shown — call <tool_hint>: <name>, <name>
</glossary>
```
- "also:" lists up to 3 aliases other than the normalized name; omit the parenthesis when there are none.
- Several senses of one alias → the "N senses" form. Fuzzy matches use the "possible match" form.
- A deprecated sense shows its replacement's **name** (looked up by `replaced_by` id in the bank; fall back
  to the id).
- **Budget order**: higher-precedence layer first (`LAYER_ORDER = ("agent_tenant", "agent", "shared_tenant",
  "shared", "repo")`), then exact before fuzzy, then longer alias first. A term matched twice renders once.
  A term that does not fit `max_terms` or `max_tokens` goes to the tail. Tokens are `len(text) // 4`.
- **One-hop expansion**: after the matched terms, entries named in `related` of included senses are appended
  (plain single-sense form) while `max_expansion` and the token budget allow.
- Return `""` when there is nothing to render. `tool_hint=None` omits the tail line.

### View rules
- `GlossaryView(layers)` takes `(layer_name, plane_dir)` pairs in precedence order.
- Bank files are re-checked (`stat().st_mtime_ns`) at most once every `refresh_seconds`; on any change the
  merged bank and its matcher are rebuilt. A missing or invalid bank is treated as empty.
- All methods are synchronous and do file I/O; async callers wrap them in `asyncio.to_thread`.
- `lookup(ref)`: entries whose `term_id` equals `ref`, or whose normalized name or any alias equals
  `normalize_text(ref)` (case-sensitive aliases compared as given), in merged-bank order.

---

## Implementation Blueprint

### Steps (in order)
1. Create `render.py` — *why*: one renderer for bots, preamble and hook.
2. Create `view.py` — *why*: bots need the merged bank per (agent, tenant) with cheap refresh.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/render.py` (CREATE)
```python
"""Render glossary matches into a prompt block within a budget (FEAT-917). Standard library only."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

LAYER_ORDER = ("agent_tenant", "agent", "shared_tenant", "shared", "repo")
HEADER = "Internal terms used in this request. Apply these meanings."
MAX_ALIASES_SHOWN = 3


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (len // 4, minimum 1)."""
    return max(1, len(text) // 4)


def render_glossary_block(
    matches: Sequence[Mapping[str, Any]],
    bank: Mapping[str, Any],
    *,
    max_terms: int = 12,
    max_tokens: int = 600,
    max_expansion: int = 3,
    tool_hint: str | None = "define_term",
) -> str:
    """Return the <glossary> block, or '' when there is nothing to render."""
    if not matches:
        return ""
    # FILL IN: order matches (layer, lane, alias length), de-duplicate terms, format lines per the block
    #   format, enforce max_terms / max_tokens (count the header and footer too), expansion, tail
    #   — bounded by the Block format and budget rules above
    raise NotImplementedError
```
**Why this shape**: signature fixed by spec §3 Module 5; plain ints keep it stdlib-only for the hook.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/view.py` (CREATE)
```python
"""Merged, refreshing glossary view over one or more planes (FEAT-917)."""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from parrot.knowledge.wiki.glossary.bank import BANK_NAME, load_bank, merge_banks
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher, normalize_text
from parrot.knowledge.wiki.glossary.render import render_glossary_block

logger = logging.getLogger(__name__)


class GlossaryView:
    """Compose layer banks (highest precedence first) and match text against the result."""

    def __init__(self, layers: Sequence[tuple[str, Path]], *, fuzzy: bool = True,
                 refresh_seconds: float = 30.0) -> None:
        self._layers = list(layers)
        self._fuzzy = fuzzy
        self._refresh_seconds = refresh_seconds
        self._checked_at = 0.0
        self._mtimes: tuple[int | None, ...] = ()
        self._bank: dict[str, Any] = {"schema_version": 1, "version": "", "entries": []}
        self._matcher = GlossaryMatcher(self._bank, fuzzy=fuzzy)

    def _refresh(self) -> None:
        """Reload and re-merge when any bank file changed (checked at most every refresh_seconds)."""
        # FILL IN: monotonic throttle; stat each plane_dir / BANK_NAME (missing -> None); on change:
        #   load_bank each (None -> skip), merge_banks, rebuild self._matcher — bounded by View rules
        raise NotImplementedError

    def resolve(self, text: str) -> list[dict[str, Any]]:
        """Matches for ``text`` against the merged bank; [] when no layer has a bank."""
        self._refresh()
        return self._matcher.match(text)

    def render(self, matches: Sequence[Mapping[str, Any]], budget: Any, *, tool_hint: str | None = "define_term") -> str:
        """Render ``matches`` with a GlossaryBudget (max_terms, max_tokens, max_expansion)."""
        return render_glossary_block(matches, self._bank, max_terms=budget.max_terms,
                                     max_tokens=budget.max_tokens, max_expansion=budget.max_expansion,
                                     tool_hint=tool_hint)

    def lookup(self, ref: str) -> list[dict[str, Any]]:
        """Bank entries whose id, name or alias equals ``ref`` (normalized), highest layer first."""
        self._refresh()
        raise NotImplementedError  # FILL IN: per View rules

    @property
    def bank(self) -> Mapping[str, Any]:
        self._refresh()
        return self._bank

    @property
    def layers(self) -> list[tuple[str, Path]]:
        """The ``(layer_name, plane_dir)`` pairs this view composes, highest precedence first."""
        return list(self._layers)
```
**Why this shape**: spec §3 Module 5 skeleton plus two decided additions: a `tool_hint` passthrough (the wiki
preamble points at `glossary_define`, bots at `define_term`) and `layers`, which `define_term` (TASK-5797) uses
to open the plane that owns a matched entry and read its long body (the bank holds only short definitions).
The view is shared by concurrent requests: keep per-call state out of it (spans travel in the match dicts).

### FILL IN checklist
- [ ] `render_glossary_block` — ordering, formats, budget, expansion, tail
- [ ] `GlossaryView._refresh` — throttled mtime check and rebuild
- [ ] `GlossaryView.lookup`
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] With 15 matches and `max_terms=12`, 12 terms render and the other 3 are named in the tail.
- [ ] Higher-precedence layer terms survive truncation before lower ones; exact before fuzzy.
- [ ] Two senses of one alias render in the "N senses" form; a fuzzy match renders as "possible match";
      a deprecated term names its replacement.
- [ ] Expansion adds at most `max_expansion` related terms and never exceeds `max_tokens`.
- [ ] `render_glossary_block([], bank) == ""`; `tool_hint=None` drops the tail.
- [ ] A view picks up a changed bank after the refresh window (use `refresh_seconds=0` in tests).
- [ ] A view whose layers have no bank returns `[]` from `resolve`.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py
from types import SimpleNamespace

from parrot.knowledge.wiki.glossary.bank import write_bank
from parrot.knowledge.wiki.glossary.render import render_glossary_block
from parrot.knowledge.wiki.glossary.view import GlossaryView


def _e(tid, name, aliases, layer="shared", **kw):
    return {"term_id": tid, "name": name, "definition": f"{name} means x.", "aliases": aliases,
            "case_sensitive": False, "status": kw.get("status", "active"), "replaced_by": kw.get("replaced_by"),
            "related": kw.get("related", []), "layer": layer}


def _m(entry, lane="exact", alias=None):
    return {"surface": entry["name"], "alias": alias or entry["aliases"][0], "lane": lane,
            "confidence": 1.0, "senses": [entry]}


def test_render_budget_order():
    entries = [_e(f"term:t{i}", f"Term {i}", [f"term {i}"]) for i in range(15)]
    bank = {"schema_version": 1, "version": "1", "entries": entries}
    block = render_glossary_block([_m(e) for e in entries], bank, max_terms=12)
    assert block.count("\n- ") == 12
    assert "call define_term: Term 12, Term 13, Term 14" in block


def test_render_multiple_senses_fuzzy_deprecated():
    a, b = _e("term:lane.a", "Lane", ["lane"]), _e("term:lane.b", "Lane", ["lane"])
    new = _e("term:new", "New Thing", ["new thing"])
    old = _e("term:old", "Old Thing", ["old thing"], status="deprecated", replaced_by="term:new")
    bank = {"schema_version": 1, "version": "1", "entries": [a, b, new, old]}
    block = render_glossary_block([{**_m(a), "senses": [a, b]}, _m(old, lane="fuzzy")], bank)
    assert "2 senses" in block and "possible match" in block and "use New Thing" in block


def test_one_hop_expansion_cap():
    rel = [_e(f"term:r{i}", f"Rel {i}", [f"rel {i}"]) for i in range(5)]
    root = _e("term:root", "Root", ["root"], related=[r["term_id"] for r in rel])
    bank = {"schema_version": 1, "version": "1", "entries": [root, *rel]}
    block = render_glossary_block([_m(root)], bank, max_expansion=3)
    assert sum(f"Rel {i}" in block for i in range(5)) == 3


def test_view_refresh(tmp_path):
    plane = tmp_path / "shared"
    plane.mkdir()
    view = GlossaryView([("shared", plane)], refresh_seconds=0)
    assert view.resolve("the sabana") == []
    write_bank(plane, {"schema_version": 1, "version": "2", "entries": [_e("term:sabana", "Sábana", ["sabana"])]})
    assert view.resolve("the sabana")[0]["senses"][0]["term_id"] == "term:sabana"
    budget = SimpleNamespace(max_terms=12, max_tokens=600, max_expansion=3)  # duck-typed GlossaryBudget
    assert "Sábana" in view.render(view.resolve("the sabana"), budget)
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5781 and TASK-5782 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5784 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 412s · Tokens: n/a. Merge-tier run: 38 passed. No corrections; one low finding filed.

**Deviations from spec**: none
