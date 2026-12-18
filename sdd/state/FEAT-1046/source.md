---
kind: file
jira_key: null
fetched_at: 2026-12-18T22:29:00Z
summary_oneline: "Ciclo de vida de los pools REPL: cierre determinista por turno (A) y pool por agente con worker exclusivo por sesión y una reserva prewarmed (B)"
file_path: ~/proyectos/navigator/navigator-agent-server/sdd/proposals/repl-worker-pool-lifecycle.proposal.md
---

<!-- User note accompanying the invocation (verbatim):
Está estructurada en dos etapas:
 • Corrección inmediata: cierre determinista de pools privados, eliminación de tareas residuales y liberación de referencias a DataFrames.
 • Rediseño: un pool por agente y proceso servidor, una reserva prewarmed y un worker exclusivo por sesión activa.
Incluye también: referencias a los informes, benchmarks y mediciones originales; componentes y métodos de ai-parrot que deben modificarse; ciclo de vida completo, concurrencia, aislamiento, cancelaciones y recuperación de errores; configuración inicial recomendada, observabilidad y límites de memoria; siete criterios de aceptación, pruebas de carga, despliegue y reversión.
He validado los nueve enlaces y contrastado las cifras con las 69 muestras registradas.
Note: relative links in the body resolve against the navigator-agent-server repo, not ai-parrot.
-->


# Ciclo de vida de los pools REPL y reutilización segura por sesión

## 1. Decisión propuesta

**Cerrar ahora los pools privados al terminar su turno. Introducir después un pool acotado por agente lógico y proceso servidor, con un worker exclusivo por sesión que use el REPL y una sola reserva limpia por pool.** Activar la segunda etapa en VerizonAnalyst cuando supere las pruebas de aislamiento, memoria y concurrencia. Mantener el modo privado corregido como vía de reversión.

El objetivo es que el número de procesos, tareas y referencias a datos dependa de las sesiones vigentes y de límites explícitos. Hoy crece con el historial de consultas. La corrección pertenece a ai-parrot y ai-parrot-server. [VerizonAnalyst](../../agents/verizon_analyst.py) será el primer consumidor. Se conserva el aislamiento en proceso hijo, la caché autorizada del catálogo y el contrato público de ejecución del REPL.

## 2. Evidencia y límites de las afirmaciones

| Fuente | Hallazgo | Consecuencia |
|---|---|---|
| [Informe del pod](../../artifacts/verizon-analyst-memory-analysis.md), producción, 3.0.2 | 24 clones, 72 arranques, 24 expulsiones de sesión y 48 reservas vivas de unos 175 MiB cada una. Una llevaba más de 27 h. | Dos reservas por turno explican unos 350 MiB adicionales por consulta REPL. Los 2,7 GiB de PSS del padre incluyen más componentes que la caché. |
| [Perfil de memoria](../../docs/verizon-analyst-memory.md) y [48 muestras](../../docs/verizon-analyst-memory.jsonl) | En 3.0.2 quedaron 2, 4 y 6 reservas tras los TTL, con dos PID nuevos por turno. PSS acumulada de 339,0, 672,9 y 1021,7 MiB. | El orden de magnitud estimado de 337 MiB por turno concuerda con la media observada de 340,6 MiB. Subir el límite del pod solo aumenta el margen. |
| Misma serie, fases `idle`, `closed` y `shutdown` | En el checkout local sin cierre, después de tres turnos quedaban cero hijos y tres tareas con sus managers y tres DataFrames sintéticos vivos. El cierre por turno dejó los contadores a cero también en 3.0.2. | La expulsión de procesos por TTL es insuficiente. La limpieza final del perfilador dejó cero `repl_worker` en las seis corridas. Se debe evaluar antes de esa limpieza. |
| [Benchmark de latencia](../../docs/verizon-analyst-memory.md#latencia-del-prewarm-y-reutilización) y [21 registros](../../docs/verizon-analyst-prewarm.jsonl) | Diez reservas tardaron 2,073 s de mediana desde `start()` hasta disponibilidad. El contador interno marcó 320 ms. Primera suma con dos reservas privadas en 2071 ms y sin reservas en 2008 ms. Resultado y dos reservas disponibles en 4187 ms. | El arranque en paralelo con la primera llamada llega tarde para acelerarla. En cinco pools privados quedaron sin usar las diez reservas. Medir el tiempo desde el padre. |
| Benchmark, modos `shared` y `session` | Con una reserva ya lista, primera suma en 21,67 ms de mediana. Cinco sesiones y una reserva usaron seis PID y 1022 MiB. En otra corrida, cinco turnos posteriores en el mismo PID tardaron 7,84 ms de mediana con reset, datos nuevos y suma. | Una reserva compartida puede reducir la espera. Reponerla tardó 2,035 s de mediana. El ensayo esperó la reposición entre sesiones. Faltan pruebas de ráfagas y con datos reales. |

**Versiones y entorno.** Se comparó la etiqueta `3.0.2` (`08cf528d9d`) con el checkout `0df3794ff5`, que incluye `ccbd738fda`. No se ensayó ese commit de forma aislada. El archivo local `env/prod/.env` ya declara `PYTHON_REPL_PREWARM_WORKERS=0`. Con ese ajuste, 3.0.2 usa dos reservas y el checkout local usa cero. Cambiar solo el entorno no corrige la imagen desplegada. Verificar el valor efectivo en el proceso al desplegar.

Las pruebas locales usaron 15 000 filas sintéticas, TTL reducido para memoria y afinidad a dos núcleos para latencia. Excluyen HTTP, LLM y catálogo de producción. Las latencias son referencias, no objetivos de Fargate. El informe del pod está en `artifacts/`, excluido de Git. La tabla conserva los datos necesarios para revisar la propuesta sin ese archivo.

## 3. Causa y puntos de intervención

Las rutas siguientes son relativas a los paquetes de ai-parrot. Los nombres de las interfaces nuevas son propuestas.

| Componente | Comportamiento actual y cambio |
|---|---|
| `ai-parrot-server/src/parrot/handlers/agent.py`, `_bind_session_datasets` | Cada petición crea un clon. El `ExitStack` restaura los ámbitos, pero carece de cierre asíncrono del pool. Registrar la limpieza al crear el clon, incluidas las reanudaciones. |
| `ai-parrot/src/parrot/bots/data.py`, `_catalog_snapshot_operation` | Las llamadas directas también pueden crear un clon. Usar el mismo gestor de turno en ambas rutas. Si ya hay un clon ligado, respetar al propietario exterior. |
| `parrot/tools/pythonpandas.py`, `create_session_clone` | Cada clon recibe un identificador nuevo, comparte executor y empieza sin pool. Conservar el clon por turno para aislar permisos y datos. Separar su identidad de la identidad estable de una sesión. |
| `parrot/tools/pythonrepl.py`, `_acquire_worker_pool` | Introducir adquisición explícita de un pool propio o prestado. Mantener creación diferida. El cierre debe consultar la referencia existente sin crear recursos. |
| `parrot/tools/repl_worker/pool.py`, `_ensure_started`, `acquire`, `release`, `shutdown` | La tarea de mantenimiento hereda el contexto del turno. `release()` actualiza la actividad. Distinguir fin de operación, fin de turno, destrucción de sesión y apagado. |
| `parrot/tools/repl_worker/handle.py` y `transport.py` | Verificar finalización y espera del hijo, observadores, pipes, descriptores y bloques de memoria compartida, incluso si falla el arranque o se cancela una transferencia. |

## 4. Implementación por etapas

### A. Corrección entregable de forma independiente

1. Incorporar en la versión publicada la expulsión de reservas inactivas y la lectura de la configuración de prewarm. Para clones privados de un turno fijar cero reservas al construir su configuración, sin mutar el objeto del tool original.
2. Añadir un cierre asíncrono idempotente al tool y registrar su ejecución mediante `AsyncExitStack` o un gestor asíncrono equivalente. Al salir del turno, esperar `shutdown()` del pool propio si llegó a crearse. Conservar el executor prestado. El propietario del executor lo cerrará al terminar su vida útil.
3. Ejecutar el cierre tras el último consumidor del REPL, incluidos la materialización de resultados, el final o abandono del stream y la desconexión del cliente. En errores, cancelación o timeout, asegurar que la limpieza termine bajo supervisión, con plazo y escalado a terminación forzada del hijo. Propagar la excepción original.
4. Desvincular callbacks y getters del DatasetManager que aún apunten al clon descartado. Comprobar la identidad del enlace antes de retirarlo para proteger un turno posterior. Soltar referencias a snapshots, locales y resultados del turno sin vaciar la caché autorizada.
5. Crear las tareas internas de larga vida con contexto limpio o una lista explícita de valores permitidos. Aplicarlo a mantenimiento, reposición, lectura de pipes y observación. En Python 3.11+ usar un `contextvars.Context()` nuevo por tarea. No capturar el clon, el request ni el manager en cierres o callbacks.

### B. Pool administrado por agente

**Propiedad.** El registro de pools pertenece al ciclo de vida de la aplicación en su proceso y event loop. Resolver una instancia por agente lógico y configuración de aislamiento compatible. Las instancias temporales por usuario obtienen un préstamo del registro. Serializar la creación para que dos primeras solicitudes concurrentes no creen pools duplicados. El pool y su executor solo reciben configuración estable, sin credenciales, rutas privadas ni datos del primer solicitante. Si el entorno de ejecución exige recursos específicos del usuario, aislarlos antes de habilitar el modo compartido o conservar el modo privado.

**Identidad.** Resolver en el servidor una clave interna que incluya agente, tenant, usuario autenticado y sesión autorizada. Evitar claves basadas solo en un identificador aportado por el cliente. Para llamadas sin identidad estable usar el modo privado. Entre procesos o réplicas se permite un arranque en frío. La corrección de los resultados debe ser independiente de la afinidad con una réplica.

| Transición | Acción y garantía |
|---|---|
| Arranque del agente | Registrar propietario y límites. En modo compartido, preparar como máximo una reserva sin datos antes de la primera consulta, fuera del contexto de petición. Tras inactividad prolongada permitir que el pool quede vacío. |
| Primer uso REPL del turno | Adquirir acceso exclusivo para la sesión. Usar su worker válido, asignar una reserva virgen o arrancar en frío dentro del límite. Un turno que no usa REPL no obtiene un worker de sesión. |
| Reserva consumida | Reponer en segundo plano con una sola operación en curso, solo si hay capacidad y memoria. No reponer por efecto del propio barrido de inactividad. |
| Nuevo turno de la misma sesión | Revalidar identidad, permisos y fuentes. Reinicializar el namespace mediante el handle, invalidar el seguimiento de datos ya enviados e inyectar solo los autorizados. Si cambia el ámbito de seguridad o falla la limpieza, destruir el proceso antes de ejecutar. |
| Llamadas sucesivas del turno | Conservar el mismo worker y sus variables hasta finalizar el turno. El bloqueo abarca el turno REPL completo, sin intercalar llamadas de otro turno de la misma sesión. |
| Fin de turno | Limpiar datos temporales y referencias del clon. Liberar el préstamo en `finally`, registrar la última actividad con reloj monotónico y soltar el bloqueo. Mantener el pool compartido. Si el estado del worker es incierto, retirarlo. |
| Logout, sesión expirada, permisos revocados o TTL | Invalidar la asignación y destruir el proceso. Retirar mapas, historial de reinicios y bloqueos sin usuarios pendientes. El barrido por TTL excluye los préstamos activos. Una revocación impide nuevas operaciones y cancela las afectadas. |
| Fallo, presión de memoria o límite alcanzado | Eliminar reservas primero. Rechazar o esperar con plazo acotado si no hay cupo. Destruir procesos dañados y limitar reinicios. No repetir automáticamente código que pudo tener efectos laterales. |
| Recarga, retirada del agente o apagado | Marcar el pool en cierre, rechazar nuevas adquisiciones, drenar préstamos con plazo, cancelar y esperar tareas internas, terminar y recoger hijos y cerrar el executor propio. Eliminar el registro. Un arranque tardío debe destruir su hijo al detectar el cierre. |

**Aislamiento.** Una reserva se asigna una sola vez. Un proceso que ejecutó código de usuario jamás vuelve a la lista de reservas ni pasa a otra sesión. El reset del namespace no demuestra aislamiento de módulos, archivos, hilos o estado nativo. Comprobar que el estado residual sea compatible con el contrato del agente. Si no puede garantizarse, destruir el worker al terminar el turno. Mantener los límites del sandbox y prohibir la ejecución automática en el proceso principal ante fallos.

**Concurrencia y presupuesto.** Contabilizar sesiones, reservas, arranques y procesos en retirada hasta confirmar su salida. Reservar el cupo bajo bloqueo antes del spawn y devolverlo en todas las rutas de error. No sostener el bloqueo global durante E/S. Al competir por la última plaza, priorizar una sesión sobre una reserva. Aplicar también un presupuesto global por proceso para que varios agentes no multipliquen los límites del pod.

### C. Configuración inicial y observabilidad

| Parámetro | Valor inicial propuesto para VerizonAnalyst |
|---|---|
| `PYTHON_REPL_POOL_SCOPE` (nuevo) | `turn` durante A y en reversión. `agent` en el canario B. |
| `PYTHON_REPL_PREWARM_WORKERS` | 0 en A. En B respetar el 0 existente y cambiar explícitamente a 1 solo para probar la reserva compartida. |
| `PYTHON_REPL_MAX_WORKERS` | 6 por pool, incluida la reserva. Con seis sesiones activas quedan cero reservas. |
| `PYTHON_REPL_IDLE_TTL_SECONDS` | 600 s desde la devolución del préstamo. Validar frente a la distribución real entre turnos. |

Los valores de 6 y 600 s son hipótesis para el canario. Dimensionar con memoria disponible del cgroup, pico del padre, memoria de sesiones con datos reales, concurrencia, CPU y margen de seguridad. Las mediciones de workers casi vacíos no fijan el límite seguro. Permitir ajustes por agente y publicar procedencia y valores efectivos al arrancar. Evitar cambiar el comportamiento de otros agentes por una variable global de Verizon.

Medir por agente y proceso los pools y tareas vivos, workers por estado, préstamos activos, esperas, arranques en frío, reservas consumidas, reutilizaciones de sesión, cierres por motivo, errores y reinicios. Medir desde el padre los tiempos hasta disponibilidad, primera ejecución, reposición y cierre. Correlacionar con PSS de padre e hijos, uso del cgroup, descriptores y memoria compartida. Evitar identificadores de usuario, sesión, código o datos en etiquetas y logs. Alertar si el total supera el límite, si hay hijos sin propietario o si los recursos privados sobreviven al plazo de limpieza.

## 5. Criterios de aceptación y pruebas

| ID | Prueba | Resultado exigido |
|---|---|---|
| AC1 | Repetir tres turnos privados, con y sin REPL, en éxito, excepción, timeout, cancelación, streaming y llamada directa. | Antes del cierre final del perfilador, cero hijos, tareas y callbacks propios del clon descartado. Las referencias débiles a managers y frames sintéticos sin otro propietario expiran tras GC. Cerrar dos veces es seguro. |
| AC2 | Verificar configuración con 0 y 1, con dos instancias temporales del mismo agente y dos agentes distintos. | El 0 se respeta. Un solo pool por agente y proceso compatible. Como máximo una reserva en el canario. Ningún agente recibe la configuración privada de otro. |
| AC3 | Cinco sesiones secuenciales con reposición completa y límite 6. Después, ráfaga superior al límite. | En el caso secuencial cada reserva se consume una vez y hay como máximo seis hijos. Bajo carga se respeta el límite contando arranques. La espera termina dentro del plazo configurado. |
| AC4 | Seis turnos con datos cambiantes y dos turnos concurrentes de una sesión. Repetir con igual ID de sesión y distinto tenant o usuario. | Se reutiliza PID solo dentro de la misma identidad válida y sin fallos. Las sumas reflejan los datos actuales. No hay intercalado ni acceso a variables, archivos o datos ajenos. La revocación destruye el proceso. |
| AC5 | Mantener una ejecución activa más que el TTL. Devolverla y esperar TTL más un barrido. Probar también cierre explícito de sesión. | La ejecución activa sobrevive al barrido. Tras inactividad quedan cero hijos y asignaciones. Como máximo una tarea de mantenimiento por pool compartido, sin contexto de turno. Cerrar sesión elimina su worker sin esperar al TTL. |
| AC6 | Interrumpir spawn, reposición, inyección y apagado. Simular crash, presión de memoria y fallo de reset. | Sin hijos huérfanos, cupos perdidos ni reutilización de procesos dudosos. Tras apagar el propietario quedan cero pools, tareas y ejecutores propios. Verificar también los bloques de memoria compartida y descriptores. |
| AC7 | Ejecutar en staging tres ciclos de 24 turnos con descansos mayores al TTL, sesiones repetidas, nuevas y concurrentes. | Tras cada descanso los contadores vuelven a su base. Comparar PSS del padre, hijos y cgroup con la caché estabilizada. Investigar crecimiento sostenido entre ciclos antes de ampliar el despliegue. Registrar percentiles de latencia y tasa de aciertos de reserva. |

Incluir pruebas unitarias con reloj controlado, pruebas de integración con procesos reales y pruebas del handler con streaming y cancelación. El aviso de `resource_tracker` del benchmark de sesión requiere comprobar el ciclo de los bloques IPC, aunque la inspección posterior de `/dev/shm` dio cero entradas.

## 6. Reproducción, entrega y reversión

- [Perfilador de memoria](../../tools/profile_verizon_memory.py). Comparar las fases posteriores a cada turno con y sin `--close-per-turn`. En el modo compartido añadir al perfilador una ruta que use la implementación pública y mida antes de cerrar el propietario.
- [Benchmark de prewarm](../../tools/profile_verizon_prewarm.py). Ejecutar el modo normal y `--session-only` según el [procedimiento](../../docs/verizon-analyst-memory.md#reproducción). El prototipo inyecta el pool y la identidad en campos privados. Repetir mediante el handler real para demostrar que el despliegue usa el diseño previsto.
- **Entrega A** en ai-parrot y ai-parrot-server. Publicar versiones compatibles y verificar en la imagen de navigator-agent-server la revisión efectiva, el cierre y el prewarm cero. Ejecutar AC1 y las rutas de fallo aplicables antes de ampliar.
- **Entrega B** detrás del selector de ámbito. Validar AC1–AC7 y comparar el modo privado con el compartido primero sin reservas y después con una. Decidir si mantener la reserva según aciertos, latencia y presupuesto observados. Confirmar qué evento del servidor representa el fin de sesión en cada canal y conectar su invalidación al registro.
- **Reversión** ante fallos de aislamiento, procesos sin dueño, crecimiento sostenido o saturación. Desactivar el modo compartido, drenar y cerrar los pools existentes y volver a A con cero reservas. Conservar la versión que garantiza el cierre por turno. Volver a 3.0.2 reintroduciría la retención.

Quedan fuera de este cambio el redimensionamiento de Fargate, la eliminación de la caché del catálogo y la persistencia de namespaces entre réplicas.
