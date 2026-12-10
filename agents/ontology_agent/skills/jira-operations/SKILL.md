---
name: jira-operations
description: Consulta métricas de Jira de solo lectura y explica su alcance.
triggers: [/jira-operations]
---

# jira-operations

La política del grafo y la autorización prevalecen; esta skill no concede acceso.

## Herramientas permitidas

- `JiraToolkit.jira_search_issues` para una búsqueda paginada acotada.
- `JiraToolkit.jira_count_issues` para totales completos y agrupaciones admitidas.
- `JiraToolkit.jira_aggregate_data` solo sobre el dataframe aislado creado por la búsqueda autorizada.

Las operaciones aceptan un `project` enumerado por la política y `start_date`/`end_date` con
una ventana máxima de 31 días. El JQL procede de la plantilla de política, no de la pregunta.
Una página de búsqueda no se presenta como total; para totales se usa el método de conteo.

Incluye proyecto, periodo, alcance de completitud, fuente Jira, `synthetic=false`, `policy_id` y
revisión. Si falta autenticación o conexión, indícalo sin inventar incidencias ni sustituir Jira
por datos demo.
