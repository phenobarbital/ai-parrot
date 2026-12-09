---
name: parrot-a2ui-authoring
description: Author Parrot A2UI widgets, dashboards and infographics, including Adaptive Cards delivery, using the live catalog.
triggers: []
category: tool_usage
---

# Parrot A2UI Authoring

Use this workflow when a response benefits from a structured visual surface.

1. Clarify the user's objective, the computed data, and whether the destination is an inline result, a full surface, or a specific renderer.
2. Choose one presentation: a focused widget, an overview-to-detail dashboard, a narrative infographic, or an A2UI surface destined for Adaptive Cards.
3. Call `a2ui_describe_catalog(detail="guide")` for the live catalog contract. Then call `a2ui_read_skill_asset` for only the relevant recipe and its matching JSON example.
4. Request `a2ui_describe_catalog(detail="schema")` only when exact fields or references are unresolved. Resolve Basic Catalog references through the locally provided catalog. The live contract always prevails over an example.
5. Compose the surface from data already computed by authorized tools. Keep labels accessible, preserve units and periods, and use data-model bindings instead of embedding chart or table rows in components.
6. Call `a2ui_validate_surface(envelope, inline=...)`. Repair reported issues and validate again, for at most two repair attempts. If issues remain, explain them or return a clear plain-text result.
7. Hand the validated surface to the existing output path. Use already-authorized deterministic builders for `HtmlDocument`, linked descriptors, or privileged actions.

Do not invent catalog versions or component fields. Presentation metadata and provenance owned by the emitter, including inline presentation metadata, are not author-supplied fields. Validation confirms structure; it does not publish, persist, execute, or authorize the surface.
