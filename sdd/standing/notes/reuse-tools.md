---
id: reuse-tools
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "Use @tool for functions, AbstractTool for single tools and AbstractToolkit for collections."
---
Simple function tools: `@tool` (`parrot/tools/decorators.py`).

Custom single tools: `AbstractTool` (`parrot/tools/abstract.py`).

Collections of related async tools: `AbstractToolkit` (`parrot/tools/toolkit.py`).
