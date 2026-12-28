# F013 — navigator-svelte merges only tags and insight back onto an uploaded envelope
## Summary
When an offline placeholder resolves, `pendingUploads.ts` takes the server envelope (`record.envelope ?? sendOne(...)`) and copies back only `tags` and `insight` from the placeholder (289-297). A client-generated photo_uuid would be lost there unless P3 adds it. It also shows that clients already submit envelope keys the model does not declare (`tags`, `insight`), which the submit path accepts (F003).
## Citations
- navigator-svelte: src/lib/services/offline/pendingUploads.ts:289-297
## Notes
Surfaced by codex finding 11; re-read by Claude. Bears on U1 and on P3, not on P1 code.
