"""
ModelSwitchingMixin — dual-LLM model switching for AbstractBot.

Adds the ability to configure a **secondary** LLM client next to the bot's
primary one, and use it in one of two modes:

- **fallback**: the primary client serves every call; when it raises, the
  same call is retried once on the secondary client (cross-provider
  failover — complementary to the client-level same-provider
  ``fallback_model`` retries). Since FEAT-968 this mode is served by
  ``AbstractBot.resilience``: the mixin only translates its configuration
  into ``resilience.secondary_llm``.
- **contrastive**: both clients answer the same prompt concurrently and the
  results are merged into a single :class:`~parrot.models.responses.AIMessage`
  whose ``metadata['model_switching']`` attributes each answer to the model
  that produced it.

The mixin hooks the ``get_client()`` / ``execute_llm_call()`` extension
points on :class:`~parrot.bots.abstract.AbstractBot` — the same cooperative
pattern used by ``IntentRouterMixin`` (``_resolve_output_mode``) and
``SkillRegistryMixin`` (``post_configure``).

Usage::

    from parrot.bots.agent import Agent
    from parrot.bots.mixins import ModelSwitchingMixin, ModelSwitchMode

    class ResearchAgent(ModelSwitchingMixin, Agent):
        pass

    agent = ResearchAgent(
        llm="google:gemini-3.8-flash",
        secondary_llm="anthropic:claude-sonnet-5",
        model_switch_mode=ModelSwitchMode.CONTRASTIVE,
    )

Streaming (FEAT-968): ``ask_stream`` is guarded at the first chunk only — when the primary fails (or
exceeds ``resilience.timeout``) before yielding anything, the secondary's stream is used instead. Once a
chunk has been yielded the stream is a passthrough. In ``contrastive`` mode ``ask_stream`` uses the primary.
"""

from __future__ import annotations

import asyncio
import time
from enum import Enum
from typing import Any, Dict, Optional, Union

from ...clients.base import AbstractClient
from ...core.exceptions import BudgetError
from ...exceptions import find_public_error
from ...clients.models import ResiliencePolicy
from ...models.basic import CompletionUsage


class ModelSwitchMode(str, Enum):
    """How the secondary LLM client participates in a call."""

    FALLBACK = "fallback"
    CONTRASTIVE = "contrastive"


class ModelSwitchingMixin:
    """Mixin to add dual-LLM model switching to any bot or agent.

    Mix in **before** the bot class so the MRO reaches this class first::

        class MyAgent(ModelSwitchingMixin, Agent):
            ...

    Attributes:
        enable_model_switching: Master switch. When ``False`` the mixin is a
            pure passthrough. Default ``True``.
        model_switch_mode: :class:`ModelSwitchMode` (or its string value)
            selecting fallback or contrastive behavior. Default ``fallback``.
        secondary_llm: Specification of the secondary client, in any format
            :meth:`~parrot.bots.abstract.AbstractBot._resolve_llm_config`
            accepts — ``"provider:model"`` string, ``AbstractClient``
            subclass or instance, or a ``model_config`` dict. Default
            ``None`` (switching disabled until provided).

    The merged response always carries a ``metadata['model_switching']``
    payload attributing which model produced what, e.g. for contrastive::

        {
            "mode": "contrastive",
            "responses": [
                {"role": "primary", "provider": "google", "model": "...",
                 "output": "...", "usage": {...}, "response_time": 1.2},
                {"role": "secondary", ...},
            ],
        }
    """

    # Configuration (overridable as class attrs or constructor kwargs)
    enable_model_switching: bool = True
    model_switch_mode: ModelSwitchMode = ModelSwitchMode.FALLBACK
    secondary_llm: Union[str, dict, AbstractClient, None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Pop the mixin kwargs, continue the cooperative chain, then translate into ``resilience``.

        Pops ``secondary_llm`` / ``model_switch_mode`` / ``enable_model_switching`` as always. When
        switching is enabled and a ``secondary_llm`` is known (kwarg or class attribute), it is written
        into the bot's ``resilience`` (a copy with ``secondary_llm`` set; an explicit
        ``resilience.secondary_llm`` wins).
        """
        if "secondary_llm" in kwargs:
            self.secondary_llm = kwargs.pop("secondary_llm")
        if "model_switch_mode" in kwargs:
            self.model_switch_mode = ModelSwitchMode(kwargs.pop("model_switch_mode"))
        if "enable_model_switching" in kwargs:
            self.enable_model_switching = bool(kwargs.pop("enable_model_switching"))
        super().__init__(*args, **kwargs)
        if self.enable_model_switching and self.secondary_llm is not None:
            current = getattr(self, "resilience", None)
            if current is None:
                current = ResiliencePolicy()
            if current.secondary_llm is None:
                # model_copy: never mutate a class-level policy shared by every instance.
                self.resilience = current.model_copy(update={"secondary_llm": self.secondary_llm})
            elif current.secondary_llm != self.secondary_llm:
                self.logger.warning(
                    "resilience.secondary_llm (%r) overrides the mixin's secondary_llm (%r)",
                    current.secondary_llm,
                    self.secondary_llm,
                )

    # ── Core override ────────────────────────────────────────────────────

    def _secondary_enabled(self) -> bool:
        """``False`` when switching is disabled: no secondary client is built that would never be used."""
        return bool(self.enable_model_switching)

    def _fallback_client(self) -> Optional[AbstractClient]:
        """``None`` in ``contrastive`` mode or when switching is disabled; otherwise ``super()``."""
        if not self.enable_model_switching or ModelSwitchMode(self.model_switch_mode) is ModelSwitchMode.CONTRASTIVE:
            return None
        return super()._fallback_client()

    async def execute_llm_call(
        self,
        client: AbstractClient,
        method: str = "ask",
        **llm_kwargs: Any,
    ) -> Any:
        """Run the LLM call, serving ``contrastive`` mode here and delegating the rest to the bot.

        ``contrastive`` mode with a secondary client and ``method == "ask"`` runs
        :meth:`_contrastive_call`. Everything else goes to ``super().execute_llm_call`` — in ``fallback``
        mode the bot (``AbstractBot.resilience``) performs the cross-provider fallback.

        Args:
            client: The already-entered primary client.
            method: Client coroutine name (only ``"ask"`` is switched).
            **llm_kwargs: Keyword arguments for the client call.

        Returns:
            The (possibly merged/annotated) ``AIMessage``.
        """
        if (
            self.enable_model_switching
            and ModelSwitchMode(self.model_switch_mode) is ModelSwitchMode.CONTRASTIVE
            and self._secondary_client is not None
            and method == "ask"
        ):
            return await self._contrastive_call(client, method, **llm_kwargs)
        return await super().execute_llm_call(client, method, **llm_kwargs)

    # ── Contrastive mode ─────────────────────────────────────────────────

    async def _contrastive_call(
        self,
        client: AbstractClient,
        method: str,
        **llm_kwargs: Any,
    ) -> Any:
        """Call primary and secondary concurrently and merge into one message."""
        started = time.perf_counter()
        primary_res, secondary_res = await asyncio.gather(
            super().execute_llm_call(client, method, **llm_kwargs),
            self._call_secondary(method, **llm_kwargs),
            return_exceptions=True,
        )
        if isinstance(primary_res, asyncio.CancelledError):
            raise primary_res
        if isinstance(secondary_res, asyncio.CancelledError):
            raise secondary_res

        # FEAT-550 §3 M3: an exhausted branch cannot be bypassed via the other branch —
        # surface budget control to the root, which performs the single finalization.
        for _label, _res in (("primary", primary_res), ("secondary", secondary_res)):
            if isinstance(_res, BudgetError):
                self.logger.warning(
                    "Contrastive call: %s branch raised %s — propagating budget control",
                    _label,
                    type(_res).__name__,
                )
                raise _res

        # FEAT-973 M7: a public error is the agent's answer to the client — never replaced by the other branch.
        for _res in (primary_res, secondary_res):
            if isinstance(_res, BaseException) and find_public_error(_res) is not None:
                raise _res
        primary_failed = isinstance(primary_res, BaseException)
        secondary_failed = isinstance(secondary_res, BaseException)

        if primary_failed and secondary_failed:
            self.logger.error(
                "Contrastive call: both models failed (primary %s: %s / secondary %s: %s)",
                self._client_label(client),
                primary_res,
                self._client_label(self._secondary_client),
                secondary_res,
            )
            raise primary_res

        entries = [
            self._contrastive_entry("primary", client, primary_res),
            self._contrastive_entry("secondary", self._secondary_client, secondary_res),
        ]

        if primary_failed or secondary_failed:
            survivor = secondary_res if primary_failed else primary_res
            self.logger.warning(
                "Contrastive call: %s model failed — returning the surviving answer",
                "primary" if primary_failed else "secondary",
            )
            self._annotate(
                survivor,
                {
                    "mode": ModelSwitchMode.CONTRASTIVE.value,
                    "responses": entries,
                },
            )
            return survivor

        # Both succeeded: primary AIMessage is the carrier so downstream
        # post-processing (sources, memory, formatter) sees a normal message.
        combined = self._combine_outputs(primary_res, secondary_res, **llm_kwargs)
        if combined is not None:
            primary_res.output = combined
            primary_res.response = combined
        self._aggregate_usage(primary_res, secondary_res)
        if primary_res.response_time is not None:
            primary_res.response_time = time.perf_counter() - started
        self._annotate(
            primary_res,
            {
                "mode": ModelSwitchMode.CONTRASTIVE.value,
                "responses": entries,
            },
        )
        return primary_res

    async def _call_secondary(self, method: str, **llm_kwargs: Any) -> Any:
        """Run one call on the secondary client, managing its own context."""
        # A per-call ``model`` names a primary-provider model; the secondary keeps its own.
        secondary_kwargs = {k: v for k, v in llm_kwargs.items() if k != "model"}
        async with self._secondary_client as secondary:
            secondary_kwargs = self._fit_system_prompt(secondary, secondary_kwargs)
            return await self._with_deadline(getattr(secondary, method)(**secondary_kwargs))

    def _combine_outputs(
        self,
        primary: Any,
        secondary: Any,
        **llm_kwargs: Any,
    ) -> Optional[str]:
        """Build the combined labeled markdown output, or ``None`` to keep primary.

        Structured-output calls and non-text outputs are not merged — the
        primary output stays authoritative and the secondary answer remains
        available in ``metadata['model_switching']``.
        """
        if llm_kwargs.get("structured_output") is not None:
            return None
        primary_text = self._response_text(primary)
        secondary_text = self._response_text(secondary)
        if primary_text is None or secondary_text is None:
            return None
        return (
            f"### {primary.provider}:{primary.model} (primary)\n\n"
            f"{primary_text}\n\n"
            f"### {secondary.provider}:{secondary.model} (secondary)\n\n"
            f"{secondary_text}"
        )

    def _contrastive_entry(
        self,
        role: str,
        client: Optional[AbstractClient],
        result: Any,
    ) -> Dict[str, Any]:
        """Build one attribution entry for the contrastive metadata payload."""
        if isinstance(result, BaseException):
            return {
                "role": role,
                **self._client_info(client),
                "error_type": type(result).__name__,
                "error": str(result),
            }
        usage = getattr(result, "usage", None)
        return {
            "role": role,
            **self._response_info(result),
            "output": self._response_text(result),
            "usage": usage.model_dump() if usage is not None else None,
            "response_time": getattr(result, "response_time", None),
        }

    @staticmethod
    def _aggregate_usage(primary: Any, secondary: Any) -> None:
        """Sum token counts of both calls into the carrier message's usage."""
        p_usage = getattr(primary, "usage", None)
        s_usage = getattr(secondary, "usage", None)
        if not isinstance(p_usage, CompletionUsage) or not isinstance(s_usage, CompletionUsage):
            return
        p_usage.prompt_tokens += s_usage.prompt_tokens
        p_usage.completion_tokens += s_usage.completion_tokens
        p_usage.total_tokens += s_usage.total_tokens

    # ── Helpers ──────────────────────────────────────────────────────────

    @staticmethod
    def _response_text(response: Any) -> Optional[str]:
        """Text of a response, or ``None`` when it is not plain text."""
        output = getattr(response, "output", None)
        return output if isinstance(output, str) else None
