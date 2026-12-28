---
id: F021
query_id: Q044
type: read
intent: "jira_auto surface used by core."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-115]
---

# F021 — jira_auto: what core imports from it and what it imports from core

## Summary

`sdd/jira_auto.py` (771 lines) imports from core `JiraSyncUnavailable`, `JiraWriter`, `build_writer` (`parrot.knowledge.wiki.ledger.jira_export`) and from SDD `JiraSyncSettings`, `load_sdd_config`, `parse_brief`. Core's ledger imports six names from it: privates `_git`, `_primary_checkout`, `_enabled`, `_intent_path`, `_write_intent` and public `dispatch`. `_git`, `_primary_checkout` and `_enabled` are stdlib-only helpers (git subprocess, `git rev-parse --git-common-dir`, reading `.parrot/config.json` key `sdd_jira_auto_create`).

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 20-22
  symbol: `imports`
  excerpt: |
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, JiraWriter, build_writer
    from parrot.sdd.config import JiraSyncSettings, load_sdd_config
    from parrot.sdd.scripts.brief_meta import parse_brief

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 28-30
  symbol: `constants`
  excerpt: |
    _RECEIPT_BRANCH = "sdd-jira-receipts"
    _INTENT_PREFIX = "sdd/state/jira-auto/"
    _MAX_CAS_ATTEMPTS = 5

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 35
  symbol: `JiraAutoConfigError`
  excerpt: |
    class JiraAutoConfigError(ValueError):

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 39-63
  symbol: `_git`
  excerpt: |
    def _git(
        root: Path,
        *args: str,
        check: bool = True,
        env_extra: dict[str, str] | None = None,
        stdin: str | None = None,
    ) -> str:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 66-71
  symbol: `_primary_checkout`
  excerpt: |
        common_dir = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        if not common_dir:
            raise RuntimeError("cannot inspect published history: Git did not report a common directory")
        return Path(common_dir).parent

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 74-88
  symbol: `_enabled`
  excerpt: |
        path = primary / ".parrot" / "config.json"
        if not path.exists():
            return True
        value = data.get("sdd_jira_auto_create", True)

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 187
  symbol: `_intent_path`
  excerpt: |
    def _intent_path(root: Path, namespace: str, identity: str) -> Path:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 194
  symbol: `_write_intent`
  excerpt: |
    def _write_intent(path: Path, intent: dict[str, str]) -> None:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 251
  symbol: `prepare`
  excerpt: |
    def prepare(root: Path, source: Path, *, work_kind: Literal["feature", "enhancement", "hotfix"]) -> Path | None:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 676
  symbol: `dispatch`
  excerpt: |
    async def dispatch(root: Path, ref: str, *, identity: str | None = None) -> int:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 697
  symbol: `reconcile`
  excerpt: |
    def reconcile(root: Path, namespace: str, identity: str, *, key: str | None = None) -> int:

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 730
  symbol: `main`
  excerpt: |
    def main(argv: Sequence[str] | None = None) -> int:

## Notes

- Public (non-underscore) names in the outline: `JiraAutoConfigError`, `prepare`, `dispatch`, `reconcile`, `main`. Everything else core uses is private.
- Import cycle today: `parrot.knowledge.wiki.ledger.integration` -> `parrot.sdd.jira_auto` -> `parrot.knowledge.wiki.ledger.jira_export` (FC-110).
- Lines 121-771 were seen as a def/class outline only; bodies of `_intent_path`, `_write_intent` and `dispatch` were not read.
