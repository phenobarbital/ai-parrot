---
kind: brief
lane: plan
slug: <slug>
key: <key>
base_branch: <base_branch>
source:
  type: <source_type>
  ref: <source_ref>
  url: <source_url>
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: <created>
approved_at: null
approved_by: null
execution: null
---

# Plan: <Title>

**Status**: pending

<!-- FEAT-1092. One plan = one fix = one task (HOTFIX-<KEY>-1). This document is both the brief and, when the
     session implements it, the task file: keep the heading texts exact and keep a single status line.
     approved_at (UTC ISO-8601), approved_by (git user.name) and execution (inline | worker) are set at the approval. -->

## Problem
<!-- What is broken or missing, for whom, and how it was observed (quote the source). -->

## Root cause
<!-- Research floor: the fetched source, a one-paragraph root-cause statement, and at least one
     verified `path:line` anchor. -->

## Requirements
<!-- Numbered; every step below cites the ones it serves. -->
- R1. <requirement>

## Files to Create / Modify
<!-- One row per file, tests included. Action is CREATE or MODIFY. -->

| File | Action | Description |
|---|---|---|
| `<path/to/file>` | MODIFY | <why> |

## Steps
<!-- In order. Each step cites its requirements and ends with a Demo: an observable check that it works. -->
- [ ] Step 1: <title> (R1)
  - <what changes>
  - **Demo:** <command or behaviour that shows it works>

## Risks
<!-- What the change could break, which step is the riskiest, and the alternatives not taken. -->

## Decisions
<!-- Q&A answers. During implementation: one line per departure from the plan, saying why. -->

## Validation Commands
<!-- Test files or node ids only, never a directory. -->
- `pytest <path/to/test_file.py> -q`

## Completion Note
<!-- Filled in when the task closes: who, when, what was done, departures from the plan. -->
