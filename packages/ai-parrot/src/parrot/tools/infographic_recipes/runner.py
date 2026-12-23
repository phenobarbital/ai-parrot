"""RecipeRunner — deterministic replay pipeline (Module 5, FEAT-324).

The heart of the feature: ONE runner behind all three triggers (chat tool,
REST, scheduler — spec G6) executes the seven-step replay:

    1. load recipe + resolve params (declared defaults + overrides + date resolvers)
    2. fetch datasets (DatasetManager, invoker pctx honored)
    3. fail-fast validation gate (spec G4)
    4. execute the registered transform chain into a data_model dict
    5. cross-check every layout ``{"path": ...}`` binding pointer against
       data_model keys, then assemble + catalog-validate the envelope
    6. render via the resolved renderer profile
    7. optionally deliver (persistence is a caller concern — see NOTE below)

Lives OUTSIDE ``parrot.outputs.a2ui`` (in ``parrot.tools.infographic_recipes``)
precisely so it may import ``DatasetManager`` (spec G8 one-way import rule).

**pctx propagation (spec G8)**: ``DatasetManager`` reads its per-call
``PermissionContext`` from the module-level ``parrot.auth.context._pctx_var``
``ContextVar`` — set by ``DatasetManager._pre_execute`` ONLY when a tool is
invoked through the toolkit dispatch mechanism (``ToolkitTool._execute``).
This runner calls ``fetch_dataset``/``get_dataset_entry`` directly (bypassing
that dispatch path), so it sets ``_pctx_var`` itself around the data-fetch
step and resets it afterwards — mirroring what ``_pre_execute``/
``_post_execute`` do, just invoked manually. Scheduled jobs pass whatever
``PermissionContext`` they resolved for ``schedule.principal`` as ``pctx``
(constructing/resolving that principal's context is TASK-1872's concern, not
this runner's).

**Persistence NOTE**: this task's ``run()`` signature (spec §2 New Public
Interfaces) takes no ``user_id``/``agent_id``/``session_id`` — the context
``ArtifactStore.save_artifact`` requires (``parrot/storage/artifacts.py``).
Full envelope/artifact persistence therefore stays with whichever caller HAS
that session context (chat tool TASK-1870, REST/scheduler TASK-1872); this
runner's ``artifact_store`` constructor param is passed straight through to
``deliver_artifact(..., artifact_store=...)`` for its one VERIFIED use (the
Slack public-URL lookup), not re-invented as a separate persist call.

**Security review follow-up (post-merge hardening)**:

* Every caller of ``run()`` MUST pass a real ``pctx`` — a missing/``None``
  ``pctx`` makes ``DatasetManager``'s PBAC/data-plane guards fail OPEN, not
  closed. Use ``parrot.auth.permission.build_principal_context()`` to build
  one from a bare user id/principal when no richer context is available.
* ``run()`` accepts ``recipe_owner`` so replay loads the SAME owner scope a
  recipe was saved under (stores key by ``(name, owner)`` — omitting this
  silently makes owner-scoped recipes unrunnable via the tools meant to run
  them).
* ``DataSourceSpec.sql`` `{param}` substitution is guarded against SQL
  injection (see :func:`_reject_unsafe_sql_params`) — ``TableSource``
  executes ``sql`` close to verbatim and is NOT a security boundary by its
  own documentation; recipe ``params`` overrides are a new, less-trusted
  input to that path compared to ``TableSource``'s existing (LLM/agent-
  authored) callers.
"""

from __future__ import annotations

import contextlib
import inspect
import logging
import re
from typing import Any, Optional

import pandas as pd

from parrot.auth.context import _pctx_var
from parrot.outputs.a2ui.artifacts import RenderedArtifact
from parrot.outputs.a2ui.builders import build_infographic, build_surface
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.delivery import deliver_artifact
from parrot.outputs.a2ui.models import is_valid_pointer
from parrot.outputs.a2ui.recipes.models import (
    InfographicRecipe,
    LayoutSpec,
    RecipeRunError,
    TransformStep,
)
from parrot.outputs.a2ui.recipes.params import resolve_params, substitute
from parrot.outputs.a2ui.recipes.store import AbstractRecipeStore
from parrot.outputs.a2ui.recipes.transformers import (
    transformer_registry,
    validate_inputs,
)
from parrot.outputs.a2ui.renderers import get_a2ui_renderer
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.tools.infographic_recipes.narrator import Narrator

__all__ = ["RecipeRunException", "RecipeRunner"]


class RecipeRunException(Exception):
    """Raised on every pipeline abort; carries the structured :class:`RecipeRunError`."""

    def __init__(self, error: RecipeRunError) -> None:
        self.error = error
        super().__init__(error.detail)


def _pointer_top_key(pointer: str) -> str:
    """Return the top-level (first) segment of an RFC 6901 JSON Pointer.

    E.g. ``"/division_breakdown/Sales/rev_actual"`` -> ``"division_breakdown"``.
    """
    segment = pointer.lstrip("/").split("/", 1)[0]
    return segment.replace("~1", "/").replace("~0", "~")


def _collect_bind_pointers(value: Any) -> list[str]:
    """Recursively collect every ``{"path": "/pointer"}`` binding pointer in ``value``.

    v2 layouts (FEAT-470 TASK-2542) never carry an inline ``"optional"``
    sibling on the binding itself — see :func:`_optional_paths` for how a
    pointer's optionality is declared instead.
    """
    pointers: list[str] = []
    if isinstance(value, dict) and isinstance(value.get("path"), str) and is_valid_pointer(value["path"]):
        pointers.append(value["path"])
    elif isinstance(value, dict):
        for item in value.values():
            pointers.extend(_collect_bind_pointers(item))
    elif isinstance(value, list):
        for item in value:
            pointers.extend(_collect_bind_pointers(item))
    return pointers


def _optional_paths(layout: LayoutSpec) -> set[str]:
    """Extract ``layout.metadata.extensions.parrot_optional`` (FEAT-420 optional binds).

    Mirrors :func:`parrot.outputs.a2ui.baking._optional_paths` for a wire
    ``Component`` — a v2 recipe layout declares "this binding may be absent"
    the same way ``compat.normalize_legacy_component`` hoists a legacy
    ``{"$bind": ..., "optional": true}`` binding: as a pointer in the
    LAYOUT's own ``metadata.extensions.parrot_optional``, never an inline
    sibling key on the binding itself.
    """
    if layout.metadata is None or layout.metadata.extensions is None:
        return set()
    return set(layout.metadata.extensions.root.get("parrot_optional") or [])


def _substitute_value(value: Any, resolved_params: dict[str, str]) -> Any:
    """Recursively apply ``{param}`` substitution to every string in ``value``."""
    if isinstance(value, str):
        return substitute(value, resolved_params)
    if isinstance(value, dict):
        return {k: _substitute_value(v, resolved_params) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_value(v, resolved_params) for v in value]
    return value


#: Characters/sequences that must never appear in a resolved param value
#: substituted directly into a ``DataSourceSpec.sql`` template — quotes,
#: statement separators, and comment markers are the classic SQL-injection
#: breakout vectors. ``DatasetManager``'s ``TableSource`` executes ``sql``
#: close to verbatim (it documents itself as NOT a security boundary,
#: trusting its existing LLM/agent-authored callers); recipe ``params``
#: overrides are a NEW, less-trusted input to that same execution path, so
#: values substituted into ``sql`` specifically are restricted here.
_SQL_UNSAFE_VALUE_RE = re.compile(r"""['";]|--|/\*|\*/""")


def _reject_unsafe_sql_params(sql_template: str, resolved_params: dict[str, str]) -> None:
    """Guard ``DataSourceSpec.sql`` `{param}` substitution against SQL injection.

    Args:
        sql_template: The recipe's ``sql`` template (before substitution).
        resolved_params: Fully resolved param values (declared defaults +
            caller overrides) about to be substituted into it.

    Raises:
        ValueError: If a param actually referenced by ``sql_template``
            resolves to a value containing an unsafe character/sequence.
    """
    for param_name, value in resolved_params.items():
        if f"{{{param_name}}}" in sql_template and _SQL_UNSAFE_VALUE_RE.search(value):
            raise ValueError(
                f"Resolved param {param_name!r}={value!r} contains characters unsafe "
                "for direct substitution into a SQL template (quotes/semicolons/comment "
                "markers). Use DataSourceSpec.conditions (parameterized, escaped at "
                "fetch time) instead of embedding untrusted {param} values inside `sql`."
            )


def _extract_metadata_columns(metadata: Any) -> Optional[set[str]]:
    """Best-effort extraction of a column-name set from ``DatasetManager.get_metadata()``.

    That method's ``"columns"`` field is a ``dict`` (name -> per-column metadata)
    when the dataset is loaded, or a plain ``list[str]`` when it is not
    (spec Codebase Contract note — both shapes observed in ``tool.py``).
    Returns ``None`` when metadata is unavailable/errored (dry_run must not
    fail just because metadata could not be fetched).
    """
    if not isinstance(metadata, dict) or metadata.get("error"):
        return None
    columns = metadata.get("columns")
    if isinstance(columns, dict):
        return set(columns.keys())
    if isinstance(columns, list):
        return set(columns)
    return None


class RecipeRunner:
    """Executes the seven-step deterministic recipe-replay pipeline (spec §2).

    Args:
        store: Recipe store (:class:`FileRecipeStore` or :class:`DBRecipeStore`)
            recipes are loaded from.
        dataset_manager: The :class:`DatasetManager` instance used to fetch
            datasets.
        artifact_store: Optional ``ArtifactStore``-shaped object forwarded to
            ``deliver_artifact`` for its Slack public-URL lookup (see module
            docstring's Persistence NOTE).
        owner: Optional ``NotificationMixin``-bearing object (e.g. an agent)
            used as ``deliver_artifact``'s ``owner`` argument.
        narrator: Optional :class:`Narrator` (FEAT-420) used to render a
            recipe's declared ``narrative`` step as prose. ``None`` (the
            default) means every recipe replays deterministically with no
            narrative step attempted — a pure replay must never fail for
            lack of an LLM (spec criterion G-E). Injected at construction
            so ``run_scheduled_refresh`` (which takes a runner *instance*)
            needs no change to support narration.
    """

    def __init__(
        self,
        store: AbstractRecipeStore,
        dataset_manager: DatasetManager,
        *,
        artifact_store: Any = None,
        owner: Any = None,
        narrator: Optional[Narrator] = None,
    ) -> None:
        self.store = store
        self.dataset_manager = dataset_manager
        self.narrator = narrator
        self.artifact_store = artifact_store
        self.owner = owner
        self.logger = logging.getLogger(f"parrot.tools.infographic_recipes.{self.__class__.__name__}")

    async def run(
        self,
        name: str,
        *,
        params: dict[str, Any] | None = None,
        pctx: Any | None = None,
        recipe_owner: Optional[str] = None,
        include_envelope: bool = False,
    ) -> RenderedArtifact:
        """Run the full seven-step replay pipeline for recipe ``name``.

        Args:
            name: Recipe name to load from ``self.store``.
            params: Override values for the recipe's declared params.
            pctx: Invoker's ``PermissionContext`` (chat/REST) or the resolved
                context for ``schedule.principal`` (scheduled jobs). Propagated
                to ``DatasetManager`` via its ``_pctx_var`` ContextVar for the
                duration of the data-fetch step. Callers SHOULD always pass a
                real ``PermissionContext`` here (e.g. via
                ``parrot.auth.permission.build_principal_context``) — a falsy
                ``pctx`` makes ``DatasetManager``'s PBAC/data-plane guards
                fail OPEN (no filtering applied), not fail closed.
            recipe_owner: Owner scope to load the recipe under (must match
                the owner it was saved with — stores key by ``(name, owner)``).
                ``None`` loads the shared/unscoped recipe. Named distinctly
                from the constructor's ``owner`` (the NotificationMixin-
                bearing delivery owner — an unrelated concept) to avoid
                confusion between the two.
            include_envelope: When ``True``, attach the assembled
                ``CreateSurface`` envelope dump
                (``envelope.model_dump(by_alias=True, mode="json")`` — the
                same shape ``persist_envelope`` stores) at
                ``RenderedArtifact.metadata["source_envelope"]`` before
                returning. Lets a refresh caller (FEAT-492) obtain the
                envelope without a second ArtifactStore round-trip.
                Non-breaking: defaults to ``False``, in which case the
                ``"source_envelope"`` key is never added.

        Returns:
            The rendered, persisted-if-configured :class:`RenderedArtifact`.
            When ``include_envelope=True``, its ``metadata`` dict carries the
            reserved ``"source_envelope"`` key with the assembled envelope
            dump.

        Raises:
            RecipeRunException: On any pipeline abort (stage-tagged diagnostic).
            ImportError: If the recipe's render profile names an uninstalled
                renderer backend (propagated from ``get_a2ui_renderer`` unchanged
                — "degrades with the existing actionable ImportError").
        """
        recipe = await self._load_recipe(name, recipe_owner)
        resolved_params = self._resolve_params_or_raise(recipe, params)
        frames = await self._fetch_frames(recipe, resolved_params, pctx)
        self._run_gate_or_raise(recipe, frames)
        data_model = self._run_transforms_or_raise(recipe, frames, resolved_params)
        await self._apply_narrative_best_effort(recipe, data_model)
        self._check_bind_drift_or_raise(recipe, data_model)
        envelope = self._assemble_envelope_or_raise(recipe, data_model)
        artifact = await self._render_or_raise(recipe, envelope)
        if include_envelope:
            artifact.metadata["source_envelope"] = envelope.model_dump(by_alias=True, mode="json")
        await self._deliver_best_effort(recipe, artifact)
        return artifact

    async def dry_run(self, recipe: InfographicRecipe) -> list[RecipeRunError]:
        """Validate a recipe WITHOUT fetching data or rendering (freeze-path use).

        Checks (spec: steps 1/3/5 only):
            - param references resolve (declared defaults / resolver names valid)
            - every ``TransformStep.transformer`` is registered
            - gate columns against dataset METADATA when available (no fetch)
            - every layout binding pointer's top-level key matches a declared
              ``output_key``

        Args:
            recipe: The (not-yet-persisted) recipe to validate.

        Returns:
            ALL problems found (empty list if the recipe is clean).
        """
        errors: list[RecipeRunError] = []

        try:
            resolve_params(recipe.params)
        except ValueError as exc:
            errors.append(RecipeRunError(recipe=recipe.name, stage="params", detail=str(exc)))

        known_aliases = {ds.alias: ds for ds in recipe.data_sources}
        declared_output_keys = {step.output_key for step in recipe.transforms}

        for step in recipe.transforms:
            try:
                registered = transformer_registry.get(step.transformer)
            except KeyError as exc:
                errors.append(
                    RecipeRunError(
                        recipe=recipe.name,
                        stage="gate",
                        transformer=step.transformer,
                        detail=str(exc),
                    )
                )
                continue

            for alias in step.inputs:
                if alias not in known_aliases:
                    continue  # chained prior output_key — nothing to check without data
                ds = known_aliases[alias]
                try:
                    metadata = await self.dataset_manager.get_metadata(ds.dataset)
                except Exception:  # noqa: BLE001 - metadata is best-effort in dry_run
                    metadata = None
                columns = _extract_metadata_columns(metadata)
                if columns is None:
                    continue
                required = registered.manifest.requires_columns.get(alias, [])
                missing = [c for c in required if c not in columns]
                if missing:
                    errors.append(
                        RecipeRunError(
                            recipe=recipe.name,
                            stage="gate",
                            transformer=step.transformer,
                            dataset=alias,
                            missing_columns=missing,
                            detail=(
                                f"Dataset metadata for {alias!r} is missing required "
                                f"column(s) {missing!r} for transformer {step.transformer!r}."
                            ),
                        )
                    )

        # FEAT-420: a layout may $bind into the narrative step's output_key,
        # which is not a TransformStep — declared via `recipe.narrative`
        # instead. Include it here so a correctly-wired narrative bind is
        # never flagged as "undeclared" (this set is layout-check-only; the
        # facts_key check below still validates against transform-only keys).
        bindable_output_keys = set(declared_output_keys)
        if recipe.narrative is not None:
            bindable_output_keys.add(recipe.narrative.output_key)

        for pointer in _collect_bind_pointers(recipe.layout.props):
            top_key = _pointer_top_key(pointer)
            if top_key not in bindable_output_keys:
                errors.append(
                    RecipeRunError(
                        recipe=recipe.name,
                        stage="layout",
                        detail=(
                            f"binding pointer {pointer!r} references undeclared output_key "
                            f"{top_key!r}; declared output_keys: {sorted(bindable_output_keys)!r}"
                        ),
                    )
                )

        if recipe.render.delivery is not None and "recipients" not in recipe.render.delivery:
            errors.append(
                RecipeRunError(
                    recipe=recipe.name,
                    stage="render",
                    detail=(
                        "render.delivery is set but missing required 'recipients' key "
                        "(deliver_artifact requires it) — this would currently fail "
                        "silently at run time (delivery is best-effort); catch it now."
                    ),
                )
            )

        if recipe.narrative is not None and recipe.narrative.facts_key not in declared_output_keys:
            # NOTE: RecipeRunError.stage is a strict Literal with no "narrative"
            # member (verified against models.py — the original task contract's
            # claim that `stage` is "a free string" is stale/incorrect). Reusing
            # "layout" here rather than widening the Literal keeps this task's
            # change additive-only and confined to runner.py — it sits right
            # alongside the structurally identical $bind-vs-declared-output-key
            # check a few lines above, which uses the same stage.
            errors.append(
                RecipeRunError(
                    recipe=recipe.name,
                    stage="layout",
                    detail=(
                        f"narrative.facts_key {recipe.narrative.facts_key!r} references "
                        f"undeclared output_key; declared output_keys: "
                        f"{sorted(declared_output_keys)!r}"
                    ),
                )
            )

        return errors

    # ── Pipeline steps ────────────────────────────────────────────────

    async def _load_recipe(self, name: str, owner: Optional[str] = None) -> InfographicRecipe:
        return await self.store.get(name, owner=owner)

    def _resolve_params_or_raise(self, recipe: InfographicRecipe, overrides: dict[str, Any] | None) -> dict[str, str]:
        try:
            return resolve_params(recipe.params, overrides)
        except ValueError as exc:
            raise RecipeRunException(RecipeRunError(recipe=recipe.name, stage="params", detail=str(exc))) from exc

    async def _fetch_frames(
        self,
        recipe: InfographicRecipe,
        resolved_params: dict[str, str],
        pctx: Any | None,
    ) -> dict[str, pd.DataFrame]:
        token = _pctx_var.set(pctx)
        try:
            frames: dict[str, pd.DataFrame] = {}
            for ds in recipe.data_sources:
                if ds.sql:
                    try:
                        _reject_unsafe_sql_params(ds.sql, resolved_params)
                    except ValueError as exc:
                        raise RecipeRunException(
                            RecipeRunError(
                                recipe=recipe.name,
                                stage="data",
                                dataset=ds.dataset,
                                detail=str(exc),
                            )
                        ) from exc
                sql = substitute(ds.sql, resolved_params) if ds.sql else None
                conditions = _substitute_value(ds.conditions, resolved_params) if ds.conditions is not None else None
                # An associated dataset (FEAT-1082) is readable only inside a freshly authorized scope.
                read_scope = getattr(self.dataset_manager, "_associated_operation", contextlib.nullcontext)
                async with read_scope():
                    result = await self.dataset_manager.fetch_dataset(
                        ds.dataset, sql=sql, conditions=conditions, force_refresh=ds.force_refresh
                    )
                    if isinstance(result, dict) and result.get("error"):
                        raise RecipeRunException(
                            RecipeRunError(
                                recipe=recipe.name,
                                stage="data",
                                dataset=ds.dataset,
                                detail=str(result["error"]),
                            )
                        )
                    entry = self.dataset_manager.get_dataset_entry(ds.dataset)
                    if entry is None:
                        available = [d.get("name") for d in await self.dataset_manager.list_datasets()]
                        raise RecipeRunException(
                            RecipeRunError(
                                recipe=recipe.name,
                                stage="data",
                                dataset=ds.dataset,
                                detail=(
                                    f"Dataset {ds.dataset!r} is not registered; " f"available datasets: {available!r}"
                                ),
                            )
                        )
                    frames[ds.alias] = entry.df
            return frames
        finally:
            _pctx_var.reset(token)

    def _run_gate_or_raise(self, recipe: InfographicRecipe, frames: dict[str, pd.DataFrame]) -> None:
        # Only DataFrame-backed (data-source alias) inputs are column-gated;
        # an input referencing a PRIOR step's dict output_key has no columns
        # to check and is validated instead at transform-execution time
        # (_run_transforms_or_raise raises stage="transform" if truly missing).
        errors: list[RecipeRunError] = []
        for step in recipe.transforms:
            frame_backed_step = TransformStep(
                transformer=step.transformer,
                inputs=[alias for alias in step.inputs if alias in frames],
                params=step.params,
                output_key=step.output_key,
            )
            errors.extend(validate_inputs(frame_backed_step, frames, recipe_name=recipe.name))
        if errors:
            raise RecipeRunException(errors[0])

    def _run_transforms_or_raise(
        self,
        recipe: InfographicRecipe,
        frames: dict[str, pd.DataFrame],
        resolved_params: dict[str, str],
    ) -> dict[str, Any]:
        data_model: dict[str, Any] = {}
        for step in recipe.transforms:
            step_inputs: dict[str, Any] = {}
            for alias in step.inputs:
                if alias in frames:
                    step_inputs[alias] = frames[alias]
                elif alias in data_model:
                    step_inputs[alias] = data_model[alias]
                else:
                    raise RecipeRunException(
                        RecipeRunError(
                            recipe=recipe.name,
                            stage="transform",
                            transformer=step.transformer,
                            detail=(
                                f"Input {alias!r} is neither a data-source alias nor a " "prior step's output_key."
                            ),
                        )
                    )
            step_params = _substitute_value(step.params, resolved_params)
            try:
                registered = transformer_registry.get(step.transformer)
                result = registered(step_inputs, step_params)
            except Exception as exc:  # noqa: BLE001 - any transform failure is stage="transform"
                raise RecipeRunException(
                    RecipeRunError(
                        recipe=recipe.name,
                        stage="transform",
                        transformer=step.transformer,
                        detail=str(exc),
                    )
                ) from exc
            data_model[step.output_key] = result
        return data_model

    async def _apply_narrative_best_effort(self, recipe: InfographicRecipe, data_model: dict[str, Any]) -> None:
        """Populate ``data_model`` with LLM prose, best-effort (spec criterion G-E).

        Never raises: a missing narrator, a missing ``narrative`` declaration,
        a missing facts key, or any narrator failure leaves ``data_model``
        untouched so the replay still renders deterministically. Mirrors the
        ``_deliver_best_effort`` posture (log-and-continue rather than abort).

        Args:
            recipe: The recipe being replayed.
            data_model: The assembled transform-chain output. Mutated in
                place with the prose at ``recipe.narrative.output_key`` when
                narration succeeds; never touched otherwise.
        """
        spec = recipe.narrative
        if spec is None or self.narrator is None:
            return
        if spec.facts_key not in data_model:
            self.logger.warning(
                "Recipe %r declares narrative facts_key %r, absent from the data_model "
                "(keys: %s) — skipping narrative.",
                recipe.name,
                spec.facts_key,
                sorted(data_model),
            )
            return
        try:
            prose = await self.narrator.narrate(data_model[spec.facts_key], spec.skill)
        except Exception as exc:  # noqa: BLE001 - narrative is never fatal
            self.logger.warning(
                "Narrator failed for recipe %r (skill=%r): %s — rendering without prose.",
                recipe.name,
                spec.skill,
                exc,
            )
            return
        if isinstance(prose, str) and prose.strip():
            data_model[spec.output_key] = prose
        else:
            self.logger.info("Narrator returned no prose for recipe %r — rendering without it.", recipe.name)

    def _check_bind_drift_or_raise(self, recipe: InfographicRecipe, data_model: dict[str, Any]) -> None:
        optional_pointers = _optional_paths(recipe.layout)
        missing: set[str] = set()
        for pointer in _collect_bind_pointers(recipe.layout.props):
            if _pointer_top_key(pointer) in data_model:
                continue
            if pointer in optional_pointers:
                self.logger.info(
                    "Optional binding pointer %r references a key absent from the "
                    "assembled data_model for recipe %r; the corresponding section "
                    "will be omitted rather than aborting the run.",
                    pointer,
                    recipe.name,
                )
                continue
            missing.add(pointer)
        if missing:
            raise RecipeRunException(
                RecipeRunError(
                    recipe=recipe.name,
                    stage="layout",
                    detail=(
                        f"binding pointer(s) {sorted(missing)!r} reference key(s) absent from the "
                        f"assembled data_model (keys present: {sorted(data_model)!r})."
                    ),
                )
            )

    def _assemble_envelope_or_raise(self, recipe: InfographicRecipe, data_model: dict[str, Any]):
        layout = recipe.layout
        props = layout.props
        try:
            if layout.component == "Infographic":
                envelope = build_infographic(
                    title=props.get("title", recipe.title),
                    sections=props.get("sections", []),
                    subtitle=props.get("subtitle"),
                    theme=props.get("theme") or recipe.render.theme,
                    surface_id=f"{recipe.name}-infographic",
                    data_model=data_model,
                    metadata=layout.metadata,
                )
            else:
                envelope = build_surface(
                    layout.component,
                    props,
                    surface_id=f"{recipe.name}-{layout.component.lower()}",
                    data_model=data_model,
                    metadata=layout.metadata,
                )
        except CatalogValidationError as exc:
            raise RecipeRunException(RecipeRunError(recipe=recipe.name, stage="layout", detail=str(exc))) from exc
        return envelope

    async def _render_or_raise(self, recipe: InfographicRecipe, envelope) -> RenderedArtifact:
        # Unknown/uninstalled renderer -> let ImportError propagate UNCHANGED
        # (acceptance criterion: "degrades with the existing actionable ImportError").
        renderer_cls = get_a2ui_renderer(recipe.render.profile)
        # Detect support rather than assume it (FEAT-493 TASK-2714): not every
        # registered renderer is an HTML one (echarts/folium-map/adaptive-cards
        # have their own constructors) — pass only the (theme, layout) kwargs
        # the callee's own constructor actually declares, so a renderer that
        # cannot be themed keeps working exactly as before instead of raising
        # a TypeError that would surface as a spurious stage="render" failure.
        params = inspect.signature(renderer_cls).parameters
        kwargs = {
            name: value
            for name, value in (("theme", recipe.render.theme), ("layout", recipe.render.layout))
            if name in params and value is not None
        }
        renderer = renderer_cls(**kwargs)
        try:
            return await renderer.render(envelope)
        except Exception as exc:  # noqa: BLE001 - any renderer failure is stage="render"
            raise RecipeRunException(RecipeRunError(recipe=recipe.name, stage="render", detail=str(exc))) from exc

    async def _deliver_best_effort(self, recipe: InfographicRecipe, artifact: RenderedArtifact) -> None:
        # No RecipeRunError stage exists for delivery (spec's stage Literal is
        # params|data|gate|transform|layout|render) — delivery is intentionally
        # best-effort and never aborts an otherwise-successful run.
        if not recipe.render.delivery:
            return
        if self.owner is None:
            self.logger.warning(
                "Recipe %r declares render.delivery but no owner is configured on this "
                "RecipeRunner; skipping delivery.",
                recipe.name,
            )
            return
        delivery_kwargs = dict(recipe.render.delivery)
        delivery_kwargs.setdefault("artifact_store", self.artifact_store)
        try:
            await deliver_artifact(self.owner, artifact, **delivery_kwargs)
        except Exception:  # noqa: BLE001 - delivery failures are logged, not raised
            self.logger.exception("Delivery failed for recipe %r", recipe.name)
