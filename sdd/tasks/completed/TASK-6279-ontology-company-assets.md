# TASK-6279: Modelos, ontología, skills y bootstrap empresarial

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6277
**Assigned-to**: unassigned

## Context

Implementar M2 de la especificación aprobada: Modelos, ontología, skills y bootstrap empresarial. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses TenantOntologyManager (tenant.py:48), schemas existentes, DNE-2 · est. 170 LOC más datos

- Crear exactamente los cinco modelos de §2; extra=forbid, tenant no vacío, E[0-9]{3}, fechas ordenadas, selección XOR aclaración, revision>=1, max_rows 1–1000, máximo tres pasos.
- Crear cuatro capítulos, knowledge humano, políticas completas, sources, skills y empleados mínimos con relaciones validadas; incluir operación de solo conocimiento de cero pasos.
- Permisos iniciales: finance_reader, operations_reader, employee OR hr_reader para directorio, self OR hr_reader para laboral. Solo requesting_user; plantillas SQL/JQL confiables y políticas acotadas.
- YAML con patrones por operación y tokens únicos; query_template vacío requerido, query_templates.sqlite y post_action=tool_call; consulta única devuelve política/revisión/conocimiento, sin duplicación ni referencias rotas.
- Validar TODOS los assets/skills/referencias antes de primera escritura; checksum+ready final. Repetición idempotente; otro checksum/revisión exige base nueva con agente detenido. No servir un seed parcial.
- Demo finanzas: dos meses, dos monedas, real/presupuesto. Connected: tablas company_demo.finance_actuals/finance_budget, driver pg, tenant permanent_filter, allowed_columns, no_cache=True; DSN solo entorno. No fallback a demo.
- La fuente workforce se desarrolla separadamente: este seed contiene solo identidad mínima; la fixture completa no se carga hasta ejecución del toolkit.
- Resolver assets respecto del archivo, no cwd. Usar I/O async existente sin nueva dependencia; esquema SQL administrativo nunca se ejecuta en configure/tests.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent_support/__init__.py` | CREATE | M2: entrega declarada |
| `agents/ontology_agent_support/models.py` | CREATE | M2: entrega declarada |
| `agents/ontology_agent_support/bootstrap.py` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/company.ontology.yaml` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/company.seed.json` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/finance.fixture.json` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/finance.schema.sql` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/skills/finance-analysis/SKILL.md` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/skills/employee-directory/SKILL.md` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/skills/labor-management/SKILL.md` | CREATE | M2: entrega declarada |
| `agents/ontology_agent/skills/jira-operations/SKILL.md` | CREATE | M2: entrega declarada |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | CREATE | M2: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
from pathlib import Path
from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from parrot.knowledge.ontology.schema import AuthorizationSpec, ToolCallSpec
import json
import hashlib
import os
import pandas as pd
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.schema import TenantContext
from parrot.tools.dataset_manager import DatasetManager
from .models import CompanyAgentConfig, CompanyPolicy
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:48` — `TenantOntologyManager.__init__`: `def __init__(self, ontology_dir: Path | str | None=None, base_file: str | None=None, domains_dir: str | None=None, clients_dir: str | None=None, db_template: str | None=None, pgvector_schema_template: str | None=None, concept_catalog_service: 'ConceptCatalogService | None'=None, schema_overlay_service: 'SchemaOverlayService | None'=None) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:92` — `TenantOntologyManager.resolve`: `def resolve(self, tenant_id: str, domain: str | None=None) -> TenantContext`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212` — `AuthorizationSpec`: `class AuthorizationSpec(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:229` — `ToolCallSpec`: `class ToolCallSpec(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:261` — `TraversalPattern`: `class TraversalPattern(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:531` — `TenantContext`: `class TenantContext(BaseModel)`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:772` — `DatasetManager.__init__`: `def __init__(self, df_prefix: str='df', generate_guide: bool=True, include_summary_stats: bool=False, auto_detect_types: bool=True, policy_guard: Optional['DatasetPolicyGuard']=None, dataplane_guard: Optional['DataPlanePolicyGuard']=None, usage_rules: Optional[str]=None, expose_admin_tools: bool=False, contexts: Optional[Dict[str, List[Any]]]=None, data_catalog: Any=None, **kwargs)`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1395` — `DatasetManager.add_dataframe`: `def add_dataframe(self, name: str, df: pd.DataFrame, description: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, is_active: bool=True, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1843` — `DatasetManager.add_table_source`: `async def add_table_source(self, name: str, table: str, driver: str, *, description: Optional[str]=None, dsn: Optional[str]=None, credentials: Optional[Dict[str, Any]]=None, metadata: Optional[Dict[str, Any]]=None, cache_ttl: int=3600, strict_schema: bool=True, permanent_filter: Optional[Dict[str, Any]]=None, query_filter: Optional[Dict[str, Any]]=None, allowed_columns: Optional[List[str]]=None, no_cache: bool=False, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:28` — `SkillFileRegistry.__init__`: `def __init__(self, skills_dir: Path, learned_dir: Optional[Path]=None, *, max_tokens: Optional[int]=None) -> None`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:58` — `SkillFileRegistry.load`: `async def load(self) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:29` — `TenantOntologyManager`: `class TenantOntologyManager()`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693` — `DatasetManager`: `class DatasetManager(AbstractToolkit)`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:16` — `SkillFileRegistry`: `class SkillFileRegistry()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182` — `create_ontology_graph_store`: `def create_ontology_graph_store(backend: str, **options: Any)`.

### Planned dependency contracts

SQLiteOntologyGraphStore procede de TASK-6277. DemoWorkforceToolkit solo se nombra en políticas/skills conforme al skeleton M3: no se importa ni ejecuta en esta tarea.

### Does NOT Exist

- No existen agents/ontology_agent_support ni los assets empresariales. TableSource no garantiza SQLite; usar driver pg. SkillFileRegistry no sustituye permisos.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "agents/ontology_agent_support/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent_support/models.py",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent_support/bootstrap.py",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/company.ontology.yaml",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/company.seed.json",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/finance.fixture.json",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/finance.schema.sql",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/skills/finance-analysis/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/skills/employee-directory/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/skills/labor-management/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/skills/jira-operations/SKILL.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_ontology_company_policy.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.resolve",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#AuthorizationSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#ToolCallSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TraversalPattern",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_table_source",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.load",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. TASK-6277 crea SQLiteOntologyGraphStore consumido por bootstrap_company_graph; esta tarea crea el test compartido que TASK-6281 ampliará.

## Implementation Blueprint

### Steps (in order)

1. Definir modelos y assets consistentes — porque el grafo constituye el contrato ejecutable, no solo documentación.
2. Implementar validación/checksum/ready antes de exponer seed — porque escrituras interrumpidas no pueden autorizar consultas.
3. Registrar datasets por modo — porque modo conectado no puede usar datos ficticios al fallar.
4. Añadir pruebas de seed/modelos y registro financiero — porque no requieren todavía el ejecutor.

### `agents/ontology_agent_support/__init__.py` (CREATE)

```python
"""Support services for the company ontology example; no import-time I/O."""
```

**Why**: Paquete de soporte sin registros ni conexiones al importar.

### `agents/ontology_agent_support/models.py` (CREATE)

```python
"""Strict data boundaries for the company ontology example."""
from __future__ import annotations
from pathlib import Path
from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from parrot.knowledge.ontology.schema import AuthorizationSpec, ToolCallSpec

class CompanyAgentConfig(BaseModel):
    """Configuración no secreta del ejemplo; tenant no vacío y modo cerrado."""
    model_config = ConfigDict(extra="forbid")
    graph_root: Path
    tenant_id: str
    mode: Literal['demo', 'connected']
    llm: str
    # FILL IN: constraints and private validators from spec §2; no additional public methods.

class CompanyArguments(BaseModel):
    """Argumentos tipados; validación cruzada de periodo y operación antes de ejecutar."""
    model_config = ConfigDict(extra="forbid")
    employee_id: str | None = None
    department: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    project: str | None = None
    record_kind: Literal['contracts', 'time_entries', 'leave_balances', 'absences'] | None = None
    # FILL IN: constraints and private validators from spec §2; no additional public methods.

class CompanySelection(BaseModel):
    """Operación única del catálogo o aclaración; ninguna instrucción ejecutable libre."""
    model_config = ConfigDict(extra="forbid")
    operation_id: str | None
    arguments: CompanyArguments
    clarification: str | None
    # FILL IN: constraints and private validators from spec §2; no additional public methods.

class CompanyPolicy(BaseModel):
    """Política de grafo validada; autorización y allowlist nunca derivadas del LLM."""
    model_config = ConfigDict(extra="forbid")
    policy_id: str
    chapter: Literal['finance', 'hr', 'labor', 'operations']
    operation_id: str
    revision: int
    enabled: bool
    knowledge_ids: list[str]
    skill_names: list[str]
    authorization: AuthorizationSpec
    steps: list[ToolCallSpec]
    dataset_names: list[str]
    projects: list[str]
    max_rows: int
    # FILL IN: constraints and private validators from spec §2; no additional public methods.

class CompanyExecution(BaseModel):
    """Resultado interno de la operación, con procedencia y errores sin secretos."""
    model_config = ConfigDict(extra="forbid")
    state: Literal['ok', 'denied', 'ambiguous', 'auth_required', 'tool_failed']
    policy_id: str | None
    revision: int | None
    sources: list[str]
    result: dict[str, Any]
    error: str | None = None
    clarification: str | None = None
    auth_prompt: dict[str, Any] | None = None
    # FILL IN: constraints and private validators from spec §2; no additional public methods.
```

**Why**: Mantener los campos públicos de §2 y validadores privados; extra=forbid corta parámetros inventados.

### `agents/ontology_agent_support/bootstrap.py` (CREATE)

```python
"""Validated immutable seed and request-scoped finance dataset setup."""
from __future__ import annotations
from pathlib import Path
import json
import hashlib
import os
import pandas as pd
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.schema import TenantContext
from parrot.tools.dataset_manager import DatasetManager
from .models import CompanyAgentConfig, CompanyPolicy

async def bootstrap_company_graph(store: SQLiteOntologyGraphStore, ctx: TenantContext, assets_dir: Path) -> None:
    """Validate complete seed before writing; publish ready last; reject changed revisions."""
    # FILL IN: immutable checksum/ready protocol, private validated asset models; AC5/AC13.
    ...

async def configure_finance_datasets(manager: DatasetManager, config: CompanyAgentConfig, assets_dir: Path) -> None:
    """Register synthetic frames or tenant-filtered read-only PostgreSQL tables."""
    # FILL IN: explicit mode split, no_cache, allowed columns and env-only DSN; AC7.
    ...
```

**Why**: Validar el conjunto antes de escribir y publicar ready al final impide servir seeds parciales. Separar registro financiero permite un manager nuevo por petición.

### `agents/ontology_agent/company.ontology.yaml` (CREATE)

```yaml
name: company-demo
version: "1.0"
description: Cuatro capítulos con conocimiento y políticas ejecutables de solo lectura.
entities:
  Chapter: {collection: chapters, key_field: _key}
  Policy: {collection: policies, key_field: _key}
  Knowledge: {collection: knowledge, key_field: _key}
  Source: {collection: sources, key_field: _key}
  Skill: {collection: skills, key_field: _key}
  Employee: {collection: employees, key_field: _key}
relations:
  governed_by: {from: Chapter, to: Policy, edge_collection: governed_by}
  has_knowledge: {from: Chapter, to: Knowledge, edge_collection: has_knowledge}
  uses_source: {from: Policy, to: Source, edge_collection: uses_source}
  requires_skill: {from: Policy, to: Skill, edge_collection: requires_skill}
traversal_patterns: {}
# FILL IN: properties and a pattern per seeded operation, post_action=tool_call.
# Every pattern has query_template: "" and query_templates.sqlite.
# Parameterized joins over active views return one complete policy + knowledge + sources/skills.
# Internal trigger tokens unique and never derived from user input; no static tool_call.
```

**Why**: El YAML usa EntityDef/RelationDef existentes. Las plantillas deben cargar política y revisión en una consulta coherente, sin duplicados por los joins.

### `agents/ontology_agent/company.seed.json` (CREATE)

```json
{
  "revision": 1,
  "chapters": [
    {"_key": "finance", "title": "Finanzas"},
    {"_key": "hr", "title": "Recursos humanos"},
    {"_key": "labor", "title": "Gestión laboral"},
    {"_key": "operations", "title": "Operaciones"}
  ],
  "knowledge": [], "policies": [], "sources": [], "skills": [], "employees": [],
  "relations": {"governed_by": [], "has_knowledge": [], "uses_source": [], "requires_skill": []}
}
```

**Why**: FILL IN: completar colecciones y relaciones con datos de §2, política knowledge-only de cero pasos y operaciones de cada capítulo. Calcular checksum canónico en bootstrap excluyendo marcadores runtime, sin checksum autorreferencial.

### `agents/ontology_agent/finance.fixture.json` (CREATE)

```json
{
  "synthetic": true,
  "finance_actuals": [
    {"tenant_id":"demo-company","period_start":"2026-01-01","account":"sales","category":"revenue","amount":"100.00","currency":"EUR"}
  ],
  "finance_budget": [
    {"tenant_id":"demo-company","period_start":"2026-01-01","account":"sales","category":"revenue","amount":"120.00","currency":"EUR"}
  ]
}
```

**Why**: FILL IN: extender a dos meses, EUR/USD e ingresos/gastos. Derivar expected totals independientes en pruebas; nunca sumar monedas. Fixture local es explícitamente sintética.

### `agents/ontology_agent/finance.schema.sql` (CREATE)

```sql
-- Example administrative preparation only; never execute on agent configure/import.
CREATE SCHEMA IF NOT EXISTS company_demo;
CREATE TABLE IF NOT EXISTS company_demo.finance_actuals (
    tenant_id text NOT NULL, period_start date NOT NULL,
    account text NOT NULL, category text NOT NULL,
    amount numeric(18,2) NOT NULL, currency text NOT NULL
);
CREATE TABLE IF NOT EXISTS company_demo.finance_budget (
    tenant_id text NOT NULL, period_start date NOT NULL,
    account text NOT NULL, category text NOT NULL,
    amount numeric(18,2) NOT NULL, currency text NOT NULL
);
-- FILL IN: explicit deterministic synthetic INSERT statements matching finance.fixture.json.
-- Document use of a separately provisioned readonly role; do not embed credentials or run DDL in tests.
```

**Why**: El script es preparación explícita del perfil conectado; no añade acceso de escritura al agente.

### `agents/ontology_agent/skills/finance-analysis/SKILL.md` (CREATE)

```markdown
---
name: finance-analysis
description: Analiza real y presupuesto por periodo y moneda.
---

# finance-analysis

DatasetManager.get_metadata(name, include_samples=False); DatasetManager.fetch_dataset(name, sql=None, conditions=None, force_refresh=False).

Solo finance_actuals/finance_budget; SQL de política confiable; Decimal; no combinar monedas.

La política del grafo y la autorización prevalecen; esta skill no concede acceso.
Incluye fuente, periodo, policy_id/revision y synthetic en la respuesta cuando corresponda.
Si faltan datos o conexión, indícalo sin inventar cifras ni cambiar de fuente.

<!-- FILL IN: procedimiento, argumentos exactos de cada operación y ejemplo limitado por su política. -->
```

**Why**: Usar nombres y firmas reales impide que la skill enseñe herramientas inexistentes. Revisar coherencia prose/policy sin agregar detector semántico.

### `agents/ontology_agent/skills/employee-directory/SKILL.md` (CREATE)

```markdown
---
name: employee-directory
description: Consulta perfiles y departamentos de empleados ficticios.
---

# employee-directory

DemoWorkforceToolkit.employee_profile(employee_id); DemoWorkforceToolkit.employees_by_department(department).

Solo campos públicos de fixture y roles autorizados; source=demo_workforce, synthetic=true.

La política del grafo y la autorización prevalecen; esta skill no concede acceso.
Incluye fuente, periodo, policy_id/revision y synthetic en la respuesta cuando corresponda.
Si faltan datos o conexión, indícalo sin inventar cifras ni cambiar de fuente.

<!-- FILL IN: procedimiento, argumentos exactos de cada operación y ejemplo limitado por su política. -->
```

**Why**: Usar nombres y firmas reales impide que la skill enseñe herramientas inexistentes. Revisar coherencia prose/policy sin agregar detector semántico.

### `agents/ontology_agent/skills/labor-management/SKILL.md` (CREATE)

```markdown
---
name: labor-management
description: Consulta contratos, jornada, vacaciones y ausencias ficticios.
---

# labor-management

DemoWorkforceToolkit.labor_records(employee_id, record_kind, start_date=None, end_date=None).

Empleado propio o hr_reader; cuatro record_kind; fechas ISO; no decisiones legales ni aprobación.

La política del grafo y la autorización prevalecen; esta skill no concede acceso.
Incluye fuente, periodo, policy_id/revision y synthetic en la respuesta cuando corresponda.
Si faltan datos o conexión, indícalo sin inventar cifras ni cambiar de fuente.

<!-- FILL IN: procedimiento, argumentos exactos de cada operación y ejemplo limitado por su política. -->
```

**Why**: Usar nombres y firmas reales impide que la skill enseñe herramientas inexistentes. Revisar coherencia prose/policy sin agregar detector semántico.

### `agents/ontology_agent/skills/jira-operations/SKILL.md` (CREATE)

```markdown
---
name: jira-operations
description: Consulta métricas de Jira de solo lectura y explica su alcance.
---

# jira-operations

JiraToolkit.jira_search_issues; JiraToolkit.jira_count_issues; JiraToolkit.jira_aggregate_data.

Proyecto permitido y ventana <=31 días; no JQL libre; una página no representa el total; no fetch_all.

La política del grafo y la autorización prevalecen; esta skill no concede acceso.
Incluye fuente, periodo, policy_id/revision y synthetic en la respuesta cuando corresponda.
Si faltan datos o conexión, indícalo sin inventar cifras ni cambiar de fuente.

<!-- FILL IN: procedimiento, argumentos exactos de cada operación y ejemplo limitado por su política. -->
```

**Why**: Usar nombres y firmas reales impide que la skill enseñe herramientas inexistentes. Revisar coherencia prose/policy sin agregar detector semántico.

### `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` (CREATE)

```python
"""Company seed, finance setup and policy execution tests."""
from __future__ import annotations
from pathlib import Path
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.tools.dataset_manager import DatasetManager

def test_company_models_and_assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cinco modelos strict; cuatro capítulos y skills; relaciones válidas; 0–3 pasos y una política knowledge-only."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_seed_atomic_visibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Validar antes de escribir; mismo checksum idempotente; revisión distinta/seed parcial nunca sirve consultas."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_finance_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo usa dos DataFrames; connected registra pg con filtro tenant, columnas y no_cache; falta DSN no hace fallback."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `agents/ontology_agent_support/__init__.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent_support/models.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent_support/bootstrap.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/company.ontology.yaml` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/company.seed.json` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/finance.fixture.json` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/finance.schema.sql` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/skills/finance-analysis/SKILL.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/skills/employee-directory/SKILL.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/skills/labor-management/SKILL.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/skills/jira-operations/SKILL.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC5: cuatro capítulos y cuatro skills cargables con referencias coherentes.
- [ ] AC7: registro DatasetManager correcto para ambos modos, sin ejecutar DDL ni conectar a Postgres real en tests.
- [ ] AC10/13: fixture/política inválida falla antes de escribir, seed parcial nunca ready, import sin credenciales.
- [ ] AC15: públicos limitados a cinco modelos y dos funciones; no nueva API ni dependencia.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_policy.py -q`

## Test Specification

Cargar soporte en tests con monkeypatch.syspath_prepend(root / "agents") antes del import, root derivado de __file__. Preservar el docstring inicial como anchor del test compartido. Doblar add_table_source y fallar cualquier red inesperada.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6279 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6279
- Feature: ontology-agent
- Implementation SHA: a75ca796653e0b61235e3dba27ff3b79742fedea
- Closed at (UTC): 2026-12-09T15:21:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 1114s · Tokens: n/a |
