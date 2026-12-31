---
id: client-boundary
section: "Stack"
source: "adr:ADR-SEED-0009"
applies_to: []
rule: "Route LLM calls through AbstractClient and protect its base module."
---
LLM calls go through `AbstractClient` (`parrot/clients/base.py`); never call a provider SDK directly. Do not modify `clients/base.py` unless a task says so.
