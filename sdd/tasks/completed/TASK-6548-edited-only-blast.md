# TASK-6548: Count only edited symbols in blast_symbols

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 "Edited symbols (G1)" and §3 Module 1. `blast_symbols` is the largest cause of strong routing because the collector queries every declared symbol, including those the task only references. Covers AC1–AC4.

---

## Scope

**Ladder**: R6 · reuses `_declared_qualnames` (`complexity_collectors.py:1238`) · est. 30 LOC

- Add the pure helper `_partition_contract_symbols`.
- Make `_collect_wiki_blast` query only the edited symbols, and return `not_applicable` before any plane lookup or subprocess when none is edited.
- Put `referenced_symbols` and `undeclared_modify_paths` in the details of every return path reached with declared symbols.
- Add the four M1 tests.

**NOT in scope**: the cyclomatic collector, thresholds, the contract schema, `downstream_tasks` (TASK-6549).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | Partition helper; edited-only loop; two detail lists |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | M1 tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityContract, ComplexityPolicy, ComplexityTarget, MetricEvidence  # verified: complexity_models.py:16,65,103
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_wiki_blast(worktree, contract, policy, semaphore)  # line 711; returns (metrics, target_hashes, wiki_hashes, versions, details)
async def _resolve_wiki_plane_root(worktree: Path, policy: ComplexityPolicy) -> Optional[Path]  # line 675
def _declared_qualnames(contract_symbols: Optional[Tuple[str, ...]], path: str) -> Tuple[str, ...]  # line 1238
# ComplexityTarget has .path and .action ("CREATE" | "MODIFY")
# test module: _run_blast(worktree, plane_root, subprocess_mock) uses the module constant _BLAST_CONTRACT; _BLAST_JSON is one impacted symbol
```

### Does NOT Exist
- ~~`ComplexityContract.edited_symbols`~~ — the model forbids extras; edited symbols are derived from paths.
- ~~`_partition_contract_symbols`~~ — created here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_wiki_blast",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_declared_qualnames"
  ]
}
```

---

## Implementation Notes

- `not_applicable` means "nothing edited". A measurement failure stays `unknown` with the observed count as a lower bound.
- Existing blast tests already declare `src/sample.py` as MODIFY. If one fails, fix its contract; do not relax the rule.

---

## Implementation Blueprint

### Steps (in order)
1. Add the helper above `_declared_qualnames` — *why*: it applies the same path rule.
2. Call it right after the `if not contract.contract_symbols` block — *why*: a task that edits no symbol must work without a wiki plane.
3. Iterate over `edited` and extend the details — *why*: the decision stays auditable.
4. Add the tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` (MODIFY)
```python
# occurrences: 1 — insert ABOVE `def _declared_qualnames(` (complexity_collectors.py:1238)
def _partition_contract_symbols(
    contract: ComplexityContract,
) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
    """Split declared symbols by whether the task edits their file.

    Args:
        contract: The task's parsed complexity contract.

    Returns:
        `(edited, referenced, undeclared_modify_paths)`, each in declaration order. `edited` holds the
        symbols whose path equals a MODIFY target; `undeclared_modify_paths` holds the Python MODIFY
        targets with no declared symbol. A malformed entry is never edited. Pure: no I/O.
    """
    symbols = contract.contract_symbols or ()
    modify_paths = [target.path for target in contract.targets if target.action == "MODIFY"]
    declared = {path: _declared_qualnames(symbols, path) for path in modify_paths}
    edited_ids = {f"sym:{path}#{name}" for path, names in declared.items() for name in names}
    edited = tuple(symbol for symbol in symbols if symbol in edited_ids)
    referenced = tuple(symbol for symbol in symbols if symbol not in edited_ids)
    undeclared = tuple(path for path in modify_paths if path.endswith((".py", ".pyi")) and not declared[path])
    return edited, referenced, undeclared
```
```python
# occurrences: 1 — insert ABOVE the comment
# `            # The wiki plane is git-ignored and built only in the MAIN checkout,` (complexity_collectors.py:743)
            edited, referenced, undeclared = _partition_contract_symbols(contract)
            scope_details: Dict[str, object] = {
                "referenced_symbols": list(referenced),
                "undeclared_modify_paths": list(undeclared),
            }
            if not edited:
                return (
                    {
                        "blast_symbols": MetricEvidence(
                            state="not_applicable",
                            reason="No declared contract symbol is in a file this task modifies",
                            source="wiki_collector",
                        )
                    },
                    {},
                    {},
                    {},
                    scope_details,
                )
```
```python
# occurrences: 1 — REPLACE `            for symbol in contract.contract_symbols:` (complexity_collectors.py:777)
            for symbol in edited:
# occurrences: 1 — REPLACE the metric_reason line (complexity_collectors.py:904)
                metric_reason = f"Union of impacted symbols across {len(edited)} edited contract symbols"
# success return: REPLACE its details dict
                {"blast_details": all_impacted_details, "unique_files": sorted(all_files), **scope_details},
```
**Why this shape**: the partition precedes the plane lookup so a docs task never depends on the wiki. Update the docstring of `_collect_wiki_blast` to say "over the EDITED symbols".

### FILL IN checklist
- [ ] plane-unavailable return — pass `scope_details` instead of `{}`; bounded by AC4.
- [ ] the two `except` returns — `scope_details` may be unbound there: initialise it to `{}` before the `try`; bounded by AC4.

---

## Acceptance Criteria

- [ ] AC1 — a symbol outside the MODIFY targets is never queried and never counted.
- [ ] AC2 — declared symbols with none edited give `not_applicable` with no subprocess and no plane lookup.
- [ ] AC3 — `contract_symbols: null` and a failed query of an edited symbol give `unknown`.
- [ ] AC4 — details carry both lists.
- [ ] `ruff check` passes on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py -q`

---

## Test Specification

Anchor: after `test_wiki_blast_reads_nested_symbol_id` (`test_complexity_collectors.py:586`). Patch `_resolve_wiki_plane_root` and `_run_subprocess` as `_run_blast` does.

| Test | Asserts |
|---|---|
| `test_blast_queries_only_edited_symbols` | one edited and one referenced symbol: one subprocess call, for the edited one; `referenced_symbols` lists the other |
| `test_blast_not_applicable_when_no_symbol_is_edited` | MODIFY target is a `.md`: `not_applicable`; neither the resolver nor the subprocess is called |
| `test_blast_failure_of_edited_symbol_is_still_unknown` | two edited symbols, one exits 1: `unknown` and the other's count as value |
| `test_partition_records_undeclared_modify_paths` | undeclared `.py` listed, `.md` not; a malformed entry is in `referenced` |

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6548
- Feature: sdd-complexity-blast-scope
- Implementation SHA: ae897a1f2e8fe7c585f27ea6a0b26d727b92e762
- Closed at (UTC): 2026-12-17T00:11:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 141.5s · Tokens: 1030928/7079 |
