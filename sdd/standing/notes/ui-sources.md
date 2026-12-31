---
id: ui-sources
section: "TypeScript + Svelte (admin UI)"
source: "human"
applies_to: ["**/*.ts", "**/*.svelte"]
rule: "Keep shared UI state in .svelte.ts files and respect import aliases and generated types."
---
- Shared reactive state lives in `.svelte.ts` files.
- Import through the `$lib` alias, `$app/*` through the shims in `src/lib/shims/`.
- `src/lib/types/generated/` is produced by `pnpm generate` from `schemas/` — never hand-edit it.
