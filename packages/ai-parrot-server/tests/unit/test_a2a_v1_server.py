"""Unit tests for A2A v1.0 server routes & version negotiation (FEAT-272)."""
import asyncio
import json
import secrets
import pytest
from unittest.mock import AsyncMock, MagicMock
from aiohttp import web

from parrot.a2a.security import A2ASecurityMiddleware, CallerIdentity, JWTAuthenticator, SecurityPolicy
from parrot.a2a.server import A2AServer
from parrot.a2a.models import AgentCapabilities, Message, TaskState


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
    agent.name = "TestAgent"
    agent.description = "Test"
    agent.tags = []
    agent.ask = AsyncMock(return_value="Hello from agent")
    agent.tool_manager = None
    agent.tools = []
    # Ensure ask_stream is not present so the fallback path is used.
    if hasattr(agent, "ask_stream"):
        del agent.ask_stream
    return agent


@pytest.fixture
def a2a_app(mock_agent):
    app = web.Application(middlewares=[_test_identity_middleware])
    server = A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True))
    server.setup(app, url="https://test.example.com/a2a")
    return app


class TestVersionNegotiation:
    async def test_v1_header_returns_v1_format(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.get("/.well-known/agent-card.json",
                                headers={"A2A-Version": "1.0"})
        assert resp.status == 200
        data = await resp.json()
        assert "supportedInterfaces" in data
        assert "url" not in data

    async def test_no_header_returns_v03(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.get("/.well-known/agent.json")
        data = await resp.json()
        assert "url" in data
        assert "supportedInterfaces" not in data

    async def test_unsupported_version(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post("/a2a/message:send",
                                 headers={**AUTH, "A2A-Version": "2.0"},
                                 json={"message": {"role": "user", "parts": [{"text": "hi"}]}})
        assert resp.status == 400
        data = await resp.json()
        assert data["error"]["code"] == -32009

    async def test_v1_content_type(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.get("/.well-known/agent-card.json",
                                headers={"A2A-Version": "1.0"})
        assert "application/a2a+json" in resp.content_type


class TestV1Routes:
    async def test_message_send_colon_route(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:send",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={"message": {"messageId": "m1", "role": "ROLE_USER",
                              "parts": [{"kind": "text", "text": "Hello"}]}},
        )
        assert resp.status == 200
        data = await resp.json()
        assert data["status"]["state"] == "TASK_STATE_COMPLETED"

    async def test_message_send_v03_route(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message/send",
            json={"message": {"messageId": "m1", "role": "user",
                              "parts": [{"kind": "text", "text": "Hello"}]}}, headers=AUTH)
        assert resp.status == 200
        data = await resp.json()
        assert data["status"]["state"] == "completed"

    async def test_cancel_colon_route(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        # Create a task first
        send = await client.post(
            "/a2a/message:send",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={"message": {"messageId": "m1", "role": "ROLE_USER",
                              "parts": [{"kind": "text", "text": "Hi"}]}},
        )
        task_id = (await send.json())["id"]
        # Completed tasks are not cancelable -> TaskNotCancelableError
        resp = await client.post(f"/a2a/tasks/{task_id}:cancel",
                                 headers={**AUTH, "A2A-Version": "1.0"})
        assert resp.status == 400

    async def test_return_immediately_submitted_then_completed(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:send",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={
                "message": {"messageId": "m1", "role": "ROLE_USER",
                            "parts": [{"kind": "text", "text": "Hi"}]},
                "configuration": {"returnImmediately": True},
            },
        )
        data = await resp.json()
        assert data["status"]["state"] == "TASK_STATE_SUBMITTED"
        task_id = data["id"]
        # Let the background task run, then confirm it progressed (not stuck).
        for _ in range(20):
            await asyncio.sleep(0.01)
            got = await client.get(f"/a2a/tasks/{task_id}", headers={**AUTH, "A2A-Version": "1.0"})
            state = (await got.json())["status"]["state"]
            if state != "TASK_STATE_SUBMITTED":
                break
        assert state == "TASK_STATE_COMPLETED"

    async def test_return_immediately_malformed_fails_not_hangs(self, aiohttp_client, a2a_app):
        # Regression: identity extraction runs INSIDE process_message's try, so a
        # malformed message in the background path fails the task instead of
        # hanging forever in SUBMITTED with an unretrieved task exception.
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:send",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={
                "message": {"messageId": "m1", "role": "ROLE_USER",
                            "parts": [{"kind": "text", "text": "Hi"}],
                            "metadata": "not-a-dict"},
                "configuration": {"returnImmediately": True},
            },
        )
        task_id = (await resp.json())["id"]
        state = "TASK_STATE_SUBMITTED"
        for _ in range(20):
            await asyncio.sleep(0.01)
            got = await client.get(f"/a2a/tasks/{task_id}", headers={**AUTH, "A2A-Version": "1.0"})
            state = (await got.json())["status"]["state"]
            if state != "TASK_STATE_SUBMITTED":
                break
        assert state == "TASK_STATE_FAILED"

    async def test_history_length_config(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:send",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={
                "message": {"messageId": "m1", "role": "ROLE_USER",
                            "parts": [{"kind": "text", "text": "Hi"}]},
                "configuration": {"historyLength": 0},
            },
        )
        data = await resp.json()
        assert data["history"] == []

    async def test_streaming_v1(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:stream",
            headers={**AUTH, "A2A-Version": "1.0"},
            json={"message": {"messageId": "m1", "role": "ROLE_USER",
                              "parts": [{"kind": "text", "text": "Hi"}]}},
        )
        assert resp.status == 200
        assert "text/event-stream" in resp.content_type
        body = await resp.text()
        assert "TASK_STATE_COMPLETED" in body

    async def test_streaming_unsupported_version_returns_400(self, aiohttp_client, a2a_app):
        # Version negotiation must happen BEFORE the SSE stream is prepared,
        # otherwise a 400 can never be returned once headers are flushed.
        client = await aiohttp_client(a2a_app)
        resp = await client.post(
            "/a2a/message:stream",
            headers={**AUTH, "A2A-Version": "99.0"},
            json={"message": {"messageId": "m1", "role": "ROLE_USER",
                              "parts": [{"kind": "text", "text": "Hi"}]}},
        )
        assert resp.status == 400
        assert (await resp.json())["error"]["code"] == -32009


_OPERATIONS = [
    ("post", "/a2a/message/send"),
    ("post", "/a2a/message:send"),
    ("post", "/a2a/message/stream"),
    ("post", "/a2a/message:stream"),
    ("get", "/a2a/tasks"),
    ("get", "/a2a/tasks/x"),
    ("post", "/a2a/tasks/x/cancel"),
    ("post", "/a2a/tasks/x:cancel"),
    ("get", "/a2a/tasks/x/subscribe"),
    ("post", "/a2a/tasks/x:subscribe"),
    ("post", "/a2a/tasks/x/pushNotificationConfigs"),
    ("get", "/a2a/tasks/x/pushNotificationConfigs"),
    ("get", "/a2a/tasks/x/pushNotificationConfigs/c"),
    ("delete", "/a2a/tasks/x/pushNotificationConfigs/c"),
    ("post", "/a2a/rpc"),
]
_BODY = {"message": {"role": "user", "parts": [{"text": "hi"}]}}


class TestOperationRequiresVerifiedIdentity:
    """Every operation needs a verified caller."""

    @pytest.mark.parametrize("method,path", _OPERATIONS)
    async def test_operation_requires_verified_identity(self, aiohttp_client, mock_agent, method, path):
        app = web.Application(middlewares=[_test_identity_middleware])
        server = A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True, push_notifications=True))
        server.setup(app)
        client = await aiohttp_client(app)
        resp = await getattr(client, method)(path, json=_BODY)
        assert resp.status == 401
        assert resp.headers.get("Content-Type", "").startswith("application/json")
        mock_agent.ask.assert_not_called()
        assert server._tasks == {}

    async def test_bare_mount_denies_operations(self, aiohttp_client, mock_agent):
        app = web.Application()
        server = A2AServer(mock_agent)
        server.setup(app)
        client = await aiohttp_client(app)
        resp = await client.post("/a2a/message/send", json=_BODY, headers=AUTH)
        assert resp.status == 401
        mock_agent.ask.assert_not_called()

    async def test_auth_disabled_policy_is_still_denied(self, aiohttp_client, mock_agent):
        security = A2ASecurityMiddleware(default_policy=SecurityPolicy(require_auth=False))
        app = web.Application(middlewares=[security.middleware])
        A2AServer(mock_agent).setup(app)
        client = await aiohttp_client(app)
        resp = await client.post("/a2a/message/send", json=_BODY)
        assert resp.status == 401
        mock_agent.ask.assert_not_called()

    async def test_policy_denial_is_403(self, aiohttp_client, mock_agent):
        jwt_auth = JWTAuthenticator(secret_key=secrets.token_urlsafe(32))
        security = A2ASecurityMiddleware(
            jwt_authenticator=jwt_auth, default_policy=SecurityPolicy(denied_agents=["blocked"])
        )
        app = web.Application(middlewares=[security.middleware])
        A2AServer(mock_agent).setup(app)
        client = await aiohttp_client(app)
        headers = {"Authorization": f"Bearer {jwt_auth.create_token('blocked')}"}
        resp = await client.post("/a2a/message/send", json=_BODY, headers=headers)
        assert resp.status == 403
        mock_agent.ask.assert_not_called()

    async def test_agent_card_stays_public(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        resp = await client.get("/.well-known/agent-card.json")
        assert resp.status == 200
        card = await resp.json()
        assert not {"securityCredentials", "extendedCard", "apiKey", "token"} & set(card)

    async def test_caller_is_bound_and_reset(self, aiohttp_client, mock_agent):
        app = web.Application(middlewares=[_test_identity_middleware])
        server = A2AServer(mock_agent)
        server.setup(app)
        seen = []

        async def capture(*args, **kwargs):
            seen.append(server._current_caller().principal_subject)
            return "ok"

        mock_agent.ask.side_effect = capture
        client = await aiohttp_client(app)
        resp = await client.post("/a2a/message/send", json=_BODY, headers=AUTH)
        assert resp.status == 200
        assert seen == ["alice"]
        assert server._current_caller() is None


ALICE = {TEST_CALLER_HEADER: "alice"}
BOB = {TEST_CALLER_HEADER: "bob"}


async def _create(client, headers, context_id=None) -> str:
    message = {"messageId": "m1", "role": "user", "parts": [{"text": "hi"}], "contextId": context_id}
    resp = await client.post("/a2a/message/send", headers=headers, json={"message": message})
    assert resp.status == 200
    return (await resp.json())["id"]


class TestTaskOwnership:
    """Tasks are private to the caller that created them."""

    async def test_task_scope_precedes_pagination(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        for _ in range(3):
            await _create(client, ALICE, "ctx-alice")
        bob_ids = {await _create(client, BOB, "ctx-bob") for _ in range(2)}

        data = await (await client.get("/a2a/tasks?pageSize=2", headers=BOB)).json()
        assert {t["id"] for t in data["tasks"]} == bob_ids
        assert data["totalSize"] == 2
        data = await (await client.get("/a2a/tasks?contextId=ctx-alice", headers=BOB)).json()
        assert data["tasks"] == [] and data["totalSize"] == 0

    @pytest.mark.parametrize(
        "method,suffix",
        [("get", ""), ("post", "/cancel"), ("post", ":cancel"), ("get", "/subscribe"), ("post", ":subscribe")],
    )
    async def test_foreign_task_looks_absent(self, aiohttp_client, a2a_app, method, suffix):
        client = await aiohttp_client(a2a_app)
        task_id = await _create(client, ALICE)
        before = await (await client.get(f"/a2a/tasks/{task_id}", headers=ALICE)).json()

        seen = []
        for target in (task_id, "00000000-0000-0000-0000-000000000000"):
            resp = await getattr(client, method)(f"/a2a/tasks/{target}{suffix}", headers=BOB)
            seen.append((resp.status, resp.content_type, await resp.text()))

        assert seen[0] == seen[1]
        assert seen[0][0] == 404 and seen[0][1] != "text/event-stream"
        assert await (await client.get(f"/a2a/tasks/{task_id}", headers=ALICE)).json() == before

    @pytest.mark.parametrize("field", ["taskId", "referenceTaskIds"])
    @pytest.mark.parametrize("path", ["/a2a/message/send", "/a2a/message/stream"])
    async def test_foreign_continuation_is_rejected(self, aiohttp_client, a2a_app, mock_agent, path, field):
        client = await aiohttp_client(a2a_app)
        task_id = await _create(client, ALICE)
        mock_agent.ask.reset_mock()
        message = {"messageId": "m2", "role": "user", "parts": [{"text": "more"}]}
        message[field] = task_id if field == "taskId" else [task_id]

        resp = await client.post(path, headers=BOB, json={"message": message})

        assert resp.status == 404
        assert resp.content_type != "text/event-stream"
        mock_agent.ask.assert_not_called()
        resp = await client.post(path, headers=ALICE, json={"message": message})
        assert resp.status == 200

    async def test_unowned_task_is_invisible(self, aiohttp_client, mock_agent):
        app = web.Application(middlewares=[_test_identity_middleware])
        server = A2AServer(mock_agent)
        server.setup(app)
        task = await server.process_message(Message.user("direct"))
        client = await aiohttp_client(app)

        assert (await client.get(f"/a2a/tasks/{task.id}", headers=ALICE)).status == 404
        assert (await (await client.get("/a2a/tasks", headers=ALICE)).json())["tasks"] == []


def _cancel_app(mock_agent):
    app = web.Application(middlewares=[_test_identity_middleware])
    server = A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True))
    server.setup(app)
    return app, server


def _held_agent(mock_agent, *, fail: bool = False):
    """Make ``ask`` wait on an event; it ignores cancellation when released, like a stubborn provider."""
    started, release = asyncio.Event(), asyncio.Event()

    async def ask(question, **kwargs):
        started.set()
        await release.wait()
        if fail:
            raise RuntimeError("provider failed")
        return "late result"

    mock_agent.ask.side_effect = ask
    return started, release


async def _send_deferred(client) -> str:
    body = {"message": {"messageId": "m1", "role": "user", "parts": [{"text": "hi"}]}}
    body["configuration"] = {"returnImmediately": True}
    resp = await client.post("/a2a/message/send", headers=AUTH, json=body)
    return (await resp.json())["id"]


class TestCancelWinsAgainstLateResult:
    """Cancellation is final."""

    @pytest.mark.parametrize("late", ["success", "failure"])
    async def test_cancel_wins_against_late_result(self, aiohttp_client, mock_agent, late):
        app, server = _cancel_app(mock_agent)
        started, release = _held_agent(mock_agent, fail=late == "failure")
        client = await aiohttp_client(app)
        task_id = await _send_deferred(client)
        await started.wait()
        worker = server._task_workers[task_id]

        resp = await client.post(f"/a2a/tasks/{task_id}/cancel", headers=AUTH)
        assert resp.status == 200
        release.set()
        await asyncio.gather(worker, return_exceptions=True)

        task = await (await client.get(f"/a2a/tasks/{task_id}", headers=AUTH)).json()
        assert task["status"]["state"] in ("canceled", "cancelled")
        assert not task.get("artifacts") and len(task["history"]) == 1
        assert task_id not in server._task_workers

    async def test_provider_ignoring_cancellation_is_discarded(self, aiohttp_client, mock_agent):
        app, server = _cancel_app(mock_agent)
        started = asyncio.Event()

        async def stubborn(question, **kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return "late result"

        mock_agent.ask.side_effect = stubborn
        client = await aiohttp_client(app)
        task_id = await _send_deferred(client)
        await started.wait()
        worker = server._task_workers[task_id]
        await client.post(f"/a2a/tasks/{task_id}/cancel", headers=AUTH)
        await asyncio.gather(worker, return_exceptions=True)

        task = server._tasks[task_id]
        assert task.status.state == TaskState.CANCELED and task.artifacts == []

    async def test_completion_first_then_cancel(self, aiohttp_client, a2a_app):
        client = await aiohttp_client(a2a_app)
        task_id = await _create(client, AUTH)
        before = await (await client.get(f"/a2a/tasks/{task_id}", headers=AUTH)).json()

        resp = await client.post(f"/a2a/tasks/{task_id}/cancel", headers=AUTH)
        assert resp.status == 400
        body = {"jsonrpc": "2.0", "id": 1, "method": "CancelTask", "params": {"id": task_id}}
        data = await (await client.post("/a2a/rpc", headers=AUTH, json=body)).json()
        assert data["error"]["code"] == -32002
        after = await (await client.get(f"/a2a/tasks/{task_id}", headers=AUTH)).json()
        assert after == before and after["artifacts"]

    async def test_cancel_does_not_touch_other_worker(self, aiohttp_client, mock_agent):
        app, server = _cancel_app(mock_agent)
        _started, release = _held_agent(mock_agent)
        client = await aiohttp_client(app)
        first, second = await _send_deferred(client), await _send_deferred(client)
        other = server._task_workers[second]

        await client.post(f"/a2a/tasks/{first}/cancel", headers=AUTH)
        release.set()
        await other

        assert server._tasks[first].status.state == TaskState.CANCELED
        assert server._tasks[second].status.state == TaskState.COMPLETED

    async def test_blocking_request_is_not_cancelled(self, aiohttp_client, mock_agent):
        app, server = _cancel_app(mock_agent)
        started, release = _held_agent(mock_agent)
        client = await aiohttp_client(app)
        body = {"message": {"messageId": "m1", "role": "user", "parts": [{"text": "hi"}]}}
        pending = asyncio.ensure_future(client.post("/a2a/message/send", headers=AUTH, json=body))
        await started.wait()
        assert server._task_workers == {}
        (task_id,) = server._tasks
        await client.post(f"/a2a/tasks/{task_id}/cancel", headers=AUTH)
        release.set()

        resp = await pending
        assert resp.status == 200
        assert (await resp.json())["status"]["state"] in ("canceled", "cancelled")

    @pytest.mark.parametrize("ending", ["chunks", "error"])
    async def test_stream_emits_one_final_status(self, aiohttp_client, mock_agent, ending):
        release = asyncio.Event()

        async def ask_stream(question, **kwargs):
            yield "first chunk long enough to flush"
            await release.wait()
            if ending == "error":
                raise RuntimeError("provider failed")
            yield "second chunk long enough to flush"

        mock_agent.ask_stream = ask_stream
        app, server = _cancel_app(mock_agent)
        client = await aiohttp_client(app)
        body = {"message": {"messageId": "m1", "role": "user", "parts": [{"text": "hi"}]}}
        resp = await client.post("/a2a/message/stream", headers=AUTH, json=body)
        received = ""
        while "artifactUpdate" not in received:
            received += (await resp.content.readline()).decode()
        (task_id,) = server._tasks

        await client.post(f"/a2a/tasks/{task_id}/cancel", headers=AUTH)
        release.set()
        rest = (await resp.content.read()).decode()

        assert "second chunk" not in rest and "artifactUpdate" not in rest and "failed" not in rest
        frames = [json.loads(line[6:]) for line in (received + rest).splitlines() if line.startswith("data: ")]
        finals = [f["statusUpdate"] for f in frames if f.get("statusUpdate", {}).get("final")]
        assert len(finals) == 1 and finals[0]["status"]["state"] in ("canceled", "cancelled")
        assert server._tasks[task_id].artifacts == []
