# HOTFIX-b49f3bc27d06-1: Guardar descriptores MCP seguros con el alcance de la sesión Navigator

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: sdd-worker

## Context

En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/agent.py:998` guarda un ToolManager en la sesión. En la instalación inspeccionada, navigator_session/data.py:184 reserva los objetos no serializables para memoria y navigator_session/storages/redis.py:301 escribe solo session_data(). En la línea 2735 del handler la recuperación en frío hidrata toolkits OAuth, sin reconstruir los servidores de PATCH. En ambas ramas, `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:315` guarda también un diccionario cuando se usa tool_config. Ese camino necesita restauración y filtrado de datos sensibles.

## Scope

Guardar descriptores MCP seguros con el alcance de la sesión Navigator. Mantener los límites del brief y dejar fuera la autenticación MCP autónoma y cualquier cambio en el otro seguimiento de FEAT-1089.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | CREATE | Modelo validado, normalización, lectura y escritura de descriptores de sesión. |
| `packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py` | CREATE | Serialización, alcance, actualización y rechazo de secretos. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.spec import agent_tooling_ref
```

### Existing Signatures to Use

Referencias verificadas en dev (9a59494a18), salvo las indicadas en FEAT-1089 (f8a0908fbd). Comprobar las firmas tras integrar la rama de origen.

- `agent_tooling_ref` en `packages/ai-parrot/src/parrot/tools/spec.py:74`.
- `UserObjectsHandler.configure_tool_manager` en `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:236`.

### Does NOT Exist

El dev de referencia todavía carece de AgentTalk._add_session_mcp_servers. SessionData no serializa gestores vivos.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/spec.py#agent_tooling_ref",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_tool_manager"
  ]
}
```

## Implementation Blueprint

1. Definir la representación serializable versionada con modelos Pydantic v2 y una lista explícita de campos permitidos. Admitir referencias opacas a configuración de servidor. Excluir credenciales, cabeceras, secretos de entorno, URLs sensibles, clientes y objetos ToolManager. Rechazar entradas que no puedan reconstruirse de forma segura.
2. Vincular cada conjunto al sujeto y tenant autorizados y a agent_tooling_ref dentro de la sesión Navigator validada. Usar su ciclo de vida y una clave sin colisiones. No usar el identificador de sesión de chat del cuerpo. Ignorar documentos de otro ámbito, corruptos o de versión desconocida sin conectar.
3. Normalizar las formas directa y anidada siguiendo la precedencia de configure_tool_manager. Mantener la semántica de actualización por nombre, evitar duplicados, conservar la configuración si no se envía el campo y definir vaciado explícito. Reasignar el documento completo para activar la persistencia.

## Acceptance Criteria

- [x] Reconstruir SessionData exclusivamente con session_data() serializado. Los descriptores sobreviven y los gestores no aparecen en los datos persistidos.
- [x] Variar tenant, usuario, agente y sesión de uno en uno. Ningún ámbito ajeno puede restaurar una configuración. Probar revocación, expiración, versión desconocida y copia dañada.
- [x] Las dos formas de entrada producen descriptores equivalentes. Probar actualización repetida, omisión y lista vacía. Inspeccionar que datos persistidos, excepciones y logs excluyan secretos.
- [x] Pasan los comandos indicados y la revisión de lint de los archivos afectados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py -q`

## Test Specification

Crear casos parametrizados para la matriz de aceptación y pruebas de regresión contra el comportamiento anterior. Verificar también que la entrada no se muta.

## Agent Instructions

Implementar ahora en la rama local de ejecución del brief, que ya incluye FEAT-1089 en 9b774ce9f4. Revalidar contra dev antes de publicar. Revisar dependencias en `sdd/briefs/mcp-redis-session-persistence.index.json`. Verificar rutas y firmas antes de implementar. Usar el entorno compartido con PYTHONPATH del worktree, registrar resultados en `artifacts/logs/` y cerrar con el flujo SDD del repositorio.

## Completion Note

Implementación en `ca192d5e5e292e16b3e75b490b7d69c470b806a1`.

Se validaron 26 casos de descriptores y 2 de preferencias con Redis real. La prueba de aislamiento de FEAT-1089 pasó antes de modificar el handler. La revisión de lint no produjo cambios, errores ni omisiones. Evidencias locales en `artifacts/logs/b49f3bc27d06-task1.log` y `artifacts/logs/b49f3bc27d06-task1-lint.log`.

Reuse Assessment | `UserObjectsHandler.configure_tool_manager` (user_objects.py, líneas 276–315) fija la precedencia de la forma anidada. Su copia de parámetros sin filtrar no sirve para la persistencia.
Decision | Se reutilizan `agent_tooling_ref` y la reasignación de `SessionData`. El modelo Pydantic v2 aplica la misma lista de campos permitidos al escribir y leer. El almacén de preferencias no aísla sesiones.
Close | La omisión conserva la configuración y una lista vacía la borra. La tarea 2 resuelve referencias y comprueba la autorización antes de conectar.
