"""Decode ``agy --output-format stream-json`` usage (FEAT-966 M3).

Mirrors ``CodexUsageCodec`` (dispatchers/codex_usage.py:14). Lives outside ``google_coding.py`` so the parsing
stays a pure, SDK-free leaf. The ``agy`` stream schema is undocumented: keys are found by a tolerant search and a
renamed key yields ``None``, never an error and never a fabricated zero.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from pydantic import ValidationError

from parrot.models.basic import CompletionUsage


class AgyUsageCodec:
    """Fold agy stream-json events into one usage observation. Never fabricates 0 tokens or $0.00."""

    _USAGE_KEYS = ("usage", "token_usage", "usage_metadata")
    _TOKEN_SPELLINGS = {
        "prompt_tokens": ("input_tokens", "prompt_token_count"),
        "completion_tokens": ("output_tokens", "candidates_token_count"),
        "cache_read_tokens": ("cached_content_token_count",),
        "reasoning_output_tokens": ("thinking_tokens", "thoughts_token_count"),
    }
    _COST_KEYS = ("total_cost_usd", "cost_usd")
    _MODEL_KEYS = ("model", "resolved_model")
    _OPAQUE_KEYS = frozenset({"step_update", "tool_call", "tool_result", "output", "content", "response"})

    def __init__(self) -> None:
        self._usage: Optional[dict[str, Any]] = None
        self._source_cost_usd: Optional[float] = None
        self._resolved_model: str = ""
        self._turns: int = 0

    @classmethod
    def _find_value(cls, value: Any, keys: tuple[str, ...], *, string_only: bool = False) -> Any:
        """First matching value in a nested JSON value, skipping opaque payload subtrees."""
        if isinstance(value, dict):
            for key in keys:
                if key in value and value[key] is not None:
                    candidate = value[key]
                    if not string_only or (isinstance(candidate, str) and candidate.strip()):
                        return candidate
            for key, nested in value.items():
                if key in cls._OPAQUE_KEYS:
                    continue
                found = cls._find_value(nested, keys, string_only=string_only)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for nested in value:
                found = cls._find_value(nested, keys, string_only=string_only)
                if found is not None:
                    return found
        return None

    def observe(self, event: dict[str, Any]) -> None:
        """Fold one event; the last usage observation wins. Tool/step payload subtrees are opaque."""
        event_type = event.get("type") or event.get("event")
        decoded_result: Optional[dict[str, Any]] = None
        raw_result = event.get("result") if event_type == "result" else None
        if isinstance(raw_result, dict):
            decoded_result = raw_result
        elif isinstance(raw_result, str):
            try:
                parsed_result = json.loads(raw_result)
            except (TypeError, ValueError):
                parsed_result = None
            if isinstance(parsed_result, dict):
                decoded_result = parsed_result

        usage = self._find_value(event, self._USAGE_KEYS)
        if usage is None and decoded_result is not None:
            usage = self._find_value(decoded_result, self._USAGE_KEYS)
        if isinstance(usage, dict):
            self._usage = dict(usage)

        cost = self._find_value(event, self._COST_KEYS)
        if cost is None and decoded_result is not None:
            cost = self._find_value(decoded_result, self._COST_KEYS)
        if cost is not None and not isinstance(cost, bool):
            try:
                parsed_cost = float(cost)
            except (TypeError, ValueError):
                parsed_cost = None
            if parsed_cost is not None:
                self._source_cost_usd = parsed_cost

        model = self._find_value(event, self._MODEL_KEYS, string_only=True)
        if model is None and decoded_result is not None:
            model = self._find_value(decoded_result, self._MODEL_KEYS, string_only=True)
        if isinstance(model, str) and model.strip():
            self._resolved_model = model.strip()

        if event_type == "result":
            turns = self._find_value(event, ("num_turns", "turns"))
            if turns is None and decoded_result is not None:
                turns = self._find_value(decoded_result, ("num_turns", "turns"))
            if isinstance(turns, int) and not isinstance(turns, bool) and turns >= 0:
                self._turns = turns
            elif isinstance(turns, str) and turns.strip().isdigit():
                self._turns = int(turns)

    def result(self) -> Optional[CompletionUsage]:
        """Terminal usage, or None unless the stream reported both input and output token counts.

        ``CompletionUsage`` defaults absent counts to ``0``, so a usage block with only one side, or with key
        names this codec does not know, is reported as unknown. Optional counters the stream did not name stay
        out of ``model_fields_set``.
        """
        if self._usage is None:
            return None

        usage = {key: value for key, value in self._usage.items() if value is not None}
        for field, spellings in self._TOKEN_SPELLINGS.items():
            for spelling in spellings:
                if field not in usage and spelling in usage:
                    usage[field] = usage[spelling]
        if "prompt_tokens" not in usage or "completion_tokens" not in usage:
            return None
        try:
            return CompletionUsage.model_validate(usage)
        except ValidationError:
            return None

    @property
    def source_cost_usd(self) -> Optional[float]:
        """Provider-reported cost when the stream carries one, else None."""
        return self._source_cost_usd

    @property
    def resolved_model(self) -> str:
        """Model named by the stream ('' when absent)."""
        return self._resolved_model

    @property
    def turns(self) -> int:
        """Turn count from the terminal result event (0 when absent)."""
        return self._turns

    def cost_fields(self) -> tuple[Optional[float], str, str]:
        """(total_cost_usd, cost_source, cost_coverage).

        ``(cost, "provider", "unknown")`` when the stream reports a cost; otherwise
        ``(None, "quota/unavailable", "unknown")``. Never a pricing-table estimate: model-token pricing is not the
        CLI account's charge.
        """
        if self._source_cost_usd is not None:
            return self._source_cost_usd, "provider", "unknown"
        return None, "quota/unavailable", "unknown"
