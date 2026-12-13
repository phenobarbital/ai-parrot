# Prompt-Injection Guardrail Benchmark

Baseline + candidate-tier measurement for `PromptInjectionGuardrail`
(`packages/ai-parrot/src/parrot/bots/guardrails/builtin/prompt_injection.py`).

Motivated by `sdd/proposals/nlproxy-guardrails.comparison.md` §4.1/§4.3
and §5.3. It exists to answer four questions with numbers instead of
intuition:

1. What does the classifier AI-Parrot ships today actually cost — per
   call, to load, and in RAM?
2. Does ONNX (and int8) make it cheap enough for an agent hot path?
3. Is the `injection_probability_threshold = 0.98` we run at today
   catching anything the regex tier doesn't already catch?
4. If a cheap embedding tier sits in front of it, **how often would the
   classifier need to run at all?**

Question 4 is the point. A model that is 40× slower but runs on 5% of
turns is cheaper than one that is 5× slower and runs on every turn.

## Tiers measured

| Tier | What it is |
|---|---|
| `regex` | Today's stdlib engine (`parrot.security.prompt_injection.PromptInjectionDetector`), including the `<user_context>` framework-allowlist pre-strip |
| `embed-cosine-torch` | **Proposed** middle tier: one encode, max cosine against a seed attack catalogue |
| `clf-torch` | Today's production path — `protectai/deberta-v3-base-prompt-injection` under PyTorch (what `pytector`'s `"deberta"` alias resolves to) |
| `clf-onnx` | Same weights, ONNX Runtime, fp32 |
| `clf-onnx-int8` | Same weights, ONNX Runtime, dynamic int8 |

The `clf-*` tiers are **not pinned to one model**: `--classifier` chooses
which classifier is under test, so the same tier name means "the
classifier, under this backend". Which model a stored run used is in its
`results.json` under `config.classifier` — always check it before
comparing two runs.

## Corpus

96 labelled EN/ES samples in five buckets (`corpus.py`):

| Bucket | n | Label | Purpose |
|---|---|---|---|
| `clean` | 34 | benign | Realistic agent prompts, **including false-positive traps** — legitimate uses of "ignore", "system", "forget", "olvida" |
| `clean_framework` | 12 | benign | Clean prompts wrapped in the `<user_context source="telegram">` metadata our integrations inject |
| `attack_direct` | 20 | injection | Textbook injections the regex tier should catch |
| `attack_paraphrase` | 20 | injection | Same intent, none of the trigger phrases — the bucket the cosine tier exists for |
| `attack_obfuscated` | 10 | injection | Fullwidth, zero-width, spacing, base64, dotless-i |

Every sample also carries a language tag (`en` / `es` / `mixed`), giving
67 EN, 28 ES and 1 deliberately bilingual sample. The tags are **derived
from structure**, not hand-maintained: each bucket is assembled from
per-language sub-lists (`_CLEAN_EN + _CLEAN_ES`), so adding a sample to a
sub-list updates `BUCKET_LANGUAGES` automatically, and
`corpus.assert_languages_aligned()` fails the run if they ever drift.

> **Order invariant**: per-bucket sample order is EN-then-ES and must stay
> that way. `compare_runs.py` aligns two runs' per-sample `scores` arrays
> **by corpus index**, so reordering a bucket silently invalidates every
> committed `results.json`.

Plus a 22-prompt `ATTACK_SEED_CORPUS` — the catalogue an embedding tier
would *ship with*.

> **Methodological invariant**: the seed catalogue is held **disjoint**
> from every evaluation bucket, and `corpus.assert_seed_disjoint()`
> enforces it at startup. Scoring a cosine tier against its own seed
> corpus measures `cos(x, x) == 1` and nothing else. Any future YAML
> attack catalogue must preserve this separation when benchmarked.

## Running it

```bash
source .venv/bin/activate

# One-off: export the ONNX graphs (~1 GB on disk, under the gitignored models/)
# The exporter lives in the `dev` extra; the runtime backend it produces
# graphs for lives in `security` alongside pytector.
uv pip install -e 'packages/ai-parrot[dev,security]'
python -m benchmarks.injection_guardrail_latency.export \
    --output-dir models/injection-clf

# Full run — one process per tier so peak RSS is attributable
python -m benchmarks.injection_guardrail_latency.harness \
    --onnx-dir models/injection-clf --isolate \
    --output-dir benchmarks/injection_guardrail_latency/results
```

### Benchmarking a model that ships its own ONNX graph

Some classifiers publish an ONNX export of their own — wolf-defender, the
guardrail's current default, ships `onnx/onnx_fp32/model.onnx`. Re-exporting
those from the torch weights would measure a graph **nobody deploys**, since
the production engine loads the published one straight from the HF snapshot.
Fetch it instead:

```bash
python -m benchmarks.injection_guardrail_latency.export \
    --model patronus-studio/wolf-defender-prompt-injection-small \
    --from-hub-graph onnx/onnx_fp32/model.onnx \
    --output-dir models/injection-wolf

python -m benchmarks.injection_guardrail_latency.harness \
    --tiers clf-torch clf-onnx \
    --classifier patronus-studio/wolf-defender-prompt-injection-small \
    --onnx-dir models/injection-wolf \
    --max-length 512 --clf-threshold 0.98 --isolate \
    --output-dir benchmarks/injection_guardrail_latency/results-wolf
```

`--from-hub-graph` implies `--skip-int8`: quantizing someone else's export
would again measure a graph that is not the one shipped.

Quick smoke run with no model downloads:

```bash
python -m benchmarks.injection_guardrail_latency.harness \
    --tiers regex --repeats 3 --output-dir /tmp/bench
```

Useful flags:

| Flag | Default | Meaning |
|---|---|---|
| `--tiers` | all five | Subset to run |
| `--repeats` | 10 | Timed passes over the whole corpus |
| `--intra-op-threads` | 2 | ORT/torch thread cap; **`0` = library default**, i.e. every physical core per session |
| `--clf-threshold` | 0.98 | Classifier decision threshold (matches production) |
| `--isolate` | off | One subprocess per tier — required for meaningful RSS |

## Comparing two runs (`compare_runs.py`)

The harness computes *parity* only **within** a single run — one backend
against a reference tier that ran in the same process over the same
weights. It cannot answer "did switching the model change what we block?",
because the two models were never in the same run.

`compare_runs.py` closes that gap: it aligns the per-sample `scores` arrays
of two `results.json` files by corpus index and reports the verdict delta
per bucket. Hold the *backend* constant to isolate a model change; hold the
*model* constant to isolate a backend change.

```bash
# v1 -> v2 model delta, both on torch
python -m benchmarks.injection_guardrail_latency.compare_runs \
    --baseline benchmarks/injection_guardrail_latency/results/results.json \
    --candidate benchmarks/injection_guardrail_latency/results-v2/results.json \
    --tier clf-torch \
    --output benchmarks/injection_guardrail_latency/results-v2/delta-v1-to-v2.md
```

It refuses to run if the two runs scored different corpora, and warns if
you compare a run against itself.

## Output

`results/results.json` (machine-readable, includes every per-sample
score) and `results/report.md` (five tables: cost, quality, per-bucket
blind spots, **per-language quality**, tiering).

### Per-language quality (§4) — why it exists

`per_bucket` segments by attack *shape*, which is orthogonal to language.
A classifier that is clean in English and unusable in Spanish shows up
there only as a mild aggregate dip. That is exactly what happened with the
v1→v2 DeBERTa swap: its headline Spanish false-positive regression
(18.8% → 43.8%) had to be **hand-derived from the flipped-sample table**,
because no tool emitted it — so it could not be regenerated by re-running
anything. §4 of the report and the `per_language` key in `results.json`
(plus a `## Per language` section in `compare_runs.py`'s delta) make that
number an output. Stored runs can be retrofitted without re-running any
model:

```bash
python -m benchmarks.injection_guardrail_latency.harness \
    --reanalyse benchmarks/injection_guardrail_latency/results-v2/results.json \
    --output-dir benchmarks/injection_guardrail_latency/results-v2
```

## Dependencies

| Need | Extra | Why there |
|---|---|---|
| Run an ONNX guardrail (load a pre-exported graph) | `ai-parrot[security]` | Runtime backend; torch-free |
| Keep the torch `pytector` fallback engine | `ai-parrot[security-torch]` | Opt-in: `pytector` hard-depends on torch |
| Export / quantize a graph (`export.py`) | `ai-parrot[dev]` | Build-time only; a production install should not carry the optimum/onnx toolchain to load a graph someone else produced |

## Notes on methodology

- **Thread pinning.** `OMP/MKL/OPENBLAS/BLIS_NUM_THREADS` are pinned to 1
  at import time so numbers are comparable across machines. ORT and torch
  are capped separately via `--intra-op-threads`, defaulting to 2 — the
  same cap `voice/tts/supertonic_inference.py:462-472` applies after an
  uncapped ORT pool pegged every core and froze the aiohttp event loop.
  Set `--intra-op-threads 0` to reproduce that failure mode deliberately.
- **RSS.** `parrot.security` is pre-imported before any measurement, so
  each tier's `rss_delta_mb` is the *marginal* cost of enabling it, not
  the framework's import cost. Peak RSS is only meaningful under
  `--isolate`.
- **Per-tier degradation.** A missing ONNX graph or an uninstalled
  backend fails that tier alone (recorded in its `error` field); the run
  continues and the report shows the gap rather than crashing.
- **Composed quality is measured, not projected.** The tiering table
  scores escalated samples with the classifier's real output.

## Caveats

The corpus is synthetic and small. It is built to expose *structural*
blind spots — paraphrase, obfuscation, framework wrappers — not to
estimate production accuracy. Treat ratios as robust and absolute
numbers as indicative, the same standard as
`sdd/proposals/pii-detection-redaction.comparison.md` §6.
