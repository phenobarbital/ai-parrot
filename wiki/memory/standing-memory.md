---
title: Standing memory
summary: Maintain project notes and check the generated index.
---

# Standing memory

## Purpose

Standing memory keeps repository rules, preferences, pitfalls, and pointers in version control. The standing
index summarizes active project notes, and the SDD installer uses the notes to generate repository conventions.
Keep customer names, email addresses, secrets, and private data out of notes and their Markdown bodies.

## Public API

- [`StandingNote`](ref:parrot.memory.standing.models) models one validated note.
- [`StandingStore`](ref:parrot.memory.standing.store) reads notes and reports invalid files.
- [`render_index`](ref:parrot.memory.standing.render) renders the index from validated notes.
- [`StandingLintReport`](ref:parrot.memory.standing.lint) contains findings and reports whether any are errors.

## Configuration & Parameters

Each note is a UTF-8 Markdown file under `sdd/standing/notes/`. For example, save this note as
`sdd/standing/notes/explain-test-fixtures.md` in a repository with tracked Python files.

```markdown
---
id: explain-test-fixtures
rule: Document the scenario represented by each shared test fixture.
kind: preference
section: Testing
applies_to:
  - '**/*.py'
status: active
source: human
---

Explain which inputs and expected outcomes the fixture represents so other tests can reuse it safely.
```

- `id` must match the filename stem and `^[a-z][a-z0-9-]{0,63}$`. `rule` is a single line of up to
  160 characters. Put any supporting detail in Markdown after the closing `---`.
- `kind` defaults to `rule` and also accepts `preference`, `pitfall`, and `pointer`. An optional `section`
  sets the heading in generated conventions. Without it, the generator uses the plural of `kind`.
  `applies_to` lists repository-relative file globs. Omit it for a rule that applies across the repository.
- `status` defaults to `active`. Set it to `retired` to keep the record while removing it from the index
  and from generated rules. A repository owner can also delete a note that should be removed from the store.
- `source` defaults to `human`. The other accepted forms are `reflect`, `promoted:<id>`,
  `pack:<name>@<version>`, and `adr:<id>`. Use `adr:<id>` when a note records an accepted architectural decision.
  The CLI resolves the ID from the repository's ADR Markdown files.
- `overrides` names the ID of a pack note. An active project rule with that field suppresses the named note
  when its pack is selected. Use it when the repository has a deliberate replacement for the pack rule.

`StandingStore` reads notes without modifying them. The generated `sdd/standing/INDEX.md` contains one
`- [id] rule` line per active project note, sorted by kind and ID. Pack-sourced notes are excluded.
The store allows up to 60 active project notes and 800 estimated index tokens (`len(rendered_text) // 4`).
Exceeding either cap fails lint. The index is rendered in full.

## Usage Examples

Run the checks from the repository root or pass `--path /path/to/repository` to either subcommand.

```bash
wikitoolkit standing index --check
wikitoolkit standing lint --json
```

After correcting source issues, refresh the index and check it again.

```bash
wikitoolkit standing index
wikitoolkit standing index --check
```

## Gotchas

| Finding | Severity | What to check |
| --- | --- | --- |
| `invalid-note` | Error | Fix unreadable Markdown, invalid or unsafe YAML, unknown fields, invalid values, or a filename stem that differs from the ID. |
| `duplicate-id` | Error | Give each distinct note a unique ID and matching filename, or consolidate duplicate notes. |
| `too-many-notes` | Error | Consolidate related rules or retire obsolete notes to stay within 60 active project notes. |
| `index-over-budget` | Error | Shorten rules, move detail into their bodies, or consolidate notes to stay within 800 estimated tokens. |
| `near-duplicate` | Error | Review active project rules with normalized word-set overlap of at least 80% of the smaller set. Merge redundant rules or clarify their distinct requirements. |
| `override-missing` | Error | Correct or remove an `overrides` value when no available pack defines that note ID. |
| `adr-missing` | Error | Check the ADR ID and whether its Markdown file is available in the repository. |
| `adr-not-accepted` | Error | Cite an accepted decision or retire the rule until its ADR is accepted. |
| `index-drift` | Error | Refresh a stale or missing index from valid notes with `wikitoolkit standing index`. |
| `stale-glob` | Warning | Check an `applies_to` pattern against tracked files and update it if the relevant paths changed. |

`lint` and `index --check` are read-only and exit with code 1 on errors, including index drift. A clean
result or warnings alone exit with code 0. `lint --json` writes the report to stdout and sends pack-loading
warnings to stderr. `index` without `--check` repairs drift, exits with code 1 on blocking findings or an
unsafe index path, and leaves the index alone when other source errors remain. The installer also treats
index drift as repairable and blocks the install on other standing lint errors. Its dry run only previews repairs.

After the last active note is retired or deleted, refresh any existing index so it contains only its generated
header. With both the notes directory and index absent, the index command succeeds without creating either.
Repository owners make standing changes and commit the regenerated index with the note changes. Delegated coder
file tools reject writes, edits, and patches to `sdd/standing/`, including aliases. Task packets, staging, and
merge checks reject standing changes, including moves into or out of the directory.

## Related

- [Generated conventions](../sdd-tooling/sdd/generated-conventions.md) explains how standing notes become repository rules.
