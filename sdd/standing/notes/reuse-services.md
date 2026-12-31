---
id: reuse-services
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "Use HTTPService for HTTP integrations and AbstractClient for LLM calls."
---
HTTP service integrations: `HTTPService` (`parrot/interfaces/http.py`).

LLM and model calls: `AbstractClient` (`parrot/clients/base.py`).
