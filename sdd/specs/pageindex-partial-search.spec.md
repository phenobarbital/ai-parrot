---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [pageindex, partial-search, character-slices, paragraphs, citations]
docs:
  policy: required
  pages: [wiki/knowledge/pageindex-partial-search.md]
  api_modules: [parrot.knowledge.pageindex.partial, parrot.knowledge.pageindex.toolkit]
---

# Feature Specification: PageIndex Partial Search

**Feature ID**: FEAT-1028
**Date**: 2026-12-14
**Author**: Jesús Lara y Codex
**Status**: approved
**Target version**: siguiente entrega compatible de 3.x; sin cambio de versión en esta feature

## 1. Motivation & Business Requirements

### Problem Statement

Los usuarios y agentes necesitan obtener evidencia localizada en documentos largos: «tercer párrafo de la página 36 del libro X», varios fragmentos relevantes de un correo, o los caracteres `[125:300]` de una página/párrafo conocido. Devolver cuerpos completos consume contexto y obliga al LLM a localizar el dato después del retrieval. Cortar siempre el principio tampoco resuelve el problema.

PageIndex ya ofrece segmentos tipados, revisiones y lectores por páginas/segmentos. Faltan selección por ordinal exclusivo de párrafo, slices de caracteres como entrada pública y localización de evidencia léxica/semántica con procedencia exacta. `read_segments(start, end)` selecciona segmentos. El ordinal existente cuenta todos los bloques. BM25 limita el cuerpo indexado por nodo a 4.000 caracteres, y sus vectores representan nodos, no fragmentos con `char_range`.

Fuente autoritativa: `sdd/proposals/pageindex-partial-search.brainstorm.md`, opción B. Los 35 correos y libros PDF motivadores no se han inspeccionado; la validación determinista usa fixtures locales sintéticos.

### Goals

- G1: extraer página física/párrafo y slice estricto sin ejecutar búsqueda, embeddings ni LLM.
- G2: encontrar evidencia en todo el texto, incluida la cola de nodos largos, por términos distintos ponderados y por significado cuando hay embeddings.
- G3: devolver varios recortes estructurados, texto unido con `…`, presupuesto configurable y continuación explícita; conservar filas/encabezados.
- G4: citar cada fragmento final con rangos verificables y página correcta, aislando revisiones y ámbitos de biblioteca.
- G5: exponer el mismo comportamiento a Python y herramientas LLM, con activación opcional y defaults compatibles; reindexación explícita permitida.

### Non-Goals (explicitly out of scope)

- Deferred: `printed-page-labels` — requeriría buscar por numeración impresa; el usuario eligió página física.
- Deferred: `ocr-and-layout-reconstruction` — requeriría corpus escaneado o tablas no recuperables con la extracción actual.
- Deferred: `byte-range-storage` — justificar con mediciones que cargar revisiones completas limita la latencia o memoria; el objetivo actual es reducir la salida.
- Deferred: `paragraph-tree-rewrite` — justificar con navegación que requiera un nodo por párrafo; los segmentos ya ofrecen la unidad adecuada.
- Deferred: `generative-excerpt-rewriting` — no satisface extracción fiel; requeriría un producto de resumen distinto.
- No cambios de UI, endpoint HTTP específico, proveedor nuevo ni reindexación implícita durante búsqueda. No adaptar un backend externo desconocido de `char_range`.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:62e8e6e9e32559d03126e800a08a1dec7ac5f3465166aed1913b244aa75e2ff1 evaluation_digest=sha256:dd3ae0969959da1fb59eae090d824cda2b02ef7445abc72bab4e976e8d31e8f2 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Extender los segmentos existentes con un manifiesto de coordenadas canónicas y una proyección de ventanas de búsqueda. El árbol sigue dando identidad, ownership, filtros y contexto. La búsqueda de ventanas cubre todo el texto de los documentos elegibles y aporta candidatos aunque su nodo no aparezca en el top-k tradicional. Un extractor común resuelve slices conocidos y los rangos localizados por búsqueda.

Las decisiones resueltas del brainstorm son normativas: API Python y herramientas LLM; parámetro opcional; se permite reindexar. Página física desde 1 y párrafos locales desde 1; títulos/tablas aparte. Slice de caracteres desde 0, fin exclusivo, relativo a la página/párrafo; validación estricta con error explícito. Fragmentos estructurados más texto unido con `…`; presupuesto configurable y continuación explícita.

### Component Diagram

```mermaid
flowchart LR
  I[Importación / reindexación explícita] --> M[Texto canónico + mapa + ventanas]
  M --> T[WriteTransaction: revisión + manifiesto + referencias]
  T --> S[Snapshot del árbol]
  S --> E[extract: selección directa]
  S --> Q[partial search: ventanas léxicas y semánticas]
  Q --> B[Límites de tema / párrafo / tabla]
  B --> R[Presupuesto + rangos + citas]
  E --> R
  R --> P[API Python / PageIndex tools / Bookstore]
```

### Coordinate and persistence contract

1. **Representación.** `canonical_version="pageindex-text-v2"`. Para PDF, texto Markdown exacto por página producido por la extracción existente, incluidas páginas vacías. Para fuentes sin páginas, texto original de cada sección antes de segmentar; `unit_id="section:<primer seq>"`. Las páginas usan `unit_id="page:<N>"`. No se promete correspondencia con bytes del PDF o numeración impresa. No se concatenan segmentos antiguos para fingir páginas originales.
2. **Offsets.** Puntos de código Python, cero-based y semiabiertos. Conservar espacios y saltos del texto canónico. La normalización de tokens sirve exclusivamente para scoring; los spans guardados proceden del recorrido original de caracteres/líneas. Nunca resolver coordenadas con `str.find` sobre texto repetido. Una transformación existente como quitar `\r` se representa mediante piezas de mapa verificables.
3. **Párrafos.** Crear un ordinal público `paragraph` desde 1 por página sobre unidades de prosa. Excluir headings, tablas, listas, código, captions y separadores reconocidos. Conservar `Segment.ordinal`, `seq` y `SegmentAddress.label` antiguos. Un separador incrustado en un segmento antiguo puede producir varias unidades de prosa en el mapa sin renumerar ese segmento. No unir párrafos a través de páginas.
4. **Identidad.** Revisiones legacy conservan hash y formato. Nuevas importaciones con mapa usan `segmenter="v2"` y un hash de 16 hex sobre serialización canónica versionada que incluye textos, tipos, páginas, ordinals, secciones y unidades canónicas. No incluir fecha, flags de scan ni `doc_id` en ese hash. Así un cambio de página o espacios crea una revisión nueva; no sobrescribe la revisión v1. El `manifest_id` es SHA-256 completo de contenido/versión/modelo/ventanas/mapas, excluido su propio campo; no se confunde con `revision` o `generation`.
5. **Ubicación.** `<storage>/<tree>/segments/partial/<doc_id>.<manifest_id>.json`. El manifiesto contiene las unidades, piezas de mapa, límites estructurales, ventanas y, si está preparada, referencia a matriz semántica. Cada raíz documental del árbol guarda `partial_ref={revision, manifest_id}`. Una lectura toma referencias del snapshot, nunca el archivo más reciente por nombre. Los nombres se validan y las rutas deben permanecer bajo el almacén; no seguir symlinks que salgan de él.
6. **Publicación.** Preparar mapas y embeddings antes del bloqueo; `WriteTransaction.set_partial()` recibe el manifiesto ya construido. Bajo el bloqueo existente, verificar la generación, todos los rangos y artefactos referenciados, escribir/fsync artefactos, revisiones y manifiestos antes del cambio atómico de árbol. Un error deja activo el snapshot anterior. Artefactos huérfanos se limpian con el período de gracia existente. No introducir otro servicio de transacciones.
7. **Retención.** Extender `SegmentStore.mark_superseded`, `sweep_unreferenced` y `delete_tree` para manifiestos y matrices asociadas. Reiniciar antigüedad al dejar de estar referenciados, respetar el grace period y lectores del snapshot previo; borrar una matriz solo cuando ningún manifiesto retenido la referencia. Rename sigue moviendo el directorio del árbol. No añadir daemon de GC.
8. **Migración.** Imports nuevos y reindexación completa generan mapa; `index_partial(tree, doc_id)` reconstruye ventanas/embeddings a partir de unidades canónicas ya almacenadas. Si falta el texto canónico, devuelve `reindex_required` indicando reimportación completa. `index_segments` legacy no inventa páginas. La deduplicación de importación debe comprobar compatibilidad del manifiesto: si el flujo existente reutiliza un documento antiguo, informar `partial_ready=false` y la acción necesaria, sin declarar migración realizada ni duplicar el documento. Bookstore conserva su flujo de reindexación y política de escritura.
9. **Ediciones posteriores.** Un cuerpo manualmente editado puede divergir de los segmentos. Invalidar la elegibilidad parcial de ese documento en la misma transacción (`partial_ref` ausente y motivo `body_edited`); búsqueda parcial exige reindexar en lugar de citar texto anterior como contenido actualizado. Borrado/optimización actualizan ownership contra el snapshot: nunca devolver ventanas de nodos eliminados o spans no autorizados. Optimizar no cambia texto ni mapas.

### Search and excerpt contract

- Ventanas persistidas de hasta 1.200 caracteres por bloque estructural, con solape de 200 en bloques largos; cubrir cada carácter elegible al menos una vez, sin saltarse el final. No modificar el texto ni cortar resultados por esos límites internos. Los límites son constantes de formato v1 del índice; cambiarlos invalida el manifiesto.
- Tokenización Unicode con `re.finditer(r"\w+", text)` y `casefold()` de cada token; conservar span original. No eliminar stopwords inglesas por defecto. Puntuar cobertura de términos **distintos**, `sum(log(1+(D+1)/(df(t)+1)))`, donde D es el número de documentos elegibles y df la frecuencia documental. BM25 existente sobre las ventanas desempata; otra repetición del mismo término no aumenta la cobertura. Usar corpus filtrado, no estadísticas de otros scopes.
- Embeddings: una fila por ventana con ID y rango verificables; reutilizar el `embed_fn`, modelo, dimensión y caché existentes. Matrices nuevas separadas de las de nodos: `embeddings/fragments/<matrix_id>.npy` y `<matrix_id>.json`. `matrix_id` incluye modelo, dimensión, versión canónica y digest de ventanas. Metadata incluye orden exacto y checksum de matriz. Validar forma, finitud, checksum y coincidencia de IDs; usar carga sin pickle.
- El import/indexado explícito prepara embeddings si la configuración vectorial está habilitada. La búsqueda solo embebe la consulta; jamás crea embeddings documentales ni escribe índices. Sin proveedor configurado, indicar `semantic_status="not_configured"` y usar léxico. Con proveedor configurado pero matriz ausente/obsoleta, `semantic_status="unavailable"`, diagnóstico y resultado léxico verificable; no reutilizar posiciones de otra matriz. Fallo de consulta semántica: `semantic_status="failed"` y degradación explícita.
- Ranking semántico por coseno, solo scores positivos; cero/no finito no es evidencia. Combinar listas léxica y semántica con RRF `k=60`, empate por `doc_id, unit_id, start`. Los candidatos del árbol añaden contexto/reordenación, pero no filtran fuera las ventanas. Respetar `use_bm25` y configuración vectorial; no activar un LLM con `partial=True`. Si ninguna señal habilitada puede localizar evidencia, error `no_localization_signal`.
- Resolver ownership antes de ranking y antes de emitir: categorías AND, metadata exacta y scope tal como las APIs existentes. Expansión no puede salir del conjunto de segmentos elegibles, aunque exista una sección mayor. Los nodos sin mapa en el ámbito solicitado causan `reindex_required` con doc_ids afectados; nunca excluirlos silenciosamente ni buscar solo sus resúmenes.
- Desde un hit, expandir a sección entre separadores temáticos si cabe. Si supera presupuesto, reducir a párrafos completos; un párrafo gigante puede reducirse a frases completas con final `.`, `?` o `!` seguido de espacio/fin, sin cortar números decimales. Si no hay límite seguro, tratarlo como unidad atómica y comunicar presupuesto insuficiente.
- Reconocer `---` como línea separadora de prosa solo fuera de fences, frontmatter inicial, tablas y headings Setext. La tabla se reconoce por fila de encabezado seguida de fila de alineación válida; conservar filas completas y encabezado. Los encabezados añadidos son spans separados `role="table_header"`. Una tabla aplanada o sin encabezado identificable no recibe uno inventado: emitir unidad original o `structure_unavailable` cuando no cabe.
- Fusionar rangos solapados/adyacentes de la misma unidad y mismo contexto, sin unir a través de contenido omitido o distintos permisos. Seleccionar varias menciones por score y presentar sus fragmentos en orden documental dentro de cada pasaje. `…` es presentación, nunca un span fuente. Un fragmento que cruza página se descompone en spans/citas por página.

### Budget, continuation and errors

Valores iniciales de API: `max_chars=12000` por respuesta, `max_passage_chars=4000` por nodo/pasaje y `max_fragments=3` por pasaje. Son decisiones iniciales de esta spec, no resultados de benchmark; el ajuste con corpus real sigue abierto. El techo de servidor es el `read_max_chars` existente; no elevarlo implícitamente. Valores no enteros, booleanos, cero/negativos o superiores al techo se rechazan con `invalid_budget` y límites válidos. No heredar el mínimo legacy de 500 caracteres.

El presupuesto mide `len(rendered_text)` incluyendo encabezados repetidos, citas y `…`. `source_chars` cuenta evidencia entregada, con repeticiones; `rendered_chars` mide presentación; `payload_chars` mide la serialización JSON compacta con `ensure_ascii=False`, excluyendo el propio campo contador, y permite observar duplicación sin confundirla con límite de tokens. No se promete limitar tokens mediante caracteres.

Para un slice explícito, devolverlo entero o `budget_too_small` con `required_chars` y `server_limit`: nunca cambiar `[start:end]`. Una página completa sin límites puede continuar por bloques completos. Si una sola unidad mínima no cabe, mismo error; ninguna respuesta promete continuación que jamás avanza. Las búsquedas pueden devolver pasajes anteriores y un cursor antes de la unidad que no cabe; exponer también el mínimo de presupuesto para esa unidad.

Cursores propios, prefijo `ps1:`, JSON URL-safe acotado a 8 KiB. Incluyen generación, doc/revision/manifiesto(s), digest de consulta/selección/filtros, configuración de ranking, lista ordenada de IDs/rangos seleccionados resumida por digest, siguiente posición y presupuesto usado. Nunca contienen rutas ni texto. Recalcular y validar selección desde el snapshot; el cursor es dato no confiable, no autorización. Rechazar manipulación, cambio de scope/query/rango/configuración o generación. Se permite aumentar el presupuesto al continuar; reducirlo requiere reiniciar. No aceptar cursores legacy en `extract` o búsqueda parcial.

Cada resultado de búsqueda parcial contiene el mismo `response_cursor` de continuación global; cuando no quedan resultados, `null`. `next_cursor` dentro de extracción corresponde solo a su selección. Las llamadas de búsqueda con cursor repiten los mismos argumentos salvo aumento de presupuesto. `retrieve` conserva retorno `str` y añade una línea de continuación si procede; quien necesite estructura usa `search` o `extract`.

`PartialSearchError(ValueError)` tiene `code` y `details` serializables. Códigos cerrados: `invalid_selection`, `invalid_range`, `invalid_budget`, `page_not_found`, `paragraph_not_found`, `reindex_required`, `source_map_mismatch`, `revision_mismatch`, `manifest_unavailable`, `cursor_mismatch`, `budget_too_small`, `structure_unavailable`, `no_localization_signal`. Mensaje inicia con el código para que sobreviva a los wrappers de herramienta existentes; `details` incluye únicamente IDs y límites pertinentes, sin rutas privadas. No atrapar errores de permisos o persistencia para convertirlos en éxito vacío.

### Data Models

Todos los modelos nuevos residen en `pageindex/partial.py` (rutas completas en §6), son Pydantic v2, rechazan extras y validan enteros estrictos. No son símbolos existentes.

| Modelo | Campos y contrato |
|---|---|
| `SourceSpan` | `seq:int, unit_start:int, unit_end:int, segment_start:int, segment_end:int`; longitudes iguales y slices idénticos; intervalos no negativos |
| `StructuralBlock` | `kind:str` de tipos existentes más `separator`; `start:int, end:int, paragraph:int\|None, header_ranges:list[tuple[int,int]]`; rangos de unidad; ordinals de prosa contiguos |
| `CanonicalUnit` | `unit_id:str, page:int\|None, section:list[str]\|None, text:str, spans:list[SourceSpan], blocks:list[StructuralBlock]`; identidad única y orden documental |
| `FragmentWindow` | `window_id:str, unit_id:str, start:int, end:int`; ID hash del contenido/rango/versionado, rango no vacío |
| `OffsetManifest` | `schema_version:Literal[1], canonical_version:Literal["pageindex-text-v2"], doc_id:str, revision:str, manifest_id:str, units:list[CanonicalUnit], windows:list[FragmentWindow], matrix_id:str\|None, embedding_model:str\|None, embedding_dimension:int\|None`; IDs consistentes y sin campos temporales |
| `ExtractSelection` | `page:int\|None, paragraph:int\|None, seq:int\|None, start:int\|None, end:int\|None`; exactamente una de page/seq; paragraph requiere page; ambos límites o ninguno; `0<=start<=end<=longitud` |
| `PartialOptions` | `max_chars:int=12000, max_passage_chars:int=4000, max_fragments:int=3`; validación frente al techo en borde de API |
| `FragmentHit` | `doc_id:str, manifest_id:str, window_id:str, score:float, signals:list[str]`; únicamente señales `lexical`, `semantic` |
| `Excerpt` | `text:str, unit_id:str, start:int, end:int, page:int\|None, paragraph:int\|None, role:Literal["evidence","table_header"], reads:list[SegmentRead], citations:list[Citation], citation_urls:list[str\|None]`; texto exactamente canónico, citas solo para rangos leídos; URLs en el mismo orden y cantidad que citas |
| `PartialResult` | `tree_name:str, doc_id:str, revision:str, manifest_id:str, generation:int, canonical_version:str, unit_length:int\|None, paragraph_count:int\|None, excerpts:list[Excerpt], text:str, rendered_text:str, framed:str, truncated:bool, next_cursor:str\|None, source_chars:int, rendered_chars:int, payload_chars:int, diagnostics:list[str]`; extracción exacta permite texto vacío |

La respuesta parcial de `search` sigue siendo `list[dict[str,Any]]` y conserva `node_id,title,summary,score,source`; añade `partial` (dump de `PartialResult`), `semantic_status`, `response_cursor` y `required_chars` opcional. `partial.text` une los recortes con `…`; cada `Excerpt.text` conserva el original. `extract.text` con límites explícitos es exactamente el slice. `rendered_text` añade citas y etiquetas, y `framed` es la representación segura. El resultado `str` de `retrieve` usa `rendered_text` sin aplicar luego el truncador legacy.

### Citations and integration points

Registrar `SegmentRead` de cada span realmente entregado en un `ReadLedger` local antes de construir citas. Verificar por rango exacto, no por primera coincidencia textual; el validador de citas del LLM actual sigue funcionando para lecturas tradicionales. Whitespace canónico entre segmentos puede devolverse en un slice, pero no crea una cita falsa. Los flags se propagan y `frame_segments` mantiene las defensas existentes; texto no mapeado solo puede ser whitespace o separadores estructurales conocidos y se enmarca como dato.

Construir las nuevas citas desde spans finales y páginas del mapa v2; la etiqueta del resultado puede usar `paragraph`, conservando `Citation.ordinal` legacy. URL opcional se toma de `metadata.source_url` en raíz documental del snapshot, solo HTTP(S) sin credenciales; reemplazar el fragmento URL con `page=N` mediante `urllib.parse`. Sin URL válida, devolver cita textual y `url=null`; no convertir una ruta local a enlace público.

| Existing Component | Integration Type | Notes |
|---|---|---|
| Segmentos + `SegmentStore` | extends | Mapa adicional; lectores y direcciones antiguas intactos |
| `WriteTransaction` | extends | Artefactos referenciados completos antes del swap |
| `HybridPageIndexSearch`, `NodeEmbeddingStore` | extends | Ranking de ventanas y caché separados de nodos |
| `ReadLedger`, `Citation`, framing | reuses | Evidencia verificable; sin registrar texto no entregado |
| `PageIndexToolkit` | extends | Extracción, indexación explícita y parámetro parcial |
| `Bookstore`, `BookstoreToolkit`, `LibraryPageIndexToolkit` | extends | Resolver libro/scope una vez y propagar contrato completo |

### New Public Interfaces

Firmas exhaustivas por módulo en §3. La extracción se expone como `pageindex_extract` y `bookstore_extract`. `pageindex_index_partial` es una operación de escritura, sometida a las mismas políticas que `index_segments`. No se añade al BookstoreToolkit de solo lectura. `pageindex_search`, `pageindex_retrieve` y `bookstore_search_book` reciben opciones de modo parcial. `partial=False` no cambia tipo de retorno, scoring, texto ni errores de llamadas anteriores y rechaza cursores parciales.

## 3. Module Breakdown

#### Necessity Ladder

R1: todos los módulos sirven metas explícitas. R2: segmentos, publication, embeddings, ledger y fachadas cubren parte del trabajo, no el contrato nuevo. R3: stdlib cubre hashing, tokens, URL y slices, pero no la procedencia persistida. R4: no hay índice de offsets en el stack. R5: bm25s/numpy/Pydantic cubren ranking y validación primitiva, no mapas, selección ni migración. R6: ningún módulo completo cabe en una sola modificación. Por ello el código restante es R7; no se atribuye a R2 el código que todavía hay que escribir.

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Coordenadas y contratos | R7 | `segments.py:150`, `:231`; ausencia N1 | G1, G4; AC1–4 | modelos, parser con spans, manifiesto | ~320 |
| M2: Persistencia/publicación | R7 | `segment_store.py:65`, `generation.py:176`; ausencia N2 | G4–5; AC5–7 | guardar/cargar/retener mapas y staging | ~220 |
| M3: Localización de fragmentos | R7 | `hybrid_search.py:198`, `embedding_store.py:264`; ausencia N3 | G2; AC8–11 | ventanas, ranking, matriz de fragmentos | ~260 |
| M4: Extracción, recortes y citas | R7 | `read_ledger.py:69`, `citations.py:47`; ausencia N4 | G1, G3–4; AC1–4, AC12–16 | selección, presupuestos, cursores y render | ~300 |
| M5: API e integración de bibliotecas | R7 | `toolkit.py:1818`, `bookstore/library.py:777`; ausencia N5 | G5; AC17–20 | wiring, flags, validación de bordes | ~240 |
| M6: Documentación | R7 | plantilla/wiki existentes; ausencia N6 | G5; AC21 | página y ejemplos de API | ~0 código |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 5 · est. new LOC 1340.

Las rutas abreviadas de esta tabla se expanden en §6. Las estimaciones excluyen tests y documentación. Un exceso cercano a 2× requiere explicar la causa; no autoriza a eliminar validación. No añadir archivos, símbolos públicos ni dependencias fuera del contrato sin actualizar la spec.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | modelos y formato decididos | parser y mapas requieren revisión de invariantes sobre fuentes |
| M2 | no | rutas, staging y errores fijados | publicación concurrente y GC requieren evidencia de atomicidad |
| M3 | no | scoring, ventanas y formatos fijados | verificar coherencia de matrices, filtros y snapshots |
| M4 | no | selección, límites y errores fijados | decisiones locales deben preservar exactitud y progreso |
| M5 | yes | firmas siguientes, wrappers y políticas existentes | — |
| M6 | yes | página y ejemplos fijados; sin código | — |

### Module 1: Coordenadas canónicas y modelos

- **Path:** crear `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py`; modificar `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py`.
- **Responsibility:** modelos de §2, `PartialSearchError`, parser con coordenadas, construcción/versionado del mapa. Mantener el comportamiento de `split_blocks` como proyección del mismo recorrido; no duplicar dos parsers divergentes.
- **Depends on:** tipos de segmentos existentes.
- **Interface Skeleton:**

```python
# NEW in partial.py. Model field contracts are fully specified in §2.
class SourceSpan(BaseModel):
    """Strict equal-length source/segment ranges; reject slices that do not match verbatim."""
class StructuralBlock(BaseModel):
    """Validated structural range and optional prose ordinal/header source ranges."""
class CanonicalUnit(BaseModel):
    """One physical page or unpaged section, with exact text and validated source mappings."""
class FragmentWindow(BaseModel):
    """Non-empty canonical range with a versioned identity for lexical and semantic ranking."""
class OffsetManifest(BaseModel):
    """Immutable validated coordinate/index artifact; reject stale hashes and inconsistent references."""
class ExtractSelection(BaseModel):
    """Strict exclusive page/segment selector and optional half-open character slice."""
class PartialOptions(BaseModel):
    """Strict positive budgets; server ceilings are checked before reading or provider calls."""
class FragmentHit(BaseModel):
    """Finite ranking score and verified window identity, never an inferred character location."""
class Excerpt(BaseModel):
    """Verbatim source range with only delivered reads and validated citations/URLs."""
class PartialResult(BaseModel):
    """Snapshot-bound extraction with explicit rendering, counts, errors and continuation state."""

class PartialSearchError(ValueError):
    """Stable code/details for invalid input or unavailable trustworthy evidence."""
    def __init__(self, code: str, details: dict[str, Any]) -> None:
        """Reject unknown codes; include no private paths or source text in details."""

def canonical_revision_id(segments: Sequence[Segment], units: Sequence[CanonicalUnit]) -> str:
    """Hash the versioned content AND coordinate layout; never rewrite a v1 revision."""

def build_offset_manifest(revision: DocumentRevision, units: list[CanonicalUnit]) -> OffsetManifest:
    """Validate complete source coverage and exact mappings; raise source_map_mismatch on mismatch."""

# NEW in segments.py; existing split_blocks verified: segments.py:150.
def split_blocks_with_spans(markdown: str) -> list[tuple[SegmentKind, str, Optional[int], list[tuple[int, int, int, int]]]]:
    """Return existing blocks plus original-start/end and block-start/end map pieces; preserve text."""
```

Los diez modelos de §2 son interfaces públicas de M1 con docstrings que indiquen unidades, formato y validación; no hay otros modelos públicos. `build_offset_manifest` valida límites/ordinals; preparar unidades desde páginas/secciones usa helpers privados de `partial.py`, sin nuevo framework de conversión. Los esqueletos públicos usan `StrictInt` de Pydantic para los parámetros numéricos **nuevos**: se rechaza coerción antes de que el wrapper de herramienta pueda convertir un booleano/string en entero; los parámetros legacy conservan sus anotaciones.

Para selección por `seq`, los offsets son relativos a `Segment.text` de ese segmento; para página/párrafo son relativos a la unidad/párrafo canónico. La respuesta declara la unidad y su longitud. El selector no acepta `seq` junto a `page` o `paragraph`.

### Module 2: Artefactos y publicación coherente

- **Path:** modificar `pageindex/segment_store.py`, `generation.py`, `toolkit.py` (prefijo de fuente en §6).
- **Responsibility:** almacenar manifiestos, preparar importación y `index_partial`, enlazar revisión/manifiesto al árbol, invalidación por edición y GC. Leer fuentes originales capturadas por importación; la ruta PDF recibe `_pages` antes de descartarlas. Markdown/ebook/contenido usa textos de sección capturados antes de segmentar, sin prometer recuperar contenido descartado por loaders anteriores.
- **Depends on:** M1; artefactos semánticos M3 cuando estén habilitados. La preparación llama ranking/build fuera del bloqueo; publicar no llama proveedores.
- **Interface Skeleton:**

```python
# additions to SegmentStore; verified: segment_store.py:25, :65, :146.
def save_partial(self, tree_name: str, manifest: OffsetManifest) -> Path:
    """Write immutable validated manifest atomically; reject bad paths, mismatches and collisions."""
def load_partial(self, tree_name: str, doc_id: str, manifest_id: str) -> Optional[OffsetManifest]:
    """Return the exact validated manifest or None; never substitute a current revision."""

# addition to WriteTransaction; verified: generation.py:116, :176, :221.
def set_partial(self, manifest: OffsetManifest) -> None:
    """Stage manifest/reference for its matching revision; publication verifies artifacts before swap."""

# additions to PageIndexToolkit; verified: toolkit.py:1527 and :2598.
async def index_partial(self, tree_name: str, doc_id: str) -> dict[str, Any]:
    """Authorized explicit rebuild from canonical units; reindex_required if absent, no implicit source reads."""
```

`index_partial` retorna `{tree_name,doc_id,revision,manifest_id,generation,windows,semantic_status}`. `set_partial` fija referencia en todas las raíces del mismo documento, sin alterar IDs. Extender los métodos existentes de lifecycle mediante helpers privados, sin métodos genéricos nuevos. Si un hash existente tiene bytes incompatibles, abortar; no reemplazar por conveniencia.

### Module 3: Índice y ranking de ventanas

- **Path:** modificar `pageindex/hybrid_search.py`, `embedding_store.py`; ventanas/modelos en `partial.py` M1.
- **Responsibility:** cobertura completa, proyección BM25 en memoria desde ventanas persistidas, términos distintos, matrices semánticas e IDs exactos.
- **Depends on:** M1. No depende del top-k tradicional de nodos.
- **Interface Skeleton:**

```python
# additions to NodeEmbeddingStore; verified: embedding_store.py:47, :264.
def build_fragment_matrix(self, tree_name: str, manifest: OffsetManifest,
                          embed_fn: Callable[[list[str]], np.ndarray]) -> str:
    """Persist immutable finite vectors/order/checksum; return matrix_id, reject inconsistent data."""
def load_fragment_matrix(self, tree_name: str, matrix_id: str) -> Optional[tuple[np.ndarray, list[str]]]:
    """Load matching validated matrix without pickle; bad identity/checksum is an explicit error."""

# addition to HybridPageIndexSearch; verified: hybrid_search.py:58, :198, :230.
async def search_fragments(self, query: str, manifests: Sequence[OffsetManifest], *,
                           eligible_seqs: dict[str, set[int]], top_k: int,
                           use_bm25: bool = True, use_vec: bool = True) -> tuple[list[FragmentHit], str]:
    """Rank only eligible spans; return hits plus semantic_status; never write indexes or truncate corpus."""
```

`eligible_seqs` se indexa por `manifest_id`, no por doc_id sin revisión. La matriz retorna IDs de ventana, nunca node_ids. CPU intensiva del nuevo recorrido se ejecuta en procesos conforme a convenciones; I/O/proveedor síncrono a través de adaptadores existentes sin bloquear el loop. No introducir un nuevo proveedor ni modificar `clients/base.py`.

### Module 4: Extracción y presentación fiel

- **Path:** `pageindex/partial.py` (mismo archivo creado por M1).
- **Responsibility:** extracción directa, expansión estructural, presupuesto, cursores, composición de resultados y citas. Reusar ledger/framing sin modificar sus contratos.
- **Depends on:** M1 y tipos existentes `SegmentRead`, `ReadLedger`, `Citation`. Recibe hits de M3 como datos; no llama al motor de búsqueda.
- **Interface Skeleton:**

```python
def extract_range(manifest: OffsetManifest, revision: DocumentRevision,
                  selection: ExtractSelection, *, tree_name: str, generation: int,
                  options: PartialOptions, cursor: Optional[str] = None) -> PartialResult:
    """Return exact canonical slice or whole-unit continuation; validate revision, range and budget strictly."""

def select_excerpts(manifest: OffsetManifest, revision: DocumentRevision,
                    hits: Sequence[FragmentHit], *, tree_name: str, generation: int,
                    eligible_seqs: set[int], options: PartialOptions,
                    cursor: Optional[str] = None) -> PartialResult:
    """Expand within eligible evidence, preserve rows/headers, cite only delivered ranges; reject stale cursors."""
```

Helpers privados manejan cursor global entre pasajes y URL; no API pública de plugins. No reutilizar `clip_read_result` para un slice exacto: puede partirlo. Ningún LLM generativo participa en estas funciones. Los resultados incluyen errores de unidad demasiado grande y no confunden framing con texto canónico.

### Module 5: Interfaces Python, LLM y Bookstore

- **Path:** modificar `pageindex/toolkit.py`, `bookstore/library.py`, `bookstore/toolkit.py`, `bookstore/pageindex.py`.
- **Responsibility:** una ruta común de extracción y búsqueda parcial, resolución de identidad, validación de parámetros y exposición de herramientas.
- **Depends on:** M2, M3, M4. Reutiliza contratos de M1.
- **Interface Skeleton:**

```python
# PageIndexToolkit: existing search/retrieve verified: toolkit.py:1818, :1891.
async def extract(self, tree_name: str, doc_id: str, *, page: Optional[StrictInt] = None,
                  paragraph: Optional[StrictInt] = None, seq: Optional[StrictInt] = None,
                  start: Optional[StrictInt] = None, end: Optional[StrictInt] = None,
                  max_chars: StrictInt = 12000, cursor: Optional[str] = None,
                  expected_revision: Optional[str] = None,
                  expected_manifest: Optional[str] = None) -> dict[str, Any]:
    """Resolve one snapshot and strictly extract known coordinates without ranking or provider calls."""

async def search(self, tree_name: str, query: str, top_k: int = 10,
                 use_bm25: bool = True, use_llm_walk: Optional[bool] = None,
                 rerank: bool = False, categories: Optional[list[str]] = None,
                 metadata_filter: Optional[dict[str, Any]] = None, *, partial: bool = False,
                 max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
                 max_fragments: StrictInt = 3, cursor: Optional[str] = None) -> list[dict[str, Any]]:
    """Preserve legacy path by default; partial path validates filters/snapshot and global rendered budget."""

async def retrieve(self, tree_name: str, query: str, top_k: int = 5, *, partial: bool = False,
                   max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
                   max_fragments: StrictInt = 3, cursor: Optional[str] = None) -> str:
    """Return legacy text or partial rendered text with per-span citations and explicit continuation."""

# Bookstore and BookstoreToolkit: verified library.py:777, :1470; bookstore/toolkit.py:135, :201.
async def extract(self, book_id: str, *, page: Optional[StrictInt] = None,
                  paragraph: Optional[StrictInt] = None, seq: Optional[StrictInt] = None,
                  start: Optional[StrictInt] = None, end: Optional[StrictInt] = None,
                  max_chars: StrictInt = 12000, cursor: Optional[str] = None,
                  expected_revision: Optional[str] = None,
                  expected_manifest: Optional[str] = None) -> dict[str, Any]:
    """Resolve book/scope then delegate; preserve error code/details and add book identity."""
async def search_book(self, book_id: str, query: str, top_k: int = 8, *, partial: bool = False,
                      max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
                      max_fragments: StrictInt = 3, cursor: Optional[str] = None) -> list[dict[str, Any]]:
    """Delegate partial options with identical scope, filters, budgets and source citations."""
```

`LibraryPageIndexToolkit` expone las mismas firmas exactas de `PageIndexToolkit.extract/search/retrieve/index_partial` mediante su patrón actual de delegación; añadir `extract` a `_READ_DELEGATES`, `index_partial` a `_WRITE_DELEGATES`. Su `retrieve` parcial debe delegar, no reconstruir cuerpos completos por su cuenta. `BookstoreToolkit.read_tools` añade `extract`; `PageIndexToolkit.write_tools` añade `pageindex_index_partial`, con `_authorize_write` incluso para llamadas directas Python. No incluir la nueva lectura entre herramientas dependientes de LLM.

Ampliar `list_documents` y `outline` con `partial_ready`, identidad canónica, longitudes de unidades y conteos de párrafos para planificar ranges sin descargar texto. Son campos aditivos; no reemplazar tamaños legacy. Los errores parciales conservan atributos al pasar Bookstore, o un objeto equivalente serializable explícitamente documentado; nunca convertirlos a éxito.

### Module 6: Documentación

- **Path:** crear `wiki/knowledge/pageindex-partial-search.md`.
- **Responsibility:** ejemplos de página 36/párrafo 3/slice `[125:300]`, parámetros, campos/costos, migración, errores, cursores, citas y diferencias frente a `read_segments`.
- **Depends on:** contratos M1–M5, sin importación de código.
- **Interface Skeleton:** no símbolos Python; página con frontmatter `title` y `summary`, enlaces a las páginas de segmentos y generación, ejemplos usando exclusivamente firmas de §3.

## 4. Test Specification

### Unit Tests

Los nombres son escenarios propuestos, no tests ya existentes. Archivos nuevos en §6. No añadir tests que solo reafirmen Pydantic o slices de Python; probar invariantes del código nuevo y errores entre capas.

| Test / comportamiento | Module | Description |
|---|---|---|
| `test_page_paragraph_mapping` | M1 | página 36 con título, lista y tabla anteriores: ordinal 3 apunta al tercer párrafo de prosa |
| `test_canonical_span_roundtrip` | M1 | CRLF, emoji, marcas combinadas, duplicados y espacios: cada pieza reproduce exactamente ambos textos |
| `test_layout_changes_revision` | M1 | mismo texto con páginas/espacios distintos produce identidad v2 distinta; cálculo v1 intacto |
| `test_publication_failure_keeps_snapshot` | M2 | fallo en matriz/manifiesto/fsync/stale generation deja árbol anterior completo |
| `test_manifest_retention_and_paths` | M2 | snapshot anterior durante gracia; GC posterior; rechazo de traversal, symlink exterior y colisión de hash |
| `test_partial_index_lifecycle` | M2 | ausencia canónica exige reindexación; mismo input idempotente; edit invalida; delete/rename/optimize mantienen referencias coherentes |
| `test_tail_hit_and_distinct_terms` | M3 | evidencia tras carácter 4.000; varios términos raros vencen repetición de uno frecuente; ningún tramo del documento queda fuera |
| `test_semantic_window_provenance` | M3 | embedding fake local con paráfrasis sin tokens compartidos; resultado vuelve al rango correcto |
| `test_matrix_identity_and_degradation` | M3 | orden/modelo/dimensión/checksum inválidos no generan citas; ausencia/fallo semántico declarados y ruta léxica válida |
| `test_exact_slice_strict_errors` | M4 | `[125:300]`, `[0:0]`, final exacto, límites negativos/invertidos/fuera de rango, booleanos y strings; ninguna expansión |
| `test_structural_boundaries` | M4 | dos menciones, separadores verdaderos y falsos en frontmatter/fences/Setext/tablas, párrafo largo sin límite seguro |
| `test_table_header_provenance` | M4 | fila completa y encabezado con rangos distintos; tabla aplanada no recibe estructura inventada |
| `test_budget_and_cursor_progress` | M4 | suma renderizada acotada; encabezados/etiquetas cuentan; cursor progresa, acepta aumento, rechaza selección/revisión alterada |
| `test_exact_citations_after_clipping` | M4 | ocurrencias idénticas y páginas distintas; solo evidencia final en ledger, URL por página y sin credenciales |
| `test_tool_schema_and_error_fidelity` | M5 | API/herramienta mismos límites y errores; `extract` visible sin LLM, indexación oculta/denegada en read-only |

### Integration Tests

| Test | Description |
|---|---|
| `test_import_extract_search_pipeline` | importación de PDF local sintético, mapa, lectura de párrafo/slice, búsqueda parcial y reanudación; sin red |
| `test_python_tool_facade_parity` | PageIndex, herramientas y fachadas Bookstore devuelven mismos spans; `retrieve` parcial no carga cuerpos completos |
| `test_filtered_expansion_no_scope_leak` | libros homónimos en scopes distintos, categorías y ownership parcial: nunca aparece texto de segmentos no elegibles |
| `test_reindex_and_manual_edit_visibility` | lectura fijada mientras se publica; cursor antiguo rechazado; edición no devuelve evidencia obsoleta como actual |
| `test_legacy_default_unchanged` | resultados por defecto, firmas posicionales y lectores legacy se mantienen; nuevo contrato exige activación explícita |
| `test_output_reduction_with_complete_evidence` | correos sintéticos largos con dos spans esperados: recupera ambos bajo presupuesto y devuelve menos caracteres que el cuerpo completo |

### Validation Contract

```yaml
tests:
  - packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py
  - packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_segments.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_generation_integration.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_embedding_store.py
  - packages/ai-parrot/tests/knowledge/pageindex/test_citations.py
  - packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py
markers: none
```

Los seis primeros archivos se crean con esta feature; los restantes son regresiones existentes. En worktree, activar la `.venv` compartida y usar `PYTHONPATH=packages/ai-parrot/src`; no `uv sync`. Logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120), ruff y los operands indicados antes de completar implementación. Esta spec no declara una ejecución E2E externa ni tests de proveedores reales.

### Test Data / Fixtures

Fixtures inline en los archivos nuevos: PDF temporal con páginas vacías y tablas construido con PyMuPDF ya declarado; 35 correos sintéticos deterministas de múltiples temas; Unicode/repeticiones; vectores fake con ranking conocido; fallo inyectado de escritura y publicación concurrente. Sin archivos PDF/correos privados en Git y sin proveedor real en los checks obligatorios. El corpus real es evaluación adicional pendiente, no sustituto de estos tests.

## 5. Acceptance Criteria

- [ ] AC1: página física 36/párrafo 3 selecciona prosa local desde 1, excluyendo títulos/tablas/listas/código/separadores, sin renumerar direcciones antiguas.
- [ ] AC2: `[125:300]` devuelve exactamente esos puntos de código de la unidad elegida; no consulta búsqueda, embedding o LLM, ni devuelve el resto de la página.
- [ ] AC3: límites, página, párrafo, tipos y combinaciones inválidos producen códigos y detalles definidos; vacío válido se diferencia de error.
- [ ] AC4: caracteres repetidos, Unicode, CRLF y espacios conservan mapping exacto; se expone revisión, manifiesto, longitud y versión canónica sin descargar todo el texto.
- [ ] AC5: mapas y matrices se publican antes de referenciarlos; fallos no exponen estados parciales. Cambio de layout no reutiliza identidad de coordenadas antigua.
- [ ] AC6: índices legacy funcionan en modo tradicional; modo parcial sin mapa compatible pide reindexar; no hay migración implícita ni falso éxito de reimportación deduplicada.
- [ ] AC7: edición manual invalida búsqueda parcial del documento; borrar/optimizar/rename/GC conservan ownership, aislamiento y gracia de snapshots.
- [ ] AC8: evidencia posterior al carácter 4.000 se recupera aunque el nodo no esté en top-k tradicional. Ninguna ventana excluye la cola del texto.
- [ ] AC9: cobertura de términos distintos pondera rareza; repetición no domina y español no pierde stopwords por una política inglesa implícita.
- [ ] AC10: paráfrasis se localiza con embeddings configurados y procedencia por ventana; no se atribuyen rangos a vectores de nodos.
- [ ] AC11: matriz/modelo/orden/revisión incompatibles nunca se usan; degradación semántica es explícita y consulta no escribe índices.
- [ ] AC12: dos menciones no contiguas producen dos recortes estructurados y `…`; no se presenta la unión como evidencia contigua.
- [ ] AC13: separadores y tablas se interpretan con las excepciones de §2; filas y encabezados mantienen rangos propios y no se inventa estructura.
- [ ] AC14: presupuestos configurables cuentan presentación; un slice exacto o unidad mínima que no cabe da `budget_too_small`; continuación progresa y no reinterpreta cursores obsoletos.
- [ ] AC15: cada cita y `#page=N` corresponde al rango final; encabezados repetidos y texto omitido no amplían cobertura citable indebidamente.
- [ ] AC16: filtros, ownership, snapshot y scope limitan también expansión/encabezados; URLs no filtran credenciales/rutas; flags/framing se conservan.
- [ ] AC17: Python y herramientas LLM exponen el mismo contrato; Bookstore y fachada propagan opciones y errores; extracción funciona sin LLM.
- [ ] AC18: defaults públicos anteriores no cambian; `read_segments` conserva semántica de segmentos y `retrieve` sigue retornando `str`.
- [ ] AC19: `index_partial` aplica autorización de escritura en Python y tools; BookstoreToolkit permanece de solo lectura.
- [ ] AC20: pasan tests del Validation Contract y lint/format de archivos implementados; cero llamadas remotas para los tests deterministas. Informe mide caracteres y latencia fría/caliente, sin umbral de SLA inventado.
- [ ] AC21: existe la página de §10 y documenta representación, límites, defaults iniciales, errores, migración y ejemplos de ambas interfaces.
- [ ] AC22: no se añaden símbolos públicos, archivos o dependencias fuera de §3/§6/§7; toda ampliación vuelve a la spec.

## 6. Codebase Contract

Verificación de esta spec: `dev` @ `34ab4c2d213f3b4deff14e1a989d12e16eac88b1`. Se releyeron puntos de extensión y se compararon SHA-256 de las fuentes del brainstorm; los contratos trasladados siguen vigentes. La reserva de FEAT-1028 publica un commit de ledger separado y no cambia estas fuentes. Imports verificados estáticamente, no mediante importación del runtime completo.

Abreviaturas usadas en §2–§3: `pageindex/` = `packages/ai-parrot/src/parrot/knowledge/pageindex/`; `bookstore/` = `packages/ai-parrot/src/parrot/knowledge/bookstore/`. Un nombre simple como `segments.py` pertenece a `pageindex/`, excepto `library.py`, que pertenece a `bookstore/`.

### Carried-forward Code Context


Contexto del brainstorm preservado y revalidado en esta spec; HEAD original `01d6e5b91b5584d1d01571492304838e1a6400c9`. Consulta wiki previa: `PageIndex text extraction char_range paragraph page mapping partial search hybrid retrieval`; página inspeccionada: `file:sdd/proposals/pageindex-tree-optimizer.brainstorm.md`. Esa página es contexto histórico; las afirmaciones del presente documento proceden del código actual.

### User-Provided Code

No se aportó código de implementación. Notación original: `char_range`, `---`, `#page=N`, `(start, end)`.

Clarificación preservada literalmente:

> significado de start/end: un slice, si sabemos que buscando entre chars 125/300 extraemos lo que queremos, evitamos el retrieval de toda la página.

### Verified Codebase References

Todas las rutas siguientes son relativas al repositorio; las firmas de una sola línea normalizan únicamente espacios/saltos de línea.

#### Classes & Signatures

| Referencia | Contrato verificado |
|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:33` | `class Segment(BaseModel)`; `seq`, `kind`, `page`, `ordinal`, `text`, `tokens`, `sha16` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:59` | `class DocumentRevision(BaseModel)`; lista de segmentos y `segmenter="v1"` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:97` | `class SegmentRead(BaseModel)`; `start/end` son offsets semiabiertos de salida dentro de un segmento |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:150` | `def split_blocks(markdown: str) -> list[tuple[SegmentKind, str, Optional[int]]]` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:231` | `def segment_pages(pages: list[tuple[int, str]]) -> list[Segment]`; enumera todos los bloques |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:249` | `def revision_id(segments: Sequence[Segment]) -> str`; hash de textos, sin páginas ni espacios entre bloques |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:65` | `def save_revision(self, tree_name: str, rev: DocumentRevision) -> Path`; puede conservar un archivo existente del mismo hash |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:87` | `def load_revision(self, tree_name: str, doc_id: str, revision: str) -> Optional[DocumentRevision]`; carga JSON entero |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1198` | `async def read_pages(self, tree_name: str, doc_id: str, pages: str, max_chars: int = 12000, cursor: Optional[str] = None) -> dict[str, Any]` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1245` | `async def read_segments(self, tree_name: str, doc_id: Optional[str] = None, start: Optional[int] = None, end: Optional[int] = None, node_id: Optional[str] = None, max_chars: int = 12000, cursor: Optional[str] = None) -> dict[str, Any]`; límites de secuencia, actualmente ajustados a rango en `:1239` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1818` | `async def search(self, tree_name: str, query: str, top_k: int = 10, use_bm25: bool = True, use_llm_walk: Optional[bool] = None, rerank: bool = False, categories: Optional[list[str]] = None, metadata_filter: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1891` | `async def retrieve(self, tree_name: str, query: str, top_k: int = 5) -> str`; agrega cuerpos de nodos |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:264` | `def build_tree_matrix(self, tree_name: str, nodes: list[dict], embed_fn: Callable[[list[str]], np.ndarray], *, generation_id: int = 0) -> tuple[np.ndarray, list[str]]`; devuelve orden de nodos |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py:47` | `class ReadLedger`; `record(self, result: ReadResult) -> None` en `:69` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py:107` | `def validate_citations(ledger: ReadLedger, load_revision: Callable[[str, str], Optional[DocumentRevision]], proposed: Sequence[ProposedCitation]) -> tuple[list[Citation], list[RejectedCitation]]` |

#### Verified Imports

Exports verificados estáticamente en `packages/ai-parrot/src/parrot/knowledge/pageindex/__init__.py`; no se afirma haber ejecutado imports del runtime completo:

- `from parrot.knowledge.pageindex import PageIndexToolkit` — `:22`.
- `from parrot.knowledge.pageindex import DocumentRevision, ReadResult, Segment, SegmentAddress` — `:26`.
- `from parrot.knowledge.pageindex import SegmentStore` — `:27`.
- `from parrot.knowledge.pageindex import ReadLedger` — `:30`.
- `from parrot.knowledge.pageindex import Citation, validate_citations` — `:31`.

#### Key Attributes & Constants

- `SegmentAddress.label` usa `ordinal + 1` y símbolo de párrafo para cualquier bloque: `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:82`.
- `_BM25_TEXT_LIMIT = 4000`: `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:50`; corte en `:191`. `_vec_rank` devuelve IDs de nodos: `:230`.
- Texto de embedding = título/resumen/key_items: `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:305`.
- El lector compartido aplica mínimo de 500 caracteres y puede cortar un segmento: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1015` y `:1041`. La nueva ruta no debe heredar silenciosamente esa política.
- Extracción de páginas físicas: `packages/ai-parrot/src/parrot/knowledge/pageindex/pdf_to_markdown.py:37`; documento denso con páginas vacías descrito en `:67`.
- Fachada delega lectores: `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:43`; `search` reenvía parámetros en `:343`, pero `retrieve` agrega cuerpos por su cuenta en `:383`: ambos caminos requieren integración explícita.
- Bookstore resuelve identidad y lector en `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1470` y `:1483`; herramientas en `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:201` y `:217`.
- Pruebas existentes leídas: `packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py:86` (presupuesto/offsets), `:119` (prefijo de segmento), `:143` (cursor fuera de selección), `:157` (revisión); `packages/ai-parrot/tests/knowledge/pageindex/test_segments.py:17` (tablas/fences), `:34` (ordinal por página), `:45` (hash independiente de página).

### Does NOT Exist (Anti-Hallucination)

- No se encontró el identificador `char_range` al buscar en archivos Python bajo `packages/`. La afirmación inicial sobre vectores con ese campo no está verificada para este checkout; no equivale a afirmar que no exista en una aplicación externa.
- `Segment` no declara un ordinal exclusivo de párrafo ni offsets respecto al texto completo de página; ver modelo en `segments.py:33`.
- `PageIndexToolkit.read_pages` no acepta `paragraph` ni `start/end` de caracteres; ver firma en `toolkit.py:1198`.
- `read_segments(start, end)` no es una API de slice de caracteres; su implementación selecciona `range(lo, hi)` de secuencias en `toolkit.py:1241`.
- No existe en `split_blocks` una rama explícita para separadores temáticos `---`; se inspeccionó la función completa en `segments.py:150`.
- `NodeEmbeddingStore.build_tree_matrix` no devuelve rangos de fragmento; no se debe inventar ese contrato.


### Edit Sites (Blueprint Anchors)

Verified against `34ab4c2d213f3b4deff14e1a989d12e16eac88b1`; occurrence counts checked with `grep -Fxc`. Class anchors identify the containing class; affected methods are fixed in §3 and the integration table below. Recheck anchors at task decomposition.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py` | MODIFY (M1) | `def split_blocks(markdown: str) -> list[tuple[SegmentKind, str, Optional[int]]]:` | `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:150` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py` | MODIFY (M2) | `class SegmentStore:` | `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:25` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py` | MODIFY (M2) | `class WriteTransaction:` | `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:116` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY (M3) | `class HybridPageIndexSearch:` | `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:58` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py` | MODIFY (M3) | `class NodeEmbeddingStore:` | `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:47` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY (M2/M5) | `class PageIndexToolkit(AbstractToolkit):` | `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:225` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY (M5) | `class Bookstore:` | `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:309` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py` | MODIFY (M5) | `class BookstoreToolkit(AbstractToolkit):` | `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:32` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY (M5) | `class LibraryPageIndexToolkit(AbstractToolkit):` | `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:114` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | CREATE (M1/M4) | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` | CREATE (M1) | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` | CREATE (M2) | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` | CREATE (M3) | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` | CREATE (M4) | — | — | — |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py` | CREATE (M5) | — | — | — |
| `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` | CREATE (M5) | — | — | — |
| `wiki/knowledge/pageindex-partial-search.md` | CREATE (M6) | — | — | — |

### Additional Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| M1 parser de spans | `split_blocks`, `segment_pages`, `segment_text` | proyección compartida, preservando salida legacy | `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:150`, `:231`, `:240` |
| M2 staging | `WriteTransaction.set_revision`, `_publish_locked` | preparar y verificar manifiesto antes del swap | `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:176`, `:221` |
| M2 import | `import_pdf`, `insert_markdown`, `_stage_document`, `_new_revision` | `_pages` y cuerpos de sección capturados antes de perder offsets | `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2296`, `:2094`, `:2598`, `:2613` |
| M2 invalidación | `update_node_content` | `locked_reason="body_edited"`, retirar referencia parcial | `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2825` |
| M2 archivos | `_atomic_write` | temp + fsync + replace, con comprobación previa de inmutabilidad | `packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py:62` |
| M3 embeddings | `NodeEmbeddingStore.__init__`, `build_tree_matrix` | reutilizar identidad/configuración; matriz separada | `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:79`, `:264` |
| M4 presentación | `frame_segments`, `frame_text` | framing de datos sin alterar los spans raw | `packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py:33`, `:39` |
| M5 herramientas | `PageIndexToolkit.get_tools`, `_authorize_write` | clasificación de extract/index_partial | `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:775`, `:505` |
| M5 biblioteca | `Bookstore.search_book`, `Bookstore.read_pages` | resolver card/scope y delegar | `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:777`, `:1470` |

Imports adicionales verificados: `from parrot.knowledge.pageindex.content_store import _atomic_write` aparece en `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:14`; `from parrot.knowledge.pageindex.framing import frame_segments, frame_text` son símbolos definidos en las líneas anteriores (importación propuesta desde su módulo, no export nuevo del paquete). Los tipos nuevos se importarán desde `parrot.knowledge.pageindex.partial`; no añadir reexports globales innecesarios.

### Does NOT Exist — Necessity Ladder Evidence

Búsquedas ejecutadas en esta sesión; las ausencias se refieren al checkout, no a aplicaciones externas. Los nombres siguientes se **crean** solo donde §3 lo autoriza.

| ID | Ausencia verificada / búsqueda | Modules |
|---|---|---|
| N1 | `rg -n '^(class OffsetManifest|def (build_offset_manifest|canonical_revision_id|split_blocks_with_spans))' packages/ai-parrot/src/parrot/knowledge/pageindex` → sin coincidencias. Segmentos existentes no tienen mapping a página canónica. | M1 |
| N2 | `rg -n '^    def (set_partial|save_partial|load_partial)\(' packages/ai-parrot/src/parrot/knowledge/pageindex` → sin coincidencias; guardar revisiones v1 no publica manifiestos. | M2 |
| N3 | `rg -n '^    (async )?def (search_fragments|build_fragment_matrix|load_fragment_matrix)\(' packages/ai-parrot/src/parrot/knowledge/pageindex` → sin coincidencias. bm25s/numpy declarados cubren matemática, no IDs/procedencia. | M3 |
| N4 | `rg -n '^(class PartialSearchError|def select_excerpts)' packages/ai-parrot/src/parrot/knowledge/pageindex` → sin coincidencias; lector legacy corta prefijos, no selección estructural de varios rangos. | M4 |
| N5 | `rg -n '^    async def (extract|index_partial)\(' packages/ai-parrot/src/parrot/knowledge/pageindex packages/ai-parrot/src/parrot/knowledge/bookstore` → sin coincidencias. Firmas existentes verificadas no aceptan modo parcial. | M5 |
| N6 | `wiki/knowledge/pageindex-partial-search.md` no existe; wiki de segmentos no documenta el contrato nuevo. | M6 |

El registro `sdd/CONVENTIONS.md` no declara componentes bajo Reuse first; tampoco hay vocabulario de áreas, por lo que `projects: [ai-parrot]` se conserva del brainstorm y puede generar advertencia de taxonomía. No existe un campo `char_range` en las fuentes Python de `packages/` revisadas; no basar esta feature en ese supuesto.

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Seguir Pydantic v2, docstrings Google y type hints estrictos; imports de paquetes ya declarados. La nueva `partial.py` no define una base abstracta ni Protocol con una única implementación.
- Mantener async-first y el pipeline de embeddings configurado por PageIndex; no llamar SDKs directamente ni modificar `parrot/clients/base.py`.
- Reutilizar transacciones, validadores de nombres, escritura atómica, scope Bookstore, lectura de revisiones, ledger y framing. No copiar un segundo almacén genérico.
- Contabilizar la presentación después de construir los fragmentos. Cualquier recorte posterior sobre el string ya citado invalidaría los offsets y está prohibido en el camino parcial.
- Validar desde el borde de API/herramienta y de nuevo al cargar artefactos; no confiar en JSON persistido, cursores o metadata de embeddings.
- Logs con logger del módulo, sin texto documental completo, credenciales ni `print` en runtime.

### Known Risks / Gotchas

| Risk | Mitigation |
|---|---|
| Hash v1 ignora distribución de páginas | identidad v2 explícita, conservar revisiones v1 y validar manifiesto por snapshot |
| Parser y extracción PDF normalizan texto | mapa por recorrido original/piezas; abortar al no poder demostrar correspondencia |
| Orden de frases/columnas de PDF difiere de lectura humana | representar lo extraído y documentarlo; sin OCR ni reconstrucción inventada |
| `---` ambiguo y tablas aplanadas | reglas estructurales probadas; degradación explícita, no encabezados falsos |
| Matriz existente usa node_ids | namespace/metadata de fragmentos separados y checksum/orden obligatorio |
| Metadata/nodos cambian tras ranking | snapshot único, elegibilidad previa y posterior, cursor ligado a generación |
| URL inexistente o privada | cita textual; no URL sintética ni publicación de rutas locales |
| Modelos no dan similitud calibrada | coseno positivo no garantiza relevancia universal; evaluar con corpus real, no prometer recall semántico perfecto |
| Salida estructurada duplica contenido | informar `payload_chars`; max_chars limita presentación definida, no presupuesto de tokens del proveedor |
| GC concurrente o crash | árbol anterior activo hasta publicación; gracia y referencias retenidas protegen lectores |

### External Dependencies

Todas existentes; no cambios en manifests ni lockfile.

| Package | Version declarada | Reason / evidence |
|---|---|---|
| pydantic | `>=2.12.5,<3` | modelos, `packages/ai-parrot/pyproject.toml:54` |
| bm25s | `>=0.2` | ranking léxico, `packages/ai-parrot/pyproject.toml:387` |
| numpy | `>=1.26` | matrices, `packages/ai-parrot/pyproject.toml:316` |
| pymupdf | `==1.27.1` en extra PDF | extracción/fixtures, `packages/ai-parrot/pyproject.toml:494` |
| pymupdf4llm | `==0.0.27` en extra PDF | Markdown por página, `packages/ai-parrot/pyproject.toml:495` |

Biblioteca estándar: `hashlib`, `json`, `re`, `math`, `urllib.parse`, `base64`, `pathlib`; no nuevas dependencias para slices, cursores o URLs.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | cargar revisión/manifiesto JSON completo | reduce salida, no I/O de bytes | profiling demuestra que tamaño/latencia exige almacenamiento por rangos |
| M3 | reconstruir BM25 en memoria desde ventanas persistidas por snapshot | coste frío proporcional al corpus filtrado | mediciones justifican persistir estructura lexical adicional |
| M4 | límites de frases conservadores por puntuación | abreviaturas/idiomas pueden requerir párrafo completo | corpus real demuestra necesidad de segmentación lingüística adicional |

Docstrings de estos módulos deben indicar el límite; implementar comentarios `# shortcut:` con el mismo alcance y criterio de mejora. Ningún shortcut elimina validación, permisos, procedencia o manejo de errores.

## Worktree Strategy

- **Isolation:** `per-spec`, un worktree de feature; no presupone ejecución secuencial de tareas. El motor puede usar sub-worktrees para tareas independientes.
- **Module dependency graph:** M2 → M1 (`OffsetManifest`); M2 → M3 (preparación de matrices en import/indexado); M3 → M1 (`FragmentWindow`, `FragmentHit`); M4 → M1 (`ExtractSelection`, `PartialResult`); M5 → M2 (manifiestos publicados), M5 → M3 (`search_fragments`), M5 → M4 (`extract_range`, `select_excerpts`); M6 → M5 (contrato público completo). Ocho aristas, seis módulos. M3 y M4 no tienen dependencia mutua.
- **Shared files:** `partial.py` M1/M4, `toolkit.py` M2/M5. Serializar tareas que escriban el mismo archivo, sin convertir toda la feature en cadena artificial.
- **Exclusive resources:** migración real sobre una biblioteca compartida, `parallel: false`; la implementación y tests con tmp_path no requieren mutar bibliotecas reales. No lockfile ni reconstrucción de extensiones.
- **Cross-feature dependencies:** PageIndex segment-store, generation-publication y embedding-router ya presentes en base verificada. El hallazgo `TASK-5469 done-with-issues` del brainstorm es contexto de revisión para PDF; no se declara dependencia bloqueante sin evidencia de defecto relevante. Revalidar fuentes antes de generar tareas.

## Consequences

<!-- decision-audit: input_digest=sha256:62e8e6e9e32559d03126e800a08a1dec7ac5f3465166aed1913b244aa75e2ff1 evaluation_digest=sha256:dd3ae0969959da1fb59eae090d824cda2b02ef7445abc72bab4e976e8d31e8f2 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/pageindex-partial-search.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: character-slices, citations, paragraphs, partial-search
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "character-slices",
      "citations",
      "paragraphs",
      "partial-search"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/pageindex-partial-search.spec.md"
    }
  ],
  "evaluation_digest": "sha256:dd3ae0969959da1fb59eae090d824cda2b02ef7445abc72bab4e976e8d31e8f2",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:62e8e6e9e32559d03126e800a08a1dec7ac5f3465166aed1913b244aa75e2ff1",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Interfaces, activación y migración — *Resolved in brainstorm*: API Python y herramientas LLM; parámetro opcional; se permite reindexar.
- [x] Página y párrafo — *Resolved in brainstorm*: página física desde 1 y párrafos locales desde 1; títulos/tablas aparte.
- [x] Semántica de start/end — *Resolved in brainstorm*: slice de caracteres desde 0, fin exclusivo, relativo a la página/párrafo; validación estricta con error explícito.
- [x] Representación y presupuesto — *Resolved in brainstorm*: fragmentos estructurados más texto unido con `…`; presupuesto configurable y continuación explícita.
- [ ] ¿Dónde están los 35 correos y qué PDFs/spans se usarán como evaluación real? — *Owner: usuario*: fixtures sintéticos permiten implementar sin bloquear; falta corpus real para medir calidad.
- [ ] ¿Qué presupuesto predeterminado y límite de fragmentos ofrecen el equilibrio deseado, y qué objetivo de latencia se exige? — *Owner: mantenedor*: §2 fija valores iniciales operativos (12000/4000/3), pendientes de calibración; no hay SLA aprobado.
- [ ] ¿La referencia a vectores con `char_range` corresponde a otro backend o aplicación? — *Owner: usuario/mantenedor*: si se identifica, evaluar reutilización en una revisión de diseño; la implementación especificada genera sus propios rangos.

## 9. Design Research Cross-Check

**Status:** skipped (el brainstorm tiene `Status: exploration`, no `accepted`; no cumple la precondición del paso opcional de investigación independiente). No se invocó reviewer ni se declara revisión independiente superada. Consulta de expertos opcional omitida: la investigación del código y los contratos locales cubren el diseño de esta spec.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

### Lean Review

L1–L10: cobertura de seis módulos; reuso anclado en §6; N1–N6 justifican nuevo código; CREATE solo R7; dependencias declaradas; símbolos ligados a metas/AC; sin abstracciones especulativas; validación y errores en contratos; tests para los cinco módulos con lógica; fidelidad a las cinco capacidades nuevas y cuatro modificadas. Registro de comprobación en `artifacts/logs/FEAT-1028/spec-validation.log`.

## 10. Documentation

- **Policy:** `required`.
- **Pages:** `wiki/knowledge/pageindex-partial-search.md` — create: contratos Python/LLM, diferencias de índices, ejemplo de párrafo/slice, búsqueda semántica y léxica, varios recortes, cuotas, cursores, migración y fallos.
- **API modules:** `parrot.knowledge.pageindex.partial`, `parrot.knowledge.pageindex.toolkit`.
- Mostrar cómo obtener identidad, versión, longitudes y conteos mediante `list_documents`/`outline`; advertir que un offset de visor UTF-16 debe convertirse a puntos de código y corresponder al texto canónico, no al PDF binario.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Jesús Lara y Codex | Spec inicial derivada del brainstorm; sin implementación |
