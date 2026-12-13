---
kind: inline
jira_key: null
fetched_at: 2026-12-08T00:37:11Z
summary_oneline: Data Catalog — curated, persisted, PBAC-filtered list of datasets that DatasetManager, QuerysourceToolkit and DatabaseToolkit must go through
---

# Source — `/sdd-proposal data-catalog`

## Original request (owner, verbatim, 2026-12-07)

> El catálogo de datos, toolkits como querysource toolkit, database toolkit (que son referencias a tablas en
> schemas) o dataset manager, actualmente consumen "manualmente" registros tipados en sus declaraciones, mi idea
> es crear un data catalog, una lista "curada" de datos, llamese query-slugs, referencias de tablas o queries (en
> concordancia con los métodos que actualmente conoce dataset manager y en interoperancia con querysource y
> database toolkit) que se puedan organizar por tenant (epson, hisense, samsung ...), category (finance, HHRR),
> por data type (forms, surveys, stores, regions) o por producto (ai-parrot, fieldsync, etc) y a la que a su vez
> se puedan aplicar políticas de filtrado por PBAC (un empleado de epson solo puede ver registros del
> data-catalog de Epson), en este caso un agente de finanzas se simplificaría muchísimo, ya que con indicar
> "tienes acceso a la categoría finanzas", el data-catalog se filtraría a los tenants específicos y un empleado
> de epson solo podría preguntar por las finanzas de epson, además, facilita el mantemiento, una tabla en
> postgres reflejaría ese data-catalogo y agregar un nuevo dataset ya estaría al alcance de los agentes, no
> tendría que editar código en lo absoluto; pero además podemos incorporar visibilidad y nivel de
> confidencialidad de cada dataset, un dataset "confidencial" no es visible por un empleado que no tenga dicho
> permiso. Este Data-Catalog sería un atributo otorgable a los toolkits de base de datos. Su configuración
> vendría por un REST endpoint tipo CRUD para su gestión por los administradores y superusers y tal y cómo
> ocurre con DatasetManager, un nuevo data-catalog entry almacena los metadatos del mismo (refrescandose cada
> vez por un endpoint específico para re-consultar la metadata del mismo).

## Decisions taken with the owner during the brainstorm (2026-12-07 / 2026-12-08)

These are settled. The proposal records them; it does not reopen them.

1. **Hard cut.** `DatabaseToolkit` and `QuerysourceToolkit` operate only through a data catalog and must
   inherit the `PermissionContext`. No context means deny.
2. **Security, not discovery, in `DatabaseToolkit`.** The catalog limits `search_schema` and validates the SQL
   of `execute_query` against the allowed tables.
3. **Resources are filtered by categorization** (tenant, category, data type, product) in the catalog itself;
   PBAC covers confidentiality and exceptions. An agent's grant is a declarative filter, for example
   `data_catalog={"category": "finance"}`.
4. **Multi-tenancy is required.** Effective access is the intersection of the agent's grant, the session's
   programs and the confidentiality rule. Tenant is Navigator's `program_slug`. Extending `RequestScope` from
   one tenant to a set of tenants is planned as a separate, earlier feature.
5. **Global and per-tenant entries share one table.** `tenant` NULL is a global template run with the caller's
   tenant; a fixed `tenant` is exclusive to it. A tenant entry shadows a global one of the same name.
6. **Confidentiality is an ordered level** (`public < internal < confidential < restricted`), with clearance
   resolved by PBAC on groups.
7. **Callers without a session** (`parrot mcp-local querysource`, seed scripts, the schema plane) get the
   lowest clearance: only `public` entries. Global templates need a tenant declared in the server
   configuration. A migration flag `allow_uncataloged` (off by default, server configuration only, still
   limited by `programs`, every use logged) lets uncatalogued slugs through; a catalogued, non-public slug is
   always denied.
8. **Management.** REST CRUD for administrators and superusers, plus a per-entry metadata refresh endpoint.
   Credentials are referenced by a named connection, never stored as a DSN in the entry.

## Facts established in the brainstorm (to be re-verified by research)

- No PBAC reference exists in `packages/ai-parrot/src/parrot/bots/database` or in
  `packages/ai-parrot-tools/src/parrot_tools/querysource`; QuerySource has only the static `TenantGuard`.
- `AbstractToolkit` injects `_permission_context` into `_pre_execute` (`tools/toolkit.py`).
- `DatasourceSpec` (`tools/dataset_manager/config.py`) already models the entry kinds.
- The Metric Definition Registry (FEAT-756) is the closest template for a tenant-scoped Postgres registry.
- navigator-auth 0.29.0 `ResourceType` has `DATASET`, `SLUG`, `DATASOURCE`, `DRIVER`, `RAW_QUERY`; resources
  match by name pattern, not by attribute.
- Production code affected by the hard cut: `MetricsToolkit`, `NavigatorToolkit`,
  `knowledge/wiki/schema/graph_adapters.py`, `DatabaseAgent`.

## Open research topics

- `parrot/auth/system_account.py` and named connections (`handlers/connections.py`, `handlers/credentials.py`).
- Catalog cache invalidation across gunicorn workers.
- Relation to dataset contexts (FEAT-949).
- Package placement and the scope of the first delivery.
