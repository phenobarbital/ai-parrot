<!--
  sdd/templates/design_research.prompt.md — neutral design-research brief (FEAT-545).
  Rendered by /sdd-spec section 3b and piped to `codex exec ... --output-schema
  design_research.schema.json`.
  FORBIDDEN INPUTS: never paste the spec draft, the spec author's reasoning, a preferred
  conclusion, or any text written by the model that will author the spec. The brief carries
  ONLY the accepted exploration document (brainstorm/proposal) and verified code anchors.
  Placeholders (double-curly-brace tokens, deliberately NOT written with literal braces in
  this comment — a renderer that does a naive whole-document string replace must not also
  rewrite this sentence): problem_statement, constraints_and_goals,
  recommended_option_or_scope, code_context_paths, open_questions, question.
-->
# Independent design review — read-only

You are an independent design reviewer for **ai-parrot**, an async-first Python
framework for AI agents (aiohttp, Pydantic v2).
You have read-only access to the repository in your working directory.

## Rules
1. Read the code you cite. Every `affected_paths` entry must be a repo-relative
   path you actually opened; suggestions with unverifiable paths are discarded.
2. Judge the design intent below against what exists in the repository: what is
   missing, what is risky, what would be simpler, what the codebase already
   provides that the intent re-invents.
3. Do not restate the intent, do not praise it, do not write code. Propose at
   most 12 concrete, falsifiable suggestions, each tagged with a kind
   (`architecture` | `api` | `testing` | `risk` | `alternative`), a risk level and
   your confidence.
4. Output exactly ONE JSON object conforming to the schema you were given — no
   markdown fences, no prose before or after.

## Accepted design intent (verbatim from the exploration document)

### Problem statement
OCA `fieldservice_activity` (installed in the target deployment, listed in the FEAT-936 spec) adds per-order activities
and makes `fsm.order.action_complete` raise while any `required` activity is `todo` (F001, F002). The toolkit's
`_refuse_complete` checks company, stage, pending returns and representative, but not activities (F004), and
`FsmOrderDetail` carries no activities (F005). In practice representatives complete activities with their own user and
warehouse users close orders (F003). `action_done` stamps `completed_by` with the RPC user, so through the toolkit the
integration user would be recorded unless the toolkit writes the representative's user afterwards (F001, F003).


A consuming application asked `complete_fso` to complete an order its representative's manager had approved. Odoo
refused `action_complete` with *"You must complete activity '<name>' before completing this order."* The order had six
`fsm.activity` rows in `todo`, two `required`. The toolkit cannot see activities and offers no way to complete them,
so the approval was spent on a write Odoo was always going to refuse (F003, F004).

Owner decisions (2026-12-17), carried verbatim from `sdd/state/FEAT-1044/source.md`:
- read activities in `get_fso_detail`; refuse `complete_fso` while a required activity is pending, before approval;
- activities can be completed through the toolkit, recorded under the representative's own Odoo user;
- completing activities takes the toolkit's human approval path (G4); one approval covers a batch;
- cancelling activities is not offered.

### Constraints and goals
- Every write goes through `_confirm_rep` with a summary that names the exact records (F006, G4).
- Only `required and state == "todo"` blocks completion; `cancel` unblocks it — so a cancel tool would be a bypass (F002).
- `completed_by` / `completed_on` / `state` are `readonly` field definitions; `action_done` is the module's own write
  path and may be overridden by deployment addons (F001, F003).
- Representative → user: `fsm.person.partner_id` = `res.users.partner_id` (active, internal); the email==login rule of
  FEAT-936 Q1 held in the same cases (F003, F006). Zero or several users → do not guess.
- No deployment identifiers in this repository (F006).

### Recommended option / probable scope
### What's New
- `FsmActivity` entity: `activity_id`, `name`, `required`, `state`, `sequence`, `completed_by: Many2one`, `completed_on`.
- `FsmOrderDetail.activities: list[FsmActivity]` and `activities_pending: list[str]` (names of required todo ones).
- Tool `complete_fso_activities(order_id, activity_ids) -> FsmActivitiesResult`: refusals before approval (order out of
  company, closed, unknown/foreign activity id, activity not `todo`), one approval whose summary lists the activity
  names, then `action_done` per activity, then `completed_by` = the representative's user, then read-back; per-activity
  outcome (`done`, `already_done`, `not_found`, `error`) and `completed_by_unresolved` / `author_not_set` warnings when the
  representative's user cannot be resolved or written (the activity stays done under the integration user).
- `complete_fso(order_id, activity_ids=())`: the listed activities are completed under the SAME approval as the order
  (summary lists them), then `action_complete`; if a required activity would still be `todo`, the call is refused
  before approval with `blocked` + `activities_pending` and the names in `detail`.

### What Changes
- `_refuse_complete`: `activities_pending` refusal unless every pending required activity is in `activity_ids`.
- `_state_changed_since`: activities of the batch that left `todo` after approval → `conflict`.

### What's Untouched (Non-Goals)
- Deferred: cancelling or re-opening activities (cancel unblocks completion; see §2.2).
- Deferred: activities inside `create_return_draft`'s approval.
- Deferred: creating activities or editing templates.

### Patterns to Follow
`fieldservice_returns.py` private-module split; `_stage_result` envelopes; strict `_confirm_rep`; read-back after every write.

### Integration Risks
Deployment addons may override `action_done`; the post-write of `completed_by` may be refused or ignored; a slow
`action_done` behaves like the `action_complete` timeout case (read back, never replay).

### Verified code anchors (paths only — open them yourself)
packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py
packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py
packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py
packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py
packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py
packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py
sdd/specs/odoo-fieldservice-toolkit.spec.md
sdd/state/FEAT-1044/findings/F001-fsm-activity-model.md
sdd/state/FEAT-1044/findings/F002-fsm-order-complete-block.md
sdd/state/FEAT-1044/findings/F003-deployment-probe.md

### Questions still open in the exploration document
- [ ] U1: Is a post-`action_done` write of `completed_by` accepted on the deployment, and is `action_done` overridden?
      Needs one live write on a test order in the pre-production copy before release. — *Owner: consuming app*
- [ ] U2: Should `complete_fso` refuse when an optional activity is pending? Default: no (Odoo does not).

## Question
Given this accepted design intent and these verified code anchors, how would you build it? What is missing, risky, or better done another way?
