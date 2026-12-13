---
id: FG-002
query_id: Q031
type: git_log
intent: "Recent activity on the HITL manager/models (escalation tiers, callbacks, audit)"
executed_at: 2026-12-08T16:54:57Z
duration_ms: 400
parent_id: null
depth: 0
---

# FG-002 — Recent activity on the HITL manager, models and base channel

## Summary

On `origin/dev`, 27 commits touched `manager.py`, `models.py` or `channels/base.py` in the last 60 days, all between 2026-12-02 and 2026-12-04, all by Jesus Lara. Two back-to-back features: FEAT-940 `hitl-interaction-actions-callbacks` (TASK-5921..5928 plus review/ledger fixes, 2026-12-02/03; tier callbacks, suspend-mode timeout winners, bounded `close()`) and FEAT-951 `hitl-audit` (TASK-5981, 5986–5988 plus review fixes, 2026-12-04; delivery attribution, voice ingress). `manager.py` is the hot file (23 of 27 commits); `channels/base.py` changed only in two FEAT-951 review-fix commits. The area is very recently and heavily edited, so any manager change must be written against current `origin/dev`.

## Citations

- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `34cb915299` · 2026-12-04 · Jesus Lara
  message: "fix(hitl-audit): follow-up review findings on delivery attribution and voice ingress"
- path: `packages/ai-parrot/src/parrot/human/channels/base.py`, `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `2220f57430` · 2026-12-04 · Jesus Lara
  message: "fix(hitl-audit): resolve deferred major review findings"
- path: `packages/ai-parrot/src/parrot/human/channels/base.py`, `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `f2ca40da16` · 2026-12-04 · Jesus Lara
  message: "fix(hitl-audit): TASK-5987 review fixes"
- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `93f04c3cfd` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5988 — engine-committed coder deliverable" (review fixes: `46301b9e3d`)
- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `40150b296c` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5987 — engine-committed coder deliverable" (lint: `fc8835bad4`)
- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `52eb417f4e` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5986 — engine-committed coder deliverable" (review fixes `9b2eae2681`, lint `f1f2c35d3e`)
- path: `packages/ai-parrot/src/parrot/human/models.py`
  commit: `329f3ebaf1` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5981 — engine-committed coder deliverable"
- path: `packages/ai-parrot/src/parrot/human/models.py`
  commit: `2986a7d079` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-interaction-actions-callbacks): expense tier 3 sets its own requester message (FEAT-940 Q17)"
- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commit: `c36f433e1e` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-interaction-actions-callbacks): protect suspend-mode timeout winners and bound close()"
- path: `packages/ai-parrot/src/parrot/human/manager.py`, `packages/ai-parrot/src/parrot/human/models.py`
  commit: `8a47973c87` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-interaction-actions-callbacks): resolve the ledger findings of FEAT-940"
- path: `packages/ai-parrot/src/parrot/human/manager.py`, `packages/ai-parrot/src/parrot/human/models.py`
  commit: `3bc29635fe` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-interaction-actions-callbacks): FEAT-940 code review fixes"
- path: `packages/ai-parrot/src/parrot/human/manager.py`
  commits: `a2fbfa2347` (TASK-5928), `59ab956662` (TASK-5927), `83ed8f08ff` (TASK-5926), `8b4103928f` (TASK-5925), `105cef570c` (TASK-5924) · 2026-12-03 · Jesus Lara
  message: "feat(hitl-interaction-actions-callbacks): TASK-59xx — engine-committed coder deliverable" (each followed by a lint autofix: `c913b18070`, `11a3cc191b`, `15f637562d`, `20e1c20568`)
- path: `packages/ai-parrot/src/parrot/human/models.py`
  commit: `f87bf6ac24` · 2026-12-02 · Jesus Lara
  message: "feat(hitl-interaction-actions-callbacks): TASK-5921 — engine-committed coder deliverable" (lint: `932c98449a`)

## Notes

- FEAT-940 = tier callbacks / interaction actions; FEAT-951 = HITL audit. Both are fully on `origin/dev` (their remote branches are ancestors of dev per the parent's earlier `branch -r --merged` check).
- [cross-lane: type=read, intent=read the FEAT-940 suspend-mode timeout-winner logic (c36f433e1e) in manager.py — it decides which response is "accepted", the signal the card update needs]
