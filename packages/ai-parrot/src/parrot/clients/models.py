from __future__ import annotations
from typing import Any, Dict, Optional, Type
from dataclasses import dataclass, field
from pydantic import BaseModel, ConfigDict, Field
from .base import AbstractClient


class LLMRetryPolicy(BaseModel):
    """Retry and exponential-backoff settings a client applies to its non-streaming wire call.

    ``max_attempts`` counts the first attempt. Wait before attempt n+1 is
    ``min(base_delay * backoff_factor ** (n - 1), max_delay)``, randomized to 50-100% when ``jitter``.
    Field names match :class:`~parrot.clients.base.StreamingRetryConfig` so
    ``AbstractClient._wait_with_backoff`` serves both.
    """

    model_config = ConfigDict(extra="forbid")

    max_attempts: int = Field(3, ge=1, le=10)
    base_delay: float = Field(1.0, ge=0.0)
    max_delay: float = Field(60.0, ge=0.0)
    backoff_factor: float = Field(2.0, ge=1.0)
    jitter: bool = True


class ResiliencePolicy(BaseModel):
    """What a bot declares about timeout, retry and fallback of its LLM calls. All parts optional."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    timeout: Optional[float] = Field(None, gt=0)
    retry: Optional[LLMRetryPolicy] = None
    fallback_model: Optional[str] = None
    secondary_llm: Any = None


@dataclass
class LLMConfig:
    """Resolved LLM configuration."""
    provider: Optional[str] = None
    model: Optional[str] = None
    temperature: float = 0.1
    top_k: int = 41
    top_p: float = 0.9
    max_tokens: Optional[int] = None
    client_class: Optional[Type[AbstractClient]] = None
    client_instance: Optional[AbstractClient] = None
    extra: Dict[str, Any] = field(default_factory=dict)
