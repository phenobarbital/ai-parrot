# Dashboard Composition Recipe

Use a dashboard when readers need an overview first and supporting detail second. Lead with the most important metric, follow with a trend or comparison, and finish with the context needed to interpret it. Keep every component tied to compatible rows and dimensions through `dataModel` paths.

Read `dashboard.json` for a minimal multi-component surface. Use `a2ui_describe_catalog(detail="guide")` to choose current components. Add filters or interactions only when the live guide offers the event and reaction for the chosen components; otherwise keep the dashboard display-only.

Presentation metadata describes how the surface should be delivered, while a renderer target describes where it will be converted. Neither is a component field unless the live contract says so. Provenance and inline metadata remain emitter-owned.

Validate the complete envelope with `a2ui_validate_surface`. Resolve any schema uncertainty from the live catalog rather than copying fields from an older example.
