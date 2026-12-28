# Triage — design research for FEAT-1083

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Structural invariants for RepeatConfig (architecture) | CONFIRM | the schema accepts shapes no consumer can handle | M1, M5 |
| S2 | Resolve the driver by field_uid (api) | CONFIRM | same lifecycle as conditions; extended to clones | M2 |
| S3 | Separate answer walk per entry (architecture) | CONFIRM | template children are not root answers | §2, M4 |
| S4 | Exact count and no scalar coercion in Loops (api) | CONFIRM | the coercion would accept a string as one entry | M4 |
| S5 | Rules with a local context (architecture) | CONFIRM | unique ids make a merged scope enough | M3 |
| S6 | Structured errors with a separate entry_number (api) | REJECT | path keys are adopted; a new error structure would break every reader of `errors`, and the message already names the entry | §2 (path only) |
| S7 | Refuse nested Loops and operations on the server (risk) | CONFIRM | the API accepts forms the designer would not create | M1, M5 |
| S8 | Isolate relational ARRAY fields (risk) | CONFIRM | relational rows are excluded; plain ARRAY stays in, because the product owner approved it | §2, M4 |
| S9 | Fail closed in non-interactive renderers (risk) | CONFIRM | a rep could never submit the form | M7 |
| S10 | Contract tests by scope (testing) | CONFIRM | cases adopted | §4 |
| S11 | A dedicated container type (architecture) | REJECT | a new type touches every renderer, extractor and sink; the exceptions stay in one key | — |

Summary: **9** confirmed · **2** rejected · **0** escalated.
