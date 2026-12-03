---
title: "Glossary of Terms (FEAT 917)"
summary: "Internal vocabulary matched deterministically and injected into bots and coding agents."
---

# Glossary of Terms (FEAT-917)

## Purpose

Questions often contain internal terms (jargon, acronyms, project nicknames) that a model cannot know. Jargon
that collides with an ordinary word is not even flagged as unknown: it is silently misread. The glossary is a
closed vocabulary, so finding its terms in a question is a *matching* problem. No LLM call, embedding call or
network request is made to detect them.

## Public API

- [`GlossaryService`](ref:parrot.knowledge.wiki.glossary.service) — reads and writes one glossary plane.
- [`GlossaryView`](ref:parrot.knowledge.wiki.glossary.view) — merges plane layers, matches and renders.
- [`GlossaryTerm`](ref:parrot.knowledge.wiki.glossary.models) — one sense of one term.
- [`GlossaryMixin`](ref:parrot.bots.mixins.glossary) — injects definitions into a bot's requests.
- [`resolve_request_tenant`](ref:parrot.utils.tenancy) — tenant resolver shared with skills.

## Configuration & Parameters

### Term model

| Field | Meaning |
|---|---|
| `name` | Canonical name, human spelling |
| `sense` | Kebab-case key; required when one name has several senses |
| `definition` | Short definition, at most 400 characters |
| `body` | Long explanation (Markdown) |
| `aliases` | Acronyms, variants, plurals, other languages |
| `language` | BCP-47 tag of the definition |
| `status` | `active` or `deprecated` |
| `case_sensitive` | Exact matching only, keeping case (acronyms) |
| `replaced_by` | Replacement term id of a deprecated term |
| `related` | Related term ids (one-hop expansion) |
| `defines` | Wiki page or symbol ids the term defines |

Term ids are `term:<slug>` or `term:<slug>.<sense>`.

### Where planes live

A plane is a directory holding `glossary.db` and the compiled `bank.json`.

- **Repository:** `<repository root>/.parrot/glossary/`. The tracked term files live in `wiki/glossary/*.md`
  (`glossary_source` in the wiki project config) and `wikitoolkit build` syncs them into the plane.
- **Deployments**, highest precedence first:

| Layer | Directory |
|---|---|
| agent-tenant | `AGENTS_DIR/<agent>/tenants/<tenant>/glossary` |
| agent | `AGENTS_DIR/<agent>/glossary` |
| shared-tenant | `AGENTS_DIR/_glossary/tenants/<tenant>` |
| shared | `AGENTS_DIR/_glossary` |

A higher layer shadows a term of the same name or alias in a lower one.

### Matching rules

- Exact matching ignores case and accents and takes the longest alias first.
- Fuzzy matching is on by default and applies to aliases of 6 or more characters: one edit for 6–9 characters,
  two edits from 10. Case-sensitive terms and shorter aliases match exactly only.
- A name with several senses injects all of them; the model picks.
- Only the first 4000 characters of a text are scanned.

### What the model sees

```
<glossary>
Internal terms used in this request. Apply these meanings.
- <name> (also: <alias>): <definition>
- <name> — 2 senses, pick the one that fits:
  1. <definition>
  2. <definition>
Also known, not shown — call define_term: <name>
</glossary>
```

Defaults: 12 terms, about 600 tokens, and at most 3 related terms added by one-hop expansion.

### Bot attributes

| Attribute | Default | Meaning |
|---|---|---|
| `glossary_enabled` | `True` | Turn injection on or off |
| `glossary_fuzzy` | `True` | Allow typo-tolerant matching |
| `glossary_tenant_based` | `False` | Also read the request tenant's planes |
| `glossary_budget` | `GlossaryBudget()` | `max_terms`, `max_tokens`, `max_expansion` |
| `glossary_record_gaps` | `False` | Record unknown jargon-looking tokens; enable it per bot |

## Usage Examples

### Bots

Put the mixin before the agent class:

```python
from parrot.bots import Agent
from parrot.bots.mixins import GlossaryMixin
from parrot.knowledge.wiki.glossary import GlossaryBudget


class SupportAgent(GlossaryMixin, Agent):
    glossary_tenant_based = True
    glossary_budget = GlossaryBudget(max_terms=8, max_tokens=400)
```

Definitions are appended to the system prompt on `ask`, `ask_stream` and `invoke`. The `define_term` tool, which
returns a term's long explanation, is registered on the first request whose layers hold at least one term.

### Coding agents

- `wiki_query` (MCP and framework tool) and `wikitoolkit query "<question>"` print a glossary block before the
  results when the question uses a known term.
- A prompt hook injects the same block when a prompt is submitted: `UserPromptSubmit` for Claude Code and codex,
  `PreInvocation` for agy. It is installed with the wiki integration:

```bash
wikitoolkit claude install
wikitoolkit codex install
wikitoolkit google install
```

- The MCP server mounts `glossary_define`, `glossary_resolve`, `glossary_list`, `glossary_add` and
  `glossary_gaps`, and serves term pages by their `term:` id, only when the repository plane already exists.

### Curation

Every verb accepts `--dir <plane directory>` for deployment planes; without it the repository plane is used.

```bash
wikitoolkit glossary add "Fast Lane" --definition "The quick SDD path." --alias fastlane
wikitoolkit glossary show "fast lane"
wikitoolkit glossary list --status active --json
wikitoolkit glossary edit "fast lane" --add-alias "quick lane" --remove-alias fastlane
wikitoolkit glossary deprecate "fast lane" --replaced-by "express lane"   # the replacement must exist
wikitoolkit glossary remove "fast lane"
wikitoolkit glossary resolve "use the fast lane"                          # print the injected block
wikitoolkit glossary rebuild-bank
wikitoolkit glossary import terms/
wikitoolkit glossary export terms/

wikitoolkit glossary gaps list
wikitoolkit glossary gaps promote TROC --name "T-ROC" --definition "The company."
wikitoolkit glossary gaps dismiss KPI2
wikitoolkit glossary gaps purge                                           # open gaps unseen for 90 days
```

`add` also takes `--sense`, `--body-file`, `--language` and `--case-sensitive`.

### Term files

One sense per file. `import` and the build sync read these frontmatter keys: `name` (required), `sense`,
`aliases`, `language`, `status`, `case_sensitive`, `replaced_by`, `related`, `defines`. The first paragraph is
the definition; the rest is the body.

```markdown
---
name: Fast Lane
aliases: [fastlane]
---
The quick SDD path.

Longer explanation.
```

## Gotchas

- codex runs project hooks only in a trusted project.
- Only `add` and `import` create a plane. The other CLI verbs fail when there is none.
- The build sync mirrors the source directory: deleting a term file removes its term, the last one included
  (git drops the emptied directory). Two files defining the same term are reported; `<slug>.md` wins.
- Term ids ignore case and accents, so names that differ only by accents (`Año`, `Ano`) need a `sense` each.
- `edit` and `remove` write `<slug>.md`; a term synced from a hand-named file keeps that file.
- The gap queue stores tokens, counters and timestamps, never the question. Bots record gaps only into an
  existing shared (or shared-tenant) plane, and nothing purges old gaps unless `gaps purge` is run.
- Names, definitions and typed text are inserted as single lines and cannot close the `<glossary>` block. They are
  still text the model reads: treat who may call `glossary_add` accordingly.
- Bots record no gaps unless `glossary_record_gaps = True`. Enable it only where users are not expected to
  type secrets.
- The gap queue records nothing from a text that names a credential: a password, passphrase, API / access / private
  key or client secret, also inside a compound such as `dbpassword`. The words `token`, `pin`, `secret`, `clave` and
  `seed` count only when a value follows (`my token is …`, `pin: …`), so "token bucket" still records its jargon.
- It also skips e-mail addresses, URLs, IBANs, base64-like and password-like runs, and tokens shaped like keys, hashes,
  TOTP seeds, account numbers or random strings. This is a filter, not a guarantee: a lower-case password or a quoted
  passphrase with no credential word near it looks like jargon and is recorded.
- A glossary failure never fails a request, a query or a hook; the answer simply has no definitions.

## Related

- [Per-tenant skills](../skills/per-tenant-skills.md) — the shared tenant resolution chain.
