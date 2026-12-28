---
id: F030
query_id: Q056
type: read
intent: "Entry-point discovery pattern in core."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-127]
---

# F030 — clients/factory.py: lazy, idempotent entry-point discovery in group parrot.clients

## Summary

`clients/factory.py` is core's existing pattern for a satellite registering itself: `_discover()` iterates `importlib_metadata.entry_points(group="parrot.clients")` once (guarded by `_DISCOVERED`) and registers `ep.name -> ep.load` (the loader callable, not the loaded object) together with the providing distribution name. Duplicates from a second distribution are ignored with a warning. With no satellite installed the registry stays empty.

## Citations

- path: `packages/ai-parrot/src/parrot/clients/factory.py`
  lines: 118-130
  symbol: `_register (tail)`
  excerpt: |
        if dict.__contains__(SUPPORTED_CLIENTS, key):
            existing = dict.__getitem__(SUPPORTED_CLIENTS, key)
            if existing is value:
                return
            logger.warning(
                "Duplicate LLM provider key '%s' from distribution '%s' ignored; " "already registered by '%s'.",
        dict.__setitem__(SUPPORTED_CLIENTS, key, value)
        _PROVIDER_DIST[key] = dist_name

- path: `packages/ai-parrot/src/parrot/clients/factory.py`
  lines: 133-150
  symbol: `_discover`
  excerpt: |
        global _DISCOVERED
        if _DISCOVERED:
            return
    
        for ep in importlib_metadata.entry_points(group="parrot.clients"):
            dist_name = ep.dist.name if getattr(ep, "dist", None) is not None else ep.name
            _register(ep.name, ep.load, dist_name)
    
        _DISCOVERED = True

- path: `packages/ai-parrot/src/parrot/clients/factory.py`
  lines: 134-140
  symbol: `_discover docstring`
  excerpt: |
        """Populate ``SUPPORTED_CLIENTS`` from installed satellites' entry
        points. Idempotent, guarded by :data:`_DISCOVERED`.
    
        FEAT-523 (TASK-2854): this is now the *only* source. With zero
        ``ai-parrot-client-*`` satellites installed, ``SUPPORTED_CLIENTS``
        stays empty and ``LLMFactory.list_providers()`` returns ``{}`` — core

## Notes

- Core itself declares entry points in two other groups, `navigator_session.vault_targets` and `parrot.migrations` (FC-119), so the mechanism exists on both the consuming and the providing side.
- Entry points are read from installed distribution metadata; in this workspace that means the editable install must be refreshed for a new group or entry to appear.
- Lines 1-115 (the `SUPPORTED_CLIENTS` container and the head of `_register`) and 183-339 were not read.
