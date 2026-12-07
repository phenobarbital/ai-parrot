---
id: F011
query_id: Q048
type: grep
intent: "Check which clustering/embedding libraries are already declared dependencies."
executed_at: 2026-12-03T02:12:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-013]
---

# F011 — Core has aiosqlite; numpy / scikit-learn / sentence-transformers are NOT core dependencies

## Summary

Source dependency table PARTLY WRONG for core. In `packages/ai-parrot/pyproject.toml`: `aiosqlite>=0.17` is
a core dependency; `numpy>=1.26` appears only inside the optional `ontology-store` extra; `scikit-learn`,
`datasketch` and `hdbscan` are not declared anywhere in core (scikit-learn is a dependency of the
`ai-parrot-advisors` satellite only). `sentence-transformers>=5.0.0` lives in the `ai-parrot-embeddings`
satellite extras (`huggingface`, `reranker-local`). The existing dream clustering deliberately uses a
plain-Python cosine (FC-006). A union-find connected-components clusterer needs no new dependency at all;
DBSCAN/HDBSCAN would add scikit-learn/hdbscan to core or require a new extra. Embeddings for user atoms do
not exist today (FC-014) — the episodic plane's opt-in `EpisodicEmbeddingConfig` (384-d local model) is the
only embedding source inside `memory/`.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 209-209
  symbol: `dependencies`
  excerpt: |
    "aiosqlite>=0.17",

- path: `packages/ai-parrot/pyproject.toml`
  lines: 308-316
  symbol: `ontology-store`
  excerpt: |
    ontology-store = [
        "asyncpg>=0.29",
        "pgvector>=0.2",
        "rdflib>=7.0",
        "pyshacl>=0.26",
        "numpy>=1.26",
    ]

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 33-37
  symbol: `huggingface`
  excerpt: |
    huggingface = [
        "sentence-transformers>=5.0.0",
        "tokenizers>=0.20.0,<=0.22.2",

- path: `packages/ai-parrot-embeddings/pyproject.toml`
  lines: 70-72
  symbol: `arango`
  excerpt: |
    arango = [
        "python-arango-async==1.2.0",
    ]

- path: `packages/ai-parrot-advisors/pyproject.toml`
  lines: 33-33
  symbol: `dependencies`
  excerpt: |
    "scikit-learn",

- path: `packages/ai-parrot/src/parrot/memory/episodic/local_embedding.py`
  lines: 24-35
  symbol: `EpisodicEmbeddingConfig`
  excerpt: |
    """Explicit local-model settings; omitted configuration keeps lexical recall enabled."""
    model_name: str = Field(default=_DEFAULT_MODEL, min_length=1)
    dimension: int = Field(default=384, gt=0)
    device: str = Field(default="cpu", min_length=1)

## Notes

The Arango driver in use is `python-arango-async==1.2.0` (not `python-arango` as the source's Option B
table says). Grep covered `packages/*/pyproject.toml` only; transitive presence of numpy in the shared venv
was not checked and is irrelevant to what core may import.
[cross-lane: type=git_log, intent=Why does the dream runner avoid numpy — was a dependency-free core a stated constraint in FEAT-390?]
