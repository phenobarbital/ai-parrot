---
id: concrete-tools
section: "Repository layout"
source: "adr:ADR-SEED-0007"
applies_to: []
rule: "Keep concrete tools in ai-parrot-tools and base machinery in core."
---
- Concrete tools live in `packages/ai-parrot-tools/src/parrot_tools/` (`import parrot_tools.<x>`); only base machinery stays in `parrot/tools/`.
