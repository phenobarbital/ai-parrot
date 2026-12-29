---
title: Plan lane
summary: How /sdd-brief --plan turns a small fix into one human-approved plan, implemented here or by a worker.
---

# Plan lane (FEAT-1092)

## Purpose

Use `/sdd-brief <source> --plan` for a one-task fix or mini-feature, typically 15–60 minutes, when you want to
approve the implementation plan before work begins. Use a regular brief for the usual delegated brief workflow,
`--split` for multiple independent tasks, or a spec for work that needs the full feature workflow.

## How it works

The command researches the source, stages a plan in the git-ignored staging directory, and prints it. Before
approval it creates no worktree and writes nothing outside staging. The plan numbers its requirements and gives
each step an observable **Demo:** check.

The approval offers four answers: **Implement here** executes in the current session; **Launch worker** delegates
to a detached worker; **Revise** updates the staged plan and asks again; **Cancel** releases any ledger claim and
leaves the draft for inspection. After approval, the worktree contains the approved `.plan.md` and an index with
one task, `HOTFIX-<KEY>-1`. The plan records the approver, approval time and execution choice.

For inline execution the index points at the plan: the session implements each step, runs its demo and commits
the code with the updated plan. It then validates, applies the required lint and review, closes the task and
pushes. For worker execution the index points at a separate task file derived from the plan, because the coder
engine cannot read the plan as a task file. The worker follows the usual hand-off. Finish with `/sdd-done <KEY>`.

## Public API

- [`BriefMeta`](ref:parrot.sdd.scripts.brief_meta) — frontmatter of a brief or a plan; `lane` selects the document.

## Configuration & Parameters

| Combination | Behavior |
|---|---|
| `--plan --split` | Refused: a plan is one task. |
| `--plan --no-interview` | Refused, as is a session unable to ask questions: human approval is required. |
| `--plan --inline` | The approval does not offer **Launch worker**. |
| `--plan --research light` | Allowed; the research floor still applies. |

## Usage Examples

```text
/sdd-brief <source> --plan
/sdd-done <KEY>
```

## Gotchas

- The lane imposes no size or severity limits; the research floor, approval, applicable review and closeout checks remain.
- Step checkboxes are ticked only by inline execution. For worker execution, the index task status is the record.
- When inline work departs from a step, rewrite the plan and record the reason under Decisions in the same commit.
- If a demo, validation or lint check remains red after one fix attempt, inline execution stops without pushing.

## Related

- [Delegated fix lane](delegated-fix-lane.md) — the worker hand-off this lane reuses
