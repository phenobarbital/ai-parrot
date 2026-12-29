<!--
  sdd/templates/design_research.prompt.md — neutral design-research brief (FEAT-545).
  Rendered by /sdd-spec section 3b and piped to `codex exec ... --output-schema
  design_research.schema.json`.
  FORBIDDEN INPUTS: never paste the spec draft, the spec author's reasoning, a preferred
  conclusion, or any text written by the model that will author the spec. The brief carries
  ONLY the accepted exploration document (brainstorm/proposal) and verified code anchors.
  Placeholders (double-curly-brace tokens, deliberately NOT written with literal braces in
  this comment — a renderer that does a naive whole-document string replace must not also
  rewrite this sentence): problem_statement, constraints_and_goals,
  recommended_option_or_scope, code_context_paths, open_questions, question.
-->
# Independent design review — read-only

You are an independent design reviewer for **ai-parrot**, an async-first Python
framework for AI agents (aiohttp, Pydantic v2).
You have read-only access to the repository in your working directory.

## Rules
1. Read the code you cite. Every `affected_paths` entry must be a repo-relative
   path you actually opened; suggestions with unverifiable paths are discarded.
2. Judge the design intent below against what exists in the repository: what is
   missing, what is risky, what would be simpler, what the codebase already
   provides that the intent re-invents.
3. Do not restate the intent, do not praise it, do not write code. Propose at
   most 12 concrete, falsifiable suggestions, each tagged with a kind
   (`architecture` | `api` | `testing` | `risk` | `alternative`), a risk level and
   your confidence.
4. Output exactly ONE JSON object conforming to the schema you were given — no
   markdown fences, no prose before or after.

## Accepted design intent (verbatim from the exploration document)

### Problem statement
The Epson Executive Summary is ported to a native A2UI / Report Builder report with the System A v2 look
("Definitiva · Epson", approved 16 Dec; mock `photo_2026-12-16_22-48-04.jpg`). A visual pass on 29 Dec closed
most differences in the renderer and the port (v2 header with logo, period and stamp; white card heads; centred
KPIs; cylinder Target/Delta pills; tile chips; zebra ledger; split bar by series with "107 total"; "Top 10 of 16"
pager; tenant-tinted neutral). What is left needs new capabilities in the parrot A2UI catalog, Report Builder and
the svelte renderer:

1. **A section is one card.** The mock groups several pieces in one card with one head: Coverage (Direct/Indirect
   bars + Direct coverage by retailer), Field execution (3 KPIs + cylinders), Attendee survey (3 KPIs), Training
   events (Events bar + 2 KPIs). Report Builder only places single components on the grid; `Column`/`Row` panels
   with `children` exist only detached (inside overlays). Today the port fakes section titles with banner
   InfoCards above loose cards.
2. **KPIs side by side inside a section** (Field execution's three KPIs in one row on desktop).
3. **Equal card heights per row** (the mock's two rows of three cards line up).
4. **Icon chip next to every card title** (pin, chart, star, calendar, people, check). Chart, DataTable and
   InfoCard have no icon prop.
5. **A data-driven note next to the title**: "1,048 stores", "17 people", "top 10 of 108". A static string would
   go stale; it must come from the rows.
6. **Ledger total row "Total" and "100%"**: `totalLabel` is accepted only on grouped/pivot tables, and the
   renderer (rightly) never sums a percentage column, so a share-of-total column shows "—".
7. **The Events split bar opens "Events by Retailer"**: the catalog says a `split` chart emits no clicks, so the
   port keeps a duplicate "Completed events" KPI only to keep that interaction.

Who is affected: Carlos and Epson stakeholders reading the report (desktop and phone), and every future port
that needs sectioned cards.

### Constraints and goals
- No ai-parrot release from us: Juan / Jesús publish versions. We open the PRs; prod gets it on their release.
- parrot capability-gate pattern (FEAT-1091): a new capability ships closed, svelte renders it, then one export
  opens it with a `PARROT_CATALOG_VERSION` bump (today `1.9.0`) and a regenerated `spec/parrot_catalog.json` +
  lock.
- Report Builder: `MAX_NAMED_DATASETS = 5` per page; detached panels hold at most `MAX_PANEL_WIDGETS = 6`
  widgets; members reuse the page's named datasets (they do not count against the cap).
- Mobile-first: verified at 375 px; no horizontal scroll; touch targets ≥ 44 px.
- Renderer: semantic tokens only (no hex), dark/light parity, `ds-ratchet` must not regress.
- Section cards work in every look (v1 and v2); v2 only styles them like the mock.
- Every inner chart/table keeps its own interactions, widget menu (⋮: export, agent thread, expand) and data.
- Title notes and totals follow the surface filters (cross-filter), like `KPICard.aggregate` does.
- Branches: new Epson branches off `dev` in each repo; commits/pushes autonomous; PRs to `dev` only after asking.

---

### Recommended option / probable scope
**Option B** is recommended because it is the only option where the section is a real unit of layout (one grid
leaf), which is what makes items 1, 2, 3 and the phone order work together, and it reuses the two pieces that
already exist for exactly this job: Report Builder's panel model and `KPICard.aggregate`. Option A gets the
container for free but leaves the head and the note as hand-assembled parts that every port must rebuild, and a
baked note does not follow filters. Option C is cheapest to author but keeps the fragility that produced the
"rompecabezas" layout earlier. We trade a larger, three-repo change and a new catalog contract (Juan's review)
for a model the next ports can author in one node per section.

---

### Option B: A parrot `Section` card plus head props on every titled piece

Add a parrot catalog component `Section` (title, icon, note, `children`) placed on the grid like any widget, and
two head props — `icon` and `meta` (a template filled from the rows) — on `Chart`, `DataTable`, `InfoCard`
(banner) and `Section`. Report Builder accepts a grid-placed `Section` whose children are detached widgets or a
nested `Row` panel (the existing panel model, reused). The renderer draws a `Section` as one card with the v2
head (icon chip, title, note) and stacks its children; inner charts/tables keep a small subtitle, their note and
a small ⋮; KPIs show only their label; a KPI `Row` is a row on desktop and stacks on the phone. Smaller
catalog changes ride along: `totalLabel` on ledger tables, a share-of-total column flag whose total reads 100%,
and per-segment `pointClick` on the `split` variant. Each capability ships behind its own gate and all open in
one export (catalog `1.10.0`).

✅ **Pros:**
- One node per section in the port; the head is a real head (same chip, note and ⋮ rules everywhere).
- `meta` reuses `KPICard.aggregate`'s contract (`source`/`column`/`fn`) and the renderer's `computeAggregate`,
  so notes follow cross-filters.
- Report Builder reuses its panel model (children, nesting, size caps, dataset reuse) instead of a new one.
- Works in every look; v2 only restyles.
- A section is one grid leaf, so the phone order is section by section (fixes the interleaved columns).

❌ **Cons:**
- Touches three repos in order (parrot → svelte/RB → parrot opens the gates → port).
- New catalog component: Juan has to accept the contract.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `@iconify/svelte` | head icon chip | already used by `WidgetTitlebar` and tiles |
| pydantic v2 | catalog/RB models | already in both Python repos |

🔗 **Existing Code to Reuse:**
- `parrot/outputs/a2ui/catalog/parrot/kpicard.py:147` — `aggregate` schema (`source`, `column`, `fn`).
- `parrot/outputs/a2ui/catalog/parrot/_interactions.py` — gate constants/pattern (`CATEGORY_TILES`).
- `src/lib/components/agents/canvas/a2ui/kpi-aggregate.ts:32` — `computeAggregate`.
- `src/lib/widgets/components/WidgetTitlebar.svelte:192` — icon rendering in the head.
- `reportbuilder/models/detached.py` — panels, `panel_widgets`, `MAX_PANEL_WIDGETS`.

---



Scope of THIS spec: only the ai-parrot catalog part (Section component, icon/meta head props, ledger totalLabel + share-of-total column flag, split pointClick), each behind a gate opened in one export with PARROT_CATALOG_VERSION 1.9.0 -> 1.10.0.

### Verified code anchors (paths only — open them yourself)
packages/ai-parrot/src/parrot/models/outputs.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/datatable.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py
packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/infocard.py

### Questions still open in the exploration document
- [ ] Equal heights in the v1 look too, or v2 only? — *Owner: Emmanuel*
- [ ] Juan accepts the `Section` / `icon` / `meta` / share-flag / split-click catalog contract — *Owner: Juan*
- [ ] Release timing of ai-parrot 1.10.0 catalog — *Owner: Juan / Jesús*
- [ ] Merge order: svelte `fix/epson-thermometer-tiles` and RB #168 before this feature — *Owner: Juan*

## Question
Given this accepted design intent and these verified code anchors, how would you build it? What is missing, risky, or better done another way?
