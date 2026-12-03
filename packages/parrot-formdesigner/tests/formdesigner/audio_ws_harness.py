"""Shared harness for the audio WebSocket tests: fakes, the app environment and frame helpers.

Imported by the audio WS test modules so no test module imports from another one.
"""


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
from parrot_formdesigner.core.options import FieldOption
from parrot_formdesigner.core.resolution import resolve_rule_references
from parrot_formdesigner.core.schema import FormField, FormSchema, FormSection
from parrot_formdesigner.core.types import FieldType
from parrot_formdesigner.core.voice import VoiceFormConfig
from parrot_formdesigner.services.partial_saves import PartialSaveStore
from parrot_formdesigner.services.plausibility import PlausibilityBatch
from parrot_formdesigner.services.submissions import FormSubmissionStorage

_TENANT = "navigator"
WS_URL = "/api/v1/{tenant}/forms/{uid}/audio/ws"
_WAV = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 244


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _DictRedis:
    """Minimal async Redis stub: get / set(nx, ex) / setex / eval(CAS) / delete / expire / close."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.data[key] = value

    async def eval(self, script: str, numkeys: int, key: str, expected: str, new: str, ttl: int) -> int:
        """Emulates AudioSessionStore's compare-and-set script."""
        if self.data.get(key, "") == expected:
            self.data[key] = new
            return 1
        return 0

    async def delete(self, *keys: str) -> int:
        return sum(1 for k in keys if self.data.pop(k, None) is not None)

    async def expire(self, key: str, ttl: int) -> bool:
        return key in self.data

    async def close(self) -> None:
        return None


class _InMemoryPartialStore(PartialSaveStore):
    """PartialSaveStore whose ``_get_redis()`` returns a shared _DictRedis (pattern: test_partial_saves_integration)."""

    def __init__(self, redis: _DictRedis) -> None:
        super().__init__(ttl_seconds=3600)
        self._fake = redis

    async def _get_redis(self) -> Any:
        return self._fake


class FakeLLM:
    """Plausibility client: scripted verdicts per field, call counter, optional failure."""

    def __init__(self, low: tuple[str, ...] = (), exc: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.low = set(low)
        self.exc = exc

    async def ask(self, prompt: str, **kwargs: Any) -> Any:
        self.calls.append(prompt)
        if self.exc:
            raise self.exc
        items = [
            {
                "field_id": fid,
                "plausible": fid not in self.low,
                "confidence": 0.1 if fid in self.low else 0.95,
                "reason": "odd" if fid in self.low else "ok",
            }
            for fid in ("name", "color", "agree", "comment")
        ]
        batch = PlausibilityBatch.model_validate({"items": items})
        return type(
            "Msg",
            (),
            {"structured_output": batch, "output": batch, "model": "fake-model-1", "provider": "fake"},
        )()


class FakeSynth:
    """Deterministic TTS: bytes derived from the text; counts calls."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.config = MagicMock(mime_format="audio/wav")

    async def synthesize(self, text: str, language: str | None = None) -> Any:
        self.calls.append(text)
        return MagicMock(audio=b"TTS:" + text.encode()[:32])


class FakeBlobStorage:
    """In-memory AbstractBlobStorage stand-in (put/delete only)."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put(self, stream: Any, *, metadata: Any) -> str:
        data = b"".join([c async for c in stream])
        ref = f"mem://{metadata.blob_id}"
        self.blobs[ref] = data
        return ref

    async def delete(self, blob_ref: str) -> None:
        self.blobs.pop(blob_ref, None)


def _voice_form(**kwargs: Any) -> FormSchema:
    """Spec §4 fixture: SELECT (with a disabled option), BOOLEAN, TEXT with hint, PASSWORD, dependent TEXT."""
    form = FormSchema(
        form_id="voice-form",
        title="Voice Form",
        tenant=_TENANT,
        is_public=True,
        sections=[
            FormSection(
                section_id="s1",
                title="About you",
                fields=[
                    FormField(
                        field_id="name",
                        field_type=FieldType.TEXT,
                        label="What is your name?",
                        required=True,
                        hint="Your full name",
                    ),
                    FormField(
                        field_id="color",
                        field_type=FieldType.SELECT,
                        label="Favourite color",
                        required=True,
                        options=[
                            FieldOption(value="red", label="Red"),
                            FieldOption(value="green", label="Green"),
                            FieldOption(value="blue", label="Blue"),
                            FieldOption(value="teal", label="Teal", disabled=True),
                        ],
                    ),
                    FormField(field_id="agree", field_type=FieldType.BOOLEAN, label="Do you agree?", required=True),
                ],
            ),
            FormSection(
                section_id="s2",
                title="Details",
                fields=[
                    FormField(
                        field_id="secret", field_type=FieldType.PASSWORD, label="Pick a passphrase", required=True
                    ),
                    FormField(
                        field_id="comment",
                        field_type=FieldType.TEXT,
                        label="Any comment?",
                        required=False,
                        depends_on=DependencyRule(
                            conditions=[FieldCondition(field_id="agree", operator=ConditionOperator.EQ, value=True)],
                            effect="show",
                        ),
                    ),
                ],
            ),
        ],
        voice=VoiceFormConfig(),
        llm_validation=kwargs.pop("llm_validation", LLMValidationConfig(enabled=True)),
        **kwargs,
    )
    return resolve_rule_references(form)


class _Env:
    """Everything a test needs: app, form, fakes."""

    def __init__(self, form: FormSchema, llm: FakeLLM) -> None:
        self.form = form
        self.llm = llm
        self.redis = _DictRedis()
        self.partial_store = _InMemoryPartialStore(self.redis)
        self.blobs = FakeBlobStorage()
        self.synth = FakeSynth()
        self.stored: list[tuple[Any, ...]] = []
        self.transcripts: list[tuple[str, float]] = []
        self.storage = MagicMock(spec=FormSubmissionStorage)
        self.storage.store = AsyncMock(side_effect=self._store)
        self.transcriber = AsyncMock()
        self.transcriber.transcribe.side_effect = self._transcribe
        registry = AsyncMock()
        registry.get.return_value = form
        validator = AsyncMock()
        from parrot.voice.handler import AuthenticatedUser  # type: ignore[import-untyped]

        validator.validate.return_value = AuthenticatedUser(user_id="test-user", username="testuser")
        self.app = web.Application()
        setup_form_api(
            self.app,
            registry,
            client=llm,
            submission_storage=self.storage,
            blob_storage=self.blobs,
            partial_store=self.partial_store,
            synthesizer=self.synth,
            transcriber=self.transcriber,
            token_validator=validator,
        )
        pipeline = self.app["submission_pipeline"]
        pipeline.submit = AsyncMock(wraps=pipeline.submit)  # spy; the audio adapter holds this same instance

    async def _store(self, *args: Any, **kwargs: Any) -> str:
        self.stored.append((args, kwargs))
        return "sub-1"

    async def _transcribe(self, path: Any, language: str | None = None) -> Any:
        text, conf = self.transcripts.pop(0)
        return MagicMock(text=text, confidence=conf, language="en", duration_seconds=1.0)

    @property
    def url(self) -> str:
        return WS_URL.format(tenant=_TENANT, uid=self.form.form_uid)




# ---------------------------------------------------------------------------
# WS helpers
# ---------------------------------------------------------------------------


async def recv(ws: Any, timeout: float = 5.0) -> Any:
    msg = await asyncio.wait_for(ws.receive(), timeout)
    if msg.type == WSMsgType.TEXT:
        return json.loads(msg.data)
    if msg.type == WSMsgType.BINARY:
        return msg.data
    return {"type": "_closed", "ws_type": str(msg.type)}


async def until(ws: Any, *stop: str, limit: int = 60) -> list[Any]:
    """Collect frames (JSON dicts and raw bytes) up to and including the first message of a ``stop`` type."""
    out: list[Any] = []
    for _ in range(limit):
        m = await recv(ws)
        out.append(m)
        if isinstance(m, dict) and m.get("type") in stop:
            return out
    raise AssertionError(f"no {stop} in {[m.get('type') if isinstance(m, dict) else 'bin' for m in out]}")


def types(frames: list[Any]) -> list[str]:
    return [m["type"] if isinstance(m, dict) else "<bin>" for m in frames]


def jsons(frames: list[Any], t: str) -> list[dict]:
    return [m for m in frames if isinstance(m, dict) and m["type"] == t]


async def sync(ws: Any) -> list[Any]:
    """Barrier: ping and drain everything up to the pong (the engine answers frames in order)."""
    await ws.send_json({"type": "ping"})
    return await until(ws, "pong")


async def connect(client: Any, env: _Env) -> Any:
    return await client.ws_connect(env.url, protocols=["test-jwt-token"])


async def start(ws: Any, env: _Env, **extra: Any) -> list[Any]:
    await ws.send_json({"type": "start_session", "form_uid": str(env.form.form_uid), "protocol_version": 2, **extra})
    return await until(ws, "question", "error", "review_start")


async def say(ws: Any, env: _Env, text: str, conf: float = 0.95, *stop: str) -> list[Any]:
    env.transcripts.append((text, conf))
    await ws.send_bytes(_WAV)
    return await until(
        ws, *(stop or ("question", "review_start", "confirm_request", "answer_rejected", "error", "command_ack"))
    )


def _http_request(
    form_uid: str, body: dict | None = None, *, method: str = "POST", merge: bool = False, session_id: str = "http-sess"
) -> MagicMock:
    """Handler-level request double (the /partial and submit routes sit behind navigator-auth in production)."""
    req = MagicMock(spec=web.Request)
    req.match_info = {"form_uid": form_uid}
    req.method = method
    req.__contains__ = lambda self, key: key == "session"
    req.__getitem__ = lambda self, key: {"id": session_id} if key == "session" else None
    req.get = MagicMock(side_effect=lambda key, default=None: _TENANT if key == "tenant" else default)
    req.session = {"session": {"programs": [_TENANT]}}
    req.json = AsyncMock(return_value=body if body is not None else {})
    req.query = MagicMock()
    req.query.get = MagicMock(
        side_effect=lambda key, default="": "true" if merge and key == "merge_partials" else default
    )
    return req


async def _fill(ws: Any, env: _Env, *, agree: bool = True) -> list[Any]:
    """Answer name → color → agree → secret (→ comment skipped); returns frames up to ``review_start``."""
    await ws.send_json({"type": "answer_text", "field_id": "name", "value": "Ann"})
    await until(ws, "question")
    await ws.send_json({"type": "answer_selection", "field_id": "color", "value": "red"})
    await until(ws, "question")
    await ws.send_json({"type": "answer_selection", "field_id": "agree", "value": agree})
    await until(ws, "question")
    await ws.send_json({"type": "answer_text", "field_id": "secret", "value": "hunter2"})
    frames = await until(ws, "question", "review_start")
    if frames[-1]["type"] == "question":  # the optional, dependent "comment" field
        assert frames[-1]["field_id"] == "comment"
        await ws.send_json({"type": "skip_question", "field_id": "comment"})
        frames += await until(ws, "review_start")
    return frames
