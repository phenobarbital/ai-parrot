# Coder-seat comparison

Task SHA-256: `5a588002cfd136b92dc09152c53df54039cc461eabf09dbe7e1ff451de8e6397`  
Shuffle seed: `964`

## Arms

| Arm | Model | Status | Tests | Lint | Changed lines | Time (ms) | Turns | Input tokens | Output tokens | Cost (USD) |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| reference | — | completed | 109/109 | clean | 98 | — | — | — | — | — |
| ergo | us.amazon.ergo-1.0 | DispatchOutputValidationError: No assistant text found in dispatch result. | 25/109 | clean | 0 | 49880 | 7 | 125144 | 15093 | — |
| codex | gpt-5.6-luna | completed | 109/109 | clean | 79 | 81882 | 1 | 239860 | 3672 | 0.052378 |
| agy | gemini-4-hydrogen | completed | 109/109 | clean | 59 | 71214 | 1 | 49470 | 13057 | 0.172132 |

## Blind ranking

| Rank | Label | Arm | Rationale |
|---:|---|---|---|
| 1 | A | codex | Passes 109/109; judged by reading the code, not by running it. It follows the docstrings most closely: region-prefixed ids and ARNs pass through verbatim, repair is done purely by table lookup (glued `namespace.<public-id>` first, then a reverse lookup restricted to allowlisted models), and a caller prefix is honoured only for models in `REQUIRES_REGION_PREFIX`. It is the only candidate that also logs the 'ignoring region prefix' warning when a repaired id is not allowlisted. Weaknesses: the inline `required` generator in `translate` is convoluted and repeats lookup logic already in the repair helper, and the `is not None` checks would turn an empty-string `region_prefix` into a leading-dot id. |
| 2 | B | agy | Passes 109/109 and is the cleanest and most compact: one tuple `startswith` in `_is_bedrock_id`, a simple partition-and-lookup repair, and `region_prefix or default` handles an empty string gracefully. The caller prefix is correctly honoured only for allowlisted models. Its one gap against the docstring is that a glued, non-allowlisted id (e.g. `anthropic.<public-id>` that repairs to a versioned base id) given a `region_prefix` drops the prefix silently, with no warning. That is a small behavioural miss, which is why it sits just behind A despite being more readable. |
| 3 | D | reference | Passes 109/109 but has latent correctness problems. `_is_bedrock_id` and the repair guard use substring `in` checks rather than `startswith`, so any id merely containing a namespace string is misclassified as Bedrock-shaped. The repair recurses into `translate(candidate, region_prefix)`, which applies the caller prefix even to non-allowlisted models, contradicting 'honoured only for models in REQUIRES_REGION_PREFIX'. The check `public_id not in REQUIRES_REGION_PREFIX` on a Bedrock-shaped id is effectively always true, since that table holds public ids. It is also the most verbose, with hand-written loops and mutual recursion. |
| 4 | C | ergo | No implementation: all four bodies still raise `NotImplementedError`, with 0 changed lines and 25/109 tests passing only where the removed functions are not exercised. It fails the task outright. |

## Limits

- Scoring requires Linux, Bubblewrap and system CPython under /usr; unavailable containment aborts the run.
- Scoring isolates host files, environment and network; it does not prevent forged scores or impose resource quotas.
- One task, one repetition: a go/no-go for a plain seat, not a ranking of models.
- Ergo runs the parrot nova seat loop; codex (gpt-5.6-luna, a strong model) and agy run their own harnesses.
- Arms are isolated by directory only; a CLI arm could read files outside its workdir.
- agy runs with --dangerously-skip-permissions; codex with --skip-git-repo-check.
- Input tokens are not comparable: codex includes cached input (priced in full), agy excludes cache reads (not priced). Turn counts are not comparable across harnesses.
- A failed test score on an arm with a failure reason may reflect infrastructure, not the model.
- ergo arm failed: DispatchOutputValidationError: No assistant text found in dispatch result.
