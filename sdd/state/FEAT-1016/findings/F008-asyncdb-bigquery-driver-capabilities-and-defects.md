---
id: F008
query_id: Q024
type: read
intent: "asyncdb bigquery driver (reuse-first rule): methods for query, write/load from DataFrame, dataset/table creation, to_arrow output."
executed_at: 2026-12-11T21:38:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-010]
---

# F008 — asyncdb 2.16.3 `bigquery` driver already does DataFrame load jobs and dataset/table DDL, but blocks the loop on queries and has a write-disposition bug

## Summary

The installed driver (`asyncdb/drivers/bigquery.py`, 1306 lines, asyncdb 2.16.3) covers most of the
brainstorm's `BigQueryClientManager` + `BulkLoadWriter`: client creation from a service-account file or
`GOOGLE_APPLICATION_CREDENTIALS`, `create_dataset` (Conflict-tolerant), `drop_dataset`, `create_table`,
`truncate_table`, `write()` with a `pandas.DataFrame` → `load_table_from_dataframe` load job (default
`use_pandas=True`, `if_exists="append"`), list → `load_table_from_json` load job (streaming
`insert_rows_json` only when `use_streams=True`), `load_table_from_uri`, `get_query_config(**kwargs)` →
`bq.QueryJobConfig` (so `maximum_bytes_billed`, `default_dataset`, `query_parameters` pass straight through
`query(sentence, job_config=...)`). Gaps and defects that block using it as-is for a knowledge backend:
(a) `execute()` and `query()` call `job.result()` / `job.to_dataframe()` directly on the event loop;
(b) in the DataFrame branch `disposition = 'WRITE_APPEND',` has a trailing comma, so `write_disposition`
receives a 1-tuple; (c) the DataFrame load job is returned without awaiting `job.result()`;
(d) no Arrow output (`to_arrow`) and no Storage Read API except through `pandas_gbq.read_gbq(use_bqstorage_api=True)`;
(e) construction raises `DriverError("Missing account Credentials")` unless a credentials file or
`GOOGLE_APPLICATION_CREDENTIALS` is set — pure ADC / workload identity (Cloud Run, GKE) is refused;
(f) module top imports `pandas_gbq`, `google.cloud.storage`, `aiofiles`, `pandas`, `pyarrow`.

## Citations

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 33-68
  symbol: `bigquery.__init__`
  excerpt: |
    if not self._credentials:
        self._account = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", None)
    if self._account is None and self._credentials is None:
        raise DriverError("BigQuery: Missing account Credentials")
    ...
    self._connection = bq.Client(credentials=self.credentials, project=self._project_id)

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 75-88
  symbol: `bigquery.execute`
  excerpt: |
    job = self._connection.query(query, **kwargs)
    result = job.result()  # Waits for the query to finish

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 108-132
  symbol: `bigquery.create_dataset`
  excerpt: |
    def get_query_config(self, **kwargs):
        return bq.QueryJobConfig(**kwargs)
    async def create_dataset(self, dataset_id: str):
        dataset_ref = bq.DatasetReference(self._connection.project, dataset_id)
        ...
        except Conflict: ... already exists

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 225-246
  symbol: `bigquery.query`
  excerpt: |
    job = self._connection.query(sentence, **kwargs)
    if factory == 'pandas':
        result = job.to_dataframe()
    elif factory == 'tuple': ...
    else:
        result = job.result()

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 251-282
  symbol: `bigquery.fetch`
  excerpt: |
    result = pandas_gbq.read_gbq(sentence, project_id=self._project_id, credentials=self.credentials,
        dialect="standard", use_bqstorage_api=True, **kwargs)

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 297-336
  symbol: `bigquery.write`
  excerpt: |
    async def write(self, data, table_id=None, dataset_id=None, use_streams=False, use_pandas=True,
                    use_schema=None, if_exists="append", **kwargs):
        ...
        elif if_exists == 'append':
            disposition = 'WRITE_APPEND',
        job_config = bq.LoadJobConfig(schema=use_schema, write_disposition=disposition)
        job = await self._thread_func(self._connection.load_table_from_dataframe, data, table, job_config=job_config, **kwargs)

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 371-393
  symbol: `bigquery.write`
  excerpt: |
    if use_streams:
        errors = await self._thread_func(self._connection.insert_rows_json, table, data, **kwargs)
    else:
        job = await self._thread_func(self._connection.load_table_from_json, data, table, job_config=job_config, **kwargs)
        await loop.run_in_executor(None, job.result)

- path: `.venv/lib/python3.12/site-packages/asyncdb/drivers/bigquery.py`
  lines: 1-24
  symbol: `bigquery`
  excerpt: |
    import aiofiles
    import pandas_gbq
    import pandas as pd
    import pyarrow
    from google.cloud import storage
    from google.cloud import bigquery as bq

## Notes

- asyncdb is the user's own repository (project memory: `/home/jesuslara/proyectos/asyncdb`, base `dev`), and
  core already depends on `asyncdb>=2.16.2` with `asyncdb[bigquery,...]` in the `db` extra
  (`packages/ai-parrot/pyproject.toml` L137, L242). Defects (a)–(e) are fixable upstream in one driver, which
  then benefits `BigQuerySource`, `handlers/bots.py`, `interfaces/database.py` and this feature at once.
  That is the reuse path the "Reuse first" convention prescribes; a parallel `BulkLoadWriter` in parrot would
  duplicate `write()`.
- What the driver cannot give even after fixes: `job.to_arrow()` passthrough and a load path from
  `pyarrow.Table` (Parquet buffer via `load_table_from_file`) — two small driver methods
  (`fetch_arrow`, `write(data=pa.Table)`).
- The trailing-comma tuple in (b) needs runtime confirmation: `LoadJobConfig(write_disposition=('WRITE_APPEND',))`
  may be serialized as a list and rejected by the API, or coerced. Not executed here (no credentials used).
- Because of (f), importing the driver pulls pandas/pyarrow/pandas_gbq — it must stay behind the lazy
  `"module:callable"` factories to respect the FEAT-540 import ceilings (FC-012).
- Path is outside the repository (site-packages); a citation probe must use an absolute/venv-relative path.
