"""The form query must not use asyncdb's ``queryrow``, which swallows cancellation."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from parrot_formdesigner.tools.services.networkninja import NetworkninjaFormService


class _Conn:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def fetch_one(self, sentence: str, *args: Any) -> Any:
        raise self.error

    async def connection(self) -> "_Conn":
        return self

    async def __aenter__(self) -> "_Conn":
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False


@pytest.mark.asyncio
@pytest.mark.parametrize("error,expected", [(asyncio.CancelledError(), asyncio.CancelledError), (ValueError("x"), RuntimeError)])
async def test_form_query_errors(error: BaseException, expected: type[BaseException]) -> None:
    service = NetworkninjaFormService(db=_Conn(error))

    with pytest.raises(expected):
        await service.fetch(formid=1, orgid=1)
