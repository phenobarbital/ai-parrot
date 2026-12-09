# Widget Composition Recipe

Use a widget for one question or one metric. State what is measured, its unit, and the period it covers. Prefer a short accessible label that still makes sense when read without surrounding prose.

Read `widget.json` for a small display-only composition, then confirm current fields with `a2ui_describe_catalog(detail="guide")`. Request the live schema only if the guide does not settle a field. Bind the value from `dataModel`; do not place chart or table row arrays inside a component.

Treat missing data honestly. Use a clear unavailable or no-data message instead of manufacturing zero, a trend, or a comparison. Include a comparison only when both periods are defined and comparable.

The author supplies content and data bindings. The emitter owns provenance, delivery metadata, and inline presentation metadata. Validate with `a2ui_validate_surface`, setting `inline` to match the real destination.
