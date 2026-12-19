---
kind: brief
slug: experience-generations
key: experience-generations
base_branch: dev
source:
  type: text
  ref: "Owner report 2026-12-19: wikitoolkit warns 'Namespace experience could not be opened'; the investigation found 471 orphaned experience generations"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-19'
---

# Brief: The experience plane is unreadable through wiki federation and has stopped publishing

## Problem

Owner report, 2026-12-19. Every `wikitoolkit` command that federates (`query`, `symbols lookup`, …) logs:

> WARNING:parrot.knowledge.wiki.federation:Namespace experience could not be opened: read-only wiki store has no plane at <repo>/.parrot/experience/wiki.db

and `wikitoolkit query` ends with `(namespace 'experience' skipped: unbuilt — wikitoolkit build --store <repo>/.parrot/experience)`. That hint names an option `wikitoolkit build` does not have (`wikitoolkit build --help` lists no `--store`).

Investigating it found a second, more serious defect in the same plane: the experience index has not published since 2026-12-03 00:25 and leaks a full generation on every rebuild.

- 471 `generation-*` directories (950 MB) under `.parrot/experience/generations/`; `index.json` names one of them.
- 727 reduced lessons (696 candidate, 26 confirmed, 5 quarantined). Their trigger map serializes to 837,573 bytes; the cap is 262,144.
- The hooks keep serving the 2026-12-03 `triggers.json`, and `ExperienceIndex.search` the 2026-12-03 generation.

## Root cause

1. **Federation and the experience index disagree on where the plane lives.**
   - `register_namespace()` registers `{"store": ".parrot/experience"}` (`packages/ai-parrot/src/parrot/knowledge/wiki/experience/sync.py:474`). It runs from `parrot sdd install` (`packages/ai-parrot/src/parrot/sdd/installer.py:1590`) and `parrot sdd experience init` (`packages/ai-parrot/src/parrot/sdd/scripts/experience_cli.py:166`), so removing the entry from `.parrot/wiki.json` is not a fix.
   - For a `store` namespace, `open_namespace_store` (`packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:413`) opens `<store>/wiki.db` through `_open_local_plane` (`federation.py:303-304`). Read-only, `SQLiteWikiStore` raises `FileNotFoundError` (`packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1339`), which `resolve_namespaces` logs at `federation.py:526`.
   - `ExperienceIndex.rebuild()` never writes `<plane>/wiki.db`. It writes `generations/<generation>/wiki.db` and selects it by atomically replacing the `index.json` marker (`packages/ai-parrot/src/parrot/knowledge/wiki/experience/index.py:131-166`); `ExperienceIndex.search` resolves the marker the same way (`index.py:175`). The namespace can therefore never open, by construction.
   - `_skip_for` suggests `wikitoolkit build --store <dir>` (`federation.py:456`) and `--store … --force` for a stale plane (`federation.py:465`): options that do not exist.
   - `_namespace_built` (`packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3044`) probes the same root `wiki.db`, so `wikitoolkit ns list` reports the namespace unbuilt.
2. **`rebuild()` leaks a generation on the oversize-trigger exit.**
   - It creates the generation directory (`index.py:134`), writes the whole `wiki.db`, then returns `-1` when the trigger payload exceeds `max_triggers_bytes` (`index.py:138`): before the marker write (`index.py:166`), before `_prune_generations` (`index.py:167`), and without removing the directory. The `except (OSError, TypeError, ValueError)` exit (`index.py:168`) leaves it too.
   - Without a new marker `is_stale()` stays true, so every `ExperienceService.refresh()` (`packages/ai-parrot/src/parrot/knowledge/wiki/experience/service.py:88`) rebuilds again and leaks another ~2 MB generation.
   - The cap stops publishing entirely instead of bounding the hook's map. The hook only matches `candidate`/`confirmed` stubs (`packages/ai-parrot/src/parrot/knowledge/wiki/experience/fastpath.py:444`), yet quarantined and retired lessons are serialized too.

## Research findings

- `open_namespace_store` has two callers: `resolve_namespaces` (read) and `_resolve_write_store` (`cli.py:4823`, the `--ns <name>` write path). A `--ns experience` write today would create a root `wiki.db` inside the experience plane; task 2 refuses it.
- The hook loads `triggers.json` with `load_triggers(plane_dir, max_bytes=limits["max_triggers_bytes"])` (`packages/ai-parrot/src/parrot/sdd/scripts/experience_hook.py:451`). The limit comes from `fastpath.json`, which `rebuild()` publishes from `config.max_triggers_bytes` (`index.py:158`); the hook accepts at most `_MAX_HOOK_TRIGGER_BYTES = 1_048_576` (`fastpath.py:52`, `fastpath.py:246`) and falls back to 262,144 without `fastpath.json` (`fastpath.py:28`).
- `fastpath.py`, `experience_hook.py` and `transitions.py` are OS-denied control files in worker sandboxes (`.claude/rules/worktree-management.md` ` 4). This brief changes none of them.
- `_prune_generations` (`index.py:375`) already removes every `generation-*` directory except the current and the previous one, under `index.lock`. Once publishing resumes, the first successful rebuild reclaims the historical orphans; no prune verb and no manual deletion are needed.
- federation.py, index.py, sync.py and fastpath.py are byte-identical on origin/main and origin/dev (2026-12-19).
- `wikitoolkit ledger context` on federation.py, index.py and fastpath.py: no open issues.
- Out of scope, worth a ledger item: 231 of the 727 lessons are keyed on executable `source` (`source .venv/bin/activate && …`) and 37 on `proxy` (`rtk proxy …`) — `leading_command` does not skip those prefixes, which inflates the trigger map with near-useless families.
- Operator note: this checkout's untracked `.parrot/wiki.json` materializes `"max_triggers_bytes": 262144` in its `experience` block, so the new 512 KiB default does not apply there until it is edited. Trimming makes publishing work either way.

## Decisions

1. Base branch: `dev` (development tooling; PR to dev).
2. Federation resolves a generation-published store through its marker: when `<store>/index.json` names a valid generation whose `wiki.db` exists, it opens `generations/<generation>/wiki.db` read-only. Writes through `--ns` to such a store are refused, and `wikitoolkit ns list` reports it built.
3. Oversize triggers — both measures: deterministic trimming (always publish; only hook-matchable states; keep a priority prefix — confirmed before candidate, repo before global, newest first; record counts in the marker) **and** a default `max_triggers_bytes` of 524,288 (512 KiB), clamped at publish time to the hook ceiling of 1,048,576.
4. Orphans: automatic. `rebuild()` removes its own generation directory on every exit that does not publish; the existing `_prune_generations` reclaims the 470 historical orphans on the next successful publish. No new verb, nothing deleted by hand.

## Fix plan

- **HOTFIX-experience-generations-1** — `ExperienceIndex`: public `published_generation_dir()`, bounded trigger publication, cleanup of non-published generations, default cap 512 KiB.
- **HOTFIX-experience-generations-2** — wiki federation: open generation-published stores through the marker, refuse writes to them, correct skip hints, `ns list` built check. Depends on task 1 (`published_generation_dir`).

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_index.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_models.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/experience/test_service.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest tests/knowledge/wiki/test_federation.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest tests/knowledge/wiki/test_env_call_sites.py -q`
