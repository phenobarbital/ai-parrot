---
id: F003
query_id: Q003
type: read
intent: "Locate aiohttp UI serving and packaging entry points"
executed_at: 2026-12-21T16:06:49Z
parent_id: null
depth: 0
---

# F003 — Locate aiohttp UI serving and packaging entry points

## Summary

BotManager.setup invokes setup_admin_ui. The SPA serves /login, /agents, /account and /admin with deferred startup exclusions. Vite builds hashed assets into dist and setuptools packages them. A public versioned SDK needs a stable separate asset path and build integration; public bundle serving must not broaden protected API exclusions.

## Citations

- path: `packages/ai-parrot-server/src/parrot/server/ui/serving.py`
  lines: "40,98-147,232-337"
  symbol: `SPA_SECTIONS / setup_admin_ui / _register_auth_exclusions_on_startup`
  excerpt: |
    SPA sections and deferred public exclusions.

- path: `packages/ai-parrot-server/src/parrot/manager/manager.py`
  lines: "3193"
  symbol: `BotManager.setup`
  excerpt: |
    setup_admin_ui(self.app)

- path: `app.py`
  lines: "298-299"
  symbol: `AuthHandler setup`
  excerpt: |
    auth = AuthHandler(); auth.setup(self.app)

- path: `packages/ai-parrot-server/ui/vite.config.ts`
  lines: "45-99"
  symbol: `defineConfig`
  excerpt: |
    Vite uses a Svelte SPA and writes dist/ui/assets.

- path: `packages/ai-parrot-server/pyproject.toml`
  lines: "138-151"
  symbol: `tool.setuptools.package-data`
  excerpt: |
    Wheel contains dist/* and dist/ui/assets/*.

- path: `packages/ai-parrot-server/ui/src/lib/config.ts`
  lines: "52-74"
  symbol: `config`
  excerpt: |
    Login, home, appSections, API URLs and storage keys.

- path: `packages/ai-parrot-server/ui/src/App.svelte`
  lines: "20-80"
  symbol: `routes`
  excerpt: |
    Login is public; admin / agent routes require auth.
