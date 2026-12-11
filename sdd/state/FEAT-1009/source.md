---
kind: inline
jira_key: null
fetched_at: 2026-12-11T01:05:26Z
summary_oneline: Integrar el resolutor de capacidades de Roost en OntologyAgent (FEAT-1007) para delegar consultas a agentes locales y remotos
---

# Source — roost_squawk_agent

## Request (verbatim)

Buscamos integrar el resolutor de capacidades de agentes de "Roost" en el OntologyAgent (FEAT-1007)
para que este agente pueda ubicar otros agentes (locales y remotos) y enviarles un request para
obtener información.

## Question that originated it (verbatim)

> podría un agente OntologyAgent tal y como lo estamos trabajando en FEAT-1007, ser capaz de ejecutar
> un proceso de delegación a otro agente externo a él con el conocimiento que el usuario necesita esto
> sin tener que usar A2A y tener que declarar ese agente B como Tool del agente A?, ya que empezamos a
> definir un protocolo de comunicación como Roost, podríamos hablar que el agente pueda comunicarse con
> otros agentes locales y remotos?

## Prior answer supplied with the request (unverified input — to be checked by research)

Sí, y casi todo el mecanismo ya existe: es Roost (FEAT-747). Lo que falta es conectarlo al turno
gobernado de `OntologyAgent`; hoy no están unidos.

### Lo que ya hay

- **Herramientas genéricas en vez de una por agente.** `RoostToolkit` (`parrot/roost/toolkit.py`) da al
  LLM `find_agents`, `send` (inform / request / query / subscribe), `report`, `call_for_proposals` y
  `watch`. El agente A no declara a B: lo descubre por capacidad y le habla por nombre.
- **Descubrimiento por capacidad.** Cada agente anuncia `capabilities` en su `RoostAgentConfig` del
  registro. `AgentRegistry.find_capability(query, caller=...)` devuelve solo lo que cubre el
  `InterAgentGrant` de quien llama y deniega si no hay grant.
- **Local y remoto en el mismo directorio.** Los carriers cubren mismo proceso, mismo host (memoria
  compartida), red (event bus) y Matrix. Las entradas `a2a` y `squawk` se clasifican como
  `Locality.REMOTE`, y el ranking prefiere lo más cercano y barato.
- **Identidad del usuario en el mensaje.** `RoostEndpoint` estampa en cada mensaje saliente el
  `PermissionContext` del request en curso, así que B puede aplicar sus propias policies al mismo usuario.
- **Auditoría y límites.** Hay ledger por conversación, `trace_id` (FEAT-790), presupuesto de saltos y
  tokens, y fallos tipados.

### Lo que falta

1. **Ningún bot monta su `RoostEndpoint`.** Fuera de los tests, solo lo construye el transporte de
   Matrix crew. `AgentTool` usa Roost únicamente si ambos lados ya tienen endpoint, y sigue siendo el
   patrón "B como tool de A".
2. **El grant es estático por agente, no por turno.** En FEAT-1007 las herramientas dependen de las
   policies del llamante. La delegación debería ser la intersección del grant de A con lo que la policy
   del usuario autoriza en ese turno. Esa atenuación hoy solo existe para Contract Net
   (`GrantPolicy.attenuate`).
3. **Solo lectura.** FEAT-1007 exige que toda herramienta guardada sea de lectura. `query` encaja;
   `request` ejecuta una capacidad en el receptor y puede tener efectos, así que quedaría fuera del
   primer corte.
4. **Lado receptor sin verificar.** Existe `squawk_bridge.resolve_authority`, pero no comprobé que el
   turno de B republique esa identidad en su ContextVar. Si no lo hace, B respondería con su propia
   autoridad y no con la del usuario.
5. **Remoto entre dominios de confianza sin verificar.** Roost se define como subprotocolo local. Para
   remoto existe `find_and_mount`, que monta capacidades vía el satélite `ai-parrot-squawk`, pero no
   verifiqué un `query` de extremo a extremo contra un agente `REMOTE`.

### Cómo lo haría

Lo dejaría fuera de FEAT-1007 y lo haría como feature aparte encima, porque el esquema del spec ya lo
admite sin cambios: un `ToolGrant` es `toolkit` + `method` + `guards`, y `RoostToolkit` es un toolkit más.

```yaml
operations:
  consult_legal:
    group: delegation
    description: consultar al agente legal sobre contratos
    tools:
      - {toolkit: Roost, method: find_agents}
      - {toolkit: Roost, method: send, guards: [roost_query_only, roost_capabilities]}
```

- **Fábrica `Roost`:** construye el endpoint del agente y devuelve el toolkit para el turno.
- **Dos guardas con nombre:** una fuerza `performative == "query"` y la otra limita el receptor a las
  capacidades que la policy concede.
- **Promoción posterior:** si un segundo agente repite el patrón, pasaría a una sección `delegates:` de
  primera clase en el YAML.

El trabajo nuevo es la fábrica del endpoint en `OntologyAgent`, las dos guardas, la atenuación por
turno y cerrar los puntos 4 y 5.

`wikitoolkit` no estaba instalado en ese contenedor, así que la revisión fue por lectura directa del
código y los specs. El siguiente paso natural es un `/sdd-brainstorm` de "delegación gobernada vía
Roost" que parta de estos cinco huecos.
