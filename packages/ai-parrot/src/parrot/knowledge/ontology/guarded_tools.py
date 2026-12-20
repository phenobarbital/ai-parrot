"""Request-local, policy-guarded tools for governed ontology agents (FEAT-1007 M4)."""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from parrot.knowledge.ontology.merger import _grant_signature
from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import MergedOntology, ToolGrant
from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit, effective_access

logger = logging.getLogger(__name__)

Guard = Callable[[dict[str, Any]], None]
"""Raises PermissionError to deny a call, ValueError for a malformed argument."""

ResultGuard = Callable[[dict[str, Any], Any], None]
"""Check one call's guarded kwargs and the inner tool's raw result; raise PermissionError to withhold it."""


@dataclass(frozen=True)
class NamedGuard:
    """What a GuardFactory may return when its guard also (or only) checks results."""

    arguments: Guard | None = None
    result: ResultGuard | None = None


class SourceUnavailable(RuntimeError):
    """Raised by a toolkit factory; ``str(exc)`` is a safe, user-visible reason."""


class PolicyGuardedTool(AbstractTool):
    """Wrap a local read-only tool; run ontology guards before it; keep its framework gates."""

    def __init__(
        self,
        inner: AbstractTool,
        guards: Sequence[Guard] = (),
        *,
        result_guards: Sequence[ResultGuard] = (),
        policy_note: str | None = None,
    ) -> None:
        """Copy the inner tool's identity and gate metadata; append ``Ontology policy: <note>``.

        Raises:
            ValueError: When the inner tool is a known write tool or has a remote execution route.
        """
        description = inner.description or f"Tool: {inner.name}"
        if policy_note:
            description = f"{description}\n\nOntology policy: {policy_note}"
        super().__init__(name=inner.name, description=description)

        owner = getattr(getattr(inner, "bound_method", None), "__self__", None)
        method_name = getattr(inner, "_method_name", None)
        owner_access = effective_access(type(owner), method_name) if owner is not None and method_name else None
        routing_access = (inner.routing_meta or {}).get("access")
        if "write" in (getattr(inner, "access", None), routing_access, owner_access):
            raise ValueError(f"Tool {inner.name!r} is a write tool and cannot be ontology-guarded")
        if inner.executor is not None or inner._execution_route() is not None:
            raise ValueError(f"Tool {inner.name!r} has a remote execution route and cannot be ontology-guarded")

        self._inner = inner
        self._guards = tuple(guards)
        self._result_guards = tuple(result_guards)
        self.args_schema = inner.args_schema
        self.studio_hidden_args = inner.studio_hidden_args
        if hasattr(inner, "input_schema"):
            self.input_schema = inner.input_schema
        self.return_direct = getattr(inner, "return_direct", False)
        for attribute in ("bound_method", "_method_name", "_from_prefixed_toolkit", "_required_permissions"):
            if hasattr(inner, attribute):
                setattr(self, attribute, getattr(inner, attribute))
        self.credential_provider = inner.credential_provider
        self.enable_redaction = inner.enable_redaction
        self._tool_output_pipeline = inner._tool_output_pipeline
        self.routing_meta = copy.deepcopy(inner.routing_meta or {})

    def get_schema(self) -> dict[str, Any]:
        """Inner schema with this wrapper's name and policy-annotated description."""
        schema = dict(self._inner.get_schema())
        schema["name"] = self.name
        schema["description"] = self.description
        return schema

    def _execution_route(self) -> Any:
        """Delegate to super; raise ValueError for any non-None route (local-only execution)."""
        route = super()._execution_route()
        if route is not None:
            raise ValueError(f"Tool {self.name!r} is ontology-guarded and must execute in-process")
        return route

    async def _execute(self, **kwargs: Any) -> Any:
        """Run every argument guard, the inner tool with this call's permission context, then every result guard."""
        for guard in self._guards:
            guard(kwargs)
        # _execute() is called directly below, so open the inner tool's lazy resources here.
        if self._inner.auto_open:
            await self._inner._ensure_open()
        self._inner._current_pctx = self._current_pctx
        try:
            result = await self._inner._execute(**kwargs)
        finally:
            self._inner._current_pctx = None
        for result_guard in self._result_guards:
            result_guard(kwargs, result)
        return result


@dataclass
class OntologyToolBundle:
    """Tools of one turn plus the resources that own them."""

    tools: list[AbstractTool] = field(default_factory=list)
    toolkits: list[AbstractToolkit] = field(default_factory=list)
    local_managers: list[ToolManager] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)
    authorized_tool_names: list[str] = field(default_factory=list)
    _cleanup_task: asyncio.Task[None] | None = field(default=None, init=False, repr=False)

    async def cleanup(self) -> None:
        """Idempotently release every distinct owning manager via ``cleanup_toolkits()``.

        Cancellation of the caller propagates only after release attempts finish.
        """
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.get_running_loop().create_task(self._release())
        task = self._cleanup_task
        cancelled = False
        while True:
            try:
                await asyncio.shield(task)
                break
            except asyncio.CancelledError:
                if task.done():
                    raise
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError

    async def _release(self) -> None:
        """Run cleanup_toolkits() once per distinct manager; log and isolate ordinary errors."""
        seen: set[int] = set()
        try:
            for manager in tuple(self.local_managers):
                manager_id = id(manager)
                if manager_id in seen:
                    continue
                seen.add(manager_id)
                try:
                    await manager.cleanup_toolkits()
                except Exception as exc:
                    logger.warning("Failed to clean up ontology ToolManager: %s", type(exc).__name__)
        finally:
            self.tools.clear()
            self.toolkits.clear()
            self.local_managers.clear()


@dataclass
class ToolBuildRequest:
    """What a toolkit factory receives for one turn."""

    principal: Principal
    policies: Mapping[str, GraphPolicy]
    local_managers: list[ToolManager]


ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
"""Return a request-owned toolkit and register resource ownership before fallible setup awaits."""

GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard | NamedGuard]
"""Build a named guard (an argument Guard, or a NamedGuard with argument and/or result checks) from one grant."""

_GENERIC_UNAVAILABLE = "unavailable: source is currently unavailable."


class OntologyToolBuilder:
    """Build the guarded tools the authorized policies grant for one turn."""

    def __init__(
        self,
        ontology: MergedOntology,
        catalog: PolicyCatalog,
        *,
        toolkit_factories: Mapping[str, ToolkitFactory],
        guard_factories: Mapping[str, GuardFactory] | None = None,
    ) -> None:
        """Validate every declared grant against the registered factories.

        Args:
            ontology: Merged ontology containing the operation contracts.
            catalog: Catalog used for role-based guard exceptions.
            toolkit_factories: Factories keyed by ``ToolGrant.toolkit``.
            guard_factories: Named guard factories keyed by declaration name.

        Raises:
            ValueError: When a grant names an unknown toolkit or named guard, or declarations
                sharing a toolkit method are incompatible.
        """
        self._ontology = ontology
        self._catalog = catalog
        self._toolkit_factories = dict(toolkit_factories)
        self._guard_factories = dict(guard_factories or {})

        signatures: dict[tuple[str, str], tuple[tuple[Any, ...], str]] = {}
        for operation_name, operation in ontology.operations.items():
            for grant in operation.tools:
                if grant.toolkit not in self._toolkit_factories:
                    raise ValueError(
                        f"Operation {operation_name!r} grants toolkit {grant.toolkit!r}, which has no registered factory"
                    )
                for guard_name in grant.guards:
                    if guard_name not in self._guard_factories:
                        raise ValueError(
                            f"Operation {operation_name!r} grants unknown named guard {guard_name!r} "
                            f"for {grant.toolkit}.{grant.method}"
                        )
                pair = (grant.toolkit, grant.method)
                signature = _grant_signature(grant)
                previous = signatures.get(pair)
                if previous is not None and previous[0] != signature:
                    raise ValueError(
                        f"Operations {previous[1]!r} and {operation_name!r} declare incompatible guards "
                        f"for {grant.toolkit}.{grant.method}"
                    )
                signatures[pair] = (signature, operation_name)

    async def build(
        self, policies: Mapping[str, GraphPolicy], principal: Principal, *, materialize: bool = True
    ) -> OntologyToolBundle:
        """Build tools granted by the authorized policies.

        With ``materialize=False``, no toolkit factory is called. Otherwise, each needed
        toolkit is built once, its original tools remain owned by one local manager, and only
        guarded wrappers are published. Factory availability failures become source statuses;
        propagated build failures and cancellation release all partial resources first.

        Args:
            policies: Authorized policies, conventionally keyed by operation id.
            principal: Authenticated caller for declarative and named guards.
            materialize: Whether to instantiate toolkits and wrappers.

        Returns:
            The request-local tool bundle.
        """
        bundle = OntologyToolBundle()
        grants_by_pair: dict[tuple[str, str], ToolGrant] = {}
        policies_by_pair: dict[tuple[str, str], dict[str, GraphPolicy]] = {}
        policies_by_toolkit: dict[str, dict[str, GraphPolicy]] = {}
        groups_by_toolkit: dict[str, set[str]] = {}
        groups_with_grants: set[str] = set()

        for policy in policies.values():
            operation = self._ontology.operations.get(policy.operation_id)
            if operation is None:
                continue
            bundle.source_status.setdefault(operation.group, "overview_only")
            for grant in operation.tools:
                pair = (grant.toolkit, grant.method)
                grants_by_pair.setdefault(pair, grant)
                policies_by_pair.setdefault(pair, {})[policy.operation_id] = policy
                policies_by_toolkit.setdefault(grant.toolkit, {})[policy.operation_id] = policy
                groups_by_toolkit.setdefault(grant.toolkit, set()).add(operation.group)
                groups_with_grants.add(operation.group)

        for group in groups_with_grants:
            bundle.source_status[group] = "available"

        if not materialize:
            bundle.authorized_tool_names = sorted(f"{toolkit}.{method}" for toolkit, method in grants_by_pair)
            return bundle

        exposed_names: set[str] = set()
        materialized_pairs: list[tuple[str, str]] = []
        try:
            for toolkit_name in sorted(policies_by_toolkit):
                manager_ids_before = {id(manager) for manager in bundle.local_managers}
                request = ToolBuildRequest(
                    principal=principal,
                    policies=dict(policies_by_toolkit[toolkit_name]),
                    local_managers=bundle.local_managers,
                )
                try:
                    toolkit = await self._toolkit_factories[toolkit_name](request)
                except SourceUnavailable as exc:
                    status = f"unavailable: {exc}"
                    for group in groups_by_toolkit[toolkit_name]:
                        bundle.source_status[group] = status
                    continue
                except Exception as exc:
                    logger.warning(
                        "Ontology toolkit factory %s failed: %s",
                        toolkit_name,
                        type(exc).__name__,
                    )
                    for group in groups_by_toolkit[toolkit_name]:
                        bundle.source_status[group] = _GENERIC_UNAVAILABLE
                    continue

                try:
                    original_tools = toolkit.get_tools()
                    new_managers = [
                        manager for manager in bundle.local_managers if id(manager) not in manager_ids_before
                    ]
                    self._retain_toolkit_owner(toolkit, original_tools, bundle, new_managers)
                except BaseException:
                    # No manager owns this toolkit yet, so the bundle cleanup would not reach it.
                    await self._release_unowned(toolkit)
                    raise
                bundle.toolkits.append(toolkit)

                tools_by_method: dict[str, AbstractTool] = {}
                for original in original_tools:
                    method_name = getattr(original, "_method_name", None) or original.name
                    if method_name in tools_by_method:
                        raise ValueError(f"Toolkit {toolkit_name!r} exposes method {method_name!r} more than once")
                    tools_by_method[method_name] = original

                toolkit_pairs = sorted(pair for pair in grants_by_pair if pair[0] == toolkit_name)
                for pair in toolkit_pairs:
                    grant = grants_by_pair[pair]
                    original = tools_by_method.get(grant.method)
                    if original is None:
                        raise ValueError(f"Toolkit {toolkit_name!r} does not expose granted method {grant.method!r}")
                    granting_policies = tuple(
                        sorted(policies_by_pair[pair].values(), key=lambda policy: policy.policy_id)
                    )
                    guards, result_guards, policy_note = self._guards_for(grant, granting_policies, principal)
                    wrapped = PolicyGuardedTool(
                        original, guards, result_guards=result_guards, policy_note=policy_note
                    )
                    if wrapped.name in exposed_names:
                        raise ValueError(f"Duplicate exposed ontology tool name {wrapped.name!r}")
                    exposed_names.add(wrapped.name)
                    bundle.tools.append(wrapped)
                    materialized_pairs.append(pair)
        except BaseException:
            await bundle.cleanup()
            raise

        bundle.authorized_tool_names = sorted(f"{toolkit}.{method}" for toolkit, method in materialized_pairs)
        return bundle

    @staticmethod
    async def _release_unowned(toolkit: AbstractToolkit) -> None:
        """Best-effort release of a toolkit that never reached an owning manager."""
        try:
            if getattr(toolkit, "_opened", False):
                await toolkit._close()
                toolkit._opened = False
            release = getattr(toolkit, "cleanup", None) or getattr(toolkit, "stop", None)
            if callable(release):
                result = release()
                if asyncio.iscoroutine(result):
                    await result
        except Exception as exc:  # noqa: BLE001 - the original build error must propagate
            logger.warning("Failed to release an unowned ontology toolkit: %s", type(exc).__name__)

    @staticmethod
    def _retain_toolkit_owner(
        toolkit: AbstractToolkit,
        original_tools: Sequence[AbstractTool],
        bundle: OntologyToolBundle,
        new_managers: Sequence[ToolManager],
    ) -> None:
        """Keep every original tool in exactly one request-local owning manager."""
        owners: list[ToolManager] = []
        seen_owner_ids: set[int] = set()
        for manager in bundle.local_managers:
            owns_toolkit = any(
                getattr(getattr(tool, "bound_method", None), "__self__", None) is toolkit
                for tool in manager.get_all_tools()
            )
            if owns_toolkit and id(manager) not in seen_owner_ids:
                seen_owner_ids.add(id(manager))
                owners.append(manager)
        if len(owners) > 1:
            raise ValueError(f"Toolkit {type(toolkit).__name__!r} is registered in more than one local manager")

        if owners:
            owner = owners[0]
        else:
            distinct_new = list({id(manager): manager for manager in new_managers}.values())
            if len(distinct_new) > 1:
                raise ValueError(
                    f"Factory for toolkit {type(toolkit).__name__!r} registered multiple candidate owning managers"
                )
            owner = distinct_new[0] if distinct_new else ToolManager(include_search_tool=False)
            if not distinct_new:
                bundle.local_managers.append(owner)

        registered = list(owner.get_all_tools())
        for original in original_tools:
            if any(tool is original for tool in registered):
                continue
            if any(getattr(tool, "name", None) == original.name for tool in registered):
                raise ValueError(
                    f"Owning manager for toolkit {type(toolkit).__name__!r} already contains "
                    f"another tool named {original.name!r}"
                )
            owner.add_tool(original)
            registered.append(original)

    def _guards_for(
        self, grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal
    ) -> tuple[list[Guard], list[ResultGuard], str]:
        """Return argument and result guards in fixed order plus a human-readable policy note."""
        guards: list[Guard] = []
        notes: list[str] = []

        if grant.allowed_from:
            allowed_by_argument = {
                argument: tuple(sorted({value for policy in policies for value in policy.scope.get(scope_key, [])}))
                for argument, scope_key in grant.allowed_from.items()
            }
            guards.append(self._allowed_from_guard(allowed_by_argument))
            notes.extend(
                f"{argument} must be one of {list(values)!r}"
                for argument, values in sorted(allowed_by_argument.items())
            )

        if grant.principal_argument is not None:
            role_authorized = any(self._catalog.role_authorized(policy, principal) for policy in policies)
            guards.append(self._principal_guard(grant.principal_argument, principal.entity_key, role_authorized))
            notes.append(
                f"{grant.principal_argument} must identify the caller ({principal.entity_key!r})"
                + (" unless a granting role authorizes broader access" if role_authorized else "")
            )

        if grant.max_rows_argument is not None:
            max_rows = max(policy.max_rows for policy in policies)
            guards.append(self._max_rows_guard(grant.max_rows_argument, max_rows))
            notes.append(f"{grant.max_rows_argument} must be an integer no greater than {max_rows}")

        result_guards: list[ResultGuard] = []
        for guard_name in grant.guards:
            built = self._guard_factories[guard_name](grant, policies, principal)
            if isinstance(built, NamedGuard):
                if built.arguments is not None:
                    guards.append(built.arguments)
                if built.result is not None:
                    result_guards.append(built.result)
            else:
                guards.append(built)
            notes.append(f"named guard {guard_name!r} applies")

        return guards, result_guards, "; ".join(notes) or "authorized by an ontology operation"

    @staticmethod
    def _allowed_from_guard(allowed_by_argument: Mapping[str, Sequence[str]]) -> Guard:
        """Require every declared argument value to belong to its authorized scope union."""

        def guard(kwargs: dict[str, Any]) -> None:
            for argument, allowed_values in allowed_by_argument.items():
                if argument not in kwargs or kwargs[argument] not in allowed_values:
                    raise PermissionError(f"Argument {argument!r} is outside the authorized ontology scope")

        return guard

    @staticmethod
    def _principal_guard(argument: str, entity_key: str | None, role_authorized: bool) -> Guard:
        """Require self-service arguments to identify the principal unless a role permits more."""

        def guard(kwargs: dict[str, Any]) -> None:
            if role_authorized:
                return
            if entity_key is None or argument not in kwargs or kwargs[argument] != entity_key:
                raise PermissionError(f"Argument {argument!r} must identify the authenticated principal")

        return guard

    @staticmethod
    def _max_rows_guard(argument: str, max_rows: int) -> Guard:
        """Allow an absent row limit or an integer between 1 and the policy cap."""

        def guard(kwargs: dict[str, Any]) -> None:
            if argument not in kwargs:
                return
            value = kwargs[argument]
            if value is None:
                # Unset reaches here as None, which several tools read as "fetch everything": apply the cap.
                kwargs[argument] = max_rows
                return
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"Argument {argument!r} must be an integer")
            if value < 1:
                raise PermissionError(f"Argument {argument!r} must be at least 1")
            if value > max_rows:
                raise PermissionError(f"Argument {argument!r} exceeds the authorized row limit")

        return guard
