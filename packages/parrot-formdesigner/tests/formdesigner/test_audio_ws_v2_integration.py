"""FEAT-649 TASK-4228 — audio WS end-to-end over aiohttp (v2, commands, resume, block mode, adversarial)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import WSMsgType, web

from parrot_formdesigner.api.routes import setup_form_api
from parrot_formdesigner.core.constraints import ConditionOperator, DependencyRule, FieldCondition
from parrot_formdesigner.core.llm_validation import LLMValidationConfig
from parrot_formdesigner.core.resolution import resolve_rule_references
from parrot_formdesigner.core.options import FieldOption
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.core.voice import VoiceFormConfig
from parrot_formdesigner.services.partial_saves import PartialSaveStore
from parrot_formdesigner.services.plausibility import PlausibilityBatch
from parrot_formdesigner.services.submissions import FormSubmissionStorage
from tests.formdesigner.audio_ws_harness import (
    _TENANT,
    FakeLLM,
    _Env,
    _fill,
    _http_request,
    _voice_form,
    connect,
    jsons,
    recv,
    say,
    start,
    sync,
    types,
    until,
)


@pytest.fixture
def voice_form() -> FormSchema:
    return _voice_form()


@pytest.fixture
def voice_app(voice_form: FormSchema) -> _Env:
    return _Env(voice_form, FakeLLM())


class TestAudioWsV2Integration:
    async def test_question_narration_v2_prefetch_includes_option_keys(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        frames = await start(ws, env)
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        frames += await until(ws, "question")
        q = jsons(frames, "question")[-1]
        assert q["field_id"] == "color"
        keys = q["narration"]["audio_keys"]
        opt_keys = [k for k in keys if ":opt:" in k]
        assert [k.rsplit(":", 1)[1] for k in opt_keys] == ["1", "2", "3"]  # Teal is disabled
        assert any(k.endswith(":options_intro") for k in keys)
        headers = {m["key"]: m["kind"] for m in jsons(frames, "audio_segment")}
        assert all(headers.get(k) == "option" for k in opt_keys)
        assert not [k for k in headers if k.startswith("pause:")]
        await ws.close()

    async def test_barge_in_flow_v2(self, aiohttp_client, voice_app: _Env) -> None:
        """Barge-in end to end: a recording sent before 'playing' anything is accepted for the cursor field."""
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        frames = await start(ws, env)
        assert frames[0]["hands_free"]["barge_in"] is True
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")  # "color" question: client is (virtually) mid-playback
        fr = await say(ws, env, "Green", 0.95, "question", "confirm_request", "answer_rejected", "error")
        accepted = jsons(fr, "answer_accepted")
        assert accepted and accepted[0]["field_id"] == "color"
        assert jsons(fr, "question")[-1]["field_id"] != "color"
        await ws.close()

    async def test_audio_ws_v1_client_still_works(self, aiohttp_client, voice_app: _Env) -> None:
        """AC1: a v1 client (no protocol_version, extra keys) sees the legacy wire and submits without review."""
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid), "bogus": 1})
        frames = await until(ws, "question", "error")
        kinds = types(frames)
        assert kinds[0] == "session_started" and "audio_segment" not in kinds and "<bin>" not in kinds
        assert "protocol_version" not in frames[0]
        q = jsons(frames, "question")[0]
        assert q["field_id"] == "name" and q.get("audio")  # base64 inline narration
        await ws.send_json({"type": "ping", "extra": "x"})
        assert (await until(ws, "pong"))[-1]["type"] == "pong"
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann", "zzz": 1})
        assert "answer_accepted" in types(await until(ws, "question"))
        await ws.close()

    async def test_audio_ws_v2_prefetch_review_submit(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        frames = await start(ws, env)
        kinds = types(frames)
        assert kinds[0] == "session_started" and frames[0]["protocol_version"] == 2
        assert kinds.index("audio_segment") < kinds.index("question")
        # every segment header is followed by its binary frame (AC3)
        for i, m in enumerate(frames):
            if isinstance(m, dict) and m["type"] == "audio_segment":
                assert isinstance(frames[i + 1], bytes) and frames[i + 1].startswith(b"TTS:")
        assert "audio" not in jsons(frames, "question")[0]
        assert env.synth.calls  # prefetch synthesised the narration up-front

        review = await _fill(ws, env)
        rs = review[-1]
        assert rs["type"] == "review_start"
        shown = {it["field_id"] for it in rs["items"]}
        assert {"name", "color", "agree", "secret"} <= shown
        assert "hunter2" not in json.dumps(rs)  # S8: sensitive answers never echoed in the review

        # plausibility ran before the review was confirmed, once, without the sensitive field (AC12)
        pl = jsons(review, "plausibility_result")
        assert pl and pl[0]["status"] == "ok"
        assert len(env.llm.calls) == 1 and "hunter2" not in env.llm.calls[0]

        await ws.send_json({"type": "review_confirm", "confirmed": True})
        done = await until(ws, "form_complete", "error", "validation_errors")
        fc = done[-1]
        assert fc["type"] == "form_complete", [
            m for m in done if isinstance(m, dict) and m["type"] in ("validation_errors", "error")
        ]
        assert fc["submission_id"] and "hunter2" not in json.dumps(fc)
        # AC9: the audio submission went through the shared pipeline into the sink, preserving the URL tenant
        env.storage.store.assert_awaited_once()
        sub = env.storage.store.call_args.args[0]
        assert sub.context.get("channel") == "audio"
        assert env.app["submission_pipeline"].submit.await_args.kwargs["tenant"] == _TENANT
        await ws.close()

    async def test_audio_ws_commands_and_go_back(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")  # now asking "color"
        fr = await say(ws, env, "repeat", 0.95, "question")
        assert [m for m in jsons(fr, "command_ack") if m["command"] == "repeat"]
        assert jsons(fr, "question")[-1]["field_id"] == "color"
        fr = await say(ws, env, "back", 0.95, "question")
        assert [m for m in jsons(fr, "command_ack") if m["command"] == "back"]
        assert jsons(fr, "question")[-1]["field_id"] == "name"
        # explicit go_back to the very first question is a no-op error-free repeat, then the flow proceeds
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Bob"})
        assert jsons(await until(ws, "question"), "question")[-1]["field_id"] == "color"
        await ws.send_json({"type": "go_back"})
        fr = await until(ws, "question", "error")
        assert jsons(fr, "question")[-1]["field_id"] == "name"
        await ws.close()

    async def test_audio_ws_resume_cross_channel(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        frames = await start(ws, env)
        sid = frames[0]["session_id"]
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "green"})
        await until(ws, "question")
        await ws.close()
        await asyncio.sleep(0.2)  # let the server finish its disconnect autosave

        audio_keys = [k for k in env.redis.data if k.startswith("parrot:audio:")]
        assert audio_keys, "snapshot should be stored under the audio prefix"

        ws2 = await connect(client, env)
        await ws2.send_json(
            {
                "type": "start_session",
                "form_uid": str(env.form.form_uid),
                "protocol_version": 2,
                "resume_session_id": sid,
            }
        )
        frames = await until(ws2, "question", "error")
        resumed = jsons(frames, "session_resumed")
        assert resumed and set(resumed[0]["answered"]) == {"name", "color"}
        assert jsons(frames, "question")[-1]["field_id"] == "agree"
        await ws2.close()

        # HTTP side: /partial is fed by the audio session itself and only ever holds scalar answers (AC16)
        handler = env.app["form_api_handler"]
        uid = str(env.form.form_uid)
        resp = await handler.get_partial(_http_request(uid, method="GET", session_id=sid))
        assert resp.status == 200
        body = json.loads(resp.body)
        assert body["data"] == {"name": "Ann", "color": "green"}
        assert set(body["data"]).isdisjoint({"phase", "answer_meta", "cursor", "history", "blob_refs"})
        assert "answer_meta" not in json.dumps(body)
        # ... and a merge_partials HTTP submit completes the same form (cross-channel)
        resp = await handler.submit_data(_http_request(uid, {"agree": True, "secret": "x"}, merge=True, session_id=sid))
        assert resp.status == 200, resp.body
        stored = env.storage.store.call_args.args[0]
        assert stored.data["agree"] is True and stored.data["name"] == "Ann"

    async def test_http_submit_with_plausibility_block_mode(self, aiohttp_client) -> None:
        down = FakeLLM(exc=RuntimeError("llm down"))
        env = _Env(_voice_form(llm_validation=LLMValidationConfig(enabled=True, on_error="block")), down)
        handler = env.app["form_api_handler"]
        uid = str(env.form.form_uid)
        body = {"name": "Ann", "color": "red", "agree": True, "secret": "pw"}
        resp = await handler.submit_data(_http_request(uid, dict(body)))
        assert resp.status == 503 and json.loads(resp.body)["code"] == "PLAUSIBILITY_UNAVAILABLE"
        env.storage.store.assert_not_called()  # AC13: retryable, nothing stored

        env2 = _Env(
            _voice_form(llm_validation=LLMValidationConfig(enabled=True, on_error="skip")),
            FakeLLM(exc=RuntimeError("llm down")),
        )
        resp = await env2.app["form_api_handler"].submit_data(_http_request(uid, dict(body)))
        assert resp.status == 200 and json.loads(resp.body)["plausibility"]["status"] == "skipped"
        env2.storage.store.assert_awaited_once()

    async def test_audio_adversarial_suite(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)

        # a wrong-field answer never moves the cursor (WRONG_FIELD), also for a duplicated frame after it moved
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann again"})
        err = await until(ws, "error")
        assert err[-1]["code"] == "WRONG_FIELD"
        await sync(ws)

        # an option outside the field's options is rejected, not stored
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "purple"})
        fr = await until(ws, "error")
        assert fr[-1]["code"] == "INVALID_OPTION" and "answer_accepted" not in types(fr)
        await sync(ws)
        fr = await say(ws, env, "purple", 0.95)
        assert "answer_accepted" not in types(fr)
        await sync(ws)
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "blue"})
        await until(ws, "question")

        # hidden / required flips mid-session: agree=False hides "comment"; flipping back re-shows it
        await ws.send_json({"type": "answer_selection", "field_id": "agree", "value": False})
        fr = await until(ws, "question")
        assert fr[-1]["field_id"] == "secret"
        # a sensitive answer is never echoed back
        await ws.send_json({"type": "answer_text", "field_id": "secret", "value": "s3cr3t-phrase"})
        fr = await until(ws, "review_start", "question", "error")
        assert "s3cr3t-phrase" not in json.dumps(fr, default=str)
        assert fr[-1]["type"] == "review_start"
        assert "comment" not in {it["field_id"] for it in fr[-1]["items"]}

        await ws.send_json({"type": "review_edit", "field_id": "agree"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "agree", "value": True})
        fr = await until(ws, "question", "review_start")
        assert fr[-1]["type"] == "question" and fr[-1]["field_id"] == "comment"
        assert any(m["type"] == "plan_updated" for m in jsons(fr, "plan_updated"))

        # one active session per user (AC16): a second concurrent start is refused while the first is connected
        busy = await connect(client, env)
        await busy.send_json({"type": "start_session", "form_uid": str(env.form.form_uid), "protocol_version": 2})
        assert (await until(busy, "error", "question"))[-1].get("code") == "SESSION_ACTIVE"
        await busy.close()
        await ws.close()

        # v2 is strict: an unknown key is an INVALID_MESSAGE error, the session survives
        env2 = _Env(_voice_form(), FakeLLM())
        client2 = await aiohttp_client(env2.app)
        ws2 = await connect(client2, env2)
        await start(ws2, env2)
        await ws2.send_json({"type": "answer_text", "field_id": "name", "value": "x", "bogus": 1})
        assert (await until(ws2, "error"))[-1]["code"] == "INVALID_MESSAGE"
        await ws2.send_json({"type": "ping"})
        assert (await until(ws2, "pong"))[-1]["type"] == "pong"
        await ws2.close()

    async def test_audio_ws_disabled_option_rejected(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "teal"})
        fr = await until(ws, "error", "answer_rejected", "question")
        assert "answer_accepted" not in types(fr)
        await ws.close()

    def test_routes_pass_shared_pipeline_and_session_store(self, voice_app: _Env) -> None:
        from parrot_formdesigner.audio.session_store import AudioSessionStore

        env = voice_app
        audio = next(
            r.handler.__self__
            for r in env.app.router.routes()
            if r.resource is not None and r.resource.canonical.endswith("/audio/ws")
        )
        assert audio._pipeline is env.app["submission_pipeline"]  # AC9: one pipeline for HTTP and audio
        assert audio._blob_storage is env.blobs
        assert isinstance(audio._session_store, AudioSessionStore)
        assert audio._session_store.partial_store is env.partial_store
        assert audio._llm_client_getter.__self__ is env.app["form_api_handler"]

        bare = web.Application()
        setup_form_api(bare, AsyncMock(), transcriber=AsyncMock())
        audio2 = next(
            r.handler.__self__
            for r in bare.router.routes()
            if r.resource is not None and r.resource.canonical.endswith("/audio/ws")
        )
        assert audio2._session_store is None and audio2._pipeline is bare["submission_pipeline"]

    def test_routes_import_stays_light(self) -> None:
        import subprocess
        import sys

        code = (
            "import sys, parrot_formdesigner.api.routes; "
            "bad = [m for m in ('parrot.voice', 'parrot_formdesigner.audio.session_store', "
            "'parrot_formdesigner.api.audio_ws') if m in sys.modules]; "
            "sys.exit(1 if bad else 0)"
        )
        assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def _active_keys(env: _Env) -> list[str]:
    return [k for k in env.redis.data if k.startswith("parrot:audio:active:")]


def _snapshot_keys(env: _Env) -> list[str]:
    return [k for k in env.redis.data if k.startswith("parrot:audio:") and ":active:" not in k]


class TestAudioWsActiveMarker:
    """Ledger 4659f40427a4: the active-session marker never outlives the connection that holds it."""

    async def test_end_before_first_answer_releases_marker(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        assert _active_keys(env)
        await ws.send_json({"type": "end_session"})
        await until(ws, "session_ended")
        await asyncio.sleep(0.2)
        assert _active_keys(env) == []

    async def test_disconnect_keeps_snapshot_releases_marker(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        sid = (await start(ws, env))[0]["session_id"]
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        await ws.close()
        await asyncio.sleep(0.2)
        assert _snapshot_keys(env) and _active_keys(env) == []
        # resume re-claims the marker
        ws2 = await connect(client, env)
        await ws2.send_json(
            {
                "type": "start_session",
                "form_uid": str(env.form.form_uid),
                "protocol_version": 2,
                "resume_session_id": sid,
            }
        )
        await until(ws2, "question", "error")
        assert _active_keys(env)
        await ws2.close()

    async def test_stale_resume_releases_marker(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        sid = (await start(ws, env))[0]["session_id"]
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        await ws.close()
        await asyncio.sleep(0.2)
        env.form.version = "99.0"
        ws2 = await connect(client, env)
        await ws2.send_json(
            {
                "type": "start_session",
                "form_uid": str(env.form.form_uid),
                "protocol_version": 2,
                "resume_session_id": sid,
            }
        )
        frames = await until(ws2, "error")
        assert frames[-1]["code"] == "RESUME_STALE"
        await asyncio.sleep(0.1)
        assert _active_keys(env) == []
        await ws2.close()


class TestAudioWsSnapshotAfterSubmit:
    """Ledger d9981c44175f: a successful submit must not be followed by a RESUME_CONFLICT error."""

    async def test_no_error_frame_after_form_complete(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await _fill(ws, env)
        await ws.send_json({"type": "review_confirm", "confirmed": True})
        done = await until(ws, "form_complete", "error")
        assert done[-1]["type"] == "form_complete"
        trailing = await until(ws, "pong", "error", "_closed") if await _ping_ok(ws) else []
        assert not any(isinstance(m, dict) and m["type"] == "error" for m in trailing), trailing
        assert _snapshot_keys(env) == []


class TestAudioWsClientSubmit:
    """FEAT-656: submit_mode="client" — voice collects, the host submits; nothing is persisted."""

    async def test_audio_ws_client_submit(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env, submit_mode="client")
        await say(ws, env, "Ann", 0.95, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "red"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "agree", "value": True})
        await until(ws, "question")
        await ws.send_json({"type": "answer_text", "field_id": "secret", "value": "hunter2"})
        frames = await until(ws, "question", "review_start")
        if frames[-1]["type"] == "question":
            await ws.send_json({"type": "skip_question", "field_id": "comment"})
            await until(ws, "review_start")
        await ws.send_json({"type": "review_confirm", "confirmed": True})
        done = await until(ws, "answers_ready", "form_complete", "error")
        assert done[-1]["type"] == "answers_ready", done[-1]
        data = done[-1]["data"]
        assert data["name"]["answer"] == "Ann" and data["name"]["blob_ref"]  # spoken answer: envelope + recording
        assert data["secret"] == "hunter2"  # sensitive typed value stays plain
        assert not any(m["type"] == "form_complete" for m in done if isinstance(m, dict))
        env.app["submission_pipeline"].submit.assert_not_called()
        env.storage.store.assert_not_called()
        assert env.stored == []
        assert _snapshot_keys(env) == [] and _active_keys(env) == []

    async def test_answers_ready_clears_partial_mirror(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        sid = (await start(ws, env, submit_mode="client"))[0]["session_id"]
        await _fill(ws, env)
        uid = str(env.form.form_uid)
        assert await env.partial_store.get(uid, sid) is not None  # mirrored while answering
        await ws.send_json({"type": "review_confirm", "confirmed": True})
        done = await until(ws, "answers_ready", "error")
        assert done[-1]["type"] == "answers_ready"
        assert await env.partial_store.get(uid, sid) is None  # cleared like server mode after submit


async def _ping_ok(ws: Any) -> bool:
    if ws.closed:
        return False
    await ws.send_json({"type": "ping"})
    return True


class TestAudioWsEndAndStop:
    """Ledger f54f8e3bf8de: ending deletes recordings; a spoken STOP asks for confirmation first."""

    async def test_end_session_deletes_stored_recordings(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await say(ws, env, "Ann")
        for _ in range(50):
            if env.blobs.blobs:
                break
            await asyncio.sleep(0.05)
        assert env.blobs.blobs  # the spoken answer was recorded
        await ws.send_json({"type": "end_session"})
        await until(ws, "session_ended")
        await asyncio.sleep(0.2)
        assert env.blobs.blobs == {}

    async def test_spoken_stop_needs_confirmation(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        frames = await say(ws, env, "stop", 0.95, "confirm_request", "session_ended", "error")
        assert frames[-1]["type"] == "confirm_request"  # not ended yet
        frames = await say(ws, env, "no", 0.95, "question", "session_ended", "error")
        assert frames[-1]["type"] == "question"
        await say(ws, env, "stop", 0.95, "confirm_request")
        frames = await say(ws, env, "yes", 0.95, "session_ended", "error")
        assert frames[-1]["type"] == "session_ended"


class TestAudioWsPartialMirror:
    """Ledger 3c4b1a24a4d4: scalar answers are mirrored to /partial; sensitive ones never; cascade clears."""

    async def test_sensitive_never_mirrored_and_cleared_removed(self, aiohttp_client, voice_app: _Env) -> None:
        from parrot_formdesigner.audio.events import AnswerCleared

        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        sid = (await start(ws, env))[0]["session_id"]
        await _fill(ws, env)
        uid = str(env.form.form_uid)
        partial = await env.partial_store.get(uid, sid)
        assert partial is not None
        fields = {f.field_id: str(f.field_uid) for f in env.form.iter_fields_recursive()}
        assert fields["name"] in partial.data and fields["secret"] not in partial.data
        # a cascade-cleared answer (AnswerCleared outbound) is dropped from the partial too
        audio = next(
            r.handler.__self__
            for r in env.app.router.routes()
            if r.resource is not None and r.resource.canonical.endswith("/audio/ws")
        )
        ctx = SimpleNamespace(
            request={},
            form=env.form,
            partial_session_id=None,
            state=SimpleNamespace(session_id=sid),
            engine=SimpleNamespace(manifest=SimpleNamespace(questions=[])),
        )
        await audio._mirror_partial(ctx, AnswerCleared(field_id="name"))
        assert fields["name"] not in (await env.partial_store.get(uid, sid)).data
        await ws.close()


class TestAudioWsMinorHardening:
    """Review minors: a non-numeric protocol_version is INVALID_MESSAGE; _guarded never leaks exception text."""

    async def test_protocol_version_type_error(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid), "protocol_version": [2]})
        msg = await recv(ws)
        assert msg["type"] == "error" and msg["code"] == "INVALID_MESSAGE"

    async def test_guarded_sends_generic_message(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        audio = next(
            r.handler.__self__
            for r in env.app.router.routes()
            if r.resource is not None and r.resource.canonical.endswith("/audio/ws")
        )
        sent: list[tuple[str, str]] = []

        async def fake_send_error(ws: Any, code: str, message: str) -> None:
            sent.append((code, message))

        audio._send_error = fake_send_error

        async def boom() -> None:
            raise RuntimeError("secret-value-123")

        await audio._guarded(None, boom(), "AUDIO_ERROR")
        assert sent and "secret-value-123" not in sent[0][1]


class TestAudioWsStopDuringReview:
    """Round 2 #1: a spoken STOP in REVIEW is confirmable even though there is no cursor."""

    async def test_stop_in_review_no_returns_yes_ends(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await _fill(ws, env)
        frames = await say(ws, env, "stop", 0.95, "confirm_request", "session_ended", "error")
        assert frames[-1]["type"] == "confirm_request"
        frames = await say(ws, env, "no", 0.95, "review_prompt", "session_ended", "error")
        assert frames[-1]["type"] == "review_prompt"
        await say(ws, env, "stop", 0.95, "confirm_request", "session_ended", "error")
        frames = await say(ws, env, "yes", 0.95, "session_ended", "error")
        assert frames[-1]["type"] == "session_ended"


class TestAudioWsPartialSessionKey:
    """Round 2 #3: mirror, cascade-remove and submit cleanup all use the same partial-session key."""

    async def test_partial_empty_after_form_complete_with_navigator_session(
        self, aiohttp_client, voice_app: _Env
    ) -> None:
        env = voice_app

        @web.middleware
        async def _nav_session(request: web.Request, handler: Any) -> Any:
            request["session"] = {"id": "nav-1"}
            return await handler(request)

        env.app.middlewares.append(_nav_session)
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
        await until(ws, "question")
        uid = str(env.form.form_uid)
        assert (await env.partial_store.get(uid, "nav-1")).data  # mirrored under the navigator session id
        await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "red"})
        await until(ws, "question")
        await ws.send_json({"type": "answer_selection", "field_id": "agree", "value": True})
        await until(ws, "question")
        await ws.send_json({"type": "answer_text", "field_id": "secret", "value": "pw"})
        frames = await until(ws, "question", "review_start")
        if frames[-1]["type"] == "question":
            await ws.send_json({"type": "skip_question", "field_id": "comment"})
            await until(ws, "review_start")
        await ws.send_json({"type": "review_confirm", "confirmed": True})
        await until(ws, "form_complete", "error")
        assert await env.partial_store.get(uid, "nav-1") is None


class TestAudioWsConfirmPurpose:
    """Round 3 #2: confirm_request carries a purpose discriminator."""

    async def test_stop_confirm_has_purpose_stop_answer_confirm_default(self, aiohttp_client, voice_app: _Env) -> None:
        env = voice_app
        client = await aiohttp_client(env.app)
        ws = await connect(client, env)
        await start(ws, env)
        frames = await say(ws, env, "stop", 0.95, "confirm_request", "session_ended", "error")
        assert frames[-1]["type"] == "confirm_request" and frames[-1]["purpose"] == "stop"
        await say(ws, env, "no", 0.95, "question")
        frames = await say(ws, env, "Ann", 0.2, "confirm_request", "question", "error")
        assert frames[-1]["type"] == "confirm_request" and frames[-1]["purpose"] == "answer"
