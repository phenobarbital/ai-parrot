# TASK-5956: Configuration keys for intentions, tools and consolidation

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5953
**Assigned-to**: unassigned

---

## Context

Module 4 of the spec (§3 "Module 4: Configuration", Phase 1). Every capability of this feature is off
by default (G8). This task adds the opt-in flags and budgets to `AgentMemoryConfig` and
`MemoryConfig`, mirrored in both, plus a dependency validator on `AgentMemoryConfig`. It also copies
every key one-to-one in `_manager_config`. `user_consolidation` embeds `GateConfig` from TASK-5953.

The schema keys (`enable_user_schemas`, `schema_context_tokens`, `max_schema_llm_calls_per_day`) are
added now, as the spec's M4 fixes them. Nothing reads them until Phase 3.

---

## Scope

**Ladder**: R6 · reuses `AgentMemoryConfig` `agent_memory/models.py:34`, `MemoryConfig` `unified/models.py:172`, `_manager_config` `agent_memory/factory.py:100` · est. ~45 LOC

- Add the eleven keys to `AgentMemoryConfig` and the ten keys (all but `user_embedding`) to `MemoryConfig`.
- Add the `AgentMemoryConfig` model validator: every flag requires `enable_user_memory`, and
  `enable_user_schemas` and `user_embedding` require `enable_user_consolidation`.
- Copy the ten keys in `_manager_config`. `user_embedding` stays in `AgentMemoryConfig` (TASK-5959 consumes it).
- Add tests to `tests/memory/agent_memory/test_config.py`.

**NOT in scope**: any consumer of these keys (TASK-5957, TASK-5958, TASK-5959), and the embedding
provider acquisition in `create_memory_manager` (TASK-5959).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/agent_memory/models.py` | MODIFY | Eleven keys and the dependency validator |
| `packages/ai-parrot/src/parrot/memory/unified/models.py` | MODIFY | Ten mirrored keys on `MemoryConfig` |
| `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py` | MODIFY | One-to-one mapping in `_manager_config` |
| `packages/ai-parrot/tests/memory/agent_memory/test_config.py` | MODIFY | `test_derived_flags_require_user_memory` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict, Field                          # memory/agent_memory/models.py:11 (add model_validator)
from parrot.memory.episodic.local_embedding import EpisodicEmbeddingConfig  # memory/agent_memory/models.py:13 (already imported)
from parrot.memory.gate import GateConfig                                  # created by TASK-5953
from parrot.memory.agent_memory.models import AgentMemoryConfig            # memory/agent_memory/models.py:34
from parrot.memory.unified.models import MemoryConfig                      # memory/unified/models.py:172
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/agent_memory/models.py
class AgentMemoryConfig(BaseModel):                     # line 34 — model_config extra="forbid" (line 37)
    enable_user_memory: bool = False                    # line 40
    max_user_records: int = Field(default=20, ge=0, le=100)   # line 67 (anchor)
    def __init__(self, **data: Any) -> None             # line 77 — rejects enable_long_term_memory; keep it

# packages/ai-parrot/src/parrot/memory/unified/models.py
from pydantic import BaseModel, ConfigDict, Field, model_validator   # line 17
class MemoryConfig(BaseModel):                          # line 172
    user_priority: Literal["high", "normal"] = "normal" # line 217 (anchor)

# packages/ai-parrot/src/parrot/memory/agent_memory/factory.py
def _manager_config(config: AgentMemoryConfig) -> MemoryConfig:   # line 100
        user_priority=config.user_memory_priority,                 # line 120 (anchor, last kwarg of MemoryConfig(...))
```

### Does NOT Exist
- ~~`enable_intentions`, `enable_user_memory_tools`, `enable_user_consolidation`, `user_consolidation`, `user_embedding`, `enable_user_schemas`~~ on either config: none exist.
- ~~a dependency validator on `MemoryConfig`~~: the spec puts the validator on `AgentMemoryConfig` only. `MemoryConfig` keeps only its legacy weight check.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/agent_memory/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/unified/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/agent_memory/factory.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/agent_memory/test_config.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/models.py#AgentMemoryConfig",
    "sym:packages/ai-parrot/src/parrot/memory/unified/models.py#MemoryConfig",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/factory.py#_manager_config"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Defaults keep today's behaviour byte-for-byte (AC10): every flag `False`, `user_embedding=None`.
- `parrot.memory.gate` is pure (pydantic + stdlib), so importing it from both model modules creates no cycle.
- Give each new `AgentMemoryConfig` field a `description=` like its neighbours. `test_config_contract.py` reads `model_fields[...].description` for some fields.
- The validator raises `ValueError` naming the offending key and the key it requires.

---

## Implementation Blueprint

### Steps (in order)
1. Add `model_validator` and `GateConfig` imports to `agent_memory/models.py`, the keys after `max_user_records`, and the validator. *Why*: G8; the dependency rules from spec §3 M4.
2. Add the `GateConfig` import and the mirrored keys after `user_priority` in `unified/models.py`. *Why*: the manager reads them from `MemoryConfig`.
3. Copy the keys in `_manager_config`. *Why*: an agent-level setting must reach the manager.
4. Add the test. *Why*: AC10 and the flag rules.

### `packages/ai-parrot/src/parrot/memory/agent_memory/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from pydantic import BaseModel, ConfigDict, Field$' memory/agent_memory/models.py)
# REPLACE line 11
from pydantic import BaseModel, ConfigDict, Field, model_validator

# occurrences: 1 (verified: grep -c '^from parrot.memory.episodic.local_embedding import EpisodicEmbeddingConfig$' memory/agent_memory/models.py)
# AFTER — insert below line 13
from parrot.memory.gate import GateConfig

# occurrences: 1 (verified: grep -c '    max_user_records: int = Field(default=20, ge=0, le=100)' memory/agent_memory/models.py)
# AFTER — insert below `    max_user_records: int = Field(default=20, ge=0, le=100)` (verified: memory/agent_memory/models.py:67)
    enable_user_memory_tools: bool = Field(default=False, description="Register confirm/reject/list-pending user-memory tools")
    enable_intentions: bool = Field(default=False, description="Enable time-triggered user intentions and their context section")
    intention_context_tokens: int = Field(default=200, ge=0, description="Fixed token cap of the pending_intentions section")
    intention_horizon_hours: int = Field(default=24, ge=0, description="Upcoming intentions due within this many hours are delivered")
    intention_grace_hours: int = Field(default=72, ge=1, description="Hours after due_at before an intention expires into a fact")
    enable_user_consolidation: bool = Field(default=False, description="Run the deterministic gate over user atoms after extraction")
    user_consolidation: GateConfig = Field(default_factory=GateConfig, description="Gate thresholds (provisional v1 defaults)")
    user_embedding: EpisodicEmbeddingConfig | None = Field(default=None, description="Opt-in vectors for the gate only, never recall")
    enable_user_schemas: bool = Field(default=False, description="Enable user schemas (Phase 3)")
    schema_context_tokens: int = Field(default=200, ge=0, description="Fixed token cap of the user_schemas section")
    max_schema_llm_calls_per_day: int = Field(default=20, ge=0, description="Per-tenant daily induction call budget (Phase 3)")

    @model_validator(mode="after")
    def _validate_user_memory_dependencies(self) -> AgentMemoryConfig:
        """Each derived flag requires enable_user_memory; schemas and embeddings require consolidation."""
        # FILL IN: raise ValueError for every violated rule — bounded by spec §3 M4 comment
        return self
```
**Why**: the field list and defaults are copied from spec §3 Module 4. Place the validator in the
class body, *after* the fields and *before* `__init__` is fine, because pydantic collects validators
regardless of position.

### `packages/ai-parrot/src/parrot/memory/unified/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^from parrot.memory.episodic.visibility import visible_to_scope$' memory/unified/models.py)
# AFTER — insert below line 14
from parrot.memory.gate import GateConfig

# occurrences: 1 (verified: grep -c '    user_priority: Literal\["high", "normal"\] = "normal"' memory/unified/models.py)
# AFTER — insert below `    user_priority: Literal["high", "normal"] = "normal"` (verified: memory/unified/models.py:217)
    enable_user_memory_tools: bool = False
    enable_intentions: bool = False
    intention_context_tokens: int = Field(default=200, ge=0)
    intention_horizon_hours: int = Field(default=24, ge=0)
    intention_grace_hours: int = Field(default=72, ge=1)
    enable_user_consolidation: bool = False
    user_consolidation: GateConfig = Field(default_factory=GateConfig)
    enable_user_schemas: bool = False
    schema_context_tokens: int = Field(default=200, ge=0)
    max_schema_llm_calls_per_day: int = Field(default=20, ge=0)
```

### `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        user_priority=config.user_memory_priority,' memory/agent_memory/factory.py)
# AFTER — insert below `        user_priority=config.user_memory_priority,` (verified: memory/agent_memory/factory.py:120)
        enable_user_memory_tools=config.enable_user_memory_tools,
        enable_intentions=config.enable_intentions,
        intention_context_tokens=config.intention_context_tokens,
        intention_horizon_hours=config.intention_horizon_hours,
        intention_grace_hours=config.intention_grace_hours,
        enable_user_consolidation=config.enable_user_consolidation,
        user_consolidation=config.user_consolidation,
        enable_user_schemas=config.enable_user_schemas,
        schema_context_tokens=config.schema_context_tokens,
        max_schema_llm_calls_per_day=config.max_schema_llm_calls_per_day,
```

### `packages/ai-parrot/tests/memory/agent_memory/test_config.py` (MODIFY)
```python
# APPEND at end of file (add the imports at the top of the module if absent:
#   import pytest; from parrot.memory.agent_memory.models import AgentMemoryConfig;
#   from parrot.memory.agent_memory.factory import _manager_config)

@pytest.mark.parametrize(
    "overrides",
    [{"enable_intentions": True}, {"enable_user_memory_tools": True}, {"enable_user_consolidation": True},
     {"enable_user_memory": True, "enable_user_schemas": True},
     {"enable_user_memory": True, "user_embedding": {"model_name": "x"}}],
)
def test_derived_flags_require_user_memory(overrides: dict) -> None:
    """Each invalid flag combination raises ValueError."""
    with pytest.raises(ValueError):
        AgentMemoryConfig(**overrides)


def test_manager_config_copies_every_overlay_key() -> None:
    """_manager_config copies each key one-to-one; defaults keep every capability off (AC10)."""
    # FILL IN: build a valid config with non-default values for all ten keys; assert equality on MemoryConfig
```

### FILL IN checklist
- [ ] `models.py::AgentMemoryConfig._validate_user_memory_dependencies`: the rule set.
- [ ] `test_config.py::test_manager_config_copies_every_overlay_key`.

---

## Acceptance Criteria

- [ ] AC10 (configuration part): with default configuration every new flag is off and `_manager_config` output only gains default-valued keys.
- [ ] Each invalid combination raises `ValueError`; every key reaches `MemoryConfig`.
- [ ] Existing config tests still pass (`test_config.py`, `test_config_contract.py`, `test_factory.py`).
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/agent_memory/test_config.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_config_contract.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_factory.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `agent_memory/test_config.py::test_derived_flags_require_user_memory` | invalid combinations raise |
| `agent_memory/test_config.py::test_manager_config_copies_every_overlay_key` | one-to-one mapping, AC10 defaults |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§3 Module 4, §8 Q1).
3. **Check dependencies**: TASK-5953 must be `done` (`parrot.memory.gate.GateConfig`).
4. **Verify the Codebase Contract** before writing any code.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5956 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note

- Implementation commit: 16a89d0541 (merge accc8151f5); no review corrections.
- Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 255.8s · Tokens: n/a
- Validation: merge-tier `06be6d5a:chunk1:merge`, 136 passed, exit 0. Review: coder-review:e5aac704328bf4fa942b612e.
- Closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: the review was recorded after the
  TASK-5955 fix commit 4d5ebdf5e1, so its head_sha does not precede this task's own commit.
