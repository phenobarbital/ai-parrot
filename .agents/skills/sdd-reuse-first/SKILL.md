---
name: sdd-reuse-first
description: Inspect existing implementations and report a reuse decision for an SDD task without editing.
---

# SDD Reuse First

Read [the shared procedure](../../../.claude/commands/sdd-reuse-first.md) and apply it to the supplied or active task. Return the assessment or STOP report. Do not modify the checkout.

Codex invocation: `$sdd-reuse-first TASK-NNN`. Use bounded reads only. Your host's adaptation contract overrides
Claude runtime syntax: the [Codex adaptation contract](../../../docs/sdd/CODEX.md#codex-adaptation-contract) on Codex,
or the [Antigravity adaptation contract](../../../docs/sdd/AGY.md#antigravity-adaptation-contract) on Google Antigravity (`agy`).
