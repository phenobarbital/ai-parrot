---
id: FEAT-1083
title: 'Loop question: a group of questions that repeats inside a form'
slug: nav-11019-loop-question
type: feature
mode: enrichment
status: discussion
source:
  kind: jira
  jira_key: NAV-11019
  jira_url: https://trocglobal.atlassian.net/browse/NAV-11019
  fetched_at: 2026-12-22
  summary_oneline: 'FieldSync Forms: New "Loop" question type (repeatable question groups)'
overall_confidence: medium
base_branch: dev
projects: [parrot-formdesigner]
tags: [forms, loop, repeatable-group, formdesigner, fieldsync]
research_state: sdd/state/FEAT-1083/
created: 2026-12-22
updated: 2026-12-22
---

# FEAT-1083 — Loop question: a group of questions that repeats inside a form

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: [NAV-11019](https://trocglobal.atlassian.net/browse/NAV-11019)
> **Audit**: [`sdd/state/FEAT-1083/`](../../sdd/state/FEAT-1083/)

---

## 0. Origin

> Add a new "Loop" question type to FieldSync forms, so a set of questions can be repeated as many times as needed without building multiple layers of conditional logic. This works like the "Survey Form" question in VisionIQ/Network Ninja.

Acceptance criteria in the ticket:

* Form builder supports a new "Loop" question type that contains a group of child questions
* The loop can be driven in two ways: an integer answer that repeats the group that number of times, or an "Add response" button, so the rep repeats the group until there are no more responses
* Each repetition is saved as a separate, numbered entry linked to the same submission
* Reps can remove an entry added by mistake before submitting
* Required child questions are validated in every repetition
* Loop answers appear in form exports and reports, one row or column set per repetition

**Added from the recording** (F001): conditions work inside each repetition. A condition in entry 2 reads the answers of entry 2.

---

## 1. Synthesis Summary

A Loop is a container: a set of questions that the rep answers several times in one submission. It is not a condition, because a condition shows, hides, requires or disables a question that exists once and has one answer. The form model already has the right shape, an `ARRAY` whose `item_template` is a `GROUP`, so no new field type is needed. What is missing is behaviour: the server does not validate rows, no engine evaluates conditions per row, the web designer does not allow a group in a row, and FieldSync would store and export all entries as one JSON value. The work spans parrot-formdesigner, navigator-svelte and fieldsync, in that release order.

---

## 2. Codebase Findings

> Read at ai-parrot `9cb360c9a0`, navigator-svelte `37ce3db5d` and fieldsync `21f9a9ea7` (`origin/dev`, 2026-12-22). Statements marked *reproduced* were run against the real code.

### 2.1 Localization

| # | Repository | Path | Symbol | Lines | Evidence |
|---|---|---|---|---|---|
| 1 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | `FormField` | 95-172 | F002 |
| 2 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | `walk_fields` | 305-335 | F002 |
| 3 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | `_validate_unique_identity` | 556 | F002 |
| 4 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py` | `DependencyRule` | 216-241 | F002 |
| 5 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py` | `FieldConstraints` | 51-52 | F002 |
| 6 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | `FormValidator.validate` | 275 | F003 |
| 7 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | `_coerce_value` | 1089-1092 | F003 |
| 8 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | `_collect_nested_fields` | 1703-1728 | F003 |
| 9 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/services/validators.py` | `ValidationResult` | 211-231 | F003 |
| 10 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/services/rule_evaluator.py` | `RuleEvaluator.resolve` | 617-637 | F004 |
| 11 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/resolution.py` | `resolve_rule_references` | 28 | F004 |
| 12 | navigator-svelte | `src/lib/formbuilder/domain/condition-engine.ts` | `evaluateCondition` | 303 | F004 |
| 13 | navigator-svelte | `src/lib/formbuilder/domain/calc-engine.ts` | `flatten` | 27-42 | F004 |
| 14 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/constraints.py` | `DependencyRule effects` | 229-241 | F004 |
| 15 | navigator-svelte | `src/lib/formbuilder/components/designer/FieldRowArrayTemplate.svelte` | `FieldRowArrayTemplate` | 43-50 | F005 |
| 16 | navigator-svelte | `src/lib/formbuilder/domain/designer/field-type-catalog.ts` | `field type catalog` | 36, 164-167 | F005 |
| 17 | navigator-svelte | `src/lib/formbuilder/fields/array-field.svelte` | `addItem / removeItem` | 90-105, 121 | F005 |
| 18 | navigator-svelte | `src/lib/formbuilder/fields/group-field.svelte` | `handleChildChange` | 78-86 | F006 |
| 19 | navigator-svelte | `src/lib/formbuilder/domain/validator.ts` | `collectFieldErrors` | 313-345 | F006 |
| 20 | navigator-svelte | `src/lib/formbuilder/components/form-builder.svelte` | `handleSubmit` | 417, 462-489 | F006 |
| 21 | fieldsync | `fieldsync/domains/execution/submission_records.py` | `project_answers` | 131-215 | F007 |
| 22 | fieldsync | `fieldsync/domains/execution/submission_records.py` | `FormDataRow` | 50-67 | F007 |
| 23 | fieldsync | `fieldsync/domains/execution/form_tables/submit_source.py` | `answer_records` | 107-110 | F007 |
| 24 | fieldsync | `fieldsync/domains/execution/form_tables/mapper.py` | `_answer_rows` | 417-436 | F007 |
| 25 | fieldsync | `fieldsync/domains/execution/form_tables/revisions.py` | `NEW_COLUMNS` | 24, 316, 385 | F007 |
| 26 | fieldsync | `fieldsync/domains/execution/form_tables/copy.py` | `DATA_KEY` | 59 | F007 |
| 27 | fieldsync | `fieldsync/helpers/submission_reads.py` | `answer_rows_sql` | 70 | F007 |
| 28 | fieldsync | `fieldsync/helpers/nextstop/answers.py` | `answers join` | 90 | F007 |
| 29 | fieldsync | `fieldsync/domains/reporting/services.py` | `_export_csv_from` | 726-767 | F008 |
| 30 | fieldsync | `fieldsync/domains/reporting/services.py` | `_export_xlsx_from` | 807-845 | F008 |
| 31 | fieldsync | `fieldsync/domains/reporting/field_map.py` | `answer_text` | 135-160 | F008 |
| 32 | navigator-svelte | `src/lib/formbuilder/domain/answer-labels.ts` | `formatComposite` | 34-54 | F008 |
| 33 | fieldsync | `fieldsync/helpers/attachment_refs.py` | `iter_attachment_envelopes` | 101 | F009 |
| 34 | fieldsync | `fieldsync/helpers/media_envelope.py` | `carry_over_blob_refs` | 94-137, 140 | F009 |
| 35 | fieldsync | `fieldsync/helpers/attachment_refs.py` | `attachment_url` | 42-46, 64 | F009 |
| 36 | fieldsync | `fieldsync/domains/execution/photo_identity.py` | `resolve_occurrences` | 65, 221, 443 | F009 |
| 37 | fieldsync | `fieldsync/helpers/forms/revision_lock.py` | `revision lock` | 41 | F009 |
| 38 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/tools/services/networkninja.py` | `_map_block_to_section` | 525-532, 922 | F010 |
| 39 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/core/schema.py` | `FormType` | 50-65 | F010 |
| 40 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py` | `ARRAY renderer` | 381 | F011 |
| 41 | ai-parrot | `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py` | `ARRAY lowering` | 238 | F011 |

### 2.2 Constraints Discovered

- **The server accepts invalid rows** (*reproduced*, 3.0.2 and 3.1.2). An empty row, a missing required child, text in a number and a value below the minimum all pass. A count of 3 with one row also passes. *Implication*: the web app cannot be the only check. *Evidence*: F003
- **No condition runs per row** (*reproduced* in the web app). *Implication*: both engines need the same scope rule: own entry first, then the form. *Evidence*: F004
- **A row error does not stop the submit** (*reproduced*). `handleSubmit` drops errors whose id is not a visible field id, and row errors are named `names[0]`. *Implication*: this affects `Array` fields already in use, and is repaired in this feature: row errors must block the submit, and the screen must scroll to the entry. *Evidence*: F006
- **A group inside a row leaks into the form** (*reproduced*). Its children write their answers to the form root as well, so the entries overwrite each other there. *Implication*: only a group **inside a row** may stop doing this. For an ordinary group, root answers are the contract that the server validator and the FieldSync photo code rely on. *Evidence*: F003, F006, F009
- **`FormField` forbids unknown keys.** *Implication*: a formdesigner without `RepeatConfig` rejects a form that has it. FieldSync must run the new release before the designer can save a Loop. *Evidence*: F002
- **`form_data` accepts several rows per question.** Its key is `(submission_id, column_name, column_id)` in the shape FieldSync creates. *Implication*: `column_id` must stay unique and deterministic once rows multiply, and adopted tenants need a catalog check. *Evidence*: F007
- **Photos in a row are only half supported** (*reproduced*). They are not counted and have no usable download link, because the link holds one field id and one index. On a revision the file is kept only if the photo comes back with its `photo_uuid`. *Evidence*: F009

### 2.3 Recent History (Relevant)

- formdesigner: `photo_uuid` on `FileEnvelope` (TASK-6574, TASK-6575), released in 3.1.0. A Loop with photos must keep that identity.
- navigator-svelte: Checklist question (FEAT-1150, PR #2678), a palette entry built on an existing type. The Loop follows the same idea.
- fieldsync: answers written to `form_information` / `form_data` at submit (FEAT-896), and column parity (FEAT-900, merged). The Loop extends that same mapper.

---

## 3. Probable Scope

### What's New

- **`RepeatConfig` on `FormField` (formdesigner)** — typed and optional: `mode` = `button` or `number`, the driving integer question, and the entry name. A Loop is an ARRAY with this block and a GROUP `item_template`; the maximum is the existing `max_items`. *If not built*: the server cannot know which question drives the loop, so it cannot reject 3 declared sales with 1 answered.
- **Row validation and row rules (formdesigner)** — coerce and validate every child in every entry, with errors addressed as `sales[0].item`. A condition looks first in its own entry, then in the rest of the form. *If not built*: "required in every repetition" is not met, and invalid data is stored.
- **"Loop" in the designer palette and its settings (navigator-svelte)** — children editor inside the Loop, the two modes, entry name, maximum. *If not built*: the form author cannot create one.
- **Loop screen for the rep (navigator-svelte)** — one numbered card per entry, Add response, Remove, and the "Choose which to delete" dialog. *If not built*: the rep cannot fill it in.
- **`entry_number` on `form_data` and `form_data_revisions` (fieldsync)** — nullable; migration, provisioning and submit mapping. *If not built*: repetitions stay inside one JSON value.
- **Loop rows in the CSV and XLSX exports (fieldsync)** — one row per entry in the same table, with an entry number column per Loop. *If not built*: reports show JSON in a cell.

### What Changes

- **formdesigner `FormValidator`, `RuleEvaluator`, `resolve_rule_references`** — row-aware, and the driving question is resolved to its `field_uid` so a rename does not break it. *Evidence*: F002, F003, F004
- **navigator-svelte `array-field`, `group-field`, `validator`, `condition-engine`, `form-builder`** — state, errors and rules scoped to the entry. *Evidence*: F004, F005, F006
- **navigator-svelte response detail** — entries shown as numbered cards with question labels. *Evidence*: F008
- **fieldsync `project_answers` and the form-table mapper** — expand a Loop into one row per question and entry. `FormDataRow` and `FsAnswerRecord` must carry `entry_number` too: `answer_records` copies only declared fields and would drop it silently. The complete answer stays in `form_information.data`. *Evidence*: F007
- **fieldsync answer readers, `nextstop/answers.py` included** — must not multiply or mix entries. *Evidence*: F007
- **fieldsync attachments and their web consumers** — count photos in rows, show them in their entry, and address each one by `photo_uuid` instead of field and index, in the detail, the download endpoint and the export links. *Evidence*: F009

### Behaviour agreed with the product owner

Mock: `artifacts/nav-11019-loop/loop-mock.html` in fieldsync (local file, not committed).

| Case | Behaviour |
|---|---|
| Driven by a number | The rep types 3 and gets 3 entries. Remove deletes one entry and lowers the number |
| Number raised | Empty entries are added at the end; existing answers stay |
| Number lowered | Empty entries are removed silently. If answers would be lost, a dialog asks which entries to delete, and Cancel restores the number |
| Driven by the button | "Add response" adds an entry up to the maximum |
| Numbering | Entries are always 1..N; removing one renumbers the rest |
| Conditions | Evaluated inside each entry |
| Submit | Blocked while any visible required question of any entry is empty |
| Report | One table in Excel and CSV, one row per entry (example below) |
| Photos | Shown in their entry, counted, downloadable, and kept on a revision |
| Server | Rejects invalid entries, and a number that does not match the entries |

Example of `form_data` for two sales:

| column_name | entry_number | data |
|---|---|---|
| sales_count | | 2 |
| item | 1 | Printer ET-2850 |
| value | 1 | 249 |
| item | 2 | Ink bottle 522 |
| value | 2 | 18 |

Example of the export, the same in Excel and CSV:

| submission | rep | store | How many sales? | Sale # | Item | Value |
|---|---|---|---|---|---|---|
| 101 | Ana | Store 5 | 2 | 1 | Printer | 249 |
| 101 | Ana | Store 5 | | 2 | Ink | 18 |
| 102 | Luis | Store 8 | 1 | 1 | Paper | 12 |

- With two Loops in one form, each has its own columns and its own rows; the columns of the other stay empty.
- A submission without entries keeps one row.
- Forms without a Loop are exported exactly as today. The JSON export keeps the nested answer.

The mock shows the report as a separate sheet; that part is superseded by this table.

### What's Untouched (Non-Goals)

- A Loop inside a Loop.
- A new condition effect.
- Deferred: calculations and assignments (`calc`, `set`) between questions of the same entry — a form that needs, for example, price × quantity per sale. Both calculation engines skip rows today, so the designer must not offer them inside a Loop. *Evidence*: F004
- Deferred: importing Network Ninja `survey` blocks as Loops — a tenant that needs to migrate one of those forms. Until then such a form is rebuilt by hand.
- Deferred: totals across entries (for example the sum of all sales) — a form that asks for it.
- Deferred: Loops in the HTML5, A2UI, PDF, Adaptive Card, Telegram and voice renderers — a tenant that fills forms with a Loop there. None of them can enter an ARRAY today, so a form with a Loop must be refused there with a clear message; otherwise the rep could never submit it. *Evidence*: F011
- `FormType.SURVEY` keeps its current meaning; it is a label on the form and does not repeat anything.

### Patterns to Follow

- Palette entry over an existing type, as Checklist does. *Evidence*: F005
- `walk_fields` for the **schema** only (ids, references). Answers need their own walk, one scope per entry: `_collect_nested_fields` leaves `item_template` out on purpose, because its children are not root answers. Reference, order and cycle checks must cover the children of a Loop too. *Evidence*: F002, F003
- `iter_identity_slots` as the model for walking entries. *Evidence*: F009

### Integration Risks

- **Rows are no longer submissions.** In the export of a form with a Loop, counting rows counts entries, and filtering by an answer outside the Loop shows only the first row of each submission. Accepted by the product owner. *Evidence*: F008
- **Release order.** formdesigner, then fieldsync, then navigator-svelte. Out of order, saving a Loop fails. *Evidence*: F002
- **Validating rows changes existing Array fields.** Forms that already use Array could start rejecting data that passed before. Mitigation: list those forms before the release. *Evidence*: F003
- **Two rule engines.** Web and server can disagree. Mitigation: shared test cases for the row scope. *Evidence*: F004
- **Reports that read `form_data` directly.** Those that expect one row per question and submission would count a Loop question several times. Only forms with a Loop are affected. *Evidence*: F007

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | A Loop can be modelled as the existing ARRAY with a GROUP item_template; conditions cannot express it | F002, F005 | high | read of the model and its effects |
| C2 | The server accepts invalid rows today | F003 | high | reproduced on two versions |
| C3 | Conditions are not evaluated per row on either side | F004 | high | server read, web reproduced |
| C4 | form_data can hold one row per question and entry without changing its key | F007 | medium | true for the shape FieldSync creates; adopted tenants must be checked in the catalog |
| C5 | Exports must write one row per entry; a loop would be JSON in one cell today | F008 | high | direct read |
| C6 | The web app needs row-scoped state, errors and rules | F005, F006 | high | three defects reproduced |
| C7 | Photos in a row are not counted, cannot be linked, and depend on photo_uuid to survive a revision | F009 | high | count and restoration reproduced; link format read |
| C8 | Survey blocks are imported as normal sections | F010 | high | direct read |
| C9 | An older formdesigner rejects a schema that carries the new key | F002 | high | FormField uses extra="forbid" |

Distribution: **8** high, **1** medium, **0** low. Overall is medium because C4 decides the storage and still needs the catalog check.

---

## 5. Open Questions

### Resolved (Juan, 2026-12-22)

- [x] **Question type or new condition?** — *Resolved*: Neither a single question nor a condition: a container of questions that repeats.
  *Resolves claims*: C1
- [x] **The rep lowers the number and entries already have answers. Which are removed?** — *Resolved*: The rep chooses which entries to delete. Empty entries are removed without asking.
  *Resolves claims*: C6
- [x] **How are the answers stored in form_data?** — *Resolved*: One row per question and per repetition, with a new entry_number column. Normal questions leave it empty.
  *Resolves claims*: C4
- [x] **How does the report look?** — *Resolved*: One table, the same in Excel and CSV, with one row per entry. No extra sheet and no ZIP. Submission data (id, rep, store, dates) is repeated in every row; answers outside the Loop appear only in the first row of the submission, so totals are not inflated. This replaces the separate sheet chosen earlier the same day.
  *Resolves claims*: C5
- [x] **Import Network Ninja survey blocks?** — *Resolved*: Out of scope for now.
  *Resolves claims*: C8
- [x] **A Loop inside a Loop?** — *Resolved*: Not for now.
  *Resolves claims*: C1
- [x] **Do photo questions inside a Loop ship in the first version?** — *Resolved*: Yes. A photo in any entry must be shown, counted and downloadable, and must survive a revision.
  *Resolves claims*: C7
- [x] **The Array submit defect: separate hotfix or here?** — *Resolved*: Here. It is repaired completely as part of this feature, with no separate hotfix.
  *Resolves claims*: C6
- [x] **What does the server check in each entry?** — *Resolved*: The same as in the rest of the form: required, type, minimum and maximum, skipping questions hidden in that entry. It rejects a number that does not match the entries, and each error names its entry. Forms that already use Array are listed before the release.
  *Resolves claims*: C2
- [x] **How are entries kept apart?** — *Resolved*: Each entry holds its own answers, errors and conditions. Ordinary groups outside a Loop keep working as today.
  *Resolves claims*: C6
- [x] **Two additions shown in the mock** — *Resolved*: Approved: a configurable maximum of entries, and Remove also lowers the number when the loop is driven by a number.
  *Resolves claims*: C6

### Unresolved


- [ ] **Is `RepeatConfig` on `FormField` acceptable, or should the block live elsewhere?** — *Owner*: formdesigner maintainer
  *Blocks claims*: C9
  *Plausible answers*: a) typed key on `FormField` (recommended: validated, and its reference can be resolved to a uid) · b) a key in `meta` (no release dependency, but nothing validates it)

---

## 6. Recommended Next Step

**`/sdd-spec`**, one per repository, starting with parrot-formdesigner — *Rationale*: the behaviour is agreed and the scope is bounded. The formdesigner contract comes first because the other two depend on it.

### Alternatives

- **`/sdd-brainstorm FEAT-1083`** if the maintainer prefers a different model for the repetition.

### Design Compliance (fieldsync ARCHITECTURE.md)

- [x] R1 Library-first: reuses `ARRAY`, `GROUP`, `item_template`, `min_items` and `max_items` (F002). Row validation goes in formdesigner, not in FieldSync.
- [x] R1 Repo reuse: `iter_identity_slots` already walks rows (F009).
- [ ] R2 No new endpoint is expected. The spec must check whether the export and submit handlers it touches are plain handlers.
- [x] R3 `app.py` is not touched.
- [ ] R4 To verify in the spec: `services.py` in reporting is already over the 500-line budget, so the row expansion goes in its own module.
- [x] R5 Mapping and export stay in services; no SQL in views.
- [ ] R6 To verify in the implementation: submit tests with `make_mocked_request`.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State | `sdd/state/FEAT-1083/state.json` |
| Source | `sdd/state/FEAT-1083/source.md` |
| Research plan | `sdd/state/FEAT-1083/research_plan.json` |
| Findings | `sdd/state/FEAT-1083/findings/F001-*.md` … `F011-*.md` |
| Synthesis | `sdd/state/FEAT-1083/synthesis.json` |
| Reproductions | `sdd/state/FEAT-1083/repro/` (the web and FieldSync ones are kept in those repositories) |

**Adversarial review**: Codex reviewed the first draft with a neutral brief and raised 7 findings. All were checked against the code and accepted: ordinary groups, answer scopes, photo links, photo restoration (the draft overstated it), calculations, typed records and other renderers.

**Limits of the research**: it began as a conversation with the product owner, before this command ran, so budget counters and times were not recorded. The audio of the recording was not transcribed. Offline drafts and partial saves were not examined. The primary key of `form_data` was read in code, not in every tenant's catalog.

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal` |
| Operator | Juan Rodriguez, with Claude Code |
