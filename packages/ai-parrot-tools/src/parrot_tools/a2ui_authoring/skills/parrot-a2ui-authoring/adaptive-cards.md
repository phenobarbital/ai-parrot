# Adaptive Cards Delivery Recipe

Author A2UI first; Adaptive Cards is a renderer destination, not the input document format. Read `adaptive-cards.json` for a compact display-only A2UI surface.

Call `a2ui_describe_catalog(renderer="adaptive_cards")` before composing. Treat its declared capabilities as the current supported subset, not a promise of universal parity. An empty support declaration does not mean every component is supported. Prefer compact text, simple layout, and components whose meaning survives conversion.

Keep important meaning visible when a feature degrades. If a capability is unavailable, simplify the A2UI composition or provide a plain-text alternative. If the renderer itself is unavailable, retain the valid A2UI source and report that delivery target clearly.

Confirm fields through the live catalog and validate with `a2ui_validate_surface`. The validated envelope remains A2UI; the existing renderer and output path are responsible for producing and delivering the Adaptive Card artifact.
