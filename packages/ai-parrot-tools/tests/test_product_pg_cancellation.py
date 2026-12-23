"""PostgreSQL cancellation regressions for the product tools."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from asyncpg.exceptions import QueryCanceledError

from parrot_tools import products as products_module
from parrot_tools.products import ProductInfoTool, ProductListTool

_PRODUCT = {
    "name": "Example",
    "model": "X1",
    "description": "Example product",
    "picture_url": "https://example.test/x1.png",
    "brand": "Example",
    "pricing": "10.00",
    "specifications": {},
    "review_average": 4.5,
    "reviews": 2,
}
_BLOCK = object()


class _NativeConnection:
    def __init__(self, *, result: Any = None, error: BaseException | None = None) -> None:
        self.result = result
        self.error = error
        self.started = asyncio.Event()
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sentence: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((sentence, args))
        self.started.set()
        if self.error is not None:
            raise self.error
        if self.result is _BLOCK:
            await asyncio.Event().wait()
        return self.result


class _WrapperConnection:
    def __init__(self, native: _NativeConnection) -> None:
        self.native = native
        self.released = False
        self.wrapper_called = False

    def get_connection(self) -> _NativeConnection:
        return self.native

    async def output(self, result: Any, error: Any) -> list[Any]:
        return [result, error]

    async def query(self, sentence: str, *args: Any, **kwargs: Any) -> list[Any]:
        self.wrapper_called = True
        try:
            return [await self.native.fetch(sentence, *args, **kwargs), None]
        finally:
            return [None, None]

    async def __aenter__(self) -> _WrapperConnection:
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        self.released = True
        return False


class _Database:
    def __init__(self, conn: _WrapperConnection) -> None:
        self.conn = conn

    async def connection(self) -> _WrapperConnection:
        return self.conn


def _install_database(monkeypatch: pytest.MonkeyPatch, conn: _WrapperConnection) -> None:
    monkeypatch.setattr(products_module, "AsyncDB", lambda *args, **kwargs: _Database(conn))
    monkeypatch.setattr(
        products_module,
        "lazy_import",
        lambda *args, **kwargs: type("Config", (), {"default_dsn": "postgres://fake"}),
    )


def _write_queries(root: Path) -> None:
    sql_dir = root / "demo" / "sql"
    sql_dir.mkdir(parents=True)
    (sql_dir / "products.sql").write_text("SELECT * FROM products WHERE model = $1")
    (sql_dir / "products_list.sql").write_text("SELECT model FROM products")
    (sql_dir / "product_single.sql").write_text("SELECT model FROM products WHERE model = ANY($1)")


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [ProductInfoTool(), ProductListTool()])
async def test_product_reads_propagate_task_cancellation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tool: ProductInfoTool | ProductListTool
) -> None:
    _write_queries(tmp_path)
    native = _NativeConnection(result=_BLOCK)
    conn = _WrapperConnection(native)
    _install_database(monkeypatch, conn)
    tool.static_dir = tmp_path
    if isinstance(tool, ProductInfoTool):
        task = asyncio.create_task(tool._execute(model="X1", program_slug="demo"))
    else:
        task = asyncio.create_task(tool._execute(program_slug="demo"))

    await native.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.released is True
    assert conn.wrapper_called is False


@pytest.mark.asyncio
async def test_product_read_propagates_statement_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _write_queries(tmp_path)
    conn = _WrapperConnection(
        _NativeConnection(error=QueryCanceledError("canceling statement due to statement timeout"))
    )
    _install_database(monkeypatch, conn)
    tool = ProductListTool()
    tool.static_dir = tmp_path

    with pytest.raises(QueryCanceledError, match="statement timeout"):
        await tool._execute(program_slug="demo")
    assert conn.released is True


@pytest.mark.asyncio
async def test_product_reads_preserve_success_empty_and_error_contracts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _write_queries(tmp_path)
    info_conn = _WrapperConnection(_NativeConnection(result=[_PRODUCT]))
    _install_database(monkeypatch, info_conn)
    info_tool = ProductInfoTool()
    info_tool.static_dir = tmp_path
    assert (await info_tool._execute(model="X1", program_slug="demo")).model == "X1"

    empty_conn = _WrapperConnection(_NativeConnection(result=[]))
    _install_database(monkeypatch, empty_conn)
    list_tool = ProductListTool()
    list_tool.static_dir = tmp_path
    assert await list_tool._execute(program_slug="demo") == []

    error_conn = _WrapperConnection(_NativeConnection(error=ValueError("unreadable")))
    _install_database(monkeypatch, error_conn)
    with pytest.raises(RuntimeError, match="Database query failed: Error on Query: unreadable"):
        await list_tool._execute(program_slug="demo")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool_cls,kwargs",
    [(ProductInfoTool, {"model": "X1", "program_slug": "demo"}), (ProductListTool, {"program_slug": "demo"})],
)
async def test_public_execute_propagates_task_cancellation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tool_cls: type, kwargs: dict[str, str]
) -> None:
    _write_queries(tmp_path)
    native = _NativeConnection(result=_BLOCK)
    conn = _WrapperConnection(native)
    _install_database(monkeypatch, conn)
    tool = tool_cls()
    tool.static_dir = tmp_path
    task = asyncio.create_task(tool.execute(**kwargs))

    await native.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert conn.released is True
