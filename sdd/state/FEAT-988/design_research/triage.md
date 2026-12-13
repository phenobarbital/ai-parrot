| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Explicit resolution key and overlay contract (architecture) | CONFIRM | shadowing needed a stated key, order and collision rule | §3 M4 "Resolution key and order" |
| S2 | CallerScope rejects inconsistent tenant identities (api) | CONFIRM | one canonical tenant set; an active tenant outside it yields no access | §3 M2 `__post_init__`, `effective_tenants` |
| S3 | Fail closed at every catalog-attached choke point (risk) | CONFIRM (in part) | gates sit before source resolution and direct calls are tested; a missing caller is the anonymous caller (public only) by owner decision, not a denial | §2 Overview, §4 `test_direct_call_equals_tool_call` |
| S4 | One SQL authorization helper for free SQL and CRUD (architecture) | CONFIRM | already the design; CRUD and `execute_sql` listed explicitly | §3 M6 |
| S5 | Reuse sqlglot extraction, fail closed on ambiguous SQL (risk) | CONFIRM | empty extraction, three-part names and views were unspecified | §3 M4 `authorize_sql` |
| S6 | Filter schema discovery and prompts, not only execution (risk) | CONFIRM | `generate_query` was missing from the filtered surfaces | §3 M6, §6 Edit Sites, AC 29, §8 Q1 |
| S7 | Remove model-controlled tenant routing; `list_programs` leak (api) | CONFIRM / ESCALATE | the tenant argument is checked (AC 19); the Agent Studio `config_options` listing is a separate surface | AC 19, §8 Q6 |
| S8 | Catalog provenance through DatasetManager registration (architecture) | CONFIRM | one adapter path, provenance in metadata, no model-registered sources under a catalog | §3 M4 `datasources`, §3 M8 |
| S9 | Versions plus bounded freshness for revocation (risk) | REJECT (in part) | writes are already version-checked; a revision check on every read is deferred with push invalidation until latency is measured (proposal non-goal). TTL fixed at 30 s | §7 Known Shortcuts |
| S10 | REST namespace, delete and concurrency rules (api) | CONFIRM (in part) | namespace rules were already fixed; audit logging added. Version-checked DELETE rejected: delete is an idempotent administrator act | §3 M9 |
| S11 | Atomic refresh that keeps the last good snapshot (risk) | CONFIRM (in part) | a failed refresh writes nothing and replay's silent skip is detected; a persisted error-state column is rejected as not required by any goal | §3 M9, §3 M10 |
| S12 | Adversarial cross-path authorization matrix (testing) | CONFIRM | discovery and execution must be asserted together | §4 `test_cross_path_matrix`, Validation Contract |

Summary: **11** confirmed (4 in part) · **1** rejected in part (S9) · **1** escalated (S7, second half).
