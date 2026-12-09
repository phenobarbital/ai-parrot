# Infographic Composition Recipe

Use an infographic to tell a short evidence-led story. Arrange the surface in reading order: headline, context, the key comparison, and attribution. Establish hierarchy with concise labels and a small number of components; do not make color or position carry the only explanation.

Read `infographic.json` for a minimal narrative surface. Confirm every current component with `a2ui_describe_catalog(detail="guide")`, and request the live schema only when a field remains unclear. Keep comparisons on the same unit and time basis, and state the period directly.

Include visible source attribution as authored content when the user provided or authorized it. Do not fabricate provenance. Delivery provenance, renderer details, and inline presentation metadata remain emitter-owned.

Use deterministic, already-computed values and readable text alternatives. Validate the full envelope with `a2ui_validate_surface` before handing it to the output path.
