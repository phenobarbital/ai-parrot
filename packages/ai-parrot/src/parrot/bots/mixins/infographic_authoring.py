"""InfographicAuthoringMixin — tier-1 infographic authoring for agents (FEAT-326).

A **cooperative mixin** (same pattern as
:class:`~parrot.bots.mixins.model_switching.ModelSwitchingMixin`) composable
onto :class:`~parrot.bots.data.PandasAgent` — or any ``DatasetManager``-bearing
agent — that wires a pre-configured :class:`InfographicToolkit` into the agent
and adds the tier-1 authoring API::

    class MyAgent(InfographicAuthoringMixin, PandasAgent):
        ...

    agent = MyAgent(name="reporter", artifact_store=store, template_dirs=[...])

Tier 1 (``generate_infographic``) builds a one-shot infographic from ad-hoc data
and returns a :class:`ProvenanceDescriptor` that records datasets/params/section
mapping and snapshot timestamps — but **never** the python code used to build it
(resolved brainstorm decision; spec §2 / §5). Tier 2 (``publish_recipe``) is
added by TASK-1885.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union

from parrot.auth.permission import build_principal_context
from parrot.outputs.a2ui.linked import has_data_sources
from parrot.outputs.a2ui.models import CreateSurface
from parrot.outputs.a2ui.recipes.models import (
    DataSourceSpec,
    InfographicRecipe,
    LayoutSpec,
    RenderSpec,
    TransformStep,
)
from parrot.outputs.a2ui.recipes.store import RecipeNotFoundError
from parrot.outputs.a2ui.recipes.transformers import transformer_registry
from parrot.tools.infographic_sections import (
    GapReport,
    ProvenanceDescriptor,
    SectionDescriptor,
    SectionSpec,
    TransformerGap,
    validate_descriptor_datasets,
)
from parrot.tools.infographic_toolkit import (
    InfographicRenderResult,
    InfographicToolkit,
    InfographicValidationError,
)

logger = logging.getLogger(__name__)


class InfographicAuthoringMixin:
    """Cooperative mixin adding infographic authoring to a data agent.

    Mix in **before** the agent class so the MRO reaches this class first::

        class MyAgent(InfographicAuthoringMixin, PandasAgent): ...

    Constructor kwargs (all optional; popped before the cooperative
    ``super().__init__`` chain):
        infographic_toolkit: A pre-built :class:`InfographicToolkit` to wire in.
        artifact_store: Used to build an :class:`InfographicToolkit` when
            ``infographic_toolkit`` is not supplied.
        recipe_store: Optional recipe store forwarded to the built toolkit
            (enables tier-2 ``publish_recipe`` + the toolkit's recipe tools).
        template_dirs: Optional template directory(ies) forwarded to the built
            toolkit (the data-splice template registry).
    """

    def __init__(
        self,
        *args: Any,
        infographic_toolkit: Optional[InfographicToolkit] = None,
        artifact_store: Optional[Any] = None,
        recipe_store: Optional[Any] = None,
        template_dirs: Optional[Any] = None,
        **kwargs: Any,
    ) -> None:
        """Build/accept the toolkit, register its tools, then chain ``__init__``."""
        if infographic_toolkit is None and artifact_store is not None:
            infographic_toolkit = InfographicToolkit(
                artifact_store=artifact_store,
                recipe_store=recipe_store,
                template_dirs=template_dirs,
            )
        self._infographic_toolkit: Optional[InfographicToolkit] = infographic_toolkit

        # Register the toolkit through the standard tools= path so its tools land
        # in the agent's ToolManager (``_initialize_tools`` accepts a toolkit
        # instance directly — see parrot/interfaces/tools.py).
        if infographic_toolkit is not None:
            tools = list(kwargs.pop("tools", None) or [])
            tools.append(infographic_toolkit)
            kwargs["tools"] = tools

        super().__init__(*args, **kwargs)

        # Bind the toolkit to this agent (enables scope resolution for renders
        # and prompt-guidance injection). Idempotent; re-run in configure().
        if self._infographic_toolkit is not None:
            self._infographic_toolkit.set_bot(self)

    async def configure(self, *args: Any, **kwargs: Any) -> None:
        """Re-bind the toolkit (prompt guidance) before base configuration.

        ``InfographicToolkit.set_bot`` appends its usage guidance to the bot's
        ``system_prompt_template``; it must run BEFORE the base ``configure()``
        finalises the prompt. Cooperative: chains ``super().configure()``.
        """
        if self._infographic_toolkit is not None:
            self._infographic_toolkit.set_bot(self)
        await super().configure(*args, **kwargs)

    # ── Tier 1 — one-shot authoring ─────────────────────────────────────────

    async def generate_infographic(
        self,
        template: str,
        descriptor: "SectionDescriptor | str",
        params: Optional[dict] = None,
    ) -> Tuple[InfographicRenderResult, ProvenanceDescriptor]:
        """Build a one-shot (tier-1) infographic from the section descriptor.

        Flow (spec §2): coerce descriptor → **fail-fast validation gate** →
        build per-section data → render via the toolkit (data-splice or Jinja
        per ``descriptor.mode``) → persist → return the render result plus a
        :class:`ProvenanceDescriptor` (datasets/params/mapping + snapshot
        timestamps — NO python code).

        Args:
            template: Registered template name to render (should match
                ``descriptor.template``).
            descriptor: A :class:`SectionDescriptor` or its JSON string.
            params: Optional parameters (e.g. ``{"title": "...", ...}``).

        Returns:
            ``(InfographicRenderResult, ProvenanceDescriptor)``.

        Raises:
            InfographicValidationError: When the descriptor's datasets/columns
                are unmet — raised BEFORE any build/render/persist.
            RuntimeError: When no toolkit or DatasetManager is wired.
        """
        descriptor = self._coerce_descriptor(descriptor)
        params = dict(params or {})
        toolkit = self._require_toolkit()
        dm = self._require_dm()

        # Fail-fast: never build/render/persist with unmet datasets/columns.
        validate_descriptor_datasets(descriptor, dm)

        payload, snapshots = await self._build_section_payload(descriptor, params)

        if descriptor.mode == "data-splice":
            result = await toolkit.render_data_template(
                template,
                payload,
                descriptor=descriptor,
                title=params.get("title"),
            )
        else:
            result = await toolkit.render_template(
                template,
                data=payload,
                title=params.get("title"),
            )

        provenance = ProvenanceDescriptor(
            descriptor=descriptor,
            dataset_snapshots=snapshots,
            artifact_id=result.artifact_id,
            tier="one-shot",
            recipe_ref=None,
        )
        self.logger.info(
            "Generated tier-1 infographic: artifact=%s template=%s mode=%s",
            result.artifact_id,
            template,
            descriptor.mode,
        )
        return result, provenance

    async def _build_section_payload(
        self,
        descriptor: SectionDescriptor,
        params: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Dict[str, str]]:
        """Assemble the payload and dataset snapshot timestamps for a descriptor.

        This is the programmatic (deterministic) build seam: each section's
        declared datasets/columns are shaped per ``SectionSpec.shape`` and placed
        under the section's ``target`` key. Conversational authoring instead
        drives the agent's pandas REPL tools; subclasses/tests may override this
        hook. NEVER records the code used to build the data.

        The default builder shapes a SINGLE declared dataset per section — it
        does NOT know how to join/merge multiple frames. Sections declaring more
        than one dataset are rejected fail-fast here (rather than silently
        dropping the extra frames); build them by overriding this hook or via the
        agent's pandas REPL tools.

        Args:
            descriptor: The validated descriptor.
            params: Author-supplied parameters (unused by the default build).

        Returns:
            ``(payload, dataset_snapshots)``.

        Raises:
            InfographicValidationError: ``multi_dataset_section_unsupported``
                when any section declares more than one dataset.
        """
        dm = self._require_dm()

        multi = [{"section": s.name, "datasets": list(s.datasets)} for s in descriptor.sections if len(s.datasets) > 1]
        if multi:
            raise InfographicValidationError(
                "multi_dataset_section_unsupported",
                {
                    "sections": multi,
                    "detail": (
                        "The default section builder shapes a single dataset per "
                        "section. Override _build_section_payload (or build these "
                        "sections via the agent's pandas REPL) to combine multiple "
                        "datasets."
                    ),
                },
            )

        payload: Dict[str, Any] = {}
        snapshots: Dict[str, str] = {}
        now_iso = datetime.now(timezone.utc).isoformat()
        for section in descriptor.sections:
            frames: Dict[str, Any] = {}
            for alias in section.datasets:
                entry = dm.get_dataset_entry(alias)
                df = getattr(entry, "df", None) if entry is not None else None
                if df is None and entry is not None and hasattr(dm, "fetch_dataset"):
                    df = await dm.fetch_dataset(alias)
                frames[alias] = df
                snapshots[alias] = now_iso
            key = section.target.lstrip("/")
            payload[key] = self._assemble_section(section, frames)
        return payload, snapshots

    @staticmethod
    def _assemble_section(section: SectionSpec, frames: Dict[str, Any]) -> Any:
        """Shape a section's dataset(s) into its declared ``shape``.

        Uses the first non-empty declared dataset. Column projection is applied
        when the section declares required columns for that alias.
        """
        df = None
        primary_alias = section.datasets[0] if section.datasets else None
        if primary_alias is not None:
            df = frames.get(primary_alias)
        if df is None:
            if section.shape in ("records", "table"):
                return []
            if section.shape == "mapping":
                return {}
            return None
        cols = section.columns.get(primary_alias or "", None)
        if cols:
            df = df[cols]
        if section.shape == "records":
            return df.to_dict("records")
        if section.shape == "table":
            return df.values.tolist()
        if section.shape == "mapping":
            return df.to_dict()
        # scalar
        return df.iloc[0, 0] if not df.empty else None

    # ── Tier 2 — publication ────────────────────────────────────────────────

    async def publish_recipe(
        self,
        name: str,
        descriptor: "SectionDescriptor | str",
        owner: Optional[str] = None,
        delivery: Optional[dict] = None,
        overwrite: bool = False,
    ) -> Union[InfographicRecipe, GapReport]:
        """Publish a descriptor as a deterministic FEAT-324 recipe (tier 2).

        Maps each descriptor section onto a **registered** transformer as a
        :class:`TransformStep`. Full coverage → build and save an
        :class:`InfographicRecipe` carrying the ``section_descriptor`` and a
        :class:`RenderSpec` with the supplied ``delivery`` config. ANY unmapped
        section → return a :class:`GapReport` (with a human-registerable
        ``suggested_source`` per gap) and save **nothing** (spec G1: never store
        or execute code).

        Section → transformer resolution uses the section's name, normalised to
        a Python identifier, as the registry key.

        FEAT-420: when ``descriptor.layout`` is set, it is used VERBATIM as the
        saved recipe's ``layout`` instead of the template-based ``LayoutSpec``
        below; absent means unchanged legacy behaviour. ``descriptor.narrative``
        (if declared) is always carried through to the saved recipe.

        Args:
            name: Recipe name (scoped by ``owner``).
            descriptor: A :class:`SectionDescriptor` or its JSON string.
            owner: Recipe owner scope.
            delivery: Optional delivery config → ``RenderSpec.delivery``.
            overwrite: Replace an existing ``(name, owner)`` recipe. When False,
                a collision raises.

        Returns:
            The saved :class:`InfographicRecipe`, or a :class:`GapReport` when
            coverage is partial.

        Raises:
            ValueError: On a ``(name, owner)`` collision when ``overwrite`` is
                False.
            RuntimeError: When no recipe store is wired.
        """
        descriptor = self._coerce_descriptor(descriptor)
        store = self._require_recipe_store()

        if not overwrite:
            try:
                await store.get(name, owner)
            except RecipeNotFoundError:
                pass
            else:
                raise ValueError(
                    f"Recipe (name={name!r}, owner={owner!r}) already exists; " f"pass overwrite=True to replace it."
                )

        transforms: List[TransformStep] = []
        gaps: List[TransformerGap] = []
        covered: List[str] = []
        for section in descriptor.sections:
            tname = self._transformer_name(section)
            try:
                transformer_registry.get(tname)
            except KeyError:
                gaps.append(
                    TransformerGap(
                        section=section.name,
                        proposed_name=tname,
                        suggested_source=self._suggest_transformer_source(section, tname),
                    )
                )
                continue
            transforms.append(
                TransformStep(
                    transformer=tname,
                    inputs=list(section.datasets),
                    params=dict(descriptor.params),
                    output_key=section.target.lstrip("/"),
                )
            )
            covered.append(section.name)

        if gaps:
            self.logger.info(
                "publish_recipe(%s): partial coverage — %d gap(s); recipe NOT saved.",
                name,
                len(gaps),
            )
            return GapReport(gaps=gaps, covered=covered)

        # Full coverage → build + persist the recipe.
        #
        # FEAT-420 bugfix (discovered by TASK-2196's actual-execution
        # requirement — see its Completion Note): a section's `datasets`
        # entries are not always real DatasetManager aliases. The generic
        # `narrative_facts` shape (FEAT-420 Module 1) declares its inputs as
        # PRIOR STEPS' `output_key`s (e.g. `variance_analysis`), which are
        # already `TransformStep.output_key`s above — NOT datasets to fetch.
        # Building a `DataSourceSpec` for one of those would make the runner
        # try to `fetch_dataset()` a name that was never registered (or,
        # worse, shadow the real transform output with an unrelated fetched
        # frame — `_run_transforms_or_raise` checks `alias in frames` BEFORE
        # `alias in data_model`). Excluding any alias that is ALSO a declared
        # output_key fixes both failure modes without touching the
        # transformer-mapping/gap-report logic above.
        declared_output_keys = {step.output_key for step in transforms}
        aliases: List[str] = []
        for section in descriptor.sections:
            for alias in section.datasets:
                if alias in declared_output_keys:
                    continue
                if alias not in aliases:
                    aliases.append(alias)
        # Per-dataset SQL, when the descriptor declares it. A `TableSource`
        # REJECTS any fetch without an explicit statement (no `SELECT *` on a
        # database table), so a recipe over one is unreplayable unless the SQL
        # travels with it — `RecipeRunner._fetch_frames` reads it straight off
        # `DataSourceSpec.sql`. Entries for aliases that are not data sources
        # (e.g. a chained `output_key` excluded above) are simply unused.
        data_sources = [
            DataSourceSpec(
                dataset=alias,
                alias=alias,
                sql=descriptor.dataset_sql.get(alias),
            )
            for alias in aliases
        ]

        # FEAT-420 (Module 7): use the descriptor's declared A2UI layout
        # verbatim when present; absent means today's template-based
        # LayoutSpec, unchanged (spec criterion G-G).
        # v2 LayoutSpec (FEAT-470 TASK-2542): props live top-level, not
        # nested under a "properties" key.
        layout = descriptor.layout or LayoutSpec(
            component="Infographic",
            template=descriptor.template,
        )

        recipe = InfographicRecipe(
            name=name,
            title=name,
            owner=owner,
            data_sources=data_sources,
            transforms=transforms,
            layout=layout,
            render=RenderSpec(delivery=delivery),
            section_descriptor=descriptor,
            narrative=descriptor.narrative,
            updated_at=datetime.now(timezone.utc),
        )
        await store.save(recipe)
        self.logger.info(
            "publish_recipe(%s): saved with %d transform(s), delivery=%s.",
            name,
            len(transforms),
            bool(delivery),
        )
        return recipe

    async def publish_surface(
        self,
        *,
        kind: str,
        title: str,
        envelope: CreateSurface | dict,
        recipe_name: str | None = None,
        recipe_owner: str | None = None,
        recipe_params: dict | None = None,
        overwrite: bool = False,
        surface_store: Any = None,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Validate + persist a surface to the ui_surfaces plane (FEAT-492 G4).

        Programmatic sibling of :meth:`publish_recipe`, for persisting a
        rehydratable A2UI surface (dashboard/infographic/widget) so it can be
        fetched later via ``GET /api/v1/ui/surfaces/{surface_id}`` (TASK-2702)
        — independent of whether ``recipe_name`` is set (a recipe-backed
        surface is additionally *refreshable*; a one-shot surface is not).

        Args:
            kind: One of ``"dashboard"``, ``"infographic"``, ``"widget"``
                (``UISurfaceKind`` — validated by the store's row model).
            title: Human-readable surface title.
            envelope: A :class:`CreateSurface` instance, or its dict dump —
                either is accepted and coerced via
                ``CreateSurface.model_validate``.
            recipe_name: When set, the surface is *refreshable* — stored as
                its ``recipe_ref`` for ``POST .../refresh`` (TASK-2702) to
                replay via ``RecipeRunner``.
            recipe_owner: Owner scope the recipe was saved under (must match
                ``publish_recipe``'s ``owner``, when applicable).
            recipe_params: Params snapshot used to produce this envelope —
                the refresh lane's "stored" precedence tier.
            overwrite: Replace an existing ``surface_id`` row. When False
                (default), a collision raises ``ValueError`` (store semantics).
            surface_store: Injection seam (spec §8) — an explicit
                ``PgUISurfaceStore``-shaped store. Takes precedence over a
                ``self._surface_store`` attribute the hosting bot may carry,
                which in turn takes precedence over lazily importing the
                default ``PgUISurfaceStore`` from ai-parrot-server (core MUST
                NOT import server code at module level — one-way import rule).
            user_id: Attributed owner of the row. Falls back to
                ``self.user_id`` (when the hosting bot carries one) and
                finally to the resolved ``agent_id`` (self-authored surface,
                never invented from nothing) — see the Completion Note for
                TASK-2704's resolution of this injection seam.
            session_id: Optional originating session, attached verbatim.

        Returns:
            The persisted ``surface_id``.

        Raises:
            ValueError: On a ``surface_id`` collision when ``overwrite`` is
                False (propagated from the store).
            RuntimeError: When no store is injected/wired AND
                ai-parrot-server is not installed — an actionable message,
                never a bare ``ModuleNotFoundError``.
            LinkedGuardRequired: A linked envelope with no data-plane guard
                configured — fails CLOSED; nothing is saved (FEAT-598 AC14).
            AuthorizationRequired: The owner is not permitted one of the
                envelope's data sources; nothing is saved.
            CatalogValidationError: The linked envelope fails structural
                validation; nothing is saved.
            SnapshotError: The save-time snapshot could not be produced;
                nothing is saved.
        """
        envelope_model = envelope if isinstance(envelope, CreateSurface) else CreateSurface.model_validate(envelope)
        # Code-review fix (post-merge hardening): ALWAYS mint a fresh UUID
        # for the row's primary key — never reuse envelope_model.surface_id.
        # navigator.ui_surfaces.surface_id is a Postgres UUID column
        # (TASK-2700); CreateSurface.surface_id is a renderer-scoped
        # identifier that is very often NOT a UUID at all — e.g. every
        # recipe-backed envelope's surfaceId is
        # f"{recipe.name}-infographic" (RecipeRunner._assemble_envelope_or_raise).
        # Passing that straight through made every recipe-backed
        # publish_surface() call fail against a real Postgres store.
        # Matches UISurfacesHandler._pin_save's convention (TASK-2702),
        # which already always mints str(uuid.uuid4()) for this exact reason.
        surface_id = str(uuid.uuid4())

        PgUISurfaceStore, UISurfaceKind, UISurfaceRecord = self._lazy_import_ui_surfaces_models()
        store = surface_store if surface_store is not None else getattr(self, "_surface_store", None)
        if store is None:
            store = PgUISurfaceStore()

        agent_id = getattr(self, "name", None) or "unknown-agent"
        resolved_user_id = user_id or getattr(self, "user_id", None) or agent_id

        envelope_dump = envelope_model.model_dump(by_alias=True, mode="json")
        linked = has_data_sources(envelope_model)
        if linked:
            # FEAT-598 S1/S2: the persistence boundary for linked envelopes — TOOL-origin validation, a mandatory
            # (fail-closed) data-plane guard, and a save-time snapshot executed ONCE in the owner's context.
            from parrot.outputs.a2ui.linked.service import LinkedSurfaceService

            service = getattr(self, "_linked_surface_service", None) or LinkedSurfaceService(
                guard=getattr(self, "_dataplane_guard", None)
            )
            owner_pctx = build_principal_context(resolved_user_id, channel="ui_surfaces")
            await service.validate_for_persistence(
                envelope_model, owner_pctx=owner_pctx, recipe_backed=recipe_name is not None
            )
            envelope_dump = await service.ensure_snapshot(envelope_dump, owner_pctx=owner_pctx)

        now = datetime.now(timezone.utc)
        record = UISurfaceRecord(
            surface_id=surface_id,
            kind=UISurfaceKind(kind),
            title=title,
            envelope=envelope_dump,
            catalog_id=envelope_model.catalog_id,
            agent_id=agent_id,
            user_id=resolved_user_id,
            session_id=session_id,
            recipe_name=recipe_name,
            recipe_owner=recipe_owner,
            recipe_params=recipe_params or {},
            created_at=now,
            updated_at=now,
        )
        persisted_id = await store.save(record, overwrite=overwrite)
        self.logger.info(
            "publish_surface(%s): saved kind=%s title=%r refreshable=%s.",
            persisted_id,
            kind,
            title,
            recipe_name is not None or linked,
        )
        return persisted_id

    @staticmethod
    def _lazy_import_ui_surfaces_models():
        """Lazily import the ui_surfaces plane's store + row models (FEAT-492).

        The store AND its Pydantic row models (``UISurfaceRecord``/
        ``UISurfaceKind``) live in the server package
        (``parrot.handlers.models.ui_surfaces``) — core MUST NOT import them
        at module level (one-way import rule). Raises an actionable
        ``RuntimeError`` (not a bare ``ModuleNotFoundError``) when
        ai-parrot-server is not installed.
        """
        try:
            from parrot.handlers.models.ui_surfaces import (
                PgUISurfaceStore,
                UISurfaceKind,
                UISurfaceRecord,
            )
        except ImportError as exc:
            raise RuntimeError(
                "InfographicAuthoringMixin.publish_surface requires the "
                "ai-parrot-server package (for PgUISurfaceStore/UISurfaceRecord/"
                "UISurfaceKind). Install/enable ai-parrot-server, or pass an "
                "explicit surface_store= (with a compatible save()) to avoid "
                "this dependency entirely."
            ) from exc
        return PgUISurfaceStore, UISurfaceKind, UISurfaceRecord

    @staticmethod
    def _transformer_name(section: SectionSpec) -> str:
        """Normalise a section name into a transformer-registry key/identifier."""
        return re.sub(r"\W+", "_", section.name).strip("_")

    @staticmethod
    def _suggest_transformer_source(section: SectionSpec, fn_name: str) -> str:
        """Return a human-registerable transformer skeleton (NEVER executed).

        Derived from the section's declared inputs/output shape — text only, for
        a developer to review and register with ``@infographic_transformer``.
        """
        inputs = ", ".join(section.datasets) or "<dataset aliases>"
        return (
            f"# Suggested transformer for section '{section.name}'.\n"
            f"# FOR HUMAN REVIEW + REGISTRATION ONLY — this text is never executed.\n"
            f"from parrot.outputs.a2ui.recipes.transformers import infographic_transformer\n\n"
            f"@infographic_transformer({fn_name!r})\n"
            f"def {fn_name}(inputs: dict, params: dict) -> dict:\n"
            f"    # Required input aliases: {inputs}\n"
            f"    # Expected output shape: {section.shape} (target {section.target!r})\n"
            f"    raise NotImplementedError('Implement the {section.name!r} transform')\n"
        )

    # ── Helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _coerce_descriptor(descriptor: "SectionDescriptor | str") -> SectionDescriptor:
        """Return a :class:`SectionDescriptor`, parsing a JSON string if needed."""
        if isinstance(descriptor, SectionDescriptor):
            return descriptor
        if isinstance(descriptor, str):
            return SectionDescriptor.model_validate_json(descriptor)
        raise TypeError(f"descriptor must be a SectionDescriptor or JSON string, got " f"{type(descriptor).__name__}")

    def _require_toolkit(self) -> InfographicToolkit:
        """Return the wired toolkit or raise a clear error."""
        toolkit = getattr(self, "_infographic_toolkit", None)
        if toolkit is None:
            raise RuntimeError(
                "InfographicAuthoringMixin: no InfographicToolkit is wired. "
                "Pass infographic_toolkit= or artifact_store= to the agent."
            )
        return toolkit

    def _require_dm(self) -> Any:
        """Return the agent's DatasetManager or raise a clear error."""
        dm = getattr(self, "_dataset_manager", None)
        if dm is None:
            raise RuntimeError(
                "InfographicAuthoringMixin: no DatasetManager found on the agent "
                "(compose onto PandasAgent or a DatasetManager-bearing agent)."
            )
        return dm

    def _require_recipe_store(self) -> Any:
        """Return the wired recipe store or raise a clear error."""
        toolkit = self._require_toolkit()
        store = getattr(toolkit, "_recipe_store", None)
        if store is None:
            raise RuntimeError(
                "InfographicAuthoringMixin.publish_recipe requires a recipe store; "
                "pass recipe_store= (or a toolkit configured with one)."
            )
        return store
