# Coder-seat comparison

Task SHA-256: `85332eaac08fa841d969b9dece4ad9920269ff84a754d256214e91c2e4997cf4`  
Shuffle seed: `964`

## Arms

| Arm | Model | Status | Tests | Lint | Changed lines | Time (ms) | Turns | Input tokens | Output tokens | Cost (USD) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| reference | — | completed | 61/61 | clean | 97 | — | — | — | — | — |
| ergo | global.amazon.ergo-1.0 | DispatchOutputValidationError: No assistant text found in dispatch result. | 2/61 | clean | 0 | 29877 | 4 | 43439 | 8304 | — |
| codex | gpt-5.6-luna | completed | 61/61 | clean | 68 | 64131 | 1 | 191018 | 2932 | 0.041722 |
| agy | gemini-4-hydrogen | completed | 61/61 | clean | 58 | 54333 | 1 | 80036 | 18818 | 0.261189 |

## Blind ranking

| Rank | Label | Arm | Rationale |
|---:|---|---|---|
| 1 | B | agy | Passes 61/61 and is the cleanest of the three working versions; I judged all candidates by reading the code and the reported checks, not by running them. `_is_bedrock_id` uses only anchored `startswith` checks against the module's own tables (ARN, region prefixes, vendor namespaces, prefixable namespaces), so an arbitrary string that merely contains a namespace is not misclassified. `_repair_unprefixed_id` handles both documented cases by pure lookup: `anthropic.<public-id>` goes through `PUBLIC_TO_BEDROCK`, and a bare base ID goes through reverse lookup, honouring the caller's prefix only for allowlisted models and returning `None` otherwise. `translate` is short and follows the docstring, warning only when a prefix is actually ignored. Minor nit: `split('.', 1)` assumes each namespace ends at its first dot, which holds for the current tables. |
| 2 | A | codex | Passes 61/61 and is correct on the tested behaviour, with sensible structure: an early return for IDs that already carry a region prefix, then repair, then a warned pass-through. Weaker than B in two ways. `_is_bedrock_id` hard-codes `'anthropic.'` and `'amazon.'` with substring (`in`) matching instead of relying on the module tables, so any string merely containing those tokens is treated as Bedrock-shaped, and the check partly duplicates `_PREFIXABLE_NAMESPACES`. `_repair_unprefixed_id` is harder to follow: it reassigns `public_id` and `mapped_id` in a fallback branch and relies on `public_ids[0]` being the allowlisted alias. `_public_ids_for` is correct but filters the list twice where a stable sort would do. |
| 3 | D | reference | Passes 61/61 but is the most verbose and loosest of the working versions. `_is_bedrock_id` uses substring matching for every namespace, vendor ones included, and `_repair_unprefixed_id` bails out if a vendor namespace appears anywhere in the ID; both are over-broad. The repair recurses into `translate` (mutual recursion) where a direct lookup would be clearer. The warning condition includes `public_id not in REQUIRES_REGION_PREFIX`, which is effectively always true for a Bedrock-shaped ID since that table is keyed by public IDs, so it is dead logic. It also skips the warning when a prefix is ignored for an ARN. Long log messages and hand-written loops instead of tuple `startswith` add bulk (97 changed lines). |
| 4 | C | ergo | No implementation: all four functions still raise `NotImplementedError`, with 2/61 tests passing and 0 changed lines. It does not accomplish the task. |

## Limits

- One task, one repetition: a go/no-go for a plain seat, not a ranking of models.
- Ergo runs the parrot nova seat loop; codex (gpt-5.6-luna, a strong model) and agy run their own harnesses.
- Arms are isolated by directory only; a CLI arm could read files outside its workdir.
- agy runs with --dangerously-skip-permissions; codex with --skip-git-repo-check.
- Costs ignore cached-input discounts; turn counts are not comparable across harnesses.
- A failed test score on an arm with a failure reason may reflect infrastructure, not the model.
- ergo arm failed: DispatchOutputValidationError: No assistant text found in dispatch result.
