---
id: F014
query_id: Q014
type: grep
intent: "Does anything turn an email into graph nodes?"
executed_at: 2026-12-14T17:00:00Z
parent_id: null
depth: 0
---

# F014 — Mail can be read, but nothing converts it to nodes and edges

## Summary

The GraphIndex extractors cover code, loaders, skills, Odoo and LLM text. The IMAP hook only announces that a message arrived, with its envelope, and the Office 365 tools search and fetch. No file under `packages/*/src` parses a MIME message. `LLMGraphExtractor` can supply topics from text.

## Citations

- path: `packages/ai-parrot/src/parrot/core/hooks/imap.py`
  lines: 157
  symbol: `_process_email`
  excerpt: |
    async def _process_email(self, email_id: bytes) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/llm.py`
  lines: 127
  symbol: `LLMGraphExtractor`
  excerpt: |
    class LLMGraphExtractor:

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py`
  lines: 142
  symbol: `LoaderExtractor`
  excerpt: |
    class LoaderExtractor:

## Notes

Absence searched with `message_from_bytes`, `message_from_string`, `email.message`, `.eml` and `imap`.
