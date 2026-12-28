---
kind: file
jira_key: null
fetched_at: 2026-12-27T13:50:51Z
summary_oneline: Extract the whole SDD flow from ai-parrot core into packages/parrot-sdd (dist parrot-sdd, import parrot.sdd), ready to move to its own repo
---

# Request (owner, 2026-12-27, verbatim)

> Separar todo el flujo SDD (Spec-Driven Development) en su propio repositorio (para este spec, en un
> sub-package dentro de "packages" que luego moveremos a su propio repo "parrot-sdd" para extraer una
> lógica destinada al trabajo de agentes con flujo SDD del codebase del core de ai-parrot, utilizando
> este documento como base `sdd/proposals/sdd-migration.proposal.md`, con la guía del brainstorm
> `sdd-core-boundary`.

Follow-up (same session): "podrías lanzar un sdd-proposal para hacer un research-first sobre el codebase
de los cambios necesarios del flujo sdd, es mi recomendación".

# Owner decisions already taken (discovery rounds, 2026-12-27)

- Flow: `type: feature`, `base_branch: dev`.
- Scope: ONE feature = core/SDD boundary (the five seams of `sdd-core-boundary`) + package creation +
  moving code, assets and tests. `sdd-core-boundary` is absorbed by this feature.
- Layout: `packages/parrot-sdd/`, distribution `parrot-sdd`; import name stays `parrot.sdd` (PEP 420).
- Done means, all four: core works without the package; tests and assets moved; own release on PyPI;
  the SDD -> core contract is declared.
- Settings for `sdd/config.json`: a new neutral module in core (not under `parrot.knowledge.wiki`,
  not inside `parrot.conf`); `parrot.sdd.config` re-exports it.
- SDD services for the dev-loop and the wiki: one small protocol per area, not a single provider.
- Every test that names `parrot.sdd` moves to the `parrot-sdd` package; core keeps tests against fakes.
- Versioning: `parrot-sdd` has its own version from the start, with an `ai-parrot>=X` pin.

Decisions carried over from `sdd-core-boundary` (2026-12-17/18): `wikitoolkit` stays in core;
`parrot/flows/dev_loop/sdd_coder/` stays in core for now; no core file may name `parrot.sdd`
(not at module level, not lazily, not as a string); SDD owns the agent prompts and the dev-loop fails
clearly without SDD; the FEAT-633 "no satellite" clause is superseded; the package depends on
`ai-parrot` (a lighter install is not a goal).

# Input documents

- `sdd/proposals/sdd-migration.proposal.md` (below, verbatim) — the November evaluation.
- `sdd/state/FEAT-1090/inputs/sdd-core-boundary.brainstorm.md` — copy of the brainstorm from branch
  `ccr-98e71545-xfrq4n` (commit 81a198233f), which is not on `dev`.

---


# Evaluación: extraer el flujo SDD a un paquete `parrot-sdd`

## Contexto
FEAT-633 (Parrot installer) dejó el flujo SDD dentro del core: `packages/ai-parrot/src/parrot/sdd/`
se instala con `parrot sdd install`. La pregunta: ¿cuánto cuesta sacarlo a un paquete `parrot-sdd`
que dependa de `ai-parrot` core, para desvincular el flujo (usable por cualquier repo) del monorepo?

**Antecedente:** esto ya se propuso como FEAT-583 (`ai-parrot-sdd` / `parrot_sdd`) y FEAT-633 lo
rechazó explícitamente (brainstorm L48, spec L150, L393: "never create these"). El argumento era
"el flujo son archivos markdown". Ese supuesto ya no se cumple: `parrot.sdd` hoy tiene
**~12.250 líneas de Python** (installer, cli, audit, config, launch_cli y 30 scripts) además de 85 assets (1,3 MB).
Hacer esto implica revertir de forma explícita la decisión D de FEAT-633 (spec nueva que la sustituya).

## Mapa de acoplamiento (medido)
**Salientes `parrot.sdd` → core** (OK, porque `parrot-sdd` dependería de core) — ~25 módulos internos:
- `parrot.knowledge.wiki.*`: claude_code.installer (8), project, ledger.log/events/sdd_meta, decisions.*
- `parrot.flows.dev_loop.sdd_coder.*`: telemetry, optimization_models, roster, models, fidelity, evidence, checkpoint
- `parrot.mcp.toolkit_install / toolkit_config / hosts`, `parrot.launcher`, `parrot.module`
→ Todo esto pasa a ser una **API pública implícita** de core. Es el riesgo principal si sale a otro repo.

**Entrantes core → `parrot.sdd`** (hay que invertirlos) — 7 puntos, casi todos ya lazy:
- `parrot/cli/__init__.py:192` dispatch `"sdd": "parrot.sdd.cli"`
- `parrot/launcher.py:277,286` hooks `worktree guard` y `dangerous_actions` (las líneas de hook ya
  instaladas en repos externos llaman a `parrot sdd …` → deben seguir funcionando)
- `parrot/self_/doctor.py` (ya lazy y tolerante a ausencia — diseñado para esto)
- `knowledge/wiki/cli.py:3759` (`ledger_destination`, `load_sdd_config`)
- `flows/dev_loop/{worktree_environment,native_claude_sandbox}.py` shims, `feature_launcher.py:135`
- `flows/dev_flow/_subagent_defs.py:85` y `dev_loop/_subagent_defs.py:114` leen prompts de agentes
  desde `files("parrot.sdd")/_assets` → **dependencia circular**: el dev-loop en core necesita assets SDD.

**Zona gris (SDD-específico pero vive en core):**
- `flows/dev_loop/sdd_coder/` (~14.400 LOC) + el resto de `dev_loop` (~53.600 LOC), apoyado en
  `bots.flows`, `clients`, `observability`.
- `knowledge/wiki/ledger/{sdd_meta,sdd_ingest,coder_feedback,coder_reviews,coder_suspensions}.py`.

**Tests:** 26 archivos (18 en `tests/sdd/`, el resto en dev_loop/dev_flow/launcher/self_).

## Observación importante
Si `parrot-sdd` depende de `ai-parrot` core, **un repo externo sigue instalando core completo**: la
huella de instalación no baja. FEAT-633 ya permite usar SDD en cualquier repo. Lo que se gana es:
ciclo de release/versión independiente, core más delgado y separación de responsabilidades —
no portabilidad nueva.

## Dificultad por alcance
| Alcance | Esfuerzo | Notas |
|---|---|---|
| **A. Satélite dentro del monorepo** `packages/ai-parrot-sdd/` (PEP 420, mismo import `parrot.sdd`) | **Media-baja** — 1 feature, ~5-6 tasks | El patrón ya existe (ai-parrot-tools/embeddings). Cero cambios de import. |
| **B. A + mover `dev_loop/sdd_coder` y los módulos `ledger/coder_*`** | **Media-alta** | Hay que desenredar `dev_loop` (53k LOC); `sdd_coder` y el MCP `parrot-sdd-coder` cuelgan de él. |
| **C. Repo propio fuera del monorepo** | **Alta** — 2-3 features | Hay que estabilizar y versionar la API interna de core (~25 módulos), CI/release propios, pins de compatibilidad, y que ai-parrot consuma su propio SDD como dependencia. |

## Recomendación: por etapas (A → luego C opcional)
1. **Spec nueva** que sustituya la decisión D de FEAT-633 (deja constancia de la reversión).
2. **Crear `packages/ai-parrot-sdd/`** con `src/parrot/sdd/` (sin `__init__.py` en `src/parrot/`),
   moviendo `parrot/sdd/` completo + `_assets` + package-data de `pyproject.toml:993-1010`; añadirlo a
   la workspace y al meta-extra `ai-parrot[sdd]` / `[all]`.
3. **Invertir los entrantes:**
   - CLI: `parrot sdd` vía entry point (grupo `parrot.cli_plugins`) o import tolerante que diga
     "instala ai-parrot-sdd" — así las líneas de hook ya instaladas siguen funcionando.
   - `launcher.py`: mismo patrón lazy + mensaje claro.
   - `wiki/cli.py`: mover `ledger_destination`/`load_sdd_config` a un helper neutro en core o import lazy.
   - Romper el ciclo de `_subagent_defs.py`: los prompts que usa el dev-loop en proceso vuelven a
     `dev_loop/_subagent_data/` (core), o `dev_loop` pasa también al satélite (alcance B).
   - Los shims `worktree_environment` / `native_claude_sandbox` quedan tolerantes a ausencia.
4. **Mover los tests** de `tests/sdd/` a `packages/ai-parrot-sdd/tests/`.
5. **Declarar en un documento la superficie de core que usa SDD** (los ~25 módulos) como contrato. Ese es el
   requisito previo para la etapa C (repo propio).

Archivos críticos: `parrot/sdd/**`, `parrot/cli/__init__.py`, `parrot/launcher.py`,
`parrot/self_/doctor.py`, `parrot/knowledge/wiki/cli.py`, `flows/dev_loop/_subagent_defs.py`,
`flows/dev_flow/_subagent_defs.py`, `packages/ai-parrot/pyproject.toml`, `pyproject.toml` (workspace).

## Verificación
- `uv pip install -e packages/ai-parrot` **sin** el satélite: `parrot doctor`, `parrot --help` y la
  importación de `dev_loop` no fallan; `parrot sdd` muestra el mensaje de instalación.
- Con el satélite: `pytest packages/ai-parrot-sdd/tests` y los tests de dev_loop/launcher/self_.
- Repetir la simulación de FEAT-633 (proyecto uv vacío → `parrot sdd install` → `/sdd-spec` →
  `sdd-worker` → `/sdd-done`) y comprobar que los hooks instalados resuelven.
- `ruff check` (TID251) en los paquetes tocados.

