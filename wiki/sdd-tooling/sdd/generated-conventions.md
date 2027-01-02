---
title: Generated conventions
summary: Generate and maintain scoped repository rules with the SDD installer.
---

# Generated conventions

## Purpose

`parrot sdd install` combines project standing notes with rule packs selected for the repository's stack. It
renders one Markdown file and uses the same bytes for every generated copy.

## Public API

- [`RulePack`](ref:parrot.sdd.conventions.packs) defines a pack's selection criteria, defaults, and notes.
- [`detect_stack`](ref:parrot.sdd.conventions.detect) discovers stack signals and tool settings.
- [`render_conventions`](ref:parrot.sdd.conventions.render) renders the rule file.
- [`generate_conventions`](ref:parrot.sdd.conventions.generate) plans and applies the generated files and updates receipt data.

## Configuration & Parameters

| Shipped pack | Required signals | Default file scope |
| --- | --- | --- |
| `python` | `python` | `**/*.py` |
| `cython` | `cython` | `**/*.pyx`, `**/*.pxd`, `**/*.pxi` |
| `rust-pyo3` | `rust`, `pyo3` | `**/*.rs`, `**/Cargo.toml` |
| `svelte5-typescript` | `svelte5`, `typescript` | `**/*.svelte`, `**/*.ts` |

Add custom `.yaml` packs in `~/.parrot/rules/packs/`. A valid user pack with the same declared name as a
shipped pack replaces it and produces a warning. Invalid YAML, invalid fields, and invalid templates are
skipped with a warning. The shipped pack remains available when its replacement is invalid. Pack notes
are rendered into conventions and stay outside `sdd/standing/notes/`.

Detection uses `git ls-files`. Untracked files do not select packs. Python project files supply `python`, and
tracked `.pyx` or `.pxd` files supply `cython`. `Cargo.toml` supplies `rust`, and a PyO3 dependency or the
Maturin build backend supplies `pyo3`. A Svelte 5 dependency in `package.json` supplies `svelte5`, and
`tsconfig.json` supplies `typescript`. The `uv` and `pnpm` signals come from their lockfiles or, for `uv`, a
`[tool.uv]` table. A pack needs every signal in `detect.signals` and, if it lists `detect.any_files`, at least
one tracked file matching those globs. Outside a Git checkout, the installer warns and detects from root
configuration files only.

Detection reads line length from Black or Ruff settings and detects `black` and `ruff check` from their
configuration. It uses `test_command` from `sdd/config.json` when set, or `pytest` when pytest is configured.
Detected values override pack defaults. The installer also pre-fills `sdd/CONVENTIONS.md` with detected package
managers and commands while it matches the packaged seed or the previous recorded pre-fill. To preserve local
edits to the seed during a full install, use `--keep-edits`.

The default target is `.agent/rules/codebase-conventions.md`. Selecting the Claude host adds
`.claude/rules/codebase-conventions.md`. Set `conventions_extra_targets` in `sdd/config.json` for additional
copies. For example, ai-parrot lists `packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md`
as its package fallback. Extra targets must be distinct, normalized, repository-relative POSIX `.md` paths
without `.` or `..` segments. Both built-in rule paths, installer manifest targets (including seeds),
`sdd/standing/` (including notes and the index), and Git metadata are reserved. Aliases of reserved or duplicate
destinations fail preflight. Symlinked or outside-root destinations are unsafe to write.

## Usage Examples

From the repository root, preview an ordinary install and compare it with a preview of explicit regeneration.
Both previews report planned actions and warnings without changing files or the receipt.
In a linked Git worktree, add `--path .` to select that checkout explicitly.

```bash
parrot sdd install --dry-run
parrot sdd install --regenerate-conventions --dry-run
```

After reviewing the preview, run `parrot sdd install` to refresh installer-owned copies. Removing `--dry-run`
from the regeneration command also authorizes replacing edited or hand-written conventions at safe selected
targets when the render is valid and non-empty. Save any local rules you want to keep as standing notes before
applying that command. Both apply commands perform the normal install for the selected hosts.

## Gotchas

### Render order and scoping

The file starts with `trigger: always_on` frontmatter, a generated-file notice, and the title and binding rule.
Project sections come first in heading order. Pack sections follow in pack-name order. Each section sorts
notes by kind and ID, then renders each rule as a bullet with its body indented below it. An active project
rule's `overrides` field suppresses the matching pack note. Retired notes and sections without active rules
drop out of the render.

When every note in a section has `applies_to` globs, the renderer puts their sorted, comma-separated union
before the heading.

```html
<!-- standing:section applies_to="**/*.pxd,**/*.pxi,**/*.pyx" -->
```

In pack rules and bodies, use `$line_length` for a parameter and `$$` for a literal dollar sign. For example,
`$$state` in a pack becomes `$state` in the generated file. Templates apply once. Project note text is used as
written. The installer skips a render over 8,000 UTF-8 bytes and preserves existing projections. Shorten or
retire source rules before trying again.

The Codex, LLM, Google Coding, and Google Antigravity dispatchers pass the task's declared files to the
conventions loader. It strips marker lines and keeps marked sections that match at least one task file, plus
all unmarked sections. With an empty file list or no readable task file, it keeps every section. Claude seats
read the full `.claude/rules/` file through the host. A checkout without a local `.agent` rule receives neutral
guidance through the loader. Calls without a working directory use the packaged fallback.

### Ownership, drift, and retirement

The installer tracks each generated file's SHA-256 hash in `generated` and the selected pack names, versions,
and origins in `packs` in `sdd/.sdd-installed.json`. Commit the updated receipt with the generated copies so a
fresh checkout can verify ownership. A normal install creates missing copies and refreshes copies whose bytes
still match their recorded hashes. It warns and skips edited or unrecorded copies. Pack selection drift is
reported when detected pack metadata differs from the receipt, for example after a stack change or a user pack
replacement. Preview an ordinary install to see which copies can be refreshed.

Source lint errors other than index drift block install and dry run before files or the receipt change. Index
drift alone can be repaired during apply. With a valid empty render, a first install creates no rule files.
On reinstall it retires only unchanged, receipt-owned rule files among the selected targets and removes their
recorded hashes. The empty-render rule preserves edited and unrecorded files even with
`--regenerate-conventions`. If all active project notes also disappeared, any existing standing index is
refreshed to its header alone.

## Related

- [Standing memory](../../memory/standing-memory.md) covers note authoring, lint, and index maintenance.
