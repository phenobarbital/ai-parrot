---
id: F010
query_id: Q022
type: read
intent: "Read the transport shared-memory lifecycle (create/unlink, cancellation)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-013]
parent_id: null
depth: 0
---

# F010 — transport.py shared-memory ownership and the host-side unlink

## Summary

Host -> worker DataFrame transport writes Arrow IPC into a brand-new `SharedMemory` block created in `encode_dataframe()`; the host owns the block, closes its local mapping and returns the block NAME. The worker attaches by name in `decode_dataframe_from_shm()`, copies the bytes and only `close()`s (never unlinks). `unlink_shm()` is best-effort and idempotent. The unlink is issued by `WorkerHandle.inject_dataframe()` in a `finally` wrapped in `asyncio.shield`, so a timed-out or cancelled SEND still frees the block. Regions read: 83-100, 125-168, 266-317 (file is 317 lines).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`
  lines: 153-162
  symbol: `encode_dataframe (shm create + fill)`
  excerpt: |
        shm = shared_memory.SharedMemory(create=True, size=max(size, 1))
        try:
            shm.buf[:size] = buf.to_pybytes()
        except BaseException:
            # Any failure while filling the block must not strand it: the host
            # owns the segment from the moment it is created, and nothing
            # downstream has learned its name yet.
            shm.close()
            unlink_shm(shm.name)
            raise

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`
  lines: 163-167
  symbol: `encode_dataframe (ownership)`
  excerpt: |
        else:
            # Host keeps ownership of the block (it created it) — closing here
            # only detaches THIS process's local mapping, it does NOT unlink.
            shm.close()
        return EncodedDataFrame(format="arrow", shm_name=shm.name, size=size, payload=None)

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`
  lines: 276-282
  symbol: `decode_dataframe_from_shm`
  excerpt: |
        shm = shared_memory.SharedMemory(name=shm_name)
        try:
            data = bytes(shm.buf[:size])
        finally:
            # Worker never unlinks — the host owns the block's lifecycle and
            # unlinks it after this call returns (its ACK reaches the host).
            shm.close()

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`
  lines: 309-317
  symbol: `unlink_shm`
  excerpt: |
        try:
            shm = shared_memory.SharedMemory(name=shm_name)
        except FileNotFoundError:
            return
        try:
            shm.close()
            shm.unlink()
        except FileNotFoundError:
            pass

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1108-1111
  symbol: `WorkerHandle.inject_dataframe (encode in executor)`
  excerpt: |
            encoded = await loop.run_in_executor(
                self._executor,
                functools.partial(encode_dataframe, df, name, strict=strict, max_bytes=max_bytes),
            )

- path: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`
  lines: 1123-1131
  symbol: `WorkerHandle.inject_dataframe (shielded unlink)`
  excerpt: |
            finally:
                if encoded.shm_name is not None:
                    # Host owns the block's lifecycle: unlink only now that the
                    # worker has ack'd (read + closed its handle) via the
                    # response awaited above. This `finally` also covers a
                    # cancelled send and a timeout — the segment is freed on
                    # every exit path, which is what stops a cancelled strict
                    # load from leaking one.
                    await asyncio.shield(loop.run_in_executor(self._executor, unlink_shm, encoded.shm_name))

## Notes

- Hypothesis to test for AC6 ('verificar tambien los bloques de memoria compartida'): `encode_dataframe` runs in an executor thread (handle.py:1108-1111). If the awaiting coroutine is cancelled DURING the encode, the thread still completes and creates the block, but `encoded` is never bound, so the `finally` at 1123-1131 is never entered and the block name is lost -> a leaked `/dev/shm` segment until the resource tracker reaps it at interpreter exit.
- Hypothesis for the source's `resource_tracker` warning: the worker attaches with `SharedMemory(name=...)`, which on Python < 3.13 also registers the segment with the attaching process's resource tracker; a SIGKILLed worker (every retirement is SIGKILL, FC-012) can make that tracker report 'leaked' segments. Not verified in code.
- The pickle fallback (135-136) carries the frame inline (base64) and involves no shm block.
- [cross-lane: type=wiki_query, intent=transport.py module docstring / FEAT-538 strict transport shm ownership contract]
