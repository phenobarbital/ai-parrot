---
# SDD flow type and base branch (FEAT-145).
# - type: feature → base_branch: integration branch, never the hotfix base.
# - type: hotfix → base_branch MUST be the hotfix_base in sdd/config.json.
type: feature
base_branch: dev
# Project-area vocabulary is not populated in sdd/CONVENTIONS.md or sdd/config.json.
# Use the affected distribution; this inferred value may produce an unknown-area warning.
projects: [ai-parrot]
tags: [pageindex, partial-search, character-slices, paragraphs, citations]
---

# Brainstorm: PageIndex Partial Search

**Date**: 2026-12-14
**Author**: Jesús Lara y Codex
**Status**: exploration
**Recommended Option**: B

## Problem Statement

Los usuarios y agentes necesitan obtener evidencia localizada en documentos largos: «tercer párrafo de la página 36 del libro X», varios fragmentos relevantes de un correo, o los caracteres `[125:300]` de una página/párrafo conocido. Devolver cuerpos completos consume contexto y obliga al LLM a localizar el dato después del retrieval. Cortar siempre el principio tampoco resuelve el problema.

La investigación matiza la premisa inicial: PageIndex **ya tiene** segmentos tipados, revisiones y lectores por páginas/segmentos. Faltan una selección explícita por ordinal de párrafo, slices arbitrarios de caracteres como entrada pública y una búsqueda que localice y recorte evidencia con procedencia exacta. Además:

- `Segment.ordinal` cuenta todos los tipos de bloque; no equivale al número de párrafo de prosa.
- `read_segments(start, end)` selecciona posiciones de segmentos, no caracteres.
- BM25 limita a 4.000 caracteres el cuerpo de cada nodo; una coincidencia al final puede no llegar a ser candidata.
- Los vectores internos son de título/resumen/key_items por nodo. No se encontró `char_range` en los archivos Python de `packages/`; reutilizar rangos vectoriales externos requiere verificar su origen, revisión y unidad.

Referencias exactas y límites de estas afirmaciones: sección Code Context. El corpus motivador son 35 correos largos separados por `---` y libros PDF; sus archivos concretos no se han inspeccionado en esta sesión.

## Constraints & Requirements

### Decisiones de descubrimiento

| Tema | Decisión |
|---|---|
| Flujo | `feature` sobre `dev`, defaults comunicados de `sdd/config.json` |
| Interfaces | API de Python y herramientas del LLM |
| Activación | Parámetro opcional; llamadas existentes conservan comportamiento por defecto |
| Migración | Se permite reindexar para disponer de metadatos fiables |
| Página | Física del PDF, desde 1; no numeración impresa |
| Párrafo | Desde 1 dentro de cada página; títulos y tablas se identifican aparte |
| Slice | Caracteres desde 0, inicio incluido y fin excluido, relativos a página/párrafo seleccionado |
| Validación | Estricta: error explícito ante límites inválidos o segmentación no disponible |
| Salida de búsqueda parcial | Fragmentos estructurados con rangos/citas individuales y texto unido con `…` |
| Presupuesto | Configurable; conservar unidades completas y comunicar continuación |

- Mantener `seq`, `ordinal`, direcciones y contratos antiguos. No reinterpretar silenciosamente los parámetros existentes.
- Los offsets se refieren a puntos de código de un `str` Python canónico, nunca bytes, tokens, glifos del PDF o unidades UTF-16. Publicar longitud, revisión y versión de representación para poder reutilizarlos sin descargar todo el texto.
- El slice explícito debe ser exacto: no expandirlo a frases, temas ni encabezados. La expansión estructural corresponde a la búsqueda parcial.
- Evitar devolver toda la página al solicitante no implica garantizar lectura parcial de bytes en disco: el almacén actual carga una revisión JSON completa. Optimizar ese I/O queda fuera del requisito inicial.
- Reutilizar Pydantic v2, PageIndex y dependencias declaradas; sin nuevas dependencias. I/O asíncrono y trabajo CPU costoso fuera del event loop según las convenciones del proyecto.
- La búsqueda parcial no debe requerir un LLM generativo para recortar texto. La señal semántica usa embeddings cuando estén configurados; su ausencia se informa y permite búsqueda léxica.

## Options Explored

### Option A: Recorte local bajo demanda sobre los nodos recuperados

Después de la búsqueda actual, leer los segmentos de cada candidato, puntuar ventanas de texto y recortar. Resolver página/párrafo y slice con un mapa calculado para cada revisión.

**Pros:** cambio acotado; aprovecha el almacén existente; no requiere un índice de fragmentos persistente.

**Cons:** no recupera un nodo descartado porque la coincidencia estaba después del límite de 4.000 caracteres; sin embeddings de fragmentos no localiza paráfrasis de manera fiable; repite trabajo sobre textos grandes. No satisface por sí sola toda la necesidad.

**Effort:** Medium.

| Package / herramienta | Propósito | Disponibilidad |
|---|---|---|
| `pydantic>=2.12.5,<3` | Contratos de selección y resultado | Core, `pyproject.toml:54` |
| `bm25s>=0.2` | Ranking local de bloques | Extra bookstore, `pyproject.toml:387` |
| Biblioteca estándar | Rangos, términos y delimitadores | Sin dependencia nueva |

**Existing Code to Reuse:** `segments.py:150`, `toolkit.py:1004`, `hybrid_search.py:180`, `segment_store.py:87` bajo `packages/ai-parrot/src/parrot/knowledge/pageindex/`.

### Option B: Mapa canónico de offsets e índice de fragmentos sobre los segmentos existentes

Ampliar la indexación con texto canónico por página y mapas hacia segmentos/párrafos, más ventanas de búsqueda que cubran todo el contenido. Mantener el árbol para navegación y contexto; el índice de fragmentos aporta candidatos, posiciones léxicas y semánticas. Un extractor común resuelve tanto slices explícitos como los rangos propuestos por búsqueda.

**Pros:** soporta extracción exacta y búsqueda por paráfrasis; cubre finales de nodos largos; conserva varios recortes y sus páginas; reutiliza las revisiones, lectores y validación de citas existentes.

**Cons:** aumenta almacenamiento y coste de indexación/embeddings; necesita versionar mapas y migrar índices. La calidad de párrafos/tablas depende de la extracción del PDF. Es necesario añadir embeddings con procedencia de fragmento: los vectores actuales no ofrecen esa granularidad.

**Effort:** High.

| Package / herramienta | Propósito | Disponibilidad |
|---|---|---|
| `pydantic>=2.12.5,<3` | Modelos y validación estricta | Core, `pyproject.toml:54` |
| `bm25s>=0.2` | Candidatos léxicos de texto completo | Extra bookstore, `pyproject.toml:387` |
| `numpy>=1.26` | Reutilizar matrices/similitud vectorial | Declarado en `pyproject.toml:316` |
| `pymupdf`, `pymupdf4llm` | Texto por página física | Extras existentes; restricciones `==1.27.1` y `==0.0.27`, `pyproject.toml:494` y `:495` |

**Existing Code to Reuse:** `segments.py:33`, `pdf_to_markdown.py:37`, `embedding_store.py:264`, `read_ledger.py:47`, `citations.py:107`, `generation.py:31` bajo `packages/ai-parrot/src/parrot/knowledge/pageindex/`.

### Option C: Documento canónico consultable sin un segundo índice persistente

Alternativa menos obvia: tratar el documento seleccionado como un espacio de direcciones. Para extracción exacta, ir directamente al mapa página/párrafo. Para búsqueda parcial, escanear todas las ventanas del documento en cada consulta y, si hay embeddings, calcular o cachear temporalmente sus representaciones. El árbol solo identifica el documento.

**Pros:** evita sincronizar otro índice de búsqueda; cubre el final del documento; encaja con consultas que ya conocen libro y página. Puede servir como referencia de corrección para evaluar B.

**Cons:** latencia y coste proporcionales al tamaño del documento en consultas frías; peor escalabilidad entre muchos libros; requiere igualmente mapas canónicos y trabajo semántico por fragmento. No debe confundir un caché temporal con una fuente persistente de citas.

**Effort:** Medium.

| Package / herramienta | Propósito | Disponibilidad |
|---|---|---|
| Biblioteca estándar | Escaneo y conteo de términos distintos | Sin dependencia nueva |
| `numpy>=1.26` | Similitud temporal si hay embeddings | Declarado, `pyproject.toml:316` |
| `pydantic>=2.12.5,<3` | Mismo contrato de extracción | Core, `pyproject.toml:54` |

**Existing Code to Reuse:** `segment_store.py:87`, `segments.py:59`, `toolkit.py:1179` bajo `packages/ai-parrot/src/parrot/knowledge/pageindex/`; resolución de libro en `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1470`.

## Recommendation

**Option B** cubre el requisito completo con una sola fuente de coordenadas. El coste adicional de indexación es aceptable porque el usuario permite reindexar y necesita tanto coincidencias semánticas como lectura precisa.

La unidad persistente sigue siendo el documento segmentado. No se propone transformar cada párrafo en un nodo del árbol ni reemplazar el almacén existente. Se añade un mapa de texto/offsets y una proyección de búsqueda de fragmentos, vinculados a una revisión y publicados de forma coherente con la generación.

Orden recomendado: contrato canónico y extracción directa; cobertura léxica y recortes estructurales; procedencia semántica por fragmento; integración de interfaces y evaluación. La entrega completa incluye todas esas partes, aunque sean verificables por separado.

## Feature Description

### User-Facing Behavior

Los nombres siguientes son propuestas de API, no símbolos existentes:

1. Una operación `extract` recibe identidad del documento, `page=36`, opcionalmente `paragraph=3`, y `start/end`. Sin párrafo, el rango se aplica al texto canónico de esa página; con párrafo, a su texto. Omitir ambos límites devuelve la unidad seleccionada bajo presupuesto; omitir solo uno es inválido. Para texto sin páginas, aceptar una dirección de segmento equivalente, sin inventar página física.
2. `start=125, end=300` devuelve exactamente `text[125:300]`. Requiere enteros estrictos y `0 <= start <= end <= length`; no acepta negativos, booleanos ni conversión silenciosa de strings. Un rango vacío válido devuelve texto vacío. Ante un error se indican la unidad, longitud y límites válidos; ante una revisión obsoleta se exige refrescar la dirección.
3. La búsqueda admite `partial=True` y un presupuesto de caracteres. Cada resultado conserva la identidad del nodo/documento y añade fragmentos, rangos, señal de selección, páginas, citas, texto combinado y estado de truncamiento. `partial=False` preserva el contrato actual.
4. `retrieve` conserva su retorno `str`, también cuando se solicite recorte: usa la representación textual con citas. Los consumidores que necesiten la estructura completa usan búsqueda parcial o `extract`. Las herramientas LLM exponen estos mismos contratos, sin una implementación de slicing separada.
5. Si un correo menciona una oferta en dos secciones, se devuelven ambas cuando caben, en orden documental dentro del pasaje. El texto combinado usa `…`; esa unión nunca se presenta como un rango contiguo de la fuente.
6. El vínculo `#page=N`, cuando exista una URL válida del PDF, se construye con la página del fragmento final. Un resultado multipágina tiene citas por página. No se inventan enlaces para fuentes sin URL o sin páginas.

### Internal Behavior

**Texto y coordenadas.** Conservar el Markdown por página obtenido en la extracción, antes de perder separadores y líneas vacías al segmentarlo. Mantener un mapa explícito entre spans de página y texto de cada segmento. No reconstruir offsets originales uniendo bloques recortados ni usando una búsqueda de substrings que pueda elegir la ocurrencia equivocada. Los saltos/espacios normalizados para ranking requieren un mapa de retorno al texto canónico.

El número público de párrafo se deriva solo de bloques `kind=paragraph`, reiniciado en cada página; no reemplaza `ordinal` ni `seq`. Los separadores `---` reconocidos como delimitadores no cuentan como párrafos. Un párrafo que cruza página se representa mediante bloques locales a cada página, conforme al contrato acordado.

**Versión y migración.** Publicar un manifiesto de offsets versionado junto a la revisión/generación; incluir huella del texto canónico, disposición por páginas y versión del segmentador. El hash actual de revisión solo cubre textos de segmentos: no distingue cambios de páginas o espacios entre bloques. No usarlo como única clave del mapa ni sobrescribir direcciones históricas. Reindexar debe publicar mapa e índices coherentes; si solo cambian metadatos, invalidar su versión y sus cursores explícitamente. Índices antiguos siguen funcionando en modo tradicional; extracción precisa y búsqueda parcial sin mapa compatible devuelven error de reindexación requerida.

**Dos señales de localización.** Construir ventanas que cubran todo el texto, con procedencia hacia uno o varios rangos de segmento. La señal léxica prioriza cobertura de términos distintos, ponderada por rareza en el corpus de documentos seleccionado; repeticiones de un término común no deben dominar. La coincidencia literal puede ser un refuerzo, nunca la única señal. Evitar aplicar stopwords inglesas indiscriminadamente al texto español.

La señal semántica recupera ventanas con rangos exactos persistidos al generar sus embeddings. Reutilizar configuración/proveedor y patrones de caché del almacén existente, manteniendo separada la matriz de nodos. Un proveedor externo que entregue `char_range` solo es aceptable si se valida documento, revisión, representación y unidad del offset. Si ese proveedor no existe, la indexación nueva produce la procedencia; no se presume disponible.

Combinar candidatos de fragmentos con los del árbol sin depender exclusivamente del top-k de nodos. De lo contrario persiste el fallo de las coincidencias posteriores al carácter 4.000. Mantener los filtros de documento/categorías/metadatos y ámbitos de biblioteca antes de exponer evidencia. Desduplicar ventanas y rangos superpuestos sin eliminar dos menciones no contiguas del mismo tema.

**Límites estructurales.** Expandir desde el hit a la sección entre líneas `---` cuando sean separadores de prosa; no tratar igual una línea de frontmatter, un fence, un encabezado Setext o una fila separadora de tabla. Sin separadores, usar párrafos y límites de frases verificables. Para tablas, seleccionar filas completas y conservar encabezados si la estructura extraída permite identificarlos. Los encabezados repetidos en la presentación son spans adicionales con procedencia propia, no parte ficticia del rango de la fila.

**Presupuesto.** Aplicar límites configurables por resultado y por respuesta. Contar también encabezados repetidos, separadores y etiquetas del texto renderizado; registrar por separado el coste de evidencia duplicada en representaciones estructuradas. Seleccionar unidades completas hasta el límite y devolver un cursor ligado a revisión, selección y configuración. Si una sola unidad o un slice explícito excede el presupuesto, devolver una indicación `budget_too_small` con el mínimo necesario y cómo continuar; no cortar a mitad de fila ni alterar silenciosamente el slice. Cualquier límite duro del servidor se comunica. Los valores predeterminados se fijarán mediante evaluación.

**Extracción y citas.** La ruta exacta resuelve página/párrafo/rango sin ejecutar ranking, embeddings ni LLM. Tanto esta ruta como la búsqueda producen spans verificables; derivar página y cita después de expandir, fusionar y presupuestar. Registrar únicamente rangos realmente entregados en `ReadLedger` y conservar el framing existente. El texto `…`, las etiquetas y otros elementos de presentación no son evidencia citable.

### Edge Cases & Error Handling

- Página vacía: longitud cero y ningún párrafo; `[0:0]` válido. Párrafo inexistente: error con cantidad disponible.
- Unicode y texto repetido: offsets de puntos de código sobre la misma representación; jamás convertirlos implícitamente desde UTF-16 o resolverlos mediante la primera coincidencia textual.
- Documento sin páginas: usar dirección de segmento/sección; solicitar página física produce error.
- PDF sin texto fiable, tabla aplanada o encabezado no identificado: informar limitación de estructura; no inventar párrafos, filas ni encabezados. OCR nuevo no forma parte del alcance.
- Embeddings no configurados: modo léxico declarado. Embeddings obsoletos: no usarlos con mapas nuevos. Ausencia de evidencia suficiente: resultado vacío/estado explícito, no el principio del nodo presentado como coincidencia.
- Reindexación concurrente: fijar snapshot durante la operación; rechazar continuaciones incompatibles, sin mezclar páginas de una revisión con texto de otra.
- Scope o libro ambiguo: resolver con las identidades de biblioteca existentes; no elegir por título arbitrariamente.

### Validation Scenarios

La implementación deberá validar al menos: tercer párrafo con título y tabla anteriores; slice exacto con Unicode y rangos inválidos; coincidencia situada después del carácter 4.000; paráfrasis sin términos literales con embeddings configurados; dos menciones separadas por `---`; falso separador dentro de código/frontmatter/tabla; fila con encabezado; fragmentos en páginas distintas y enlaces correctos; presupuesto insuficiente; revisión obsoleta; y ausencia de cambios en llamadas antiguas.

Usar fixtures sintéticos deterministas de correos y PDFs como base. Evaluar luego los 35 correos y libros reales cuando se identifiquen, con spans esperados revisados. Medir cobertura de evidencia, exactitud de página/rango, caracteres devueltos frente al retrieval completo y latencia fría/caliente. No se ha ejecutado un benchmark ni se promete un SLA todavía.

## Capabilities

### New Capabilities

- `page-local-paragraph-addressing`: seleccionar párrafos de prosa por página física. *If not built*: «tercer párrafo» seguiría contando títulos/tablas o requiriendo leer la página.
- `strict-character-extraction`: extraer rangos explícitos de página/párrafo sin búsqueda previa. *If not built*: se seguiría devolviendo texto innecesario para ubicaciones conocidas.
- `full-text-fragment-localization`: localizar evidencia léxica y semántica en todo el documento con procedencia. *If not built*: las colas de nodos largos y las paráfrasis pueden perderse antes del recorte.
- `structured-multi-excerpts`: devolver varios recortes respetando secciones, filas/encabezados y presupuesto. *If not built*: se omiten menciones o se pierde el contexto estructural que hace interpretable el dato.
- `post-extraction-page-citations`: calcular citas y enlaces después de seleccionar spans finales. *If not built*: el enlace puede abrir la página inicial del nodo en vez de la evidencia.

### Modified Capabilities

- `pageindex-segment-store`: añadir mapas versionados y selector de párrafos preservando direcciones antiguas.
- `pageindex-embedding-router`: incorporar procedencia de ventanas sin atribuir offsets a vectores de nodos.
- `pageindex-agentic-retrieval`: integrar fragmentos exactos con cobertura leída y citas verificadas.
- `bookstore-notebooks-shared-pageindex`: propagar la nueva API y sus opciones por la fachada de biblioteca.

### Deferred Capabilities

- Deferred: `printed-page-labels` — requeriría buscar por numeración impresa; el usuario eligió página física.
- Deferred: `ocr-and-layout-reconstruction` — requeriría corpus escaneado o tablas no recuperables con la extracción actual.
- Deferred: `byte-range-storage` — justificar con mediciones que cargar revisiones completas limita la latencia o memoria; el objetivo actual es reducir la salida.
- Deferred: `paragraph-tree-rewrite` — justificar con navegación que requiera un nodo por párrafo; los segmentos ya ofrecen la unidad adecuada.
- Deferred: `generative-excerpt-rewriting` — no satisface extracción fiel; requeriría un producto de resumen distinto.

## Impact & Integration

Rutas de la tabla relativas a `packages/ai-parrot/src/parrot/knowledge/`.

| Affected Component | Impact Type | Notes |
|---|---|---|
| `pageindex/segments.py`, `segment_store.py` | extends | Mapas canónicos, ordinal público de párrafo, metadatos de versión; conservar referencias antiguas |
| `pageindex/pdf_to_markdown.py` | depends on | Capturar texto por página antes de segmentar |
| `pageindex/generation.py` | extends | Publicación coherente de mapas/índices con la generación |
| `pageindex/hybrid_search.py`, `embedding_store.py` | extends | Cobertura completa y procedencia semántica por ventana |
| `pageindex/toolkit.py` | extends | Selector exacto y modo parcial opcional; mismos defaults |
| `pageindex/read_ledger.py`, `citations.py` | integrates | Reutilizar rangos realmente leídos; procedencia de encabezados y páginas |
| `bookstore/library.py`, `toolkit.py`, `pageindex.py` | extends | Propagar parámetros/resultados sin perder ámbito, identidad ni política existente |

No se propone dependencia externa nueva, endpoint HTTP específico ni cambio de UI. El detalle de módulos nuevos y firmas finales corresponde a `$sdd-spec`. La reindexación es una operación explícita, no una mutación automática durante una consulta.

## Code Context

Verificado por lectura de fuentes en `dev`, HEAD inicial `01d6e5b91b5584d1d01571492304838e1a6400c9`. Consulta wiki previa: `PageIndex text extraction char_range paragraph page mapping partial search hybrid retrieval`; página inspeccionada: `file:sdd/proposals/pageindex-tree-optimizer.brainstorm.md`. Esa página es contexto histórico; las afirmaciones del presente documento proceden del código actual.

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

## Parallelism Assessment

- **Internal parallelism:** definir primero el contrato de coordenadas, manifiesto y errores. Después podrían separarse ranking y fachadas, pero comparten modelos, toolkit y publicación.
- **Cross-feature independence:** alto solapamiento con `pageindex-segment-store`, `pageindex-embedding-router`, `pageindex-agentic-retrieval` y `pageindex-toolkit-tech-debt`; sus índices locales muestran tareas `done`. El barrido de índices PageIndex/Bookstore no mostró tareas pendientes; `bookstore-pymupdf-layout` conserva `TASK-5469` como `done-with-issues`. Revisar sus hallazgos antes de implementar extracción PDF. Esto describe el estado local, no garantiza ausencia de ramas externas concurrentes.
- **Recommended isolation:** per-spec.
- **Rationale:** una migración coherente requiere coordinar mapas, fragmentos, lectores y citas; un worktree de feature reduce conflictos en `toolkit.py`, `segments.py` y las fachadas. Esta sesión solo produce el brainstorm.

## Open Questions

- [x] Interfaces, activación y migración — *Owner: usuario*: API Python y herramientas LLM; parámetro opcional; se permite reindexar.
- [x] Página y párrafo — *Owner: usuario*: página física desde 1 y párrafos locales desde 1; títulos/tablas aparte.
- [x] Semántica de start/end — *Owner: usuario*: slice de caracteres desde 0, fin exclusivo, relativo a la página/párrafo; validación estricta con error explícito.
- [x] Representación y presupuesto — *Owner: usuario*: fragmentos estructurados más texto unido con `…`; presupuesto configurable y continuación explícita.
- [ ] ¿Dónde están los 35 correos y qué PDFs/spans se usarán como evaluación real? — *Owner: usuario*: fixtures sintéticos permiten redactar la spec sin bloquear; falta corpus real para medir calidad.
- [ ] ¿Qué presupuesto predeterminado y límite de fragmentos ofrecen el equilibrio deseado, y qué objetivo de latencia se exige? — *Owner: mantenedor*: medir antes de fijar valores; no hay SLA aprobado.
- [ ] ¿La referencia a vectores con `char_range` corresponde a otro backend o aplicación? — *Owner: usuario/mantenedor*: si se identifica, evaluar su reutilización; B incluye producir rangos propios si no existe un proveedor compatible.
