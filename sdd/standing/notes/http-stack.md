---
id: http-stack
section: "Stack"
source: "adr:ADR-SEED-0004"
applies_to: []
rule: "Use aiohttp, navigator-api and gunicorn for HTTP."
---
HTTP: **aiohttp** + **navigator-api**, served by **gunicorn** (aiohttp worker). There is no ASGI stack.
