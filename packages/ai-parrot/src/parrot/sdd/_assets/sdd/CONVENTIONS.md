# Team conventions

> Seeded by `parrot sdd install`. This file belongs to your team: edit it freely — the
> installer never overwrites or removes it. The SDD commands and agents read it before
> writing code.

## Stack
<!-- Languages, frameworks, runtime versions. -->

## Repository layout
<!-- Source roots and test roots (for example `src/<package>/` and `tests/`), how the repository is
     split into packages or modules, and the exact command that runs ONE test file. The SDD
     commands send layout and environment questions here. -->

## Project areas
<!-- One line per area name that SDD documents use in their `projects:` frontmatter, with the
     paths it covers (for example `api: src/api/, tests/api/`). List the same names in `projects`
     in sdd/config.json to have them validated; unknown names only warn. -->

## Package manager and environment
<!-- How dependencies are declared and installed; how a shell is prepared. -->

## Format, lint and test commands
<!-- The exact commands an agent must run before committing. -->

A fresh worktree checkout does not automatically inherit ignored local config. The operator
supplies host prerequisites in the project's normal way. A test the sandbox cannot run is
recorded as pending host verification (see `sdd/WORKFLOW.md`, Phase 4); never copy
credentials or add a global skip to make it pass.

## Forbidden libraries and patterns
<!-- What must never be imported or done, and what to use instead. -->

## Reuse first
<!-- In-house and preferred packages to check BEFORE writing new code or adding a dependency,
     one line each with what it covers (for example `<package>: database access`). `/sdd-spec`
     reads this list when it builds a spec's Necessity Ladder. -->

## Style
<!-- Naming, docstrings, line length, logging, error handling. -->
