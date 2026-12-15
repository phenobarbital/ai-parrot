"""Dataset binding shared by the opt-in statistical analysis tools."""

from collections.abc import Callable
from typing import Any

import pandas as pd

from .abstract import AbstractTool, ToolResult

DataContextProvider = Callable[[], tuple[dict[str, pd.DataFrame], dict[str, str]]]


class AnalysisDataTool(AbstractTool):
    """Resolve each call against its current catalog without caching session data."""

    def __init__(
        self,
        dataframes: dict[str, pd.DataFrame] | None = None,
        alias_map: dict[str, str] | None = None,
        context_provider: DataContextProvider | None = None,
        parent_agent: Any = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.dataframes = dataframes if dataframes is not None else {}
        self.alias_map = alias_map
        self.context_provider = context_provider
        self._parent_agent = parent_agent

    def set_parent_agent(self, agent: Any) -> None:
        """Support callers using the legacy parent-agent binding API."""
        self._parent_agent = agent

    async def execute(self, *args: Any, **kwargs: Any) -> ToolResult:
        """Keep the failure flag consistent for errors raised before the tool body."""
        result = await super().execute(*args, **kwargs)
        if result.status == "error":
            result.success = False
        return result

    def _get_dataframe(self, df_name: str) -> pd.DataFrame:
        """Resolve canonical names or aliases; a provider's catalog is authoritative."""
        if self.context_provider is not None:
            frames, aliases = self.context_provider()
        elif self._parent_agent is not None:
            frames = self._parent_agent.dataframes
            alias_getter = getattr(self._parent_agent, "_get_dataframe_alias_map", None)
            aliases = alias_getter() if alias_getter else None
        else:
            frames, aliases = self.dataframes, self.alias_map
        if aliases is None:
            aliases = {name: f"df{i + 1}" for i, name in enumerate(frames)}

        if df_name in frames:
            name = df_name
        else:
            matches = {
                name
                for name in frames
                if name.casefold() == df_name.casefold() or aliases.get(name, "").casefold() == df_name.casefold()
            }
            if len(matches) > 1:
                raise ValueError(f"Ambiguous dataset '{df_name}'; use a canonical name")
            if not matches:
                raise ValueError(f"Dataset '{df_name}' not found. Available datasets: {list(frames)}")
            name = matches.pop()
        frame = frames[name]
        if not isinstance(frame, pd.DataFrame):
            raise ValueError(f"Dataset '{name}' is not a pandas DataFrame")
        return frame
