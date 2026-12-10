"""Fresh and assurance-aware PDP decisions for ``AbstractBot.session()`` (FEAT-1005).

navigator-auth's ``PolicyEvaluator`` caches decisions under a key that has no roles and no
assurance, and its Rust engine ignores ``conditions.context``. These helpers take a decision that
is never read from or left in that cache, and report the assurance conditions (``mfa``, ``amr``,
``auth_method``) of the winning policy that the request does not satisfy.

navigator-auth's ``EvalContext`` has no ``amr`` attribute and stores ``bool(userinfo["mfa"])``, so
``amr`` falls back to the session userinfo and ``mfa`` is checked against the raw userinfo value.

Duck-typed on purpose: no navigator-auth import, so this module loads without it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger("parrot.auth.session_pdp")

ASSURANCE_CONDITION_KEYS: tuple[str, ...] = ("mfa", "amr", "auth_method")
_COLLECTIONS = (list, tuple, set, frozenset)


def evaluator_cache_user(eval_ctx: Any) -> str:
    """User component navigator-auth's PolicyEvaluator puts in its cache key for ``eval_ctx``.

    Mirrors ``PolicyEvaluator.check_access``: ``userinfo["username"]``, else ``userinfo["user_id"]``,
    else ``"anonymous"`` (also for a missing/empty userinfo or an AttributeError/TypeError, including
    one raised while building the set of groups), as ``str``.

    Args:
        eval_ctx: The navigator-auth ``EvalContext`` about to be evaluated.

    Returns:
        The cache-key user component, ``str``-ed exactly as navigator-auth does.
    """
    try:
        userinfo = eval_ctx.userinfo
        user = userinfo.get("username", userinfo.get("user_id", "anonymous")) if userinfo else "anonymous"
        if userinfo:
            # Same ``try`` as the evaluator: unhashable groups make it file the decision as "anonymous".
            set(userinfo.get("groups", []))
    except (AttributeError, TypeError):
        user = "anonymous"
    return str(user)


def _invalidate(evaluator: Any, user: str) -> None:
    """Drop ``user``'s cached decisions; an empty user component clears the whole cache."""
    if user:
        evaluator.invalidate_cache(user)
    else:
        logger.debug("PDP cache user is empty: clearing the whole evaluator cache")
        evaluator.invalidate_cache()


def check_access_fresh(
    evaluator: Any,
    eval_ctx: Any,
    resource_type: Any,
    resource_name: str,
    action: str,
    *,
    org_id: int,
    client_id: int,
) -> Any:
    """Evaluate one decision that is neither read from nor left in the evaluator's cache.

    Invalidates the user's entries (``evaluator_cache_user``) immediately before ``check_access``
    and, in ``finally``, immediately after; an empty user component clears the whole cache
    instead. No await between the calls.

    Args:
        evaluator: The navigator-auth ``PolicyEvaluator``.
        eval_ctx: The ``EvalContext`` to evaluate.
        resource_type: The navigator-auth ``ResourceType`` member.
        resource_name: The resource name (e.g. the bot name).
        action: The action (e.g. ``"agent:chat"``).
        org_id: Tenant organization id forwarded to ``check_access``.
        client_id: Tenant client id forwarded to ``check_access``.

    Returns:
        The evaluator's result, unchanged.

    Raises:
        Exception: Whatever ``check_access`` or ``invalidate_cache`` raised, after the cleanup.
    """
    # shortcut: per-call invalidation drops the user's other cached decisions on every session,
    # remove it when navigator-auth puts roles and assurance in its cache key.
    user = evaluator_cache_user(eval_ctx)
    _invalidate(evaluator, user)
    try:
        return evaluator.check_access(
            eval_ctx, resource_type, resource_name, action, org_id=org_id, client_id=client_id
        )
    finally:
        _invalidate(evaluator, user)


def _condition_met(key: str, expected: Any, actual: Any) -> bool:
    """Whether the context value ``actual`` satisfies the policy's ``expected`` assurance condition.

    Args:
        key: One of ``ASSURANCE_CONDITION_KEYS``.
        expected: The policy's ``conditions[key]`` value.
        actual: The request's value for ``key`` (``_context_value``).

    Returns:
        ``True`` when satisfied (or when ``expected`` imposes no requirement).
    """
    if key == "mfa":
        return actual is True if expected else True
    if expected is None or (isinstance(expected, _COLLECTIONS) and not expected):
        return True
    if not isinstance(expected, (str, *_COLLECTIONS)):
        return False
    wanted = (expected,) if isinstance(expected, str) else tuple(expected)
    # Compare by equality, never by hashing: a TypeError here would fail open on the HTTP branch.
    if key == "auth_method":
        return actual is not None and any(actual == item for item in wanted)
    if key == "amr":
        if not isinstance(actual, _COLLECTIONS):
            return False
        return any(value is not None and value == item for value in actual for item in wanted)
    return False


def _userinfo_entry(eval_ctx: Any, key: str) -> tuple[bool, Any]:
    """``(present, value)`` of ``key`` in ``eval_ctx.userinfo``: a mapping key, else an attribute.

    Never raises: a userinfo whose lookup fails counts as carrying an unusable value
    (``(True, None)``), which satisfies no requirement. Raising here would fail open on the HTTP
    branch of ``AbstractBot.session()``.
    """
    userinfo = getattr(eval_ctx, "userinfo", None)
    if userinfo is None:
        return False, None
    try:
        if isinstance(userinfo, Mapping) and key in userinfo:
            return True, userinfo[key]
        # navigator-auth reads a non-``dict`` userinfo by attribute, so a mapping without the key
        # is looked up that way too.
        if hasattr(userinfo, key):
            return True, getattr(userinfo, key)
    except Exception:  # pylint: disable=broad-except
        logger.debug("session userinfo lookup of %r failed: treated as unmet", key, exc_info=True)
        return True, None
    return False, None


def _context_value(eval_ctx: Any, key: str) -> Any:
    """The request's value for the assurance condition ``key``.

    ``getattr(eval_ctx, key, None)``, with two corrections for navigator-auth's ``EvalContext``:

    - ``amr``: the context has no such attribute, so a missing (``None``) one falls back to the
      session userinfo's ``amr`` entry.
    - ``mfa``: the context stores ``bool(userinfo["mfa"])``, which turns ``"false"`` or ``1`` into
      ``True``. When the userinfo carries an ``mfa`` entry, that raw value is returned instead, so
      only a literal ``True`` satisfies the condition.

    Args:
        eval_ctx: The ``EvalContext`` that was evaluated.
        key: One of ``ASSURANCE_CONDITION_KEYS``.

    Returns:
        The value to compare against the policy's condition; ``None`` when the request has none.
    """
    value = getattr(eval_ctx, key, None)
    if key == "amr" and value is None:
        return _userinfo_entry(eval_ctx, key)[1]
    if key == "mfa" and value is True:
        present, raw = _userinfo_entry(eval_ctx, key)
        return raw if present else value
    return value


def unmet_assurance_conditions(evaluator: Any, result: Any, eval_ctx: Any) -> tuple[str, ...]:
    """Assurance keys of the policy that allowed ``result`` that ``eval_ctx`` does not satisfy.

    The request's values come from ``_context_value``: the context attribute, with ``amr`` falling
    back to the session userinfo and ``mfa`` checked against the raw userinfo value.

    Args:
        evaluator: The navigator-auth ``PolicyEvaluator`` that produced ``result``.
        result: Its ``EvaluationResult``.
        eval_ctx: The ``EvalContext`` that was evaluated.

    Returns:
        ``()`` when ``result.allowed`` is falsy or ``result.matched_policy`` is not a non-empty
        ``str``; otherwise the unmet keys of every policy named ``matched_policy``, in
        ``ASSURANCE_CONDITION_KEYS`` order, without duplicates.

    Raises:
        AttributeError: ``evaluator`` has no ``_index`` (navigator-auth API drift).
    """
    matched = getattr(result, "matched_policy", None)
    if not getattr(result, "allowed", False) or not isinstance(matched, str) or not matched:
        return ()
    # shortcut: post-check through the private ``_index``, with no fall-through to lower-priority
    # policies; remove it when navigator-auth's engine evaluates ``conditions.context``.
    policies = [policy for policy in evaluator._index.all() if getattr(policy, "name", None) == matched]
    unmet: list[str] = []
    for key in ASSURANCE_CONDITION_KEYS:
        for policy in policies:
            conditions = getattr(policy, "conditions", None)
            if not isinstance(conditions, Mapping) or key not in conditions:
                continue
            if not _condition_met(key, conditions[key], _context_value(eval_ctx, key)):
                unmet.append(key)
                break
    return tuple(unmet)
