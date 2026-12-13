# TASK-6280: Toolkit ficticio de RRHH y gestión laboral

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implementar M3 de la especificación aprobada: Toolkit ficticio de RRHH y gestión laboral. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses AbstractToolkit (toolkit.py:232), DNE-3 · est. 140 LOC

- Implementar tres métodos públicos exactos de M3; modelos privados de Employee, Contract, TimeEntry, LeaveBalance, Absence con extra=forbid y referencias verificadas.
- Llamar super().__init__(**kwargs); validar la fixture completa antes de permitir consultas. No red, Workday, credenciales ni escritura.
- employee_profile valida ID y devuelve not_found si falta; employees_by_department orden estable y campos públicos; labor_records valida record_kind y fechas ISO antes de filtrar empleado/periodo.
- Cada resultado de registro incluye synthetic=true/source=demo_workforce y tipo; para lista de departamento incluir metadatos por elemento manteniendo list[dict]. No mezclar empleados.
- Fixture contiene cinco conjuntos sintéticos; errores son ValueError/validación Pydantic consistente. Permisos son responsabilidad del ejecutor, no se inventa contexto de usuario.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py` | CREATE | M3: entrega declarada |
| `agents/ontology_agent/workforce.fixture.json` | CREATE | M3: entrega declarada |
| `packages/ai-parrot-tools/tests/test_demo_workforce.py` | CREATE | M3: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from parrot.tools.toolkit import AbstractToolkit
from pathlib import Path
import pytest
from parrot_tools.demo_workforce import DemoWorkforceToolkit
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/toolkit.py:366` — `AbstractToolkit.__init__`: `def __init__(self, **kwargs)`.
- `packages/ai-parrot/src/parrot/tools/toolkit.py:544` — `AbstractToolkit.get_tools`: `def get_tools(self, permission_context: Optional['PermissionContext']=None, resolver: Optional['AbstractPermissionResolver']=None) -> list[AbstractTool]`.
- `packages/ai-parrot/src/parrot/tools/toolkit.py:232` — `AbstractToolkit`: `class AbstractToolkit(ServerManagedToolkit, ABC)`.

### Planned dependency contracts

Los símbolos nuevos de esta tarea se definen en los bloques siguientes; no asumir que ya existen.

### Does NOT Exist

- DemoWorkforceToolkit no existe. WorkdayToolkit existe pero no es la fuente ficticia solicitada.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py",
      "action": "CREATE"
    },
    {
      "path": "agents/ontology_agent/workforce.fixture.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_demo_workforce.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. Independiente: usa AbstractToolkit ya existente y su propia fixture; no necesita el backend ni los modelos del agente.

## Implementation Blueprint

### Steps (in order)

1. Validar modelos y referencias al construir — porque un fixture inconsistente no debe servir datos parciales.
2. Implementar lecturas puras por empleado/departamento/periodo — porque se requiere un reemplazo ficticio reproducible.
3. Comprobar superficie exportada y marcadores synthetic — porque AbstractToolkit expone métodos públicos automáticamente.

### `packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py` (CREATE)

```python
"""Read-only synthetic workforce toolkit."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from parrot.tools.toolkit import AbstractToolkit

class DemoWorkforceToolkit(AbstractToolkit):
    """Solo datos ficticios, sin red/escrituras."""
    def __init__(self, fixture: dict[str, Any], **kwargs: Any) -> None:
        """Valida todos los registros antes de aceptar consultas."""
        ...  # FILL IN: __init__ conforme a Scope y AC de esta tarea.
    async def employee_profile(self, employee_id: str) -> dict[str, Any]:
        """Perfil ficticio; ValueError ante ID inválido; not_found si no existe."""
        ...  # FILL IN: employee_profile conforme a Scope y AC de esta tarea.
    async def employees_by_department(self, department: str) -> list[dict[str, Any]]:
        """Directorio estable, solo campos públicos de la fixture."""
        ...  # FILL IN: employees_by_department conforme a Scope y AC de esta tarea.
    async def labor_records(self, employee_id: str, record_kind: Literal['contracts', 'time_entries', 'leave_balances', 'absences'], start_date: str | None=None, end_date: str | None=None) -> dict[str, Any]:
        """Filtra empleado/periodo ISO; nunca devuelve registros de todos los empleados."""
        ...  # FILL IN: labor_records conforme a Scope y AC de esta tarea.
```

**Why**: Heredar AbstractToolkit genera las herramientas; helpers/modelos privados impiden ampliar accidentalmente la superficie pública.

### `agents/ontology_agent/workforce.fixture.json` (CREATE)

```json
{
  "employees": [
    {"employee_id":"E001","name":"Alex Demo","department":"Operations"},
    {"employee_id":"E002","name":"Sam Demo","department":"Finance"}
  ],
  "contracts": [{"record_id":"C001","employee_id":"E001","start_date":"2025-01-01","end_date":"2026-12-31","kind":"demo"}],
  "time_entries": [{"record_id":"T001","employee_id":"E001","date":"2026-01-15","hours":"8.00"}],
  "leave_balances": [{"record_id":"L001","employee_id":"E001","date":"2026-01-31","days":"12.00"}],
  "absences": [{"record_id":"A001","employee_id":"E001","start_date":"2026-01-20","end_date":"2026-01-21","kind":"leave"}]
}
```

**Why**: FILL IN: registros de E002 y casos de límites de periodo. Mantener IDs únicos/referencias/fechas válidas y evitar salarios, salud o identificadores personales reales.

### `packages/ai-parrot-tools/tests/test_demo_workforce.py` (CREATE)

```python
"""Synthetic workforce tools and fixture validation tests."""
from __future__ import annotations
from pathlib import Path
import pytest
from parrot_tools.demo_workforce import DemoWorkforceToolkit

def test_fixture_integrity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cinco conjuntos; IDs duplicados, referencias rotas, fechas invertidas y horas negativas se rechazan al construir."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_directory_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Perfil y departamento estables, not_found y validación de IDs, solo campos públicos."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_labor_kinds_and_periods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Parametrizar cuatro tipos y límites de fechas; no filtrar todos los empleados; source/synthetic presentes."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

def test_tool_surface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Solo tres operaciones de dominio, docstrings completos y cero I/O de red o escrituras."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `agents/ontology_agent/workforce.fixture.json` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot-tools/tests/test_demo_workforce.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC8: tres operaciones y cuatro tipos laborales completos, aislados por empleado.
- [ ] Entradas inválidas fallan; unknown employee tiene resultado explícito; fuente sintética visible.
- [ ] Sin herramientas extra de negocio, conexiones externas ni modificación de Workday.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_demo_workforce.py -q`

## Test Specification

Cargar fixture mediante root derivado de __file__; mutar copias por caso adversario y verificar que no cambian datos del toolkit original. No usar red.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6280 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6280
- Feature: ontology-agent
- Implementation SHA: 2c7d2cfdae294d8583b1b4c0bf3643a6e48d068e
- Closed at (UTC): 2026-12-09T14:44:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 422s · Tokens: n/a |
