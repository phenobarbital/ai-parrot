# Local semantic episodic memory

Agent memory can combine local semantic retrieval with lexical matches. Configuration is opt-in;
existing agents remain lexical. Both failure warnings and previous-session interactions use the
same query embedding, computed once per invocation. Queries are not cached across users or turns.

## Configuration

Add `episodic_embedding` to an agent's existing `agent_memory_config`:

```python
enable_episodic_memory = True
agent_memory_config = {
    "storage_path": "/path/to/existing/memory.sqlite3",
    "episodic_embedding": {},
}
```

The empty mapping selects `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dimensions,
CPU inference, one CPU thread and batches of 16. The built-in model is pinned to Hugging Face revision
`e8f8c211226b894fcb81acc59f3b34ba3efd5f42`. The existing embeddings extra supplies sentence-transformers
and torch; this feature does not introduce another dependency or call an LLM API.

The model loads and warms during `configure()`, before conversations begin. Agents with identical
embedding settings share one inference worker within each application process. Inference uses a
spawned process, keeping CPU work outside the event loop. Closing the last owner shuts down its worker.
With multiple gunicorn application workers, account for one model worker per application worker/configuration.
Standalone scripts must put their entry point behind `if __name__ == "__main__":`, as required by spawned processes.

To prohibit model downloads, use `"episodic_embedding": {"local_files_only": True}` after provisioning
the weights. Model initialization failures propagate during configuration. After initialization, a
query-inference failure logs a warning and falls back to lexical retrieval. Setting the configuration
to `None` or removing it restores lexical mode.

Standalone maintenance and application workers both initialize the Hugging Face cache from
`HUGGINGFACE_EMBEDDING_CACHE_DIR` before loading model libraries; an explicit `HF_HOME` takes precedence.

Other supported settings: `model_name`, `revision`, `dimension`, `device`, `batch_size`, `cpu_threads`.
Pin `revision` when selecting a different model and set its matching dimension. Changing the model or
revision requires backfilling its vectors. The stored vector-space identity prevents comparison against
vectors tagged for a different configuration; untagged historical vectors are not assumed compatible.

## Existing memories

New episodes receive embeddings on write. Historical memories remain retrievable lexically until the
offline backfill completes. The backfill is never run by a user request or automatically at startup:

```bash
source .venv/bin/activate
python -m parrot.memory.episodic.backfill \
  --storage-path /path/to/existing/memory.sqlite3 \
  --tenant-id actual-tenant \
  --agent-id actual-stored-agent-id \
  --local-files-only
```

Use the tenant and agent identity stored in the database, which can differ from a Python class name or
registry identifier. For a custom model, pass the same `--model-name`, `--revision` and `--dimension`
as the agent configuration. The command requires an existing database and explicit tenant/agent scope.
Run once for each intended scope. It encodes bounded batches and updates only derived vectors and their
model tag. It preserves source text, timestamps, reviews and full-text index entries. A concurrent edit
causes the row to be skipped; a concurrent deletion is never undone. Re-running fills the remaining rows.

Semantic interaction searches apply tenant, agent, user, explicit null dimensions, session exclusion,
failure exclusion and retraction filters before limiting vector candidates. Lexical matches are merged
and deduplicated with semantic matches before the existing dynamics ranking and context budget apply.
The SQLite vector ceiling remains 5,000 scoped candidates; larger sets emit the existing degradation
warning and score only the newest candidates. Lexical retrieval retains its existing paging behavior.

## Latency verification

```bash
source .venv/bin/activate
python -m scripts.benchmarks.episodic_semantic_recall
python -m scripts.benchmarks.episodic_semantic_recall \
  --concurrency 4 --output artifacts/logs/episodic_semantic_benchmark_c4.json
```

The benchmark uses a temporary synthetic SQLite database and the real model. It defaults to cached
weights only; `--allow-download` explicitly permits weight provisioning. Results separate startup,
warm memory preparation and episode writes, and report p50/p95. `--episodes` and `--iterations` set
the corpus and sample sizes. The acceptance target is a warm recall p95 increment below 200 ms versus
lexical recall on the same host/workload. This does not guarantee production HTTP latency: CPU contention,
query lengths, model choice, memory sizes and LLM prompt contents also affect the complete response.

New-episode encoding is part of `record_episode()`. Whether users wait for that write depends on the
existing agent lifecycle: response recording is already detached when user-knowledge extraction is
configured; otherwise the caller awaits it. Backfill is a separate operator command in both cases.
