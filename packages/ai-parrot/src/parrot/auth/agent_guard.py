"""Agent-level PBAC guard for bot resolution.

This module provides the building blocks for enforcing PBAC policies at the
bot-resolution entry points (``BotManager.get_bot`` and
``AgentRegistry.get_instance``).

Public API:
    - ``AgentAccessDenied``: Exception raised when a caller is denied resolution.
    - ``parse_bot_permissions``: Validate and parse the JSONB shape stored in
      ``navigator.ai_bots.permissions``.
    - ``enforce_agent_access``: Async helper that raises ``AgentAccessDenied``
      when the evaluator denies access.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional, Sequence

from aiohttp import web

from parrot.auth.eval_context import build_eval_context as _build_eval_context_from_request
from parrot.auth.models import PolicyRuleConfig

if TYPE_CHECKING:
    from navigator_auth.abac.policies.resource_policy import ResourcePolicy

    from parrot.auth.permission import PermissionContext

logger = logging.getLogger("parrot.auth.agent_guard")


class AgentAccessDenied(PermissionError):
    """Raised by ``enforce_agent_access`` when PBAC denies bot resolution.

    Attributes:
        bot_name: Name of the bot that was denied.
        user_id: User/subject identifier extracted from the request session.
        matched_policy: Name of the policy rule that triggered the denial
            (may be ``None`` if the evaluator did not report one).
        reason: Human-readable denial reason from the evaluator (may be ``None``).

    Example::

        try:
            await enforce_agent_access(evaluator, "finance_bot", request)
        except AgentAccessDenied as exc:
            # 403 response
            return web.Response(status=403, text=str(exc))
    """

    def __init__(
        self,
        bot_name: str,
        user_id: Optional[str] = None,
        matched_policy: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> None:
        """Initialize ``AgentAccessDenied``.

        Args:
            bot_name: Name of the bot whose resolution was denied.
            user_id: Subject identifier from the request session.
            matched_policy: Policy name that triggered the denial, if any.
            reason: Human-readable denial reason, if any.
        """
        self.bot_name = bot_name
        self.user_id = user_id
        self.matched_policy = matched_policy
        self.reason = reason
        msg = (
            f"Access denied to bot '{bot_name}'"
            + (f" for user '{user_id}'" if user_id else "")
            + (f": {reason}" if reason else "")
        )
        super().__init__(msg)


def parse_bot_permissions(
    value: dict | list | None,
) -> list[PolicyRuleConfig]:
    """Validate and parse the JSONB shape stored in ``ai_bots.permissions``.

    Accepted shapes (all treated as **public** — any authenticated user allowed):
      - ``None``
      - ``{}``
      - ``{"permissions": []}``

    Accepted shape (deny-by-default with explicit rules):
      - ``{"permissions": [<PolicyRuleConfig dict>, ...]}``

    Forgiving fallback (bare list coerced to canonical shape):
      - ``[<rule dict>, ...]``

    Any other shape raises ``ValueError`` so that malformed rows fail loudly
    at load time rather than being silently treated as public.

    Args:
        value: Raw value read from ``navigator.ai_bots.permissions``.

    Returns:
        List of ``PolicyRuleConfig`` instances. Empty list means public.

    Raises:
        ValueError: When ``value`` has an unrecognised shape or contains
            invalid rule dicts (e.g., missing required ``action`` field).

    Examples::

        >>> parse_bot_permissions(None)
        []
        >>> parse_bot_permissions({})
        []
        >>> parse_bot_permissions({"permissions": []})
        []
        >>> rules = parse_bot_permissions(
        ...     {"permissions": [{"action": "agent:resolve", "effect": "allow",
        ...                       "groups": ["engineering"]}]}
        ... )
        >>> len(rules)
        1
    """
    # None / empty dict → public
    if value is None:
        return []
    if isinstance(value, dict):
        if not value:
            # {} → public
            return []
        if "permissions" not in value:
            raise ValueError(
                f"Invalid bot permissions shape: dict must have 'permissions' key, "
                f"got keys {list(value.keys())!r}"
            )
        rules_raw = value["permissions"]
        if not isinstance(rules_raw, list):
            raise ValueError(
                f"Invalid bot permissions shape: 'permissions' must be a list, "
                f"got {type(rules_raw).__name__!r}"
            )
    elif isinstance(value, list):
        # Forgiving bare-list fallback
        rules_raw = value
    else:
        raise ValueError(
            f"Invalid bot permissions shape: expected dict or list, "
            f"got {type(value).__name__!r}"
        )

    if not rules_raw:
        return []

    parsed: list[PolicyRuleConfig] = []
    for idx, rule_data in enumerate(rules_raw):
        if not isinstance(rule_data, dict):
            raise ValueError(
                f"Invalid rule at index {idx}: expected dict, "
                f"got {type(rule_data).__name__!r}"
            )
        try:
            parsed.append(PolicyRuleConfig(**rule_data))
        except Exception as exc:
            raise ValueError(
                f"Invalid rule at index {idx} for bot permissions: {exc}"
            ) from exc

    return parsed


### `_build_eval_context_from_request` moved to `parrot.auth.eval_context`
# (FEAT-446 TASK-2321). Re-exported above via the module-level import so
# every existing caller in this module (and any external caller relying on
# `parrot.auth.agent_guard._build_eval_context_from_request`) keeps working
# unchanged. See `parrot/auth/eval_context.py::build_eval_context` for the
# canonical implementation and docstring.


PEER_ACTION = "agent:chat"
"""PBAC action evaluated for peer consultation — the action the HTTP chat routes evaluate."""


def _engine_covers_agent(policies: Sequence[ResourcePolicy], bot_name: str) -> bool:
    """Ask the policy engine whether any of ``policies`` applies to ``agent:<bot_name>``.

    ``ResourcePolicy.covers_resource`` does not implement the engine's pattern dialect (bracket
    classes, policies without resources), so the engine itself is asked. Every candidate becomes a
    deny probe for everyone, next to one lower-priority allow probe on ``agent:*``: access is
    allowed only when no candidate matched. Only resources count: subjects, conditions, effect,
    actions and tenant of each policy are ignored.

    Args:
        policies: Loaded policies, as returned by the evaluator's policy index.
        bot_name: Agent name, matched as resource ``agent:<bot_name>``.

    Returns:
        ``True`` when the engine applies at least one policy to the agent. An engine error is
        reported by ``check_access`` as not allowed, so it also counts as covered (fail closed).
    """
    from navigator_auth.abac.policies.abstract import PolicyEffect  # noqa: PLC0415
    from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415
    from navigator_auth.abac.policies.evaluator import PolicyEvaluator  # noqa: PLC0415
    from navigator_auth.abac.policies.resource_policy import ResourcePolicy  # noqa: PLC0415
    from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415

    from parrot.auth.permission import build_principal_context, to_eval_context  # noqa: PLC0415

    everyone = {"groups": ["*"]}
    probes = []
    for position, policy in enumerate(policies):
        patterns = policy._resource_patterns
        if patterns and all(
            isinstance(pattern.resource_type, ResourceType) and pattern.resource_type is not ResourceType.AGENT
            for pattern in patterns
        ):
            # Only other known resource types (tool:, kb:, ...): the engine never matches an agent.
            continue
        resources = [f"{getattr(p.resource_type, 'value', p.resource_type)}:{p.pattern}" for p in patterns]
        probes.append(
            ResourcePolicy(
                name=f"covers_{position}",
                effect=PolicyEffect.DENY,
                resources=resources,
                subjects=everyone,
                priority=1,
            )
        )
    if not probes:
        return False
    probes.append(ResourcePolicy(name="uncovered", effect=PolicyEffect.ALLOW, resources=["agent:*"], subjects=everyone))
    probe = PolicyEvaluator()
    probe.load_policies(probes)
    identity = build_principal_context("policy-coverage", channel="internal", tenant_id="internal")
    result = probe.check_access(
        ctx=to_eval_context(identity),
        resource_type=ResourceType.AGENT,
        resource_name=bot_name,
        action=PEER_ACTION,
        env=Environment(),
    )
    return not result.allowed


def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool:
    """Detect loaded agent resource policies; propagate lookup errors to the fail-closed guard.

    Inspects the evaluator's policy index — the single documented integration seam into
    navigator-auth internals (``PolicyEvaluator._index`` is a ``PolicyIndex`` whose ``all()``
    returns every loaded ``ResourcePolicy``) — for any policy whose resources cover
    ``agent:<bot_name>``. A policy covers the agent when it matches the qualified
    ``ResourceType.AGENT`` patterns (exact, ``agent:<name>`` globs or ``agent:*``) or the
    unqualified wildcard resource (``*``), mirroring the resources the PDP itself evaluates
    for an agent check. ``check_access`` is never used to infer policy existence: a failed
    subject match is not evidence that no policy covers the agent.

    When ``covers_resource`` finds nothing the engine itself is asked, because the helper does
    not know bracket patterns (``agent:[h]r-agent``) or policies without resources, although
    the engine applies both. The policy's actions are ignored on purpose: a policy limited to
    another action (``agent:resolve``, ``agent:configure``, ``*``) still protects the agent,
    because treating it as absent would make the agent public while the engine denies
    ``agent:chat``.

    Args:
        evaluator: Shared ``PolicyEvaluator`` instance (never ``None`` here).
        bot_name: Agent name, matched as resource ``agent:<bot_name>``.

    Returns:
        ``True`` when at least one loaded policy covers the agent resource.

    Raises:
        Exception: Whatever the index lookup or ``covers_resource`` raises; the caller
            (``agent_access_allowed``) fails closed on it.
    """
    from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415

    index = getattr(evaluator, "_index", None)
    if index is None:
        raise ValueError("PolicyEvaluator has no policy index to inspect")
    all_policies = index.all()
    if not isinstance(all_policies, (list, tuple)):
        raise ValueError("PolicyEvaluator policy index did not return a policy sequence")
    for policy in all_policies:
        if policy.covers_resource(ResourceType.AGENT, bot_name) or policy.covers_resource("*", bot_name):
            return True
    return _engine_covers_agent(all_policies, bot_name)


def agent_access_allowed(
    evaluator: object | None,
    bot_name: str,
    context: "PermissionContext | None",
    *,
    has_policy: bool,
    action: str = PEER_ACTION,
) -> bool:
    """Whether ``context`` may consult agent ``bot_name``, without an HTTP request. Never raises.

    Args:
        evaluator: Shared ``PolicyEvaluator`` (``AgentRegistry.evaluator``) or ``None``.
        bot_name: Agent name, evaluated as resource ``agent:<bot_name>``.
        context: Identity of the user the consultation acts for, or ``None``.
        has_policy: Whether policy rules are registered for this agent.
        action: PBAC action to evaluate.

    Returns:
        ``True`` for an agent without a registered policy. With a policy: ``False`` when the
        evaluator or the context is missing, navigator-auth is absent or evaluation raises;
        otherwise the evaluator's ``allowed``.
    """
    if not has_policy:
        if evaluator is None:
            # No declaration and no evaluator: the agent stays public.
            return True
        try:
            has_policy = _has_agent_resource_policy(evaluator, bot_name)
        except Exception as exc:  # noqa: BLE001 — fail closed on policy-inspection errors (spec §7, AC 4)
            user_id = context.session.user_id if context is not None else None
            logger.warning(
                "PBAC PEER DENY: bot=%s user=%s (policy inspection failed: %s)",
                bot_name,
                user_id,
                type(exc).__name__,
            )
            return False
        if not has_policy:
            # Confirmed absence of any agent-targeting policy: public agent.
            return True
    if evaluator is None or context is None:
        return False
    try:
        from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415
        from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415

        from parrot.auth.permission import to_eval_context  # noqa: PLC0415
    except ImportError:
        return False
    try:
        eval_ctx = to_eval_context(context)
        result = evaluator.check_access(
            ctx=eval_ctx,
            resource_type=ResourceType.AGENT,
            resource_name=bot_name,
            action=action,
            env=Environment(),
        )
        allowed = bool(result.allowed)
    except Exception as exc:  # noqa: BLE001 — fail closed when the agent has a policy (spec §2, AC 5)
        logger.warning(
            "PBAC PEER DENY: bot=%s user=%s (policy evaluation failed: %s)",
            bot_name,
            context.session.user_id,
            type(exc).__name__,
        )
        return False
    if not allowed:
        # Never log the matched policy or the denial reason (spec §7 "Existence leak").
        logger.warning("PBAC PEER DENY: bot=%s user=%s", bot_name, context.session.user_id)
    return allowed


async def enforce_agent_access(
    evaluator: object | None,
    bot_name: str,
    request: Optional[web.Request],
) -> None:
    """Raise ``AgentAccessDenied`` if the request's subject cannot resolve ``bot_name``.

    Allow-paths (no exception raised):
      - ``evaluator is None`` — PBAC not initialized; backwards-compatible allow.
      - ``request is None`` — programmatic Python invocation (script, CLI, internal
        crew composition, tests). PBAC enforcement is HTTP-scoped: no request,
        no check. (Resolved §8 Q1.)
      - No policies are registered for ``agent:<bot_name>`` — bot is public.
      - ``PolicyEvaluator.check_access(...)`` returns ``allowed=True``.

    Deny-path (``AgentAccessDenied`` raised):
      - ``request is not None`` AND policies are registered AND
        ``PolicyEvaluator.check_access(...)`` returns ``allowed=False``.

    Logs a WARNING on denials, mirroring the ``PBACPermissionResolver`` pattern.

    Args:
        evaluator: Shared ``PolicyEvaluator`` instance (from
            ``AgentRegistry._evaluator``), or ``None`` when PBAC is disabled.
        bot_name: Base name of the bot being resolved (used as ``resource_name``).
        request: The incoming aiohttp request, or ``None`` for programmatic calls.

    Raises:
        AgentAccessDenied: When the evaluator denies the request's subject.

    Example::

        await enforce_agent_access(self.registry._evaluator, name, request)
    """
    if evaluator is None:
        # PBAC not initialized — fail open for backwards compat.
        return
    if request is None:
        # Programmatic Python invocation — enforcement is HTTP-scoped.
        return

    # Lazy navigator-auth import — mirror resolver.py:312-317.
    # If navigator-auth is absent, fail open.
    try:
        from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415
        from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415
    except ImportError:
        return

    # Build an EvalContext from the request session.
    try:
        eval_ctx = await _build_eval_context_from_request(request)
    except Exception:  # pylint: disable=broad-except
        # Cannot build context → fail open (session unavailable).
        return

    if eval_ctx is None:
        return

    env = Environment()
    result = evaluator.check_access(
        ctx=eval_ctx,
        resource_type=ResourceType.AGENT,
        resource_name=bot_name,
        action="agent:resolve",
        env=env,
    )

    if not result.allowed:
        user_id = getattr(eval_ctx, "username", None) or getattr(eval_ctx, "user", None)
        matched_policy = getattr(result, "matched_policy", None)
        reason = getattr(result, "reason", None)

        logger.warning(
            "PBAC AGENT DENY: bot=%s user=%s policy=%s reason=%s",
            bot_name,
            user_id,
            matched_policy,
            reason,
        )
        raise AgentAccessDenied(
            bot_name=bot_name,
            user_id=user_id,
            matched_policy=matched_policy,
            reason=reason,
        )
