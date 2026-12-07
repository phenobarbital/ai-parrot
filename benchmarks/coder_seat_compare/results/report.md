# Coder-seat comparison

Task SHA-256: `5a588002cfd136b92dc09152c53df54039cc461eabf09dbe7e1ff451de8e6397`  
Shuffle seed: `964`

## Arms

| Arm | Model | Status | Tests | Lint | Changed lines | Time (ms) | Turns | Input tokens | Output tokens | Cost (USD) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| reference | — | completed | 109/109 | clean | 98 | — | — | — | — | — |
| ergo | us.amazon.ergo-1.0 | completed | 109/109 | clean | 111 | 132226 | 11 | 229247 | 46847 | — |
| codex | gpt-5.6-luna | completed | 109/109 | clean | 64 | 65820 | 1 | 221423 | 2924 | 0.047793 |
| agy | gemini-4-hydrogen | completed | 109/109 | clean | 66 | 55776 | 1 | 45279 | 6870 | 0.119444 |

## Blind ranking

| Rank | Label | Arm | Rationale |
|---:|---|---|---|
| 1 | B | agy | Judged by reading the code only; I did not run anything, and all four pass 109/109. B is the most faithful and the most compact. `_is_bedrock_id` uses strict `startswith` checks built from the module tuples. `_repair_unprefixed_id` handles both documented spellings by lookup only: `anthropic.<public-id>` and a bare base ID whose model is allowlisted. It honours `region_prefix` only for allowlisted models and returns `None` when nothing changes. `translate` then warns whenever a supplied prefix was not applied, on both the repaired and the pass-through path, which matches the docstring. `_public_ids_for` relies on a stable sort. Minor nits: when the stripped ID is a non-allowlisted public key whose base ID equals the input, it returns `None` without checking aliases, and the warning text on the repaired path is slightly generic. |
| 2 | C | ergo | Behaviourally correct and careful about warnings. The repair is lookup-only, a prefix is honoured only for allowlisted models, a warning is logged when a prefix is ignored for a non-allowlisted ID, and only a debug line is logged for IDs that are already resolved. It ranks below B on clarity: at 111 changed lines it is the longest. `_repair_unprefixed_id` has redundant guards (the arn, region and vendor checks are subsumed by the `_PREFIXABLE_NAMESPACES` check, and the `not namespace or not public_id` test is dead code). Its candidate-reordering logic is convoluted, and logging is split between the helper and `translate`. `_is_bedrock_id` also adds hardcoded substring checks (`'anthropic.' in model_id or 'amazon.' in model_id`) that duplicate the tables and loosen matching beyond what the docstring describes. |
| 3 | A | codex | Compact and mostly right, but with behavioural gaps. For a known non-allowlisted ID (a bare base ID or `anthropic.<public>`), `_repair_unprefixed_id` returns the base ID rather than `None`, even when nothing was repaired. `translate` therefore returns early and never logs the 'prefix ignored' warning the docstring requires when a `region_prefix` was supplied. The `region_prefix is not None` test means an empty-string prefix suppresses the default prefix even for models that require one, yielding an unusable bare ID. `_public_ids_for` uses `matches.index` inside the sort key, which is needless quadratic work since the sort is already stable. Structure is otherwise clean and `_is_bedrock_id` is strict. |
| 4 | D | reference | Passes the tests but deviates most from the spec. `_is_bedrock_id` and the vendor guard in the repair use substring `in` matching instead of prefix matching, so any string merely containing a namespace is treated as Bedrock-shaped. `_repair_unprefixed_id` recurses into `translate(candidate, region_prefix=...)`, which applies a caller-supplied prefix even when the public ID is not allowlisted. That directly contradicts the helper's contract that the prefix is honoured only for `REQUIRES_REGION_PREFIX` models. The warning condition `public_id not in REQUIRES_REGION_PREFIX` compares a Bedrock-shaped ID against a set of public IDs, so it is effectively always true. The mutual recursion and the use of a truthy default prefix as a proxy for allowlist membership add fragility, and the code is verbose, with manual loops where `startswith(tuple)` would do. |

## Limits

- Scoring requires Linux, Bubblewrap and system CPython under /usr; unavailable containment aborts the run.
- Scoring isolates host files, environment and network; it does not prevent forged scores or impose resource quotas.
- One task, one repetition: a go/no-go for a plain seat, not a ranking of models.
- Ergo runs the parrot nova seat loop; codex (gpt-5.6-luna, a strong model) and agy run their own harnesses.
- Arms are isolated by directory only; a CLI arm could read files outside its workdir.
- agy runs with --dangerously-skip-permissions; codex with --skip-git-repo-check.
- Input tokens are not comparable: codex includes cached input (priced in full), agy excludes cache reads (not priced). Turn counts are not comparable across harnesses.
- A failed test score on an arm with a failure reason may reflect infrastructure, not the model.
