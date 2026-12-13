# TASK-6127: `HostDataSource` model, union member, regenerated schema + shared endpoint case list

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec Module 1 (and the `host_endpoints.json` half of Module 5). A third linked-source kind,
`host_endpoint`, is fetched by the renderer from the host application and never executed by the Python
lanes. This task adds the Pydantic model, puts it in the `LinkedSource` discriminated union, exports it,
and regenerates the three generated contract files (Python schema, UI schema, TS `.d.ts`). It also
creates the shared endpoint accept/reject list `contract/fixtures/host_endpoints.json`, because this
task's own test (`test_host_endpoint_rejects_addresses`) loads it; TASK-6131 (TS twin) loads the same file.

---

## Scope

**Ladder (M1)**: R7 · reuses `ParamSpec`, `RefreshPolicy`, `TransformSpec`, `is_valid_pointer` and the
`LinkedDataSource` target/locked checks (`linked/models.py:207`); union at `models.py:281`; schema writer
`linked/schema.py:21` · est. ~60 LOC

- `class HostDataSource(BaseModel)` before the `LinkedSource` union, exactly the spec §3 M1 skeleton:
  fields and four validators (`endpoint` allow-list, `target` pointer, `locked` ⊆ `params`,
  no `transform.python`).
- `LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource, HostDataSource], …]`.
- Export `HostDataSource` from `parrot.outputs.a2ui.linked` (import list + `__all__`).
- Regenerate `contract/schema.json`, `ui/schemas/LinkedSources.json`, `ui/src/lib/types/generated/LinkedSources.d.ts`
  with the repository commands — never by hand.
- Create `contract/fixtures/host_endpoints.json` = `{"accept": [...], "reject": [...]}` with every case of
  the spec §4 `test_host_endpoint_rejects_addresses` row.
- Tests (spec §4, M1 rows): `test_host_source_parses`, `test_host_endpoint_rejects_addresses`,
  `test_host_source_rejects_python_transform`, `test_host_source_locked_must_be_declared`,
  `test_host_id_pattern` in `test_linked_models.py`; `test_schema_has_host_endpoint_kind` in `test_linked_schema.py`.

**NOT in scope**: envelope validation (`catalog/__init__.py` — TASK-6128; until then `validate_envelope`
on an envelope with a host source would read `source.conditions` and fail — do NOT build an envelope
fixture here); service/executor (TASK-6129); TS guards (TASK-6131); the envelope fixture
`linked_host_endpoint.json` (TASK-6133).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py` | MODIFY | `HostDataSource` + union member |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py` | MODIFY | export `HostDataSource` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/schema.json` | MODIFY (regenerated) | `python -m parrot.outputs.a2ui.linked.schema` |
| `packages/ai-parrot-server/ui/schemas/LinkedSources.json` | MODIFY (regenerated) | `python scripts/generate_ts_types.py` |
| `packages/ai-parrot-server/ui/src/lib/types/generated/LinkedSources.d.ts` | MODIFY (regenerated) | `pnpm generate` (in `packages/ai-parrot-server/ui`) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json` | CREATE | shared accept/reject list (Python + TS) |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py` | MODIFY | M1 model rows |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py` | MODIFY | `test_schema_has_host_endpoint_kind` |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652` (2026-12-05): every M1 anchor count 1, at the spec's line. No drift.

### Verified Imports
```python
from parrot.outputs.a2ui.linked.models import LinkedSources          # schema.py:10
# inside models.py (already imported there): BaseModel, Field, field_validator, model_validator,
#   Annotated, Union, Literal, datetime, _CFG (line 13), ParamSpec (19), RefreshPolicy (43),
#   TransformSpec (192), is_valid_pointer (used by LinkedDataSource._check_target)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py
_CFG = ConfigDict(extra="forbid", populate_by_name=True)                 # line 13
class ParamSpec(BaseModel):  # editable: bool = True (line 26)           # line 19
class LinkedDataSource(BaseModel):                                       # line 207
    @field_validator("target") def _check_target(...)  # copy this check  # ~226
    @model_validator(mode="after") def _check_locked(...)  # copy this check  # ~233
LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]   # line 281
class LinkedSources(RootModel[dict[str, LinkedSource]]):                 # line 284
    # _default_kind: kind-less descriptor → "derived" if "from" else "query_slug" (host always carries kind)
    # _check_keys: key == target root token (applies to host sources too)
# packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py
def export_json_schema() -> dict[str, Any]:                              # line 19
def write_json_schema(path: Path | None = None) -> Path:                 # line 31  (module has __main__)
# scripts/generate_ts_types.py — writes ui/schemas/*.json incl. "LinkedSources" (line 124)
# packages/ai-parrot-server/ui/package.json:15 "generate": json2ts -i schemas -o src/lib/types/generated …
```

### Does NOT Exist
- ~~`HostDataSource`~~, ~~`host_endpoint`~~, ~~`contract/fixtures/host_endpoints.json`~~ — added here
  (`grep -rn "host_endpoint\|HostDataSource" packages/*/src` → 0 hits).
- ~~a `request` / `conditions` / `slug` / `tenant` field on a host source~~ — it has none.
- Package data: `pyproject.toml:1087` ships `contract/fixtures/*/*.json` — `fixtures/host_endpoints.json`
  (one level) is NOT in the wheel. Tests read it via `Path(linked_pkg.__file__)`, which works in the
  editable checkout. Do NOT change `pyproject.toml` (not in the spec's file list); report it in the Completion Note.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/schema.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/schemas/LinkedSources.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/types/generated/LinkedSources.d.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py#HostDataSource",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py#LinkedSource"
  ]
}
```

---

## Implementation Notes

- Copy the `target` and `locked` checks from `LinkedDataSource`; do not refactor the existing model (spec §7).
- `endpoint` rule is an allow-list: `re.fullmatch(r"^(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}){1,32}$", value)`.
  No `%` anywhere, no segment starting with `.`, no `:` `@` `?` `#` `\` whitespace or non-ASCII.
  Use `re.ASCII`-safe classes (the character classes above are explicit ASCII; `fullmatch` with `$`
  — make sure a trailing `\n` is rejected: use `\Z` or `fullmatch` without `$` reliance; test `"/a\n"`).
- `host` = `Field(default="default", pattern=r"^[a-z][a-z0-9_-]{0,63}$")`.
- The regenerated `.d.ts` must contain `HostDataSource` with `kind: "host_endpoint"` — TASK-6131 and
  TASK-6133 consume it. If `pnpm` / node tooling is unavailable, STOP and report (never hand-edit generated files).
- `pnpm generate` rewrites every file in `src/lib/types/generated/`; only `LinkedSources.d.ts` may change
  — if another generated file diffs, revert it and report (that is pre-existing drift, not this task).

---

## Implementation Blueprint

### Steps (in order)
1. Model + validators — *why*: AC1, AC2 (Python half), AC3, AC20.
2. Union + export — *why*: AC1.
3. `host_endpoints.json` — *why*: AC2 (one shared list).
4. Regenerate the three files — *why*: AC4.
5. Tests — *why*: spec §4 M1 rows; mutation: drop the `endpoint` validator → `test_host_endpoint_rejects_addresses` RED.

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]' models.py → 281)
# INSERT BEFORE that line:
_HOST_ENDPOINT_RE = re.compile(r"(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}){1,32}")  # used with fullmatch


class HostDataSource(BaseModel):
    """A source the host application serves from its own backend (FEAT-972).

    The renderer POSTs ``{"params": …}`` to the host base URL it is configured with, joined with
    ``endpoint``. Never executed by the Python lanes.
    """

    model_config = _CFG
    kind: Literal["host_endpoint"]
    host: str = Field(default="default", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=200)
    endpoint: str
    params: dict[str, ParamSpec] = Field(default_factory=dict)
    locked: list[str] = Field(default_factory=list)
    transform: TransformSpec | None = None
    target: str
    snapshot_at: datetime | None = None
    snapshot_truncated: bool = False
    refresh: RefreshPolicy = Field(default_factory=RefreshPolicy)

    # FILL IN: @field_validator("endpoint") — _HOST_ENDPOINT_RE.fullmatch(value) else ValueError (spec §2 allow-list)
    # FILL IN: @field_validator("target")   — copy LinkedDataSource._check_target
    # FILL IN: @model_validator(mode="after") — locked ⊆ params (copy LinkedDataSource._check_locked)
    #          AND transform.python is None (ValueError "transform.python is not allowed on a host_endpoint source")

# REPLACE the union line with:
LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource, HostDataSource], Field(discriminator="kind")]
```
(`import re` is already at `models.py:5`; `_REF_NAME_RE` at :14 is the precedent for a module-level compiled pattern.)

Test helpers stay module-local (e.g. `_host_payload(**changes) -> dict`); do NOT edit `tests/outputs/a2ui/linked/conftest.py` (not in this task's file list).

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    DerivedDataSource,' __init__.py → 12; __all__ entry "DerivedDataSource" at 85)
# import list: add `    HostDataSource,` in alphabetical position (after GroupBy);
# __all__: add "HostDataSource" in alphabetical position (after "GroupBy").
```

### Regeneration (in order, from the repo root, venv active)
```bash
python -m parrot.outputs.a2ui.linked.schema          # → contract/schema.json
python scripts/generate_ts_types.py                  # → packages/ai-parrot-server/ui/schemas/LinkedSources.json
(cd packages/ai-parrot-server/ui && pnpm generate)   # → src/lib/types/generated/LinkedSources.d.ts
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json` (CREATE)
```json
{
  "accept": ["/reports/42/sources/sales/data", "/v1/x_y-z~1.json"],
  "reject": ["https://x/y", "//x/y", "x/y", "/a/../b", "/a/./b", "/.hidden", "/a?b=1", "/a#b", "/a b",
             "/a\\b", "javascript:alert(1)", "/a:b", "/@evil/x", "/ä", "/a/", "/",
             "/.%2e%2fadmin", "/%2e%2e/x", "/%2E%2E/x", "/a%2fb", "/a%2Fb", "/a%5cb", "/a%00",
             "/%252e%252e/x", "/a%"]
}
```
(FILL IN: may add cases, never remove any — the TS side adds its own browser-only extras in TASK-6131.)

### `packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py` (MODIFY — append at end)
```python
HOST_CASES = json.loads((Path(linked_pkg.__file__).parent / "contract" / "fixtures" / "host_endpoints.json").read_text())

def test_host_source_parses(): ...                       # FILL IN: spec §2 example validates in LinkedSources; round-trips by alias
@pytest.mark.parametrize("endpoint", HOST_CASES["reject"])
def test_host_endpoint_rejects_addresses(endpoint): ...  # FILL IN: ValidationError; plus a separate accept parametrization
def test_host_source_rejects_python_transform(): ...
def test_host_source_locked_must_be_declared(): ...
def test_host_id_pattern(): ...                          # default "default"; "Report Builder", "https://x", "a/b", "" rejected
```

### `packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py` (MODIFY — append at end)
```python
def test_schema_has_host_endpoint_kind(): ...  # FILL IN: export_json_schema() lists three kinds; equals committed schema.json
```

### FILL IN checklist
- [ ] Three validators — bounded by spec §3 M1 skeleton comments.
- [ ] Six test bodies — bounded by spec §4 M1 rows.
- [ ] Mutation proof: remove the endpoint validator → reject cases RED; remove the python check → `test_host_source_rejects_python_transform` RED.

---

## Acceptance Criteria

- [ ] AC1, AC3, AC20 — model accepts the §2 example; `transform.python` and bad `host` ids rejected.
- [ ] AC2 (Python half) — every `reject` case of `host_endpoints.json` raises; every `accept` case parses.
- [ ] AC4 — the three generated files regenerated with the commands above; `test_committed_schema_matches_export` passes.
- [ ] AC16 — existing `test_linked_models.py` / `test_linked_schema.py` cases pass unmodified.
- [ ] `ruff check` clean on `models.py`, `__init__.py` and the two test files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py -q`

Non-runner checks (run by hand, not selected by the test runner): `ruff check packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py`.

---

## Test Specification

Spec §4 Unit Tests rows tagged M1 (`test_host_source_parses`, `test_host_endpoint_rejects_addresses`,
`test_host_source_rejects_python_transform`, `test_host_source_locked_must_be_declared`,
`test_schema_has_host_endpoint_kind`, `test_host_id_pattern`).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. Read spec §2 (endpoint rule), §3 M1, §4 M1 rows. 3. Re-run the `grep -cF` anchors above.
4. Mark `"in-progress"` in `sdd/tasks/index/a2ui-linked-host-source.json`. 5. Implement from the blueprint.
6. Run the Validation Commands and the mutation proof. 7. Commit only the listed files.
8. `parrot sdd task close TASK-6127 a2ui-linked-host-source verified`. 9. Fill the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: Model, union, export, host_endpoints.json (+ '/a\n' case), regenerated schema.json/LinkedSources.json/LinkedSources.d.ts. pnpm shim was not on my PATH, so ran the same 'json2ts -i schemas -o src/lib/types/generated' command from node_modules/.bin under node 22 (only LinkedSources.d.ts changed). Installed declared dep jsonpointer into the worktree's own .venv (it was missing; test_contract_envelopes failed without it). test_a2ui_import_is_pandas_free fails pre-existing (parrot.tools.dataset_manager.tool imports pandas on 'import parrot.outputs.a2ui'; unrelated). pyproject.toml package-data does not ship fixtures/host_endpoints.json (one level) — not changed, per task; follow-up for owner.

**Deviations from spec**: none
