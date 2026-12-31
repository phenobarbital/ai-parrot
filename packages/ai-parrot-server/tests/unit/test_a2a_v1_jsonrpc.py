"""Unit tests for A2A v1.0 JSON-RPC methods & error codes (FEAT-272 TASK-1715)."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from aiohttp import web

from parrot.a2a.security import CallerIdentity
from parrot.a2a.server import A2AServer
from parrot.a2a.models import AgentCapabilities, A2A_ERROR_CODES


TEST_CALLER_HEADER = "X-Test-Caller"
AUTH = {TEST_CALLER_HEADER: "alice"}


@web.middleware
async def _test_identity_middleware(request, handler):
    """Test-only stand-in for A2ASecurityMiddleware: a header names the verified caller."""
    subject = request.headers.get(TEST_CALLER_HEADER)
    if subject:
        request["a2a_identity"] = CallerIdentity(
            agent_name=subject, principal_subject=subject, principal_issuer="test-issuer"
        )
    return await handler(request)


@pytest.fixture
def mock_agent():
    agent = MagicMock()
    agent.name = "RpcAgent"
    agent.description = "Test"
    agent.tags = []
    agent.ask = AsyncMock(return_value="Hello")
    agent.tool_manager = None
    agent.tools = []
    if hasattr(agent, "ask_stream"):
        del agent.ask_stream
    return agent


@pytest.fixture
def a2a_app(mock_agent):
    app = web.Application(middlewares=[_test_identity_middleware])
    server = A2AServer(
        mock_agent,
        capabilities=AgentCapabilities(streaming=True, push_notifications=True),
    )
    server.setup(app, url="https://test.example.com/a2a")
    return app


def _msg():
    return {"message": {"messageId": "m1", "role": "ROLE_USER",
                        "parts": [{"kind": "text", "text": "hi"}]}}


class TestJsonRpcV1Methods:
    async def test_send_message_pascal_case(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", headers={**AUTH, "A2A-Version": "1.0"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": _msg()})
        data = await resp.json()
        assert "result" in data
        assert data["result"]["status"]["state"] == "TASK_STATE_COMPLETED"

    async def test_v03_method_compat(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "message/send", "params": _msg()}, headers=AUTH)
        data = await resp.json()
        assert "result" in data
        assert data["result"]["status"]["state"] == "completed"

    async def test_unknown_method(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "DoesNotExist", "params": {}}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32601

    async def test_invalid_request(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", json={"id": 1}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32600

    async def test_task_not_found_error_code(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {"id": "nope"}}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32001

    async def test_cancel_not_cancelable(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        send = await client.post("/a2a/rpc", headers={**AUTH, "A2A-Version": "1.0"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": _msg()})
        task_id = (await send.json())["result"]["id"]
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 2, "method": "CancelTask", "params": {"id": task_id}}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32002

    async def test_extended_card_not_configured(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "GetExtendedAgentCard", "params": {}}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32007

    async def test_push_config_via_rpc(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        send = await client.post(
            "/a2a/rpc", json={"jsonrpc": "2.0", "id": 0, "method": "SendMessage", "params": _msg()}, headers=AUTH
        )
        task_id = (await send.json())["result"]["id"]
        # Create
        create = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "CreateTaskPushNotificationConfig",
            "params": {"taskId": task_id, "pushNotificationConfig": {"url": "https://ex.com/h"}}}, headers=AUTH)
        cfg = (await create.json())["result"]
        assert cfg["taskId"] == task_id
        cfg_id = cfg["id"]
        # List
        lst = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 2, "method": "ListTaskPushNotificationConfigs",
            "params": {"taskId": task_id}}, headers=AUTH)
        assert len((await lst.json())["result"]["configs"]) == 1
        # Delete
        dele = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 3, "method": "DeleteTaskPushNotificationConfig",
            "params": {"taskId": task_id, "pushNotificationConfigId": cfg_id}}, headers=AUTH)
        assert (await dele.json())["result"]["deleted"] is True


class TestErrorTable:
    def test_all_codes_present(self):
        assert A2A_ERROR_CODES["TaskNotFoundError"] == (-32001, 404)
        assert A2A_ERROR_CODES["VersionNotSupportedError"] == (-32009, 400)


class TestPushDisabled:
    async def test_push_not_supported_error(self, aiohttp_client, mock_agent):
        app = web.Application(middlewares=[_test_identity_middleware])
        server = A2AServer(mock_agent, capabilities=AgentCapabilities())  # no push
        server.setup(app, url="https://x.example.com/a2a")
        client = await aiohttp_client(app)
        resp = await client.post("/a2a/rpc", json={
            "jsonrpc": "2.0", "id": 1, "method": "CreateTaskPushNotificationConfig",
            "params": {"taskId": "t1", "pushNotificationConfig": {"url": "https://ex.com/h"}}}, headers=AUTH)
        data = await resp.json()
        assert data["error"]["code"] == -32003


@pytest.mark.parametrize("method", sorted({*A2AServer._JSONRPC_METHODS, *A2AServer._JSONRPC_STREAMING_METHODS}))
async def test_rpc_method_requires_verified_identity(aiohttp_client, a2a_app, mock_agent, method):
    client = await aiohttp_client(a2a_app)
    resp = await client.post("/a2a/rpc", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": _msg()})
    assert resp.status == 401
    assert resp.headers.get("Content-Type", "").startswith("application/json")
    mock_agent.ask.assert_not_called()


_BOB = {TEST_CALLER_HEADER: "bob"}


async def _rpc(client, method, params, headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    resp = await client.post("/a2a/rpc", headers=headers, json=body)
    return await resp.json()


@pytest.mark.parametrize(
    "method", ["GetTask", "tasks/get", "CancelTask", "tasks/cancel", "SubscribeToTask"]
)
async def test_rpc_foreign_task_looks_absent(aiohttp_client, a2a_app, method):
    client = await aiohttp_client(a2a_app)
    task_id = (await _rpc(client, "SendMessage", _msg(), AUTH))["result"]["id"]
    foreign = await _rpc(client, method, {"id": task_id}, _BOB)
    absent = await _rpc(client, method, {"id": "00000000-0000-0000-0000-000000000000"}, _BOB)
    assert foreign == absent
    assert foreign["error"]["code"] == -32001


@pytest.mark.parametrize("method", ["ListTasks", "tasks/list"])
async def test_rpc_list_is_owner_scoped(aiohttp_client, a2a_app, method):
    client = await aiohttp_client(a2a_app)
    await _rpc(client, "SendMessage", _msg(), AUTH)
    data = await _rpc(client, method, {}, _BOB)
    assert data["result"]["tasks"] == [] and data["result"]["totalSize"] == 0


@pytest.mark.parametrize("method", ["SendMessage", "message/send", "SendStreamingMessage", "message/stream"])
async def test_rpc_foreign_continuation_is_rejected(aiohttp_client, a2a_app, mock_agent, method):
    client = await aiohttp_client(a2a_app)
    task_id = (await _rpc(client, "SendMessage", _msg(), AUTH))["result"]["id"]
    mock_agent.ask.reset_mock()
    params = _msg()
    params["message"]["taskId"] = task_id
    data = await _rpc(client, method, params, _BOB)
    assert data["error"]["code"] == -32001
    mock_agent.ask.assert_not_called()
