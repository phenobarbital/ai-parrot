# TASK-6822: Documentation — wiki/bots/web-navigator-agent.md

**Feature**: FEAT-1087 - Browsing CDP Tab Inspection
**Spec**: `sdd/specs/browsing-cdp-tab-inspection.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6812, TASK-6813, TASK-6814, TASK-6817, TASK-6818, TASK-6819, TASK-6820
**Assigned-to**: unassigned

## Context

Spec §3 M7 · AC11, AC12. Operators need a dedicated debugging profile and a way to diagnose duplicate tabs without accidentally enabling sensitive capabilities.

TASK-6812 supplies external attach lifecycle and no_defaults contract. TASK-6813 supplies enumerate_tabs, bind_tab and InspectionConfig. TASK-6814 supplies CaptureJournal retention semantics. TASK-6817 supplies nine inspection tools. TASK-6818 supplies catalog capture_id inputs. TASK-6819 supplies HAR, body and frame methods. TASK-6820 supplies interception and metrics tools.

## Scope

**Ladder**: R2 · reuses browsing template — verified: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7` · est. ~0 LOC

- Commented operator configuration.
- Mirror installed example.
- Explain the full operator workflow.

**NOT in scope**: No shipped attach configuration or TabDiagnostics API. Preserve existing launch defaults and the catalog guide. No Python edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml` | MODIFY | Commented operator configuration |
| `examples/mcp-toolkits.yaml` | MODIFY | Mirror installed example |
| `wiki/bots/web-navigator-agent.md` | MODIFY | Explain the full operator workflow |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports required.

### Existing Signatures to Use

- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:384` · `WebBrowsingToolkit.run_site_action` — `async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None, include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:422` · `WebBrowsingToolkit.run_site_sequence` — `async def run_site_sequence(self, site: str, plan: List[Union[str, Dict[str, Any]]], params: Optional[Dict[str, Any]] = None, include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:464` · `WebBrowsingToolkit.execute_web_task` — `async def execute_web_task(self, request: Dict[str, Any]) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:176` · `WebBrowsingToolkit.close_browser` — `async def close_browser(self) -> Dict[str, Any]:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:81` · `PlaywrightDriver.start` — `async def start(self) -> None:`
- `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:159` · `PlaywrightDriver.quit` — `async def quit(self) -> None:`

### Does NOT Exist

No shipped attach configuration or TabDiagnostics API. Preserve existing launch defaults and the catalog guide. No Python edits.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml",
      "action": "MODIFY"
    },
    {
      "path": "examples/mcp-toolkits.yaml",
      "action": "MODIFY"
    },
    {
      "path": "wiki/bots/web-navigator-agent.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.run_site_action",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.run_site_sequence",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.execute_web_task",
    "sym:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py#WebBrowsingToolkit.close_browser",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.start",
    "sym:packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py#PlaywrightDriver.quit"
  ]
}
```

## Implementation Notes

Merge into the existing guide, retaining unrelated sections. Keep YAML examples inert. The guide sketch specifies structure, with final prose based on implemented behavior.

## Implementation Blueprint

### Steps (in order)

1. Follow `sdd/templates/techwiki-page.md` in the existing guide. Keep the launch/profile walkthrough. Distinguish a dedicated Chrome 136+ debug profile from an ordinary user profile. Cover local endpoint verification and a trusted single-client configuration.
2. Use the same commented attach example under both browsing.kwargs mappings. Keep catalog_dir, headless and all live launch values unchanged. Explain Playwright 1.60.0, compatible QuerySource, no_defaults=True and the recording incompatibility.
3. Document each public argument, result, error, permission and effect for the nine basic and six advanced tools and catalog changes. Show a duplicate-tab selection, manual reproduction, filtered incremental reads, loss, consent and troubleshooting through close and reconnect.
4. Verify module links and guide structure with the spec-scoped techwiki check. Explain secret scrubbing limits, context and origin boundaries, cache and service-worker effects, missing history and irreversible evidence clearing.

### `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml` (MODIFY)

```yaml
# Add comments under kwargs after headless `    class: parrot_tools.browsing.toolkit.WebBrowsingToolkit` (verified: packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7)
# occurrences: 1 (verified: grep -Fc '    class: parrot_tools.browsing.toolkit.WebBrowsingToolkit' packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml)
      # driver_type: playwright
      # browser: chrome
      # connection_mode: attach
      # cdp_endpoint_url: http://127.0.0.1:9222
      # record_video: false
      # capture_console: true
      # capture_network: true
      # max_console_messages: 1000
      # max_network_requests: 500
      # allowed_origins: ["http://localhost:5173"]
      # allow_json_bodies: false
      # capture_websockets: false
      # allow_interception: false
      # include_other_contexts: false
```

**Why** — Installed templates must preserve launch behavior for existing clients.

### `examples/mcp-toolkits.yaml` (MODIFY)

```yaml
# Add comments under browsing.kwargs after headless `  browsing:` (verified: examples/mcp-toolkits.yaml:35)
# occurrences: 1 (verified: grep -Fc '  browsing:' examples/mcp-toolkits.yaml)
      # driver_type: playwright
      # browser: chrome
      # connection_mode: attach
      # cdp_endpoint_url: http://127.0.0.1:9222
      # record_video: false
      # capture_console: true
      # capture_network: true
      # max_console_messages: 1000
      # max_network_requests: 500
      # allowed_origins: ["http://localhost:5173"]
      # allow_json_bodies: false
      # capture_websockets: false
      # allow_interception: false
      # include_other_contexts: false
```

**Why** — The sample should match the installed template so the same operator settings work in both places.

### `wiki/bots/web-navigator-agent.md` (MODIFY)

```markdown
# Preserve this H1 and merge the sections into the existing guide `# WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile` (verified: wiki/bots/web-navigator-agent.md:1)
# occurrences: 1 (verified: grep -Fc '# WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile' wiki/bots/web-navigator-agent.md)
---
title: WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile
summary: Run catalog actions and inspect one authorized Chrome tab over local MCP.
---
# WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile

## Purpose
Keep the existing catalog introduction. Add trusted attachment and its ownership boundary.

## Public API
- [WebBrowsingToolkit](ref:parrot_tools.browsing.toolkit)
- [PlaywrightDriver](ref:parrot_tools.scraping.drivers.playwright_driver)

## Configuration & Parameters
FILL IN: Cover each §2 setting, default and rejection case (AC11).

## Usage Examples
FILL IN: Show dedicated startup, endpoint checks and the §2 tools/call sequence (AC11).

## Gotchas
FILL IN: Cover permission, privacy, capture loss, shutdown and recovery per §10 (AC11).

## Related
- [WebAgent](web-agent.md)
```

**Why** — The guide needs both catalog and inspection workflows because they share the same session.

### FILL IN checklist

- [ ] `web-navigator-agent.md` — Cover each §2 setting, default and rejection case (AC11).
- [ ] `web-navigator-agent.md` — Show dedicated startup, endpoint checks and the §2 tools/call sequence (AC11).
- [ ] `web-navigator-agent.md` — Cover permission, privacy, capture loss, shutdown and recovery per §10 (AC11).

## Acceptance Criteria

- [ ] AC11, AC12 — Both commented configurations match and active defaults remain unchanged. Dedicated-profile instructions, tool contracts, permission boundaries and recovery are complete.
- [ ] AC11, AC12 — The guide passes the specified techwiki check, including links for both API modules.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/browsing-cdp-tab-inspection.spec.md --root .`

## Test Specification

- Compare both YAML mappings with comments removed against the base. Check each §10 topic and both module links.

## Agent Instructions

Work in the feature worktree provisioned by `$sdd-start`. Check prerequisites in `sdd/tasks/index/browsing-cdp-tab-inspection.json` and read the spec before editing. Recheck all anchors and imports after dependencies land. Stop on drift and refresh the contract first. Mark this task in progress in the per-spec index. Complete every planning gap, run the checks above and keep sanitized logs under `artifacts/logs/FEAT-1087/`. Stage only declared changes. Use `parrot sdd task finalize` with completion evidence and the implementation HEAD for closeout.

## Completion Note


- Task: TASK-6822
- Feature: browsing-cdp-tab-inspection
- Implementation SHA: 632cb8183d8d5a83be259cce5d8ab8bf57fd40db
- Closed at (UTC): 2026-12-27T04:10:04+00:00
- Fix commits: 5e25f3209d7ec19534328767ac2ced79dbace69a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 327s · Tokens: n/a |
