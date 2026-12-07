"""Dispatch profile for the antigravity-preview-09-2026 managed-agent seat (FEAT-966 M6)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from parrot.flows.dev_loop.models.llm import LLMCodeDispatchProfile


class GoogleAntigravityDispatchProfile(LLMCodeDispatchProfile):
    """Profile for the antigravity-preview-09-2026 managed-agent seat."""

    llm: str = "google_antigravity:gemini-4-carbon"
    bridge_mode: Literal["remote_sync", "local_tools"] = "local_tools"
    thinking_level: Optional[str] = None  # roster effort; validated per model by GeminiClient
    max_remote_files: int = Field(default=2000, ge=1, le=20000)
    max_remote_bytes: int = Field(default=20_000_000, ge=1)
