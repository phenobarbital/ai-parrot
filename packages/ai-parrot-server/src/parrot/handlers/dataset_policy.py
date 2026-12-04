"""Dataset PBAC for session DatasetManagers, shared by AgentTalk and the dataset endpoints.

Fails closed: when a security policy is configured but cannot be evaluated, nothing is served.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from aiohttp import web

from parrot.auth.eval_context import build_eval_context

from ..tools.dataset_manager import DatasetManager
from ..tools.dataset_manager.sources.composite import CompositeDataSource

try:
    from navigator_auth.abac.policies.resources import ResourceType
except ImportError:  # navigator-auth without PBAC support: there is no dataset policy to apply.
    ResourceType = None

POLICY_ERROR_MESSAGE = "Dataset access policy could not be evaluated; request refused."


class DatasetPolicyError(RuntimeError):
    """The configured dataset policy could not be applied, so the catalog must not be used."""


async def _denied_datasets(request: web.Request, resource_type: Any, names: List[str]) -> List[str]:
    """Return the names the caller may not query.

    Raises:
        DatasetPolicyError: A security guardian is configured but offers no way to evaluate the policy.
    """
    guardian = request.app.get("security")
    if hasattr(guardian, "filter_resources"):
        filtered = await guardian.filter_resources(
            resources=names, request=request, resource_type=resource_type, action="dataset:query"
        )
    else:
        evaluator = getattr(request.app.get("abac"), "_evaluator", None)
        if evaluator is None:
            raise DatasetPolicyError("No policy evaluator is available.")
        from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415

        eval_ctx = await build_eval_context(request)
        if eval_ctx is None:
            raise DatasetPolicyError("No evaluation context is available.")
        filtered = evaluator.filter_resources(
            ctx=eval_ctx,
            resource_type=resource_type,
            resource_names=names,
            action="dataset:query",
            env=Environment(),
        )
    return list(filtered.denied or ())


async def filter_datasets_for_request(
    dataset_manager: DatasetManager, request: web.Request, logger: logging.Logger
) -> List[str]:
    """Remove from a session catalog every dataset the caller may not query.

    Covers every registered dataset, loaded or not, and removes composites that join a denied dataset.
    Never pass an agent's own DatasetManager: the catalog is modified in place.

    Args:
        dataset_manager: The session catalog.
        request: The current request, whose app carries the security guardian.
        logger: Caller's logger.

    Returns:
        The names removed.

    Raises:
        DatasetPolicyError: The policy is configured but could not be evaluated or applied.
    """
    if request.app.get("security") is None or ResourceType is None:
        return []  # PBAC not configured
    resource_type = ResourceType.__members__.get("DATASET")  # requires navigator-auth >= 0.19.0
    if resource_type is None:
        logger.debug("PBAC: ResourceType.DATASET not available — skipping dataset filtering.")
        return []

    names = list(dataset_manager._datasets)
    if not names:
        return []
    composites: Dict[str, List[str]] = {
        name: entry.source.component_names
        for name, entry in dataset_manager._datasets.items()
        if isinstance(entry.source, CompositeDataSource)
    }
    components = {component for members in composites.values() for component in members}

    try:
        blocked = set(await _denied_datasets(request, resource_type, names + sorted(components - set(names))))
        # A composite is only as readable as everything it joins, including other composites.
        while True:
            joined = {name for name, members in composites.items() if name not in blocked and blocked & set(members)}
            if not joined:
                break
            blocked |= joined
        removed = [name for name in names if name in blocked]
        for ds_name in removed:
            # remove(), not the LLM-facing remove_dataset(): that one refuses protected entries.
            dataset_manager.remove(ds_name)
            # A policy denial is not a user deletion: offer the dataset again once the policy allows it.
            dataset_manager._inherited_names.discard(ds_name)
    except DatasetPolicyError:
        raise
    except Exception as exc:  # noqa: BLE001 - any failure means the catalog may still hold denied data.
        raise DatasetPolicyError(f"Dataset policy evaluation failed ({type(exc).__name__}).") from exc

    if removed:
        logger.info("PBAC filtered %d datasets for user", len(removed))
        logger.debug("PBAC denied datasets: %s", removed)
    return removed
