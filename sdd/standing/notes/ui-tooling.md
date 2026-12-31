---
id: ui-tooling
section: "TypeScript + Svelte (admin UI)"
source: "human"
applies_to: ["**/*.ts", "**/*.svelte"]
rule: "Use the prescribed UI styling, icons, package manager, tests, build, and formatting conventions."
---
- Styling: Tailwind 4 utilities + `app.css`; icons via `@iconify/svelte`.
- Package manager is `pnpm`; tests are `vitest` + `@testing-library/svelte` next to the code (`*.test.ts`); build with `pnpm build`. No prettier/eslint step exists — match the surrounding formatting.
