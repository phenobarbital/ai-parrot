---
id: FEAT-1082
title: Incorporar queries de QuerySource al catálogo persistente de un agente
slug: agenttalk-catalog-query-slugs
type: feature
mode: enrichment
status: review
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-tools]
tags: [agenttalk, data-catalog, querysource, abac]
source:
  kind: inline
  jira_key: null
  fetched_at: 2026-12-22
  summary_oneline: Alta autorizada de query-slugs en el catálogo de un agente.
overall_confidence: medium
research_state: sdd/state/FEAT-1082/
created: 2026-12-23
updated: 2026-12-23
---

# FEAT-1082 — Incorporar queries al catálogo de un agente

## 0. Origen

> correcto, ahora un sdd-proposal para el follow-up, poder incorporarle via un metodo PATCH de AgentTalk (o un API REST especifica) queries al data-catalog por usuarios autorizados

El informe de Verizon aporta el caso de uso. Un usuario descubre las queries que alimentan sus KPIs y solicita que el agente pueda usarlas en futuras sesiones. La decisión de producto incluye expresamente el namespace público de QuerySource.

## 1. Recomendación

Crear **`PATCH /api/v1/agents/{agent_id}/data-catalog/query-slugs`**. La operación incorpora referencias persistentes para el agente y el tenant activos. El namespace identifica de dónde procede cada query. Incluso cuando la fuente pertenece a `public`, la asociación conserva el alcance del agente y tenant de destino.

El PATCH de chat ya interpreta `query_slugs` como configuración de sesión bajo `agent:chat`. El CRUD del catálogo administra entradas compartidas por tenant o globales. Una ruta específica permite expresar la nueva operación y mantener ambos contratos [F003–F008].

## 2. Evidencia del repositorio

| Superficie | Contrato observado | Evidencia |
|---|---|---|
| `AgentTalk.patch` y pruebas de perfiles | Seleccionan el contexto de la sesión y permiten repetir altas de slugs. | F001–F004 |
| `DataCatalogHandler` y `navigator.data_catalog` | La publicación global exige superusuario. La tabla identifica entradas por UUID, con unicidad del nombre dentro del tenant. | F005, F006 |
| `CatalogGrant.matches` y `DataCatalog.resolve` | La vista combina filtros del agente, alcance del lector, estado activo y nivel de confidencialidad. | F007, F008 |
| `LinkedSurfaceService` y `SlugCatalog.get_allowed` | Hay precedentes de autorización por fuente y de resolución independiente para definiciones públicas y de tenant. | F009, F010 |
| `listQuerySlugs` y `ParrotAuth.query` | El extractor del paso anterior entrega strings. La ruta usada por el SDK del informe tampoco identifica el namespace en el path. | F011, F012 |
| Almacenamiento | El commit `854c115a9d` del 17 de diciembre hizo que el handler utilizara el store compartido. | F013 |

## 3. Contrato propuesto

El host entrega la salida de `ParrotAgentTalk.listQuerySlugs()` a través de su transporte autenticado. La detección por sí sola no inicia la escritura [F011, F012].

```http
PATCH /api/v1/agents/verizon_analyst/data-catalog/query-slugs
Content-Type: application/json

{"query_slugs":["verizon_visits_analysis_html"]}
```

La primera alta devuelve `200` con `{"added":["verizon_visits_analysis_html"],"already_present":[]}`. En un reintento autorizado el slug aparece en `already_present`. Cada lista conserva el orden de entrada y contiene una sola aparición de cada fuente.

1. **Identidad.** Aceptar strings para el caso del SDK. Resolver cada slug mediante metadatos de QuerySource en el tenant activo y en `public`, aplicando la visibilidad del solicitante. Si hay dos candidatos autorizados, devolver `409` y admitir un reintento explícito, por ejemplo `{"query_slugs":[{"slug":"visits","namespace":"public"}]}`. El selector alternativo `tenant` significa el tenant de la sesión. Un selector explícito sólo consulta su namespace. Un candidato oculto no debe poder inferirse de la respuesta. Esta regla evita asociar un homónimo incorrecto [F009–F012].
2. **Autorización.** Resolver identidad, tenant activo y agente en el servidor. Exigir `agent:configure` sobre ese agente y, por cada fuente, permiso de lectura y una decisión ABAC explícita que autorice su incorporación al destino. La decisión incluye actor, tenant, agente y namespace de origen. Aplicarla también a las asociaciones existentes. Ante falta de sesión, devolver `401`; ante denegación sobre el agente, `403`. Un slug desconocido o ajeno al alcance del actor recibe el mismo error opaco. Si el evaluador está indisponible, fallar sin escribir. Esto evita convertir el acceso al chat o el conocimiento del slug en permisos de publicación [F003, F005, F009, F010].
3. **Persistencia y lectura.** Registrar la asociación por tenant de destino, agente e identidad canónica de la fuente. Reutilizar entradas elegibles conservando sus filtros y clasificación. Si la definición existe sólo en QuerySource, crear un descriptor privado del agente con metadatos fiables; rechazar el alta si no se puede clasificar o confinar. Integrar las asociaciones en la resolución efectiva del agente y volver a evaluar el acceso del lector en cada uso. Un alta nunca amplía el grant base de otros agentes. La asociación privada evita la publicación accidental que permitiría una fila compartida [F005–F010, F013].
4. **Integridad del lote.** Validar una lista acotada con esquema estricto. Rechazar SQL, overrides de conexión y atributos de seguridad enviados por el cliente. Comprobar el lote completo antes del commit, deduplicar por identidad canónica y proteger la unicidad ante escrituras concurrentes. Si dos fuentes tendrían el mismo nombre de dataset en el agente, devolver `409` sin sobrescribirlo. Tras el commit, actualizar la vista efectiva también en otros workers. Auditar actor, destino y resultado sin registrar SQL ni filas. Estas garantías evitan altas parciales y catálogos divergentes [F004–F008, F013].

### Criterios de aceptación para la spec

- El resultado del extractor de Verizon se puede enviar sin transformaciones. Una sesión nueva y otro worker ven el dataset tras el alta. Un reinicio conserva la asociación.
- Una fuente de `public` requiere permiso explícito. Un segundo agente o tenant con el mismo nombre de slug conserva su catálogo anterior.
- Dos homónimos visibles requieren selector. Una fuente privada inaccesible produce la misma respuesta observable que una inexistente.
- Una denegación dentro del lote revierte el lote completo. Dos solicitudes concurrentes o repetidas dejan una única asociación.
- Un lector con permisos distintos de los del editor sólo recibe su vista autorizada. Revocar su permiso impide usar la fuente aunque la asociación persista.
- Las pruebas existentes del PATCH de chat y la publicación administrativa continúan pasando [F003–F005].

Quedan para otras propuestas la eliminación de asociaciones, la publicación global, la edición de definiciones QuerySource y una interfaz administrativa.

## 4. Confianza

**Alta** en el contrato de sesión [F001–F004], el alcance del catálogo compartido [F005–F008], la identidad por fuente [F009, F010] y el formato que entrega el SDK [F011, F012]. **Media** en la integración de persistencia [F006–F008, F013]. La especificación deberá fijar el esquema de las asociaciones privadas y verificar que la invalidación funciona entre workers.

## 5. Decisión de alcance

**Resuelta.** Ante la pregunta sobre fuentes del namespace público, el usuario respondió «aceptar namespace publico». Aplican la autorización explícita por fuente y el alcance del agente y tenant de destino. El usuario aprobó la regla para homónimos: si el slug sin namespace tiene dos candidatos autorizados, el PATCH devuelve `409 Conflict` sin modificar el catálogo. El cliente puede reintentar indicando `public` o `tenant`.

## 6. Siguiente paso

`$sdd-spec agenttalk-catalog-query-slugs` para concretar persistencia, política ABAC, formato de errores e invalidación, y convertir los casos anteriores en pruebas de contrato.

## 7. Auditoría y procedencia

Propuesta elaborada con `sdd-proposal` en modo de enriquecimiento. Se completaron las seis consultas planificadas. La auditoría conserva el encargo original, los anclajes de código y la respuesta sobre el namespace público. [Estado](../state/FEAT-1082/state.json) · [Plan](../state/FEAT-1082/research_plan.json) · [Hallazgos](../state/FEAT-1082/findings/) · [Síntesis](../state/FEAT-1082/synthesis.json)
