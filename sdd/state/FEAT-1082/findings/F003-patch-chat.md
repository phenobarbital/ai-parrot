---
id: F003
query_id: Q003
type: read
intent: "patch-chat"
executed_at: 2026-12-22T23:42:28.132784+00:00
depth: 1
---

# F003 — patch-chat

## Summary

El PATCH actual clasifica query_slugs como configuración de sesión autorizada por agent:chat. El comportamiento documentado permite acceso si falta PBAC.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 3258-3308
  symbol: `AgentTalk.patch`
  excerpt: action="agent:chat" if has_dataset_context and not has_tool_config else "agent:configure"
