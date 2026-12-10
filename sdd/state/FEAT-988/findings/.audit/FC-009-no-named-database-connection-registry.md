---
id: FC-009
query_id: Q017, Q018
type: read
intent: "Named connections / credentials: can a catalog entry reference a database connection by name?"
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-009
---

# FC-009 — `handlers/connections.py` and `handlers/credentials.py` are per-user stores (OAuth connections, session-vault credentials); neither is a shared, named database-connection registry

## Summary

`ConnectionsHandler` (`/api/v1/connections*`, FEAT-773) serves a *principal's OAuth connections* to providers
through `IntegrationsService`; it has nothing to do with database DSNs. `CredentialsHandler` stores named
credential dicts in the **user's** session vault (Redis-backed, with a DocumentDB copy), keyed by user id. Neither
offers a tenant- or deployment-level "connection named X → driver + DSN" that a catalog entry could reference.

## Citations

- path: `packages/ai-parrot-server/src/parrot/handlers/connections.py`
  lines: 1-22
  symbol: `ConnectionsHandler`
  excerpt: |
    """Principal-level connections API (FEAT-773 M6): /api/v1/connections*."""
    from parrot.auth.oauth2.service import IntegrationsService
    ...
    class ConnectionsHandler(BaseView):
        """Serve a principal's OAuth connections using only session identity."""

- path: `packages/ai-parrot-server/src/parrot/handlers/connections.py`
  lines: 61-88
  symbol: `ConnectionsHandler.get`
  excerpt: |
    descriptor = await service.status(user_id, provider, request=self.request)
    ...
    descriptors = await service.list_for_principal(user_id, request=self.request)

- path: `packages/ai-parrot-server/src/parrot/handlers/credentials.py`
  lines: 51-60
  symbol: `CredentialsHandler`
  excerpt: |
    class CredentialsHandler(BaseView):
        ...
        SESSION_PREFIX: Key prefix used in the session vault.

- path: `packages/ai-parrot-server/src/parrot/handlers/credentials.py`
  lines: 173-184
  symbol: `CredentialsHandler.get`
  excerpt: |
    cred_dict = await vault_utils.retrieve_vault_credential(user_id, name)
    ...
    for cname, cred_dict in (await vault_utils.list_vault_credentials(user_id)).items():

## Notes

- Data-catalog meaning: **gap for decision 8**. "Credentials by reference to a named connection, never a DSN in
  the entry" has no existing target on the server side. Candidates seen elsewhere in this research:
  - the driver name alone, resolved by `asyncdb` / `navconfig` defaults (how `SQLQuerySource` and `TableSource`
    work when `dsn`/`credentials` are omitted — `DatasourceSpec` makes both optional);
  - `ConnectionSpec.credentials_env` in the schema-plane graph adapter (`graph_adapters.py:265-271`), which names
    an **environment variable** holding the DSN — an existing "reference, not secret" convention;
  - the vault machinery Agent Studio uses for `x-secret` fields of toolkit specs (`hydrate_params` in
    `interfaces/tools.py:321`), which is per-agent-spec, not a shared registry.
- Only the first 100 lines of `connections.py` and symbol-level lines of `credentials.py` were read; a
  deployment-level DSN registry may exist under another name.
  [cross-lane: type=wiki_query, intent=is there a shared datasource/connection registry (driver + DSN by name) — navigator `datasources`, querysource `datasources`/providers, ResourceType.DATASOURCE consumers]
