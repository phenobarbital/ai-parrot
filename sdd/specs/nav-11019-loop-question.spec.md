---
type: feature
base_branch: dev
projects: [parrot-formdesigner]
tags: [forms, loop, repeatable-group, formdesigner, fieldsync]
docs:
  policy: required
  pages: [wiki/outputs/formdesigner-loop-question.md, wiki/outputs/formdesigner-validation-audit-trail.md]
  api_modules: [parrot_formdesigner.core.repeat, parrot_formdesigner.services.entry_validation]
---

# Feature Specification: Loop question — a group of questions that repeats inside a form

**Feature ID**: FEAT-1083
**Date**: 2026-12-22
**Author**: Juan (with Claude)
**Status**: approved
**Target version**: next parrot-formdesigner release (owned by the repository owner)

Source: [`sdd/proposals/nav-11019-loop-question.proposal.md`](../proposals/nav-11019-loop-question.proposal.md) · Jira NAV-11019

---

## 1. Motivation & Business Requirements

### Problem Statement

Form authors need to ask the same set of questions several times in one submission. Example: "How many sales did
you make?" (3), and then "Which item was sold?" and "Total sale value?" for each sale. A condition cannot do it: it
shows, hides, requires or disables a question that exists once and has one answer.

The schema already has the right shape, an `ARRAY` whose `item_template` is a `GROUP`. The behaviour is missing.
The server accepts any row: an empty one, a missing required answer, text in a number (reproduced on 3.0.2 and
3.1.2). Conditions are never evaluated per row.

This spec covers **parrot-formdesigner only**. The web app (navigator-svelte) and the storage and export
(fieldsync) get their own specs, which depend on the release of this one.

### Goals

- **G1** — A form can declare a Loop: an `ARRAY` of `GROUP` with a typed `repeat` block, driven by a button or by an
  integer question.
- **G2** — The server validates every answer of every entry with the same rules as the rest of the form, and its
  errors say which entry failed.
- **G3** — A condition inside an entry reads the answers of that entry first, then the rest of the form.
- **G4** — When a number drives the Loop, the server rejects a submission whose entries do not match it.
- **G5** — Renaming the driving question or cloning the form does not break the Loop.
- **G6** — A channel that cannot fill a Loop refuses the form with a clear message.

### Non-Goals (explicitly out of scope)

- A Loop inside a Loop. An `ARRAY` inside a Loop is refused for the same reason.
- A new condition effect.
- Removing entries, the "choose which to delete" dialog, and photos in the web app: navigator-svelte and fieldsync specs.
- Row validation of relational `ARRAY` fields (`relation.mode="embed"`): their rows belong to the consumer.
- Deferred: `set` / `calc` between questions of the same entry — a form that needs, for example, price × quantity
  per sale. Refused by `check_schema` until then.
- Deferred: totals across entries — a form that asks for them.
- Deferred: Network Ninja `survey` blocks imported as Loops — a tenant that has to migrate such a form.
- Deferred: filling a Loop in HTML5, A2UI, PDF, Adaptive Card/Teams, Telegram or audio — a tenant that uses that channel.
- Deferred: rebuilding a Loop from JSON Schema (`JsonSchemaExtractor`) — someone who imports Loops that way. It
  already loses the children of any `ARRAY` of `GROUP`.
- Deferred: a prompt example so the LLM form generator proposes Loops — a request for it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:db07e99b5aaa5911e907bfacf70aa07b78d085e9a1af1747aa81c4296fb94068 evaluation_digest=sha256:76c966dde852f90a46ebff545c8e5c7717d80c0a6e2a1c4ccccb973e9ad1cc5e rules_version=1 status=pass -->

No eligible decisions govern subsystems: none

## 2. Architectural Design

### Overview

**A Loop is an `ARRAY` field with a `repeat` block.** No new field type. `RepeatConfig` has a mode (`button` or
`number`), the reference to the driving question, and the name of an entry ("Sale"). The maximum number of entries
is the existing `constraints.max_items`.

**An entry has its own answer scope.** `field_id` is unique in the whole form, `item_template` included
(`core/schema.py:556`). So the answers visible to entry *i* are the form's answers, without any key that belongs to
the template, plus the answers of entry *i*. Rules, cross-field validators and voice answers then work unchanged on
that dictionary. An unanswered question never falls through to another entry or to a stray root key.

**Validation has a second step for rows.** `FormValidator.validate` keeps its loop over root fields as it is. After
an `ARRAY` passes its own checks, each of its entries is validated with `validate_field` on the entry scope.
`_collect_nested_fields` keeps excluding `item_template`: its children are not root answers.

**Which fields get row validation**

| Field | Values of each row | Count against the number | Schema checks of the children |
|---|---|---|---|
| Loop (`repeat` set) | yes | yes, in `number` mode | yes |
| `ARRAY` without `repeat` | yes | — | no (unchanged) |
| `ARRAY` with `relation.mode="embed"` | no (unchanged) | — | no (unchanged) |

Plain `ARRAY` rows are included because the product owner approved it: today the web app and the server both accept
a blank required row. Their schema checks stay as they are, because a rule error blocks *every* submission of a form.

**Errors.** `ValidationResult.errors` keeps its type. A row error uses the key `sales[0].item` for a `GROUP` template
and `names[0]` for a single-question template, the form the web validator already uses. The message names the entry
for people: `Sale 1: Item is required`. Keys are 0-based and messages 1-based. Errors about the whole Loop use its
own `field_id`.

**Hidden questions.** A question hidden in an entry is not required there. If it arrives with a value, the value is
still validated, like in the rest of the form. In a hidden Loop nothing is required and the count is not checked.

**Count.** In `number` mode the number of entries must equal the driving answer; no answer counts as 0. The count is
not checked when the driving question is hidden. `required` on the Loop is not enforced in this mode, because the
number already decides, and 0 is a valid answer. In `button` mode a required Loop needs at least one entry.

**Order of entries.** The server never reorders, drops or adds entries. The position is the entry number, and it is
kept in `sanitized_data`.

### Component Diagram

```
FormSchema ── FormField.repeat: RepeatConfig ── resolve_rule_references (field_id → field_uid)
     │                                     └── derive_stable_identities (clone keeps references)
     ▼
FormValidator.check_schema ── repeat rules (driver, supported children)
FormValidator.validate ── root fields ── EntryValidator ── RuleEvaluator.resolve_entry
                                              └── validate_field (per question, per entry)
Renderers ── ensure_repeat_supported ── RepeatNotSupportedError
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `FormField` | extended | one optional key, `repeat` |
| `resolve_rule_references` | extended | resolves the driving question |
| `derive_stable_identities` | extended | rewrites references when uids change |
| `RuleEvaluator` | extended | `resolve_entry` shares the passes of `resolve` |
| `FormValidator` | extended | calls the entry validator; schema checks for Loops |
| `ValidationTraceCollector` | uses | one new `CheckId` on the `ARRAY` field |
| `JsonSchemaRenderer` | extended | emits `x-repeat` |

### Data Models

```python
class RepeatConfig(BaseModel):
    mode: Literal["button", "number"] = "button"
    count_field_id: str | None = None         # authored
    count_field_uid: uuid.UUID | None = None  # resolved, authoritative
    entry_label: LocalizedString | None = None
```

Example of a Loop driven by a number:

```yaml
- field_id: sales_count
  field_type: integer
  label: How many sales did you make?
- field_id: sales
  field_type: array
  label: Sales
  repeat: {mode: number, count_field_id: sales_count, entry_label: Sale}
  constraints: {max_items: 20}
  item_template:
    field_id: sale
    field_type: group
    label: Sale
    children:
      - {field_id: item, field_type: text, label: Which item was sold?, required: true}
      - {field_id: value, field_type: number, label: Total sale value?, required: true}
```

Its answer: `{"sales_count": 2, "sales": [{"item": "Printer", "value": 249}, {"item": "Ink", "value": 18}]}`.
Children of a `GROUP` nested in the template are keys of the entry itself, the same convention the root uses.

### New Public Interfaces

`RepeatConfig` and `RepeatNotSupportedError` are exported from `parrot_formdesigner.core`. Everything else is internal.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Repeat model | R7 | `ARRAY` + `item_template` — `core/schema.py:172`; `max_items` — `core/constraints.py:52`; `LocalizedString`. Nothing describes a repetition: Does NOT Exist `RepeatConfig` (query: `grep -rniE "class .*(repeat\|loop)" src/`, only the unrelated `RepeatQuestion` in `audio/events.py:149`) | G1, AC1 | 1 model, 1 key, 1 validator | ~75 |
| M2: References | R7 | `_uid_for` — `core/resolution.py:63`; `derive_stable_identities` — `core/schema.py:696`. No reference is rewritten when uids change: Does NOT Exist a remap (query: `grep -rnE "def .*remap" src/`, only `_remap_partial_to_field_ids`) | G5, AC2, AC3 | 1 lookup, resolution of the driver, remap | ~65 |
| M3: Entry rules | R7 | `_eval_rule`, `_apply_pre_dependency`, `_topo_order` — `services/rule_evaluator.py:745,523`. Does NOT Exist a per-row resolve (query: `grep -rn "item_template" services/rule_evaluator.py`, 0 hits) | G3, AC6 | 2 functions, 1 extraction | ~70 |
| M4: Entry validation | R7 | `validate_field` — `services/validators.py:462`; `_coerce_value`; `_scalar_view` — `services/validators.py:939`. `_coerce_value` returns the list untouched (`:1089`) and nothing else reads rows: Does NOT Exist a row validator (query: `grep -n "item_template" services/validators.py`) | G2, G4, AC4, AC5, AC7, AC8 | 1 module, 1 extraction, trace check | ~190 |
| M5: Schema checks | R7 | `validate_rules` — `services/validators.py:1794`; `_detect_circular_dependencies` — `:1975`. Both skip template children: Does NOT Exist a Loop check (same query as M4) | G1, G3, AC9 | 1 method, 2 extractions | ~85 |
| M6: Input and output formats | R6 | `_field_to_property` — `renderers/jsonschema.py:608`; `_parse_field` — `extractors/yaml.py:383` | G1, AC10 | one key in each | ~10 |
| M7: Channel refusal | R7 | `handle_render` already maps `ValueError` to 400 — `api/render.py:233`. Does NOT Exist a refusal by capability (query: `grep -rn "NotSupported" renderers/`, 0 hits) | G6, AC11 | 1 error, 1 function, call sites | ~55 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 6 · deferred 6 · est. new LOC ~550

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model, validator rules and messages fixed below | |
| M2 | yes | `FieldCondition` id/uid pair; every reference kind listed below | |
| M3 | yes | scope definition and passes fixed below | |
| M4 | no | | touches the validator every submission goes through; review by the thinking model |
| M5 | no | | extraction of shared rule checks must not change today's messages |
| M6 | yes | one key per file | |
| M7 | yes | call sites and responses listed below | |

### Module 1: Repeat model

- **Path**: `packages/parrot-formdesigner/src/parrot_formdesigner/core/repeat.py` (new), `core/schema.py`, `core/__init__.py`
- **Responsibility**: declare a Loop and refuse shapes that no consumer could handle.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # core/repeat.py (new; leaf module like core/relations.py)
  class RepeatConfig(BaseModel):  # extra="forbid"
      """How an ARRAY of GROUP repeats (FEAT-1083). The maximum is FieldConstraints.max_items."""
      mode: Literal["button", "number"] = "button"
      count_field_id: str | None = None
      count_field_uid: uuid.UUID | None = None
      entry_label: LocalizedString | None = None

      @model_validator(mode="after")
      def _validate_mode(self) -> "RepeatConfig":
          """Raise ValueError when 'number' has neither reference, or 'button' has one."""

  # core/schema.py — FormField, after `llm_validation` (verified: core/schema.py:181)
      repeat: RepeatConfig | None = None

      @model_validator(mode="after")
      def _validate_repeat(self) -> FormField:
          """No-op when ``repeat`` is None. Raise ValueError unless field_type is ARRAY, relation is None and
          item_template is a GROUP with at least one child and no ARRAY at any depth."""
  ```

### Module 2: References that survive a rename and a clone

- **Path**: `core/schema.py`, `core/resolution.py`
- **Responsibility**: resolve the driving question to its `field_uid`, and keep every reference valid when
  `derive_stable_identities` mints new uids. Today it rewrites the uids and leaves the references behind, so
  **cloning any form that has a condition fails** (reproduced: `Cloned form failed validation: ["Field 'b':
  depends_on condition references unknown field …"]`). A Loop driven by a number would fail the same way.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # core/resolution.py — inside resolve_rule_references (verified: core/resolution.py:28)
  # For every field with repeat.mode == "number": a set count_field_uid must be known; otherwise it is resolved from
  # count_field_id with _uid_for (verified: core/resolution.py:63). Unknown reference → ValueError naming the Loop.

  def find_count_field(form: FormSchema, loop: FormField) -> FormField | None:
      """The driving question of ``loop``: by count_field_uid, else by count_field_id. None when absent or unknown.
      The fallback is needed because POST/PUT store a form without resolving it (api/handlers.py:1879, 1947)."""

  # core/schema.py
  def derive_stable_identities(schema: FormSchema, form_uid: uuid.UUID) -> None:  # verified: core/schema.py:696
      """…unchanged contract, plus: every reference to an old field_uid follows it to the new one."""

  def _remap_references(schema: FormSchema, uids: Mapping[str, uuid.UUID]) -> None:
      """Rewrite field_uid references in place: conditions (flat and ``groups``), operation operands and targets,
      post_depends targets, conditions and operations — of fields, subsections and sections — and
      repeat.count_field_uid. A reference that is not in ``uids`` is left as it is."""
  ```

### Module 3: Rules inside an entry

- **Path**: `services/rule_evaluator.py`
- **Responsibility**: visibility and required state of the questions of one entry.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  def entry_scope(template_fields: list[FormField], answers: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
      """Answers visible to one entry: ``answers`` without any template field_id, plus the entry's own template keys.
      Keys of ``entry`` that the template does not declare are ignored, so they cannot shadow a form answer."""

  class RuleEvaluator:  # verified: services/rule_evaluator.py:586-615
      async def resolve_entry(
          self, form: FormSchema, template_fields: list[FormField], scope: dict[str, Any], *,
          location_vars: dict[str, Any] | None = None, visit_context: dict[str, Any] | None = None,
      ) -> RuleResolution:
          """Resolution for one entry, keyed by the children's field_id. Runs the same pre- and post-dependency
          passes as ``resolve``. Then a hidden GROUP hides, and stops requiring, all its descendants.
          Results about fields outside the entry are discarded."""

      async def _resolve_fields(self, fields, answers, form, location_vars, visit_context) -> RuleResolution:
          """The passes extracted from ``resolve`` (verified: services/rule_evaluator.py:637-663); no behaviour change."""
  ```

### Module 4: Entry validation

- **Path**: `services/entry_validation.py` (new), `services/validators.py`, `core/audit_trail.py`, `services/validation_trace.py`, `wiki/outputs/formdesigner-validation-audit-trail.md`
- **Responsibility**: validate and sanitize the rows of an `ARRAY`.
- **Depends on**: M1, M2 (`find_count_field`), M3
- **Interface Skeleton**:
  ```python
  # services/entry_validation.py (new; validators.py is already ~2,060 lines)
  @dataclass
  class EntriesResult:
      errors: dict[str, list[str]]   # "sales", "sales[0].item", "names[0]"
      entries: list[Any]             # sanitized, same length and order as the input

  class EntryValidator:
      """Validates the rows of one ARRAY with the owning FormValidator's field checks (FEAT-1083)."""
      def __init__(self, validator: FormValidator) -> None: ...

      async def validate(
          self, form: FormSchema, field: FormField, rows: list[Any], *, answers: dict[str, Any], visible: bool,
          expected: int | None, locale: str, auth_context: AuthContext | None,
          location_vars: dict[str, Any] | None, visit_context: dict[str, Any] | None,
      ) -> EntriesResult:
          """Trust boundary: ``rows`` is client data. Never raises on a malformed row.
          - ``expected`` is not None and differs from len(rows) → one error on the Loop, naming both numbers, and the
            rows are not validated.
          - GROUP template: a row that is not a dict → "<entry> is not valid" on ``sales[i]``. Otherwise each child is
            validated on ``entry_scope`` with the state from ``resolve_entry``; not ``visible`` relaxes every required.
          - Any other template: the row value itself is validated on ``names[i]``.
          - Sanitized rows hold coerced values. An empty answer is omitted. Keys the template does not declare are
            kept as they arrived. A blank row of a single-question template stays as None, so positions never move."""

  def has_validated_rows(field: FormField) -> bool:
      """ARRAY with an item_template and without an embed relation."""

  # services/validators.py
  class FormValidator:
      def _sanitize_value(self, field: FormField, raw: Any) -> Any | None:
          """The branch extracted from ``validate`` (verified: services/validators.py:391-419); None = omit."""

      def _expected_entries(self, form: FormSchema, field: FormField, answers: dict[str, Any],
                            resolution: RuleResolution) -> int | None:
          """None when there is nothing to compare: no Loop, button mode, or a hidden Loop or driving question.
          Otherwise the coerced driving answer, 0 when unanswered. A value that is not a whole number → None: the
          driving question already reports its own error."""

  # core/audit_trail.py — after FIELD_REST (verified: core/audit_trail.py:46)
      FIELD_ENTRIES = "field.entries"
  ```
- **Behaviour in `FormValidator`**:
  - Rows are validated only after the `ARRAY` passes its own checks, so `max_items` bounds the work.
  - For a Loop, a value that is not a list is an error. The coercion that wraps a scalar in a list stays for plain `ARRAY`.
  - For a required Loop, `[]` counts as empty in `button` mode. In `number` mode `required` is not enforced, and a
    missing value is read as `[]`.
  - The trace records one `field.entries` check on the `ARRAY`: PASS, FAIL with the first message, or SKIP when the
    rows were not reached. The children are not recorded one by one.
  - `schema_fingerprint` covers `repeat` and the template of an `ARRAY`. The keys are added only to fields that have
    them, so the fingerprint of a form without `ARRAY` does not change.

### Module 5: Schema checks

- **Path**: `services/validators.py`
- **Responsibility**: refuse a Loop that cannot work, when the form is checked and before validating answers.
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  class FormValidator:
      def validate_rules(self, form: FormSchema) -> list[str]:  # verified: services/validators.py:1794
          """…unchanged for root fields, plus ``_validate_repeat_rules`` for each Loop."""

      def _validate_repeat_rules(self, form: FormSchema, loop: FormField, root_fields: list[FormField]) -> list[str]:
          """- The driving question exists, is INTEGER, is a root field and is declared before the Loop.
          - The children's rules reference their own entry or root fields, with today's order and type checks; the
            children count as declared right after the Loop.
          - No ``operations``, and no post_depends with effect set, calc or reload_options, in a child."""

      def _field_rule_errors(self, field, field_map, field_order) -> list[str]:
          """The per-field body extracted from ``validate_rules``; same messages."""

      def _cycle_errors(self, fields: list[FormField]) -> list[str]:
          """The graph search extracted from ``_detect_circular_dependencies`` (verified: services/validators.py:1975);
          also run on root fields plus the children of each Loop, reporting only cycles that include a child."""
  ```
  `validate_rules` also refuses a Loop that sits inside the template of a plain `ARRAY`: that is a Loop inside a
  repeated entry, and its rows would not be validated.

  A root rule that points into a Loop is already refused as an unknown field; that stays.

### Module 6: Input and output formats

- **Path**: `renderers/jsonschema.py`, `extractors/yaml.py`
- **Responsibility**: a client reading the JSON Schema sees that the field is a Loop; a YAML author can declare one.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # renderers/jsonschema.py, after `items` (verified: renderers/jsonschema.py:608)
  #   prop["x-repeat"] = field.repeat.model_dump(mode="json", exclude_none=True)   — only when set
  # extractors/yaml.py, in _parse_field's FormField(...) (verified: extractors/yaml.py:383)
  #   repeat=RepeatConfig.model_validate(raw)   — a malformed block raises, as ``relation`` does
  ```

### Module 7: Channels that cannot fill a Loop

- **Path**: `renderers/base.py`, `renderers/{html5,a2ui,adaptive_card,pdf,audio}.py`, `renderers/telegram/{renderer,router}.py`, `api/handlers.py`, `api/audio_ws.py`, `ui/{handlers,telegram}.py`
- **Responsibility**: refuse with a clear message instead of showing a form nobody can submit.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # core/repeat.py
  class RepeatNotSupportedError(ValueError):
      """A form with a Loop reached a channel that cannot fill it. ``str()`` is safe to show to a person."""

  # renderers/base.py
  def ensure_repeat_supported(form: FormSchema, renderer: str) -> None:
      """Raise RepeatNotSupportedError naming the first Loop and ``renderer``; no-op without Loops."""
  ```

  | Where it is called | What the caller answers |
  |---|---|
  | `render` of html5, a2ui, pdf, telegram; `render` and `render_section` of adaptive_card (Teams inherits both) | `api/render.py:233` already returns 400 |
  | `AudioFormRenderer.split_into_questions` | `api/audio_ws.py:663`: `_send_error(ws, "FORM_NOT_SUPPORTED", …)` and close |
  | — | `api/handlers.py:1155` (`?dialect=a2ui`): 400 with the message. The list at `:1017` already isolates one bad form |
  | — | `ui/handlers.py:173` and `:307` (HTML page, and the page shown again with errors): 400 page with the message |
  | — | `ui/telegram.py:65` (Telegram WebApp page): 400 with the message |
  | — | `tools/voice_optimizer.py:145`: the error reaches the caller of the tool; no change |
  | — | `renderers/telegram/router.py:114`: sends the message to the chat |

  `xforms` and `jsonschema` are not touched: both can express a repetition.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_repeat_config_modes` | M1 | `number` needs a reference; `button` refuses one; unknown keys refused |
| `test_repeat_requires_array_of_group` | M1 | refused on TEXT, on a scalar template, on an empty GROUP, with a relation, with a nested ARRAY |
| `test_field_without_repeat_unchanged` | M1 | a stored form without the key loads |
| `test_count_field_resolved_and_idempotent` | M2 | id → uid; second run identical; unknown reference raises |
| `test_count_field_survives_rename` | M2 | the driving question is found after its `field_id` changes |
| `test_find_count_field_unresolved_form` | M2 | found by `field_id` when the uid is missing |
| `test_clone_form_with_conditions` | M2 | conditions, groups, operations, post_depends, section and subsection rules work in the clone |
| `test_clone_form_with_loop` | M2 | the clone of a Loop driven by a number validates a submission |
| `test_entry_scope_isolation` | M3 | an unanswered question does not read another entry nor a stray root key; undeclared keys cannot shadow |
| `test_resolve_entry_per_row` | M3 | one condition, different result in two entries; a condition on a root field works |
| `test_resolve_entry_hidden_group` | M3 | a hidden nested GROUP hides its children |
| `test_loop_required_and_types` | M4 | missing required, `{}`, "abc" in a number, below minimum: each fails on its own key |
| `test_loop_error_names_entry` | M4 | key `sales[1].item`, message `Sale 2: …`; fallback to the template label |
| `test_loop_hidden_child_not_required` | M4 | hidden in entry 1 and required in entry 2 of the same submission |
| `test_loop_count_mismatch` | M4 | 3 against 1; 0 against none; unanswered against none; hidden driver; hidden Loop; spoken number |
| `test_loop_required_button_mode` | M4 | `[]` fails when required, passes when optional |
| `test_loop_malformed_rows` | M4 | string instead of list; `null`, number and list as a row |
| `test_loop_max_items_skips_rows` | M4 | above the maximum only the Loop's error is reported |
| `test_loop_sanitized_rows` | M4 | "249" → 249; order and length kept; undeclared keys kept |
| `test_loop_photo_answer_kept` | M4 | a file envelope with `photo_uuid` inside an entry comes out unchanged |
| `test_plain_array_rows_validated` | M4 | `["", "ok"]` with a required template fails on `names[0]` |
| `test_embed_relation_rows_untouched` | M4 | rows of a relational ARRAY are neither checked nor changed |
| `test_trace_field_entries` | M4 | PASS, FAIL and SKIP |
| `test_fingerprint_scope` | M4 | changes with `repeat` or a template constraint; fixed value for a form without ARRAY |
| `test_check_schema_driver` | M5 | missing, not INTEGER, inside a Loop, declared after |
| `test_check_schema_children_rules` | M5 | later sibling, other Loop's child, cycle, `set`/`calc` refused; valid rules pass |
| `test_check_schema_loop_in_plain_array` | M5 | a Loop inside the template of a plain ARRAY is refused |
| `test_check_schema_messages_unchanged` | M5 | the errors of today's root rules are identical |
| `test_jsonschema_emits_x_repeat` | M6 | present on a Loop, absent on a plain ARRAY |
| `test_yaml_loop` | M6 | the §2 example loads resolved; a malformed block raises |
| `test_renderers_refuse_loop` | M7 | each listed renderer raises; a form without Loops renders as before |
| `test_callers_answer_refusal` | M7 | 400 on `/render/html5`, `?dialect=a2ui` and the HTML page; error on audio; message on Telegram |

### Integration Tests

| Test | Description |
|---|---|
| `test_loop_submit_end_to_end` | POST a valid two-entry submission and read it back; then a wrong entry returns 422 with `sales[1].item` |

### Validation Contract

tests:
- packages/parrot-formdesigner/tests/unit/core/test_repeat.py
- packages/parrot-formdesigner/tests/unit/core/test_resolution.py
- packages/parrot-formdesigner/tests/unit/test_clone_form.py
- packages/parrot-formdesigner/tests/unit/services/test_entry_validation.py
- packages/parrot-formdesigner/tests/unit/services/test_rule_evaluator.py
- packages/parrot-formdesigner/tests/unit/services/test_rule_validation.py
- packages/parrot-formdesigner/tests/unit/services/test_validator_visibility.py
- packages/parrot-formdesigner/tests/unit/services/test_validator_relation.py
- packages/parrot-formdesigner/tests/unit/services/test_validation_trace.py
- packages/parrot-formdesigner/tests/unit/services/test_validator_trace_fields.py
- packages/parrot-formdesigner/tests/unit/renderers/test_repeat_refusal.py
- packages/parrot-formdesigner/tests/unit/renderers/test_jsonschema_repeat.py
- packages/parrot-formdesigner/tests/unit/api/test_repeat_refusal_callers.py
- packages/parrot-formdesigner/tests/unit/test_audit_trail_docs.py
- packages/parrot-formdesigner/tests/unit/test_extractors.py
- packages/parrot-formdesigner/tests/integration/test_loop_submit.py
- packages/parrot-formdesigner/tests/integration/test_relational_forms.py
- packages/parrot-formdesigner/tests/unit/core/test_formfield_relation.py
- packages/parrot-formdesigner/tests/unit/core/test_uid_identity.py
- packages/parrot-formdesigner/tests/integration/test_clone_rest.py
- packages/parrot-formdesigner/tests/integration/test_integration_conditional.py
- packages/parrot-formdesigner/tests/unit/test_audit_trail_models.py
- packages/parrot-formdesigner/tests/unit/services/test_validators_rest.py
- packages/parrot-formdesigner/tests/formdesigner/test_validator_envelope_any_type.py
- packages/parrot-formdesigner/tests/unit/services/test_validator_extra_data.py
- packages/parrot-formdesigner/tests/unit/test_submission_mapper.py
- packages/parrot-formdesigner/tests/unit/services/test_validator_trace_form.py
- packages/parrot-formdesigner/tests/unit/test_edit_toolkit_rules.py
- packages/parrot-formdesigner/tests/unit/api/test_get_schema_dialect.py
- packages/parrot-formdesigner/tests/unit/test_renderers.py
- packages/parrot-formdesigner/tests/unit/renderers/test_pdf.py
- packages/parrot-formdesigner/tests/unit/renderers/test_a2ui_renderer.py
- packages/parrot-formdesigner/tests/unit/test_teams_renderer.py
- packages/parrot-formdesigner/tests/unit/test_telegram_renderer.py
- packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py
- packages/parrot-formdesigner/tests/unit/test_telegram_router.py
- packages/parrot-formdesigner/tests/unit/ui/test_telegram_tenant.py
- packages/parrot-formdesigner/tests/formdesigner/test_audio_ws_handler.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def loop_form() -> FormSchema:
    """The §2 example plus `is_new` (boolean) and `product_name` (text, required, shown when is_new is true)."""
```

---

## 5. Acceptance Criteria

- [ ] **AC1** — A Loop with mode, driving question, entry name and maximum is saved and loaded without loss; a form without `repeat` behaves as before.
- [ ] **AC2** — Renaming the driving question does not break the Loop.
- [ ] **AC3** — A form with conditions, and a form with a Loop, can be cloned and the clone accepts submissions.
- [ ] **AC4** — A required question is enforced in every entry where it is visible.
- [ ] **AC5** — Type, range, length, pattern and options are checked in every entry.
- [ ] **AC6** — A condition in one entry never reads another entry.
- [ ] **AC7** — In `number` mode, entries that do not match the number are rejected with both numbers in the message.
- [ ] **AC8** — Each error has a stable key (`sales[0].item`) and a message that names the entry.
- [ ] **AC9** — `check_schema` refuses a Loop with an invalid driver, a rule across Loops, or `set`/`calc` inside.
- [ ] **AC10** — The JSON Schema of a Loop carries `x-repeat`, and YAML can declare a Loop.
- [ ] **AC11** — HTML5, A2UI, PDF, Adaptive Card/Teams, Telegram and audio refuse a form with a Loop, and no caller answers 500.
- [ ] **AC12** — Relational `ARRAY` fields behave exactly as today.
- [ ] Every new test was seen failing without its change.
- [ ] The Validation Contract passes, and `wiki/outputs/formdesigner-loop-question.md` exists (`parrot sdd techwiki check`).
- [ ] The changelog states that plain `ARRAY` rows are now validated.
- [ ] No public symbol, file or dependency beyond §3, §6 and §7.

---

## 6. Codebase Contract

> Paths are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/`. Verified at `18af964415`.

### Verified Imports

```python
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection, FormSubsection, walk_fields, derive_stable_identities
from parrot_formdesigner.core.resolution import resolve_rule_references, find_field_by_uid, resolve_answer
from parrot_formdesigner.core.types import FieldType, LocalizedString
from parrot_formdesigner.core.audit_trail import CheckId, CheckOutcome, SkipReason
from parrot_formdesigner.services.validators import FormValidator, ValidationResult
from parrot_formdesigner.services.rule_evaluator import RuleEvaluator, RuleResolution
from parrot_formdesigner.services.registry import FormRegistry
```

### Existing Class Signatures

```python
# core/schema.py
class FormField(BaseModel):                                              # line 95, extra="forbid"
    children: list[FormField] | None                                     # line 171
    item_template: FormField | None                                      # line 172
def walk_fields(items: Iterable[SectionItem]) -> Iterator[FormField]     # line 305 — includes item_template
def derive_stable_identities(schema: FormSchema, form_uid: uuid.UUID) -> None  # line 696
class FormSchema(BaseModel):
    def iter_all_fields(self) -> Iterator[FormField]                     # root fields only, no GROUP children
    def iter_fields_recursive(self) -> Iterator[FormField]
    def _validate_unique_identity(self) -> "FormSchema"                  # line 556 — field_id unique in the whole tree

# core/constraints.py
class FieldCondition(BaseModel): field_id: str | None; field_uid: uuid.UUID | None; source: str = "field"
class DependencyRule(BaseModel): conditions; groups; effect; operations  # line 216
class PostDependency(BaseModel): target: str; effect; conditions; operation  # line 334

# core/resolution.py
def resolve_rule_references(form: FormSchema) -> FormSchema              # line 28

# services/rule_evaluator.py
class RuleEvaluator:
    async def resolve(self, form, answers, *, locale="en", location_vars=None, visit_context=None) -> RuleResolution  # line 617
def _topo_order(fields: list[FormField]) -> list[FormField]              # line 523 — tolerates references outside the list

# services/validators.py
class FormValidator:
    async def validate(self, form, data, *, locale, auth_context, location_vars, visit_context, trace) -> ValidationResult  # line 275
    async def validate_field(self, field, value, *, all_data, locale, auth_context, required, trace) -> list[str]  # line 462
    def _scalar_view(cls, fields, data) -> dict[str, Any]                # line 939
    def _collect_nested_fields(self, field) -> list[FormField]           # line 1703 — excludes item_template on purpose
    def validate_rules(self, form) -> list[str]                          # line 1794
    def check_schema(self, form) -> list[str]
    def _detect_circular_dependencies(self, form) -> list[str]           # line 1975

# services/registry.py
class FormRegistry:
    async def clone_form(self, source_form_uid: uuid.UUID, new_form_id: str, patch=None, *, persist=True, tenant=None) -> FormSchema  # line 833
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `EntryValidator` | `FormValidator.validate` | called after an ARRAY passes its checks | `services/validators.py:388` |
| `EntryValidator` | `FormValidator.validate_field` | one call per question and entry | `services/validators.py:462` |
| `_remap_references` | `clone_form` | inside `derive_stable_identities` | `services/registry.py:943` |
| `ensure_repeat_supported` | `handle_render` | `ValueError` → 400 | `api/render.py:233` |

### Does NOT Exist (Anti-Hallucination)

- ~~`RepeatConfig`, `FormField.repeat`, `FieldType.LOOP`~~ — M1 adds the first two; the third is not added.
- ~~A row validator~~ — a comment in `validate_field` mentions an "existing ARRAY recursive path"; there is none.
- ~~A per-row rule resolution~~ — `rule_evaluator.py` never reads `item_template`.
- ~~A reference remap on clone~~ — `derive_stable_identities` rewrites uids only.
- ~~`resolve_rule_references` in `api/handlers.py`~~ — POST and PUT store the form as it arrives.
- ~~`x-field-uid` or a round trip of `ARRAY` of `GROUP`~~ — `JsonSchemaExtractor` keeps only the type of the template.
- ~~Evaluation of rules on children of a normal GROUP~~ — `resolve` reads root fields only. Known limit, not changed here.
- ~~`NotSupported` errors in renderers~~ — M7 adds the first one.

### Edit Sites (Blueprint Anchors)

Verified against: `18af964415`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `core/repeat.py` | CREATE | — | — | — |
| `services/entry_validation.py` | CREATE | — | — | — |
| `core/schema.py` | MODIFY | `    llm_validation: bool \| None = None` | `schema.py:181` | 1 |
| `core/schema.py` | MODIFY | `        field.field_uid = uuid.uuid5(form_uid, f"field:{field.field_id}")` | `schema.py:728` | 1 |
| `core/__init__.py` | MODIFY | `from .relations import EntityRef, RelationSpec` | `__init__.py:28` | 1 |
| `core/resolution.py` | MODIFY | `    # Section rules need resolving too. They were skipped here for as long as` | `resolution.py:123` | 1 |
| `core/audit_trail.py` | MODIFY | `    FIELD_REST = "field.rest"` | `audit_trail.py:46` | 1 |
| `services/rule_evaluator.py` | MODIFY | `        all_fields = list(form.iter_all_fields())` | `rule_evaluator.py:637` | 1 |
| `services/validators.py` | MODIFY | `            if field_errors:` | `validators.py:388` | 1 |
| `services/validators.py` | MODIFY | `    def validate_rules(self, form: FormSchema) -> list[str]:` | `validators.py:1794` | 1 |
| `services/validators.py` | MODIFY | `    def _detect_circular_dependencies(self, form: FormSchema) -> list[str]:` | `validators.py:1975` | 1 |
| `services/validation_trace.py` | MODIFY | `        "meta": _validation_meta(field.meta),` | `validation_trace.py:240` | 1 |
| `renderers/jsonschema.py` | MODIFY | `            prop["items"] = self._field_to_property(field.item_template, locale, prefilled)` | `jsonschema.py:608` | 1 |
| `extractors/yaml.py` | MODIFY | `            item_template=item_template,` | `yaml.py:383` | 1 |
| `renderers/base.py` | MODIFY | `class AbstractFormRenderer(ABC):` | `base.py:57` | 1 |
| `renderers/html5.py` | MODIFY | `    async def render(` (4-space indent, the class method) | `html5.py:397` | 1 |
| `renderers/a2ui.py` | MODIFY | `    async def render(` | `a2ui.py:329` | 1 |
| `renderers/adaptive_card.py` | MODIFY | `    async def render(` and `    async def render_section(` | `adaptive_card.py:184, 281` | 1 each |
| `renderers/pdf.py` | MODIFY | `    async def render(` | `pdf.py:191` | 1 |
| `renderers/telegram/renderer.py` | MODIFY | `    async def render(` | `renderer.py:231` | 1 |
| `renderers/telegram/router.py` | MODIFY | `        result = await self.renderer.render(form, mode=mode)` | `router.py:114` | 1 |
| `renderers/audio.py` | MODIFY | `        for section in form.sections:` in `split_into_questions` | `audio.py:311` | 1 |
| `api/audio_ws.py` | MODIFY | `        questions = renderer.split_into_questions(form, locale=locale)` | `audio_ws.py:663` | 1 |
| `api/handlers.py` | MODIFY | `                envelopes, a2ui_rendered, a2ui_warnings = await render_a2ui_schema(` | `handlers.py:1155` | 1 |
| `ui/handlers.py` | MODIFY | `        rendered = await self.renderer.render(form, style=style)` | `handlers.py:173` | 1 |
| `ui/handlers.py` | MODIFY | `        rendered = await self.renderer.render(form, prefilled=submission, errors=result.errors)` | `handlers.py:307` | 1 |
| `ui/telegram.py` | MODIFY | `        rendered = await self.renderer.render(form)` | `telegram.py:65` | 1 |
| `wiki/outputs/formdesigner-validation-audit-trail.md` | MODIFY | ``| `field.rest` | Validates custom REST endpoint validator response`` | `:89` | 1 |
| `CHANGELOG.md` (package root) | MODIFY | `## [Unreleased]` (the first one, followed by `### Added` and "Voice forms — barge-in") | `CHANGELOG.md:5` | 2 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- `core/relations.py`: a leaf module with a strict Pydantic model for an optional aspect of `FormField`.
- `FieldCondition`: the authored `field_id` next to the resolved `field_uid`.
- Extractions (`_resolve_fields`, `_sanitize_value`, `_field_rule_errors`, `_cycle_errors`) are pure moves, committed
  before the behaviour that uses them, with the existing tests green in between.
- Google-style docstrings, strict type hints, `self.logger`.

### Known Risks / Gotchas

- **Plain `ARRAY` forms can start rejecting data.** Approved. FieldSync lists its forms with `ARRAY` before it
  upgrades; the changelog says so.
- **Release order.** `FormField` forbids unknown keys, so an older formdesigner rejects a form that carries `repeat`.
  FieldSync upgrades first; the web designer offers the Loop afterwards. Going back to an older version after saving
  forms with this one has the same problem, as with every key added before.
- **`validate_field` mutates `field` for REMOTE_RESPONSE** (`_resolved_remote_value`). Sanitize each answer right after
  validating it; never validate entries concurrently.
- **Two existing statements become false on purpose.** `test_excludes_array_item_template` (in `test_validation_trace.py`)
  asserts that a template does not move the fingerprint "because the validator does not run them", and line 169 of the
  audit-trail page says the same. Both are updated. `test_audit_trail_docs.py` requires every `CheckId` on that page.
- **The clone fix also changes forms without Loops**: cloning a form with conditions goes from failing to working.
- **A `field_uid` used as a dictionary key can be `str` or `UUID`.** Operands and targets are strings; conditions are UUIDs.
- **Photos.** Formdesigner only has to keep the envelope and its position. Counting, links and revisions are in FieldSync's spec.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M4 | undeclared keys inside an entry are kept, and not reported in `extra_data` | the unknown-fields policy does not see them | a form with policy `reject` needs it inside entries |
| M4 | the audit trace holds one check per Loop | an auditor sees the first failing entry only | audits need the detail per entry |

---

## Consequences

<!-- decision-audit: input_digest=sha256:db07e99b5aaa5911e907bfacf70aa07b78d085e9a1af1747aa81c4296fb94068 evaluation_digest=sha256:76c966dde852f90a46ebff545c8e5c7717d80c0a6e2a1c4ccccb973e9ad1cc5e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/juanfran1512/Documents/navigator/.sdd-clones/nav11019-ai-parrot/sdd/specs/nav-11019-loop-question.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: fieldsync, formdesigner, forms, loop, repeatable-group
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "fieldsync",
      "formdesigner",
      "forms",
      "loop",
      "repeatable-group"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/juanfran1512/Documents/navigator/.sdd-clones/nav11019-ai-parrot/sdd/specs/nav-11019-loop-question.spec.md"
    }
  ],
  "evaluation_digest": "sha256:76c966dde852f90a46ebff545c8e5c7717d80c0a6e2a1c4ccccb973e9ad1cc5e",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:db07e99b5aaa5911e907bfacf70aa07b78d085e9a1af1747aa81c4296fb94068",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Question type or new condition? — *Resolved in proposal*: a container of questions that repeats, on `ARRAY` + `GROUP`.
- [x] Where does the repeat configuration live? — *Resolved (Juan, 2026-12-22)*: a typed, optional key on `FormField`. The maintainer reviews it in the feature PR and can ask for changes there.
- [x] What does the server check in each entry? — *Resolved in proposal*: the same as in the rest of the form, skipping hidden questions; it rejects a number that does not match. → §2, M4
- [x] How are entries kept apart? — *Resolved in proposal*: each has its own answers, errors and conditions; ordinary groups do not change. → M3, M4
- [x] Do plain `ARRAY` fields get row validation? — *Resolved in proposal*: yes; those forms are listed before the release. → §2, §7
- [x] A Loop inside a Loop? — *Resolved in proposal*: not for now. → M1
- [x] Import Network Ninja survey blocks? — *Resolved in proposal*: out of scope. → §1
- [x] Maximum of entries? — *Resolved in proposal*: configurable. → existing `max_items`
- [x] Lowering the number, photos, `entry_number`, export as one table — *Resolved in proposal*: navigator-svelte and fieldsync specs.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: completed · Transcript: `sdd/state/FEAT-1083/design_research/`

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Structural invariants for RepeatConfig (architecture) | CONFIRM | the schema accepts shapes no consumer can handle | M1, M5 |
| S2 | Resolve the driver by field_uid (api) | CONFIRM | same lifecycle as conditions; extended to clones | M2 |
| S3 | Separate answer walk per entry (architecture) | CONFIRM | template children are not root answers | §2, M4 |
| S4 | Exact count and no scalar coercion in Loops (api) | CONFIRM | the coercion would accept a string as one entry | M4 |
| S5 | Rules with a local context (architecture) | CONFIRM | unique ids make a merged scope enough | M3 |
| S6 | Structured errors with a separate entry_number (api) | REJECT | path keys are adopted; a new error structure would break every reader of `errors`, and the message already names the entry | §2 (path only) |
| S7 | Refuse nested Loops and operations on the server (risk) | CONFIRM | the API accepts forms the designer would not create | M1, M5 |
| S8 | Isolate relational ARRAY fields (risk) | CONFIRM | relational rows are excluded; plain ARRAY stays in, because the product owner approved it | §2, M4 |
| S9 | Fail closed in non-interactive renderers (risk) | CONFIRM | a rep could never submit the form | M7 |
| S10 | Contract tests by scope (testing) | CONFIRM | cases adopted | §4 |
| S11 | A dedicated container type (architecture) | REJECT | a new type touches every renderer, extractor and sink; the exceptions stay in one key | — |

Summary: **9** confirmed · **2** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/formdesigner-validation-audit-trail.md` — update: the `field.entries` check; item-template rules are validated now.
  - `wiki/outputs/formdesigner-loop-question.md` — create: how to declare a Loop, the answer format, the error keys, the count rule, what is refused, and the row validation of plain `ARRAY` fields.
- **API modules**:
  - `parrot_formdesigner.core.repeat`
  - `parrot_formdesigner.services.entry_validation`

---

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-1083, based on `origin/dev`.
- **Module graph**: M2 → M1 (`RepeatConfig`) · M4 → M1, M2 (`find_count_field`), M3 (`resolve_entry`) · M5 → M1, M2 ·
  M6 → M1 · M7 → M1. M1 and M3 have no dependency.
- **Shared files**: `core/schema.py` (M1, M2) · `core/repeat.py` (M1, M7) · `services/validators.py` (M4, M5).
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none in this repository. The fieldsync and navigator-svelte specs wait for this release.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-22 | Juan (with Claude) | Initial draft |
| 0.2 | 2026-12-23 | Juan (with Claude) | Found while decomposing: more callers of the refused renderers, a Loop inside a plain ARRAY, and the audit-trail page and test |
