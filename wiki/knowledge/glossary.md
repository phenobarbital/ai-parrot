---
title: "Glossary of Terms (FEAT-917)"
summary: "User guide for the glossary of terms integrated into WikiToolkit."
---

# Glossary of Terms (FEAT-917)

## Purpose

The glossary of terms is a dedicated subsystem for managing and resolving internal terms, jargon, acronyms, and project-specific vocabulary. It addresses the problem where models do not know what they do not know, leading to misinterpretation of terms that collide with ordinary words. The glossary provides a closed vocabulary for deterministic matching, ensuring that terms are resolved before being processed by the LLM.

## Public API

- [`GlossaryService`](ref:parrot.knowledge.wiki.glossary.GlossaryService) — Core service for managing glossary terms.
- [`GlossaryView`](ref:parrot.knowledge.wiki.glossary.GlossaryView) — View for rendering glossary terms.
- [`GlossaryTerm`](ref:parrot.knowledge.wiki.glossary.GlossaryTerm) — Model for a glossary term.
- [`GlossaryMixin`](ref:parrot.bots.mixins.GlossaryMixin) — Mixin for bots to integrate glossary functionality.

## Configuration & Parameters

### Term Model

Each term in the glossary is defined by the following attributes:

- **name**: Canonical name of the term (human-readable spelling).
- **sense**: Optional sense identifier (kebab-case key) for terms with multiple meanings.
- **definition**: Short definition (1–2 sentences, ≤ 400 characters).
- **body**: Long explanation (Markdown).
- **aliases**: List of acronyms, variants, plurals, or translations.
- **language**: BCP-47 tag for the definition language (optional).
- **status**: Term status (`active` or `deprecated`).
- **case_sensitive**: Whether the term is case-sensitive (e.g., acronyms).
- **replaced_by**: Term ID for deprecated terms (optional).
- **related**: List of related term IDs.
- **defines**: List of wiki page or symbol IDs that the term defines.

### Glossary Plane Locations

The glossary plane is stored in the following locations:

- **Repository**: `.parrot/glossary/` (tracked as `wiki/glossary/*.md`).
- **Deployments**:
  - Shared: `AGENTS_DIR/_glossary` and `AGENTS_DIR/_glossary/tenants/<tenant>`.
  - Agent-specific: `AGENTS_DIR/<agent>/glossary` and `AGENTS_DIR/<agent>/tenants/<tenant>/glossary`.

Precedence order (highest to lowest):
1. Agent-tenant
2. Agent
3. Shared-tenant
4. Shared

### Matching Rules

- **Exact Matching**: Longest exact match is prioritized.
- **Fuzzy Matching**: Enabled by default for aliases ≥ 6 characters (1 edit up to 9 characters, 2 edits from 10 characters).

### Budget

- **Max Terms**: 12 terms per request.
- **Max Tokens**: ~600 tokens per request.
- **Max Expansion**: 3 additional terms per request.

## Usage Examples

### Bots

```python
from parrot.bots.mixins import GlossaryMixin

class SupportAgent(GlossaryMixin, Agent):
    glossary_tenant_based = True
    glossary_fuzzy = True
    glossary_budget = GlossaryBudget(max_terms=12, max_tokens=600, max_expansion=3)
```

### Coding Agents

```python
# Using wiki_query
result = await wiki_query("What is a seat?", tenant="example")

# Using wikitoolkit query
result = await wikitoolkit.query("What is a seat?", tenant="example")
```

### Curation

```bash
# Add a term
wikitoolkit glossary add --name "seat" --definition "A workspace in the system."

# List terms
wikitoolkit glossary list

# Deprecate a term
wikitoolkit glossary deprecate "seat" --replaced-by "workspace"

# Manage gaps
wikitoolkit glossary gaps list
wikitoolkit glossary gaps promote "unknown-term"
```

### Tenant Resolution

The glossary uses `parrot.utils.tenancy.resolve_request_tenant` for tenant resolution. This resolver is shared with the skills subsystem and ensures consistent tenant handling across both features.

### Prompt Hooks

- **Claude Code**: Uses the `UserPromptSubmit` event to inject glossary terms.
- **codex**: Uses the `UserPromptSubmit` event to inject glossary terms.
- **agy**: Uses the `PreInvocation` event to inject glossary terms.

### Tools

- **define_term**: A tool provided by `GlossaryToolkit` to retrieve the long definition of a term.

## Gotchas

- **Case Sensitivity**: Terms marked as case-sensitive (e.g., acronyms) are compared without case-folding.
- **Fuzzy Matching**: Only applies to aliases ≥ 6 characters.
- **Budget Limits**: Exceeding the budget will truncate the list of terms injected into the prompt.
- **Tenant Resolution**: Ensure `glossary_tenant_based` is set to `True` for tenant-specific glossaries.

## Related

- [Per-tenant Skills](per-tenant-skills.md) — How tenant resolution works for skills.
- [WikiToolkit Documentation](https://phenobarbital.github.io/ai-parrot/docs/) — General WikiToolkit documentation.
