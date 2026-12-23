---
kind: brief
slug: worker-startup-gate
key: "77608d953504"
base_branch: dev
source:
  type: ledger
  ref: "issue:77608d953504"
  url: null
jira_issue_key: null
ledger_issue: "issue:77608d953504"
ledger_issues: ["issue:77608d953504"]
claim_actor: "agent:sdd-brief"
created: "2026-12-23"
---

# Read worker startup metadata within the pre-engine gate

## Problem

The FEAT-1082 worker reported “PreToolUse:Bash hook error: coder fallback gate: parrot sdd docs parse”. A reachable coder engine activates the hook before its first response. The worker loses turns recovering the spec and index metadata required to start.

## Root cause

At dev commit 07155eb389b8, `.claude/agents/sdd-worker.md:176` collects spec metadata with an assignment and command substitution. The plain parser invocation is also outside the three permitted Parrot subcommands at `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py:83`. The worktree check in the same block and the feature lookup at `.claude/agents/sdd-worker.md:218` likewise depend on shell evaluation. Any one rejected component blocks the whole Bash tool call.

## Research findings

The distributed Claude prompt matches the repository prompt byte for byte. TASK-6695 deliberately narrowed the shell contract. Read and Glob are already available to this worker. The brief lane also derives a review profile from its index. Ledger context identified a separate completion-notification issue, outside this startup fix.

## Decisions

Use the existing read-only tools for metadata discovery and carry values in worker context. Preserve the parser’s defaults and validation, linked-worktree detection, feature matching order and brief fallback. Scope regression coverage to the startup metadata path. Keep host provisioning and later state mutations distinct from those reads.

## Fix plan

- HOTFIX-77608d953504-1 — Align the canonical and packaged prompts and exercise their documented startup reads against the active gate. Use the authorized host editing path for the protected prompt.

## Validation commands

From the provisioned worktree with the shared environment active, run `PYTHONPATH=packages/ai-parrot/src pytest -q packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` and compare the two prompt files with `cmp`.
