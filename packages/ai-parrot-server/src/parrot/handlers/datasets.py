"""
HTTP handler for managing user's DatasetManager.

Provides REST endpoints for dataset operations:
- GET    /api/v1/agents/datasets/{agent_id}              - List datasets
- PATCH  /api/v1/agents/datasets/{agent_id}              - Activate/deactivate dataset
- PUT    /api/v1/agents/datasets/{agent_id}              - Upload Excel/CSV file
- POST   /api/v1/agents/datasets/{agent_id}              - Add SQL query or query slug
- DELETE /api/v1/agents/datasets/{agent_id}              - Delete dataset
- GET    /api/v1/agents/datasets/{agent_id}/{dataset_id} - Describe a single dataset
"""

from __future__ import annotations

import inspect
import re
from io import BytesIO
from typing import TYPE_CHECKING, Any

import pandas as pd
from aiohttp import web
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from navigator_session import get_session
from pydantic import ValidationError

from ..models.datasets import (
    DatasetAction,
    DatasetDeleteResponse,
    DatasetListResponse,
    DatasetPatchRequest,
    DatasetQueryRequest,
    DatasetUploadResponse,
)
from ..tools.dataset_manager import DatasetEntry, DatasetManager
from ..tools.dataset_manager.config import CONTEXT_NAME_PATTERN
from ..tools.dataset_manager.sources import request_scoped_copy
from .dataset_policy import POLICY_ERROR_MESSAGE, DatasetPolicyError, filter_datasets_for_request
from .user_objects import UnknownDatasetContextError, UserObjectsHandler

if TYPE_CHECKING:
    pass


# Maximum file size: 50 MB
MAX_FILE_SIZE = 50 * 1024 * 1024


# ---------------------------------------------------------------------------
# Module-level helpers shared by both handlers
# ---------------------------------------------------------------------------


def _clone_entry(name: str, entry: DatasetEntry) -> DatasetEntry:
    """Clone ordinary rows securely; carry a bound entry's binding without a local frame."""
    cloned_entry = DatasetEntry(
        name=name,
        description=entry.description,
        source=request_scoped_copy(entry.source) if entry.source else None,
        metadata=dict(entry.metadata or {}),
        is_active=entry.is_active,
        auto_detect_types=entry.auto_detect_types,
        cache_ttl=entry.cache_ttl,
        no_cache=entry.no_cache,
        computed_columns=list(entry._computed_columns),
        usage_guidance={k: list(v) for k, v in (entry.usage_guidance or {}).items()},
        protected=entry.protected,
    )
    binding = getattr(entry, "_refresh_binding", None)
    if binding is not None:
        cloned_entry._refresh_binding = binding
        return cloned_entry
    governed = bool(entry.source is not None and getattr(entry.source, "self_governed", False))
    if not governed and entry.loaded and entry.df is not None:
        cloned_entry._df = entry.df.copy(deep=True)
    if not governed and entry.column_types:
        cloned_entry._column_types = dict(entry.column_types)
    return cloned_entry


def _clone_agent_dm(agent: object, logger: object) -> DatasetManager | None:
    """Clone an agent's DatasetManager into a fresh user-scoped instance.

    Copies both loaded DataFrames and query-slug-based datasets so the
    user starts with the full catalog the agent was configured with.

    Args:
        agent: Agent instance that exposes ``_dataset_manager``.
        logger: Logger used for per-entry warnings.

    Returns:
        A new DatasetManager seeded with the agent's datasets, or
        ``None`` if the agent has no DatasetManager or it is empty.
    """
    agent_dm: DatasetManager | None = getattr(agent, "_dataset_manager", None)
    if not agent_dm or not agent_dm._datasets:
        return None

    user_dm = UserObjectsHandler.new_session_dataset_manager(agent_dm)
    UserObjectsHandler(logger=logger).inherit_agent_state(user_dm, agent_dm, _clone_entry)

    logger.debug(
        "Cloned %d datasets from agent into user DatasetManager",
        len(user_dm._datasets),
    )
    return user_dm


async def _resolve_dataset_manager(
    request: web.Request,
    agent_id: str,
    session_key: str,
    logger: object,
) -> DatasetManager:
    """Get or create a session-scoped DatasetManager, seeding it from the agent.

    Returns the existing user DM (preserving the user's customisations) after
    adding datasets the agent gained since.  When absent, looks up the agent in
    BotManager and clones its catalog.

    Args:
        request: The current aiohttp request.
        agent_id: Agent identifier to look up in BotManager.
        session_key: Session key under which the DM is stored.
        logger: Logger for warnings/debug output.

    Returns:
        The user's DatasetManager (may be empty for a fresh agent with no datasets).

    Raises:
        KeyError: If the agent is not registered in BotManager and there is no
            existing session DatasetManager to fall back to.
    """
    request_session = await get_session(request)

    bot_manager = request.app.get("bot_manager")
    agent = bot_manager._bots.get(agent_id) if bot_manager else None

    # Reuse the user's catalog, even an emptied one: what the user removed stays removed.
    dm = request_session.get(session_key)
    if isinstance(dm, DatasetManager):
        UserObjectsHandler(logger=logger).inherit_agent_state(
            dm, getattr(agent, "_dataset_manager", None), _clone_entry
        )
        return dm

    # No session DM — the agent must exist to seed from.
    if agent is None:
        raise KeyError(agent_id)

    # Seed from agent's catalog (may be empty for a freshly-configured agent).
    handler = UserObjectsHandler(logger=logger)
    dm = _clone_agent_dm(agent, logger)
    if dm is None:
        agent_dm = getattr(agent, "_dataset_manager", None)
        dm = handler.new_session_dataset_manager(agent_dm)
        handler.inherit_agent_state(dm, agent_dm, handler._share_entry)
    handler.restore_query_slugs(dm, request_session, agent_id)
    request_session[session_key] = dm
    return dm


# ---------------------------------------------------------------------------
# Collection handler  — /api/v1/agents/datasets/{agent_id}
# ---------------------------------------------------------------------------


@is_authenticated()
@user_session()
class DatasetManagerHandler(BaseView):
    """HTTP handler for managing a user's DatasetManager via REST API.

    Endpoints:
        GET    /api/v1/agents/datasets/{agent_id}              - List datasets
        GET    /api/v1/agents/datasets/{agent_id}/{dataset_id} - Describe a single dataset
        PATCH  /api/v1/agents/datasets/{agent_id}              - Activate/deactivate dataset
        PUT    /api/v1/agents/datasets/{agent_id}              - Upload file as dataset
        POST   /api/v1/agents/datasets/{agent_id}              - Add query as dataset
        DELETE /api/v1/agents/datasets/{agent_id}              - Delete dataset
    """

    _user_objects_handler: UserObjectsHandler = None
    #: ``(agent name, dataset context)`` of the catalog resolved for this request.
    _dataset_catalog: tuple[str, str | None] = ("", None)

    @property
    def user_objects_handler(self) -> UserObjectsHandler:
        """Lazy-initialized UserObjectsHandler instance."""
        if self._user_objects_handler is None:
            self._user_objects_handler = UserObjectsHandler(logger=self.logger)
        return self._user_objects_handler

    async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:
        """Get or create user's DatasetManager from session.

        A ``dataset_context`` query parameter selects an agent-declared context
        catalog. Without that parameter, the session's active context is used
        when it remains declared by the agent; otherwise the default catalog is
        resolved. If the default session DM is absent or empty, the agent's
        catalog is cloned into a new user-scoped DatasetManager.

        Raises:
            KeyError: If the agent is not found in BotManager and there is no
                existing session DatasetManager for this agent_id.
            ValueError: If ``dataset_context`` is not a valid context name.
            UnknownDatasetContextError: If the context is not declared by the
                agent.
        """
        context = self.request.query.get("dataset_context") or None
        if context is not None and not re.fullmatch(CONTEXT_NAME_PATTERN, context):
            raise ValueError(f"Invalid dataset_context '{context}'.")

        agent = await self._authorized_agent(agent_id)
        self._dataset_catalog = (agent_id, None)
        if context is None and agent is not None:
            request_session = await get_session(self.request)
            active_context = self.user_objects_handler.get_active_dataset_context(request_session, agent.name)
            contexts = getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}
            if active_context in contexts:
                context = active_context
            elif active_context is not None:
                self.user_objects_handler.set_active_dataset_context(request_session, agent.name, None)

        # A catalog-backed agent has one session manager, the one chat turns use.
        agent_dm = getattr(agent, "_dataset_manager", None)
        if context is not None or UserObjectsHandler._resolve_data_catalog(agent_dm) is not None:
            if agent is None:
                raise KeyError(agent_id)
            self._dataset_catalog = (agent.name, context)
            return await self.user_objects_handler.configure_dataset_manager(
                await get_session(self.request),
                agent,
                agent_name=agent.name,
                context=context,
                request=self.request,
            )

        session_key = self.user_objects_handler.get_session_key(agent_id, "dataset_manager")
        return await _resolve_dataset_manager(self.request, agent_id, session_key, self.logger)

    async def _authorized_agent(self, agent_id: str) -> Any:
        """Return the agent after its access policy accepts the caller, building it when needed.

        Returns:
            The agent, or ``None`` when BotManager does not know it.

        Raises:
            PermissionError: The agent's policy denies the caller (``AgentAccessDenied``).
            KeyError: The agent could not be resolved; fails closed.
        """
        bot_manager = self.request.app.get("bot_manager")
        if bot_manager is None:
            return None
        get_bot = getattr(bot_manager, "get_bot", None)
        if not inspect.iscoroutinefunction(get_bot):
            return bot_manager._bots.get(agent_id)
        try:
            # get_bot applies agent PBAC, to built and not-yet-built agents alike.
            agent = await get_bot(agent_id, request=self.request)
        except (web.HTTPException, PermissionError):
            raise
        except Exception as exc:  # noqa: BLE001 - never fall back to an agent whose access check did not run.
            self.logger.error("Could not resolve agent '%s' for a dataset request: %s", agent_id, exc)
            raise KeyError(agent_id) from exc
        return agent if agent is not None else bot_manager._bots.get(agent_id)

    async def _forget_query_slug(self, name: str) -> None:
        """Drop the recorded slug of ``name`` so a rebuilt catalog does not bring it back."""
        catalog_agent, context = self._dataset_catalog
        self.user_objects_handler.forget_query_slug(await get_session(self.request), catalog_agent, context, name)

    async def _remember_query_slug(self, name: str, slug: str, metadata: dict) -> None:
        """Record a query slug added through this endpoint against the catalog the request resolved."""
        catalog_agent, context = self._dataset_catalog
        self.user_objects_handler.remember_query_slug(
            await get_session(self.request),
            catalog_agent,
            context,
            name,
            slug,
            metadata.get("description", ""),
            metadata,
        )

    async def _dataset_manager_or_error(self, agent_id: str) -> DatasetManager | web.Response:
        """Return the caller's session catalog, filtered by dataset PBAC, or an error response.

        Unknown agents or contexts map to 404, bad names to 400, a denied agent to 403 and a dataset
        policy that cannot be evaluated to 503.
        """
        try:
            dataset_manager = await self._get_dataset_manager(agent_id)
            await filter_datasets_for_request(dataset_manager, self.request, self.logger)
            return dataset_manager
        except DatasetPolicyError as exc:
            self.logger.error("Refusing dataset request for agent '%s': %s", agent_id, exc)
            return self.json_response({"error": POLICY_ERROR_MESSAGE}, status=503)
        except PermissionError:
            return self.json_response({"error": f"Access to agent '{agent_id}' is denied"}, status=403)
        except UnknownDatasetContextError as exc:
            return self.json_response({"error": str(exc)}, status=404)
        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except ValueError as exc:
            return self.json_response({"error": str(exc)}, status=400)

    async def get(self) -> web.Response:
        """List all datasets or describe a single dataset.

        Endpoint:
            GET /api/v1/agents/datasets/{agent_id}
            GET /api/v1/agents/datasets/{agent_id}/{dataset_id}

        Query params for detail:
            eda:           bool - Include EDA summary (default: true)
            samples:       bool - Include sample rows (default: false)
            column_stats:  bool - Include per-column statistics (default: false)
            metrics_guide: bool - Include metrics guide (default: false)
            column:        str  - Describe a single column only (optional)

        Returns:
            DatasetListResponse with dataset information, or single Dataset metadata.
        """
        agent_id = self.request.match_info.get("agent_id")
        dataset_id = self.request.match_info.get("dataset_id")
        if not agent_id:
            return self.json_response({"error": "agent_id is required"}, status=400)

        dm = await self._dataset_manager_or_error(agent_id)
        if isinstance(dm, web.Response):
            return dm

        if dataset_id:
            q = self.request.query
            include_eda = q.get("eda", "true").lower() == "true"
            include_samples = q.get("samples", "").lower() == "true"
            include_column_stats = q.get("column_stats", "").lower() == "true"
            include_metrics_guide = q.get("metrics_guide", "").lower() == "true"
            column = q.get("column") or None

            try:
                metadata = await dm.get_metadata(
                    name=dataset_id,
                    include_eda=include_eda,
                    include_samples=include_samples,
                    include_column_stats=include_column_stats,
                    include_metrics_guide=include_metrics_guide,
                    column=column,
                )
                return self.json_response(metadata)
            except KeyError:
                return self.json_response({"error": f"Dataset '{dataset_id}' not found"}, status=404)
            except Exception as e:
                self.logger.error("Error describing dataset '%s': %s", dataset_id, e)
                return self.json_response({"error": str(e)}, status=500)
        else:
            try:
                datasets_info = await dm.list_available()

                datasets = []
                for info in datasets_info:
                    dataset_dict = {
                        "name": info.get("name", ""),
                        "type": info.get("source_type", "dataframe"),
                        "description": info.get("description", ""),
                        "shape": info.get("shape", (0, 0)),
                        "is_active": info.get("is_active", True),
                        "loaded": info.get("loaded", False),
                    }
                    datasets.append(dataset_dict)

                response = DatasetListResponse(
                    datasets=datasets,
                    total=len(datasets),
                    active_count=sum(1 for d in datasets if d.get("is_active", True)),
                )
                return self.json_response(response.model_dump())
            except Exception as e:
                self.logger.error("Error listing datasets: %s", e)
                return self.json_response({"error": str(e)}, status=500)

    async def patch(self) -> web.Response:
        """Activate or deactivate a dataset.

        Body: DatasetPatchRequest
        """
        agent_id = self.request.match_info.get("agent_id")
        if not agent_id:
            return self.json_response({"error": "agent_id is required"}, status=400)

        try:
            data = await self.request.json()
            request_body = DatasetPatchRequest(**data)
        except ValidationError as e:
            return self.json_response({"error": "Invalid request", "detail": str(e)}, status=400)
        except Exception as e:
            return self.json_response({"error": f"Invalid JSON: {e}"}, status=400)

        try:
            dm = await self._dataset_manager_or_error(agent_id)
            if isinstance(dm, web.Response):
                return dm

            if request_body.action == DatasetAction.ACTIVATE:
                result = dm.activate(request_body.dataset_name)
                if not result:
                    return self.json_response(
                        {"error": f"Dataset '{request_body.dataset_name}' not found"},
                        status=404,
                    )
                message = f"Dataset '{request_body.dataset_name}' activated"
            else:
                result = dm.deactivate(request_body.dataset_name)
                if not result:
                    return self.json_response(
                        {"error": f"Dataset '{request_body.dataset_name}' not found"},
                        status=404,
                    )
                message = f"Dataset '{request_body.dataset_name}' deactivated"

            return self.json_response(
                {
                    "name": request_body.dataset_name,
                    "action": request_body.action,
                    "message": message,
                }
            )
        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except Exception as e:
            self.logger.error("Error patching dataset: %s", e)
            return self.json_response({"error": str(e)}, status=500)

    async def put(self) -> web.Response:
        """Upload an Excel/CSV file as a new dataset.

        Accepts multipart/form-data with:
            file: The file to upload
            name: Optional dataset name (defaults to filename without extension)
        """
        agent_id = self.request.match_info.get("agent_id")
        if not agent_id:
            return self.json_response({"error": "agent_id is required"}, status=400)

        try:
            reader = await self.request.multipart()
            dataset_name = None
            df = None
            filename = None

            async for field in reader:
                if field.name == "name":
                    dataset_name = (await field.read()).decode("utf-8")
                elif field.name == "file":
                    filename = field.filename
                    data = await field.read()

                    if len(data) > MAX_FILE_SIZE:
                        return self.json_response(
                            {"error": (f"File too large. " f"Maximum size is {MAX_FILE_SIZE // (1024 * 1024)}MB")},
                            status=400,
                        )

                    if filename.endswith((".xlsx", ".xls")):
                        df = pd.read_excel(BytesIO(data))
                    elif filename.endswith(".csv"):
                        df = pd.read_csv(BytesIO(data))
                    else:
                        return self.json_response(
                            {"error": "Unsupported file format. Use .xlsx, .xls, or .csv"},
                            status=400,
                        )

            if df is None:
                return self.json_response({"error": "No file provided"}, status=400)

            if not dataset_name:
                dataset_name = filename.rsplit(".", 1)[0] if filename else "uploaded_dataset"

            dm = await self._dataset_manager_or_error(agent_id)
            if isinstance(dm, web.Response):
                return dm
            dm.add_dataframe(dataset_name, df)
            await self._forget_query_slug(dataset_name)

            response = DatasetUploadResponse(
                name=dataset_name,
                rows=len(df),
                columns=len(df.columns),
                columns_list=list(df.columns),
            )
            return self.json_response(response.model_dump(), status=201)

        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except Exception as e:
            self.logger.error("Error uploading dataset: %s", e)
            return self.json_response({"error": str(e)}, status=500)

    async def post(self) -> web.Response:
        """Add a dataset from query/sql/datasource configuration.

        Body: DatasetQueryRequest

        """
        agent_id = self.request.match_info.get("agent_id")
        if not agent_id:
            return self.json_response({"error": "agent_id is required"}, status=400)

        try:
            data = await self.request.json()
            request_body = DatasetQueryRequest(**data)
            request_body.validate_query_source()
        except ValidationError as e:
            return self.json_response({"error": "Invalid request", "detail": str(e)}, status=400)
        except ValueError as e:
            return self.json_response({"error": str(e)}, status=400)
        except Exception as e:
            return self.json_response({"error": f"Invalid JSON: {e}"}, status=400)

        try:
            dm = await self._dataset_manager_or_error(agent_id)
            if isinstance(dm, web.Response):
                return dm

            if request_body.datasource:
                ds = request_body.datasource
                ds_type = str(ds.get("type", "")).lower().strip()
                metadata = {"description": request_body.description or ""}
                if ds.get("metadata") and isinstance(ds.get("metadata"), dict):
                    metadata.update(ds.get("metadata"))

                raw_cache_ttl = ds.get("cache_ttl", 3600)
                try:
                    cache_ttl = int(raw_cache_ttl)
                except (TypeError, ValueError):
                    return self.json_response(
                        {"error": "datasource.cache_ttl must be an integer (seconds)"},
                        status=400,
                    )
                if cache_ttl < 0:
                    return self.json_response(
                        {"error": "datasource.cache_ttl must be a non-negative integer (seconds)"},
                        status=400,
                    )

                if ds_type == "query_slug":
                    slug = ds.get("slug") or ds.get("query_slug")
                    if not slug:
                        return self.json_response({"error": "datasource.slug is required for query_slug"}, status=400)
                    dm.add_query(name=request_body.name, query_slug=slug, metadata=metadata)
                    await self._remember_query_slug(request_body.name, slug, metadata)
                elif ds_type == "sql":
                    sql = ds.get("sql")
                    driver = ds.get("driver")
                    if not sql or not driver:
                        return self.json_response(
                            {"error": "datasource.sql and datasource.driver are required for sql"}, status=400
                        )
                    dm.add_sql_source(
                        name=request_body.name,
                        sql=sql,
                        driver=driver,
                        dsn=ds.get("dsn"),
                        metadata=metadata,
                        cache_ttl=cache_ttl,
                    )
                elif ds_type == "table":
                    table = ds.get("table")
                    driver = ds.get("driver")
                    if not table or not driver:
                        return self.json_response(
                            {"error": "datasource.table and datasource.driver are required for table"}, status=400
                        )
                    await dm.add_table_source(
                        name=request_body.name,
                        table=table,
                        driver=driver,
                        dsn=ds.get("dsn"),
                        credentials=ds.get("credentials"),
                        metadata=metadata,
                        cache_ttl=cache_ttl,
                        strict_schema=bool(ds.get("strict_schema", True)),
                    )
                elif ds_type == "airtable":
                    base_id = ds.get("base_id")
                    table = ds.get("table")
                    api_key = ds.get("api_key")
                    if not base_id or not table:
                        return self.json_response(
                            {"error": "datasource.base_id and datasource.table are required for airtable"}, status=400
                        )
                    await dm.add_airtable_source(
                        name=request_body.name,
                        base_id=base_id,
                        table=table,
                        api_key=api_key,
                        view=ds.get("view"),
                        metadata=metadata,
                        cache_ttl=cache_ttl,
                        fetch_on_create=True,
                    )
                elif ds_type == "smartsheet":
                    sheet_id = ds.get("sheet_id")
                    access_token = ds.get("access_token")
                    if not sheet_id:
                        return self.json_response(
                            {"error": "datasource.sheet_id is required for smartsheet"}, status=400
                        )
                    await dm.add_smartsheet_source(
                        name=request_body.name,
                        sheet_id=str(sheet_id),
                        access_token=access_token,
                        metadata=metadata,
                        cache_ttl=cache_ttl,
                        fetch_on_create=True,
                    )
                elif ds_type == "dataframe":
                    data = ds.get("data")
                    if data is None:
                        return self.json_response({"error": "datasource.data is required for dataframe"}, status=400)
                    df = pd.DataFrame(data)
                    dm.add_dataframe(request_body.name, df, metadata=metadata)
                else:
                    return self.json_response({"error": f"Unsupported datasource type '{ds_type}'"}, status=400)

                if ds_type != "query_slug":
                    await self._forget_query_slug(request_body.name)

                if ds.get("refresh"):
                    # Only support automatic refresh for datasource types that can
                    # be materialized without additional parameters. For other
                    # types, return a controlled 400 instead of risking a 500.
                    if ds_type in ("airtable", "smartsheet", "query_slug", "dataframe"):
                        await dm.materialize(request_body.name, force_refresh=True)
                    else:
                        return self.json_response(
                            {"error": f"Refresh is not supported for datasource type '{ds_type}' via this endpoint"},
                            status=400,
                        )

                return self.json_response(
                    {
                        "name": request_body.name,
                        "type": ds_type,
                        "message": f"Datasource dataset '{request_body.name}' added successfully",
                    },
                    status=201,
                )

            if request_body.query_slug:
                dm.add_query(
                    name=request_body.name,
                    query_slug=request_body.query_slug,
                    metadata={"description": request_body.description or ""},
                )
                await self._remember_query_slug(
                    request_body.name, request_body.query_slug, {"description": request_body.description or ""}
                )
                query_type = "query_slug"
            elif request_body.query:
                dm.add_query(
                    name=request_body.name,
                    query_slug=request_body.name,
                    metadata={
                        "description": request_body.description or "",
                        "raw_sql": request_body.query,
                    },
                )
                await self._remember_query_slug(
                    request_body.name,
                    request_body.name,
                    {"description": request_body.description or "", "raw_sql": request_body.query},
                )
                query_type = "query"
            else:
                return self.json_response(
                    {"error": "Either 'query', 'query_slug', or 'datasource' must be provided"},
                    status=400,
                )

            return self.json_response(
                {
                    "name": request_body.name,
                    "type": query_type,
                    "message": f"Query dataset '{request_body.name}' added successfully",
                },
                status=201,
            )
        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except Exception as e:
            self.logger.error("Error adding query dataset: %s", e)
            return self.json_response({"error": str(e)}, status=500)

    async def delete(self) -> web.Response:
        """Delete a dataset from the DatasetManager.

        Query params:
            name: str - Dataset name to delete
        """
        agent_id = self.request.match_info.get("agent_id")
        if not agent_id:
            return self.json_response({"error": "agent_id is required"}, status=400)

        dataset_name = self.request.query.get("name")
        if not dataset_name:
            return self.json_response({"error": "Query parameter 'name' is required"}, status=400)

        try:
            dm = await self._dataset_manager_or_error(agent_id)
            if isinstance(dm, web.Response):
                return dm
            resolved_name = dm._resolve_name(dataset_name)
            dm.remove(dataset_name)
            catalog_agent, context = self._dataset_catalog
            self.user_objects_handler.forget_query_slug(
                await get_session(self.request), catalog_agent, context, resolved_name
            )

            response = DatasetDeleteResponse(name=dataset_name)
            return self.json_response(response.model_dump())

        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except ValueError:
            # remove() raises ValueError when dataset not found
            return self.json_response({"error": f"Dataset '{dataset_name}' not found"}, status=404)
        except Exception as e:
            self.logger.error("Error deleting dataset: %s", e)
            return self.json_response({"error": str(e)}, status=500)
