"""``/ws/speak/{agent_id}`` — streamed narration over a WebSocket (FEAT-941).

Streams one ``speech_segment`` frame (subtitle text + audio) per sentence as soon as it is synthesized. One
narration in flight per connection: a new ``speak`` supersedes the running one; ``cancel`` stops it.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import contextlib
import json
import uuid
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from aiohttp import WSMsgType
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent_speak import (
    MAX_SPEAK_CHARS,
    SpeakRequest,
    SpeechSegment,
    SpeechSegmenter,
    _duration_ms,
    resolve_tts_config,
    split_speech_segments,
    synthesize_segments,
)
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext

_MSG_UNAVAILABLE: str = "Narration is not available."
_MSG_FAILED: str = "Narration failed."


MAX_APPEND_CHARS: int = 4000
MAX_STREAM_CHARS: int = 20000
MAX_STREAM_SEGMENTS: int = 120
STREAM_SYNTH_LOOKAHEAD: int = 2
STREAM_IDLE_TIMEOUT_S: float = 180.0
_RECENTLY_CLOSED: int = 16


class SpeakStreamOpen(SpeakRequest):
    """``speak`` frame with ``stream: true``; ``text`` is an optional first chunk."""

    text: str = Field(default="", max_length=MAX_SPEAK_CHARS)


class SpeakAppend(BaseModel):
    """``speak_append`` body (minus type/request_id): ``text`` 1..MAX_APPEND_CHARS."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_APPEND_CHARS)


class _StreamedNarration:
    """Text intake of one streamed narration (FEAT-997 §2): segmenter, FIFO of ready segments, char and segment
    budgets (overflow dropped and remembered as ``truncated``), monotonic ``last_intake`` with an idle watchdog
    independent of reads, and an ended flag. ``append``/``end`` never await TTS."""

    def __init__(self, request_id: str, logger: Any) -> None:
        self.request_id = request_id
        self.truncated: bool = False
        self._logger = logger
        self._segmenter = SpeechSegmenter()
        self._loop = asyncio.get_running_loop()
        self._ready: Deque[str] = deque()
        self._wake = asyncio.Event()
        self._chars = 0  # accepted raw characters
        self._produced = 0  # segments queued so far (one TTS call each)
        self._ended = False
        self._closed = False
        self.last_intake: float = self._loop.time()
        self._watchdog: Optional[asyncio.TimerHandle] = None
        self._arm_watchdog()

    @property
    def ended(self) -> bool:
        """Whether the intake is closed (``end`` called, or the idle watchdog fired)."""
        return self._ended

    def append(self, text: str) -> None:
        """Feed text; queue newly final segments; wake the narrator."""
        if self._ended or self._closed:
            return
        self.last_intake = self._loop.time()
        self._arm_watchdog()
        room = MAX_STREAM_CHARS - self._chars
        if len(text) > room:
            if not self.truncated:
                self._logger.info(
                    "Narration %r reached the %d-char cap; the rest is dropped", self.request_id, MAX_STREAM_CHARS
                )
            self.truncated = True
            text = text[: max(room, 0)]
        self._chars += len(text)
        if text:
            self._push(self._segmenter.feed(text))

    def end(self) -> None:
        """Flush the segmenter into the queue and mark the intake closed."""
        if self._ended:
            return
        if not self._closed:
            self._push(self._segmenter.flush())
        self._ended = True
        self._cancel_watchdog()
        self._wake.set()

    async def next_text(self) -> Optional[str]:
        """Next ready segment; ``None`` once ended and drained (the watchdog may have ended it)."""
        while not self._ready:
            if self._ended:
                return None
            self._wake.clear()
            await self._wake.wait()
        return self._ready.popleft()

    def close(self) -> None:
        """Cancel the idle watchdog (narration finished or cancelled)."""
        self._closed = True
        self._cancel_watchdog()

    def _push(self, segments: List[str]) -> None:
        """Queue ``segments`` within the per-narration segment budget; the overflow is dropped."""
        for segment in segments:
            if self._produced >= MAX_STREAM_SEGMENTS:
                if not self.truncated:
                    self._logger.info(
                        "Narration %r reached the %d-segment budget; the rest is dropped",
                        self.request_id,
                        MAX_STREAM_SEGMENTS,
                    )
                self.truncated = True
                break
            self._produced += 1
            self._ready.append(segment)
        if segments:
            self._wake.set()

    def _arm_watchdog(self) -> None:
        """(Re)schedule the idle watchdog; independent of whether the narrator is reading."""
        self._cancel_watchdog()
        self._watchdog = self._loop.call_later(STREAM_IDLE_TIMEOUT_S, self._on_idle)

    def _cancel_watchdog(self) -> None:
        if self._watchdog is not None:
            self._watchdog.cancel()
            self._watchdog = None

    def _on_idle(self) -> None:
        """No accepted intake for ``STREAM_IDLE_TIMEOUT_S``: behave exactly as ``speak_end``."""
        self._watchdog = None
        self.end()


class SpeakWSHandler(AuthenticatedVoiceWS):
    """GET /ws/speak/{agent_id} — streams ``speech_segment`` frames as ``synthesize_segments`` yields them."""

    _logger_name: str = "Parrot.SpeakWSHandler"

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Message loop for the frames in spec §2.

        Args:
            ctx: Authenticated connection context supplied by the shared voice WebSocket base.
        """
        running: Optional[Tuple[str, asyncio.Task]] = None
        intake: Optional[_StreamedNarration] = None  # set while ``running`` is a streamed narration
        recently_closed: "collections.deque[str]" = collections.deque(maxlen=_RECENTLY_CLOSED)
        try:
            async for msg in ctx.ws:
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except (ValueError, TypeError):
                    data = None
                if not isinstance(data, dict):
                    await self.send_error(ctx.ws, "BAD_REQUEST", "Expected a JSON object.")
                    continue

                if intake is not None and running is not None and running[1].done():
                    # A streamed narration that ended on its own (completed, errored): late frames for it are ignored.
                    recently_closed.append(running[0])
                    running, intake = None, None

                frame_type = data.get("type")
                if frame_type == "ping":
                    await self._send_frame(ctx.ws, {"type": "pong"})
                elif frame_type == "cancel":
                    await self._stop(running)
                    if intake is not None and running is not None:
                        recently_closed.append(running[0])
                    running, intake = None, None
                elif frame_type == "speak":
                    streamed = False
                    if "stream" in data:
                        stream = data.pop("stream")
                        if not isinstance(stream, bool):
                            await self._send_request_error(ctx, data, "stream", "Expected a boolean.")
                            continue
                        streamed = stream
                    if streamed:
                        if data.get("request_id") is None:
                            await self._send_request_error(
                                ctx, data, "request_id", "request_id is required for a streamed narration."
                            )
                            continue
                        request_id, open_frame = await self._parse_stream_open(ctx, data)
                        if open_frame is None:
                            continue
                        await self._stop(running)
                        if intake is not None and running is not None:
                            recently_closed.append(running[0])
                        intake = _StreamedNarration(request_id, self.logger)
                        if open_frame.text:
                            intake.append(open_frame.text)
                        running = (
                            request_id,
                            asyncio.create_task(self._narrate_stream(ctx, request_id, open_frame, intake)),
                        )
                    else:
                        request_id, speak = await self._parse_speak(ctx, data)
                        if speak is None:
                            continue
                        await self._stop(running)
                        if intake is not None and running is not None:
                            recently_closed.append(running[0])
                        intake = None
                        running = (request_id, asyncio.create_task(self._narrate(ctx, request_id, speak)))
                    # Let the task enter its ``try``: a task cancelled before its first step would never
                    # emit ``speech_cancelled``.
                    await asyncio.sleep(0)
                elif frame_type in ("speak_append", "speak_end"):
                    raw_id = data.get("request_id")
                    target = str(raw_id)[:64] if raw_id is not None else None
                    if intake is not None and running is not None and target == running[0]:
                        if frame_type == "speak_end":
                            intake.end()
                        else:
                            append = await self._parse_append(ctx, data, target)
                            if append is not None:
                                intake.append(append.text)
                    elif target is None or target not in recently_closed:
                        await self._send_request_error(
                            ctx, data, "request_id", "No open streamed narration with this request_id."
                        )
                else:
                    await self.send_error(ctx.ws, "BAD_REQUEST", "Unknown frame type.")
        finally:
            await self._stop(running)

    async def _send_request_error(self, ctx: VoiceWSContext, data: Dict[str, Any], field: str, message: str) -> None:
        """Send a per-request ``BAD_REQUEST`` for ``field``, echoing the frame's ``request_id`` when it has one."""
        extra: Dict[str, Any] = {"field": field}
        if data.get("request_id") is not None:
            extra["request_id"] = str(data["request_id"])[:64]
        await self.send_error(ctx.ws, "BAD_REQUEST", message, **extra)

    async def _parse_stream_open(
        self, ctx: VoiceWSContext, data: Dict[str, Any]
    ) -> Tuple[str, Optional[SpeakStreamOpen]]:
        """Validate a ``speak`` frame with ``stream: true`` (its ``stream`` key already removed).

        Returns:
            The request id and the validated open frame, or ``None`` after an error frame was sent.
        """
        request_id = str(data["request_id"])[:64]
        body = {key: value for key, value in data.items() if key not in ("type", "request_id")}
        try:
            return request_id, SpeakStreamOpen.model_validate(body)
        except ValidationError as exc:
            first_error = exc.errors()[0]
            location = first_error["loc"]
            await self.send_error(
                ctx.ws,
                "BAD_REQUEST",
                first_error["msg"],
                request_id=request_id,
                field=location[0] if location else "body",
            )
            return request_id, None

    async def _parse_append(self, ctx: VoiceWSContext, data: Dict[str, Any], request_id: str) -> Optional[SpeakAppend]:
        """Validate a ``speak_append`` frame; a bad one is reported without closing the narration."""
        body = {key: value for key, value in data.items() if key not in ("type", "request_id")}
        try:
            return SpeakAppend.model_validate(body)
        except ValidationError as exc:
            first_error = exc.errors()[0]
            location = first_error["loc"]
            await self.send_error(
                ctx.ws,
                "BAD_REQUEST",
                first_error["msg"],
                request_id=request_id,
                field=location[0] if location else "text",
            )
            return None

    async def _parse_speak(self, ctx: VoiceWSContext, data: Dict[str, Any]) -> Tuple[str, Optional[SpeakRequest]]:
        """Validate a ``speak`` frame, reporting a per-request error when it is invalid.

        Args:
            ctx: Authenticated connection context.
            data: The decoded ``speak`` frame.

        Returns:
            The request id and the validated request, or ``None`` after an error frame was sent.
        """
        client_id = data.get("request_id")
        request_id = str(client_id)[:64] if client_id is not None else uuid.uuid4().hex
        body = {key: value for key, value in data.items() if key not in ("type", "request_id")}
        try:
            return request_id, SpeakRequest.model_validate(body)
        except ValidationError as exc:
            first_error = exc.errors()[0]
            location = first_error["loc"]
            await self.send_error(
                ctx.ws,
                "BAD_REQUEST",
                first_error["msg"],
                request_id=request_id,
                field=location[0] if location else "body",
            )
            return request_id, None

    async def _stop(self, running: Optional[Tuple[str, asyncio.Task]]) -> None:
        """Cancel the running narration (if any) and wait for it to emit ``speech_cancelled``.

        Args:
            running: Request id and task of the narration in flight, or ``None``.
        """
        if running is None or running[1].done():
            return
        running[1].cancel()
        # ``wait``, not ``await task``: suppressing CancelledError would also swallow our own cancellation.
        await asyncio.wait([running[1]])

    async def _send_narration_error(self, ctx: VoiceWSContext, request_id: str, exc: Exception) -> None:
        """Report a failed narration with today's codes and fixed messages; never sends or logs ``str(exc)``.

        Args:
            ctx: Authenticated connection context.
            request_id: Identifier of the failed narration.
            exc: The exception that ended it (not ``CancelledError``).
        """
        if isinstance(exc, VoiceOptionError):
            await self.send_error(
                ctx.ws, "BAD_REQUEST", str(exc), request_id=request_id, field=exc.field, valid=list(exc.valid)
            )
            return
        # Provider SDK errors may echo the narrated text or provider details: report and log the type only.
        if isinstance(exc, (ImportError, VoiceBackendUnavailable)):
            self.logger.warning("Narration %r unavailable (%s)", request_id, type(exc).__name__)
            await self.send_error(ctx.ws, "TTS_UNAVAILABLE", _MSG_UNAVAILABLE, request_id=request_id)
            return
        self.logger.warning("Narration %r failed (%s)", request_id, type(exc).__name__)
        await self.send_error(ctx.ws, "TTS_FAILED", _MSG_FAILED, request_id=request_id)

    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:
        """Synthesize ``speak`` sentence by sentence, streaming each segment; errors stay per request.

        Args:
            ctx: Authenticated connection context.
            request_id: Identifier echoed on every frame of this narration.
            speak: Validated narration request.
        """
        try:
            config, shared = resolve_tts_config(speak, ctx.agent)
            texts = split_speech_segments(speak.text)
            if not texts:
                await self.send_error(
                    ctx.ws,
                    "BAD_REQUEST",
                    "Text contains no speakable content.",
                    request_id=request_id,
                    field="text",
                )
                return
            count = 0
            generator = synthesize_segments(texts, config, shared=shared, language=speak.language)
            async with contextlib.aclosing(generator) as segments:
                async for segment in segments:
                    await self._send_frame(
                        ctx.ws, {"type": "speech_segment", "request_id": request_id, **segment.model_dump()}
                    )
                    count += 1
            await self._send_frame(ctx.ws, {"type": "speech_complete", "request_id": request_id, "segments": count})
        except asyncio.CancelledError:
            await self._send_frame(ctx.ws, {"type": "speech_cancelled", "request_id": request_id})
            raise
        except Exception as exc:  # noqa: BLE001 - the client must always learn that its narration ended
            await self._send_narration_error(ctx, request_id, exc)

    async def _narrate_stream(
        self, ctx: VoiceWSContext, request_id: str, speak: SpeakStreamOpen, intake: _StreamedNarration
    ) -> None:
        """Synthesize ``intake`` segments keeping ``started - emitted < STREAM_SYNTH_LOOKAHEAD``.

        ``speech_segment`` frames go out in index order; the window counts results that completed but were not sent
        yet, so a blocked head never lets more than ``STREAM_SYNTH_LOOKAHEAD`` calls pile up. ``speech_complete``
        carries ``truncated: true`` when text or segments were dropped. Cancellation cancels the TTS tasks, starts no
        new call and sends ``speech_cancelled`` (a call already running in a worker thread may finish; its result is
        dropped). Errors use the fixed messages of ``_send_narration_error``; ephemeral synthesizers are closed.

        Args:
            ctx: Authenticated connection context.
            request_id: Identifier echoed on every frame of this narration.
            speak: Validated opening frame (voice options).
            intake: Text intake fed by the socket loop.
        """
        pending: "collections.deque[Tuple[str, asyncio.Task]]" = collections.deque()
        next_task: Optional[asyncio.Task] = None
        synthesizer = None
        shared = True
        try:
            config, shared = resolve_tts_config(speak, ctx.agent)
            from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer

            synthesizer = await get_shared_synthesizer(config) if shared else VoiceSynthesizer(config)

            async def _synth(text: str) -> Any:
                result = await synthesizer.synthesize(text, language=speak.language)
                if not result.audio:
                    raise RuntimeError("The text-to-speech backend returned no audio.")
                return result

            count = 0
            intake_done = False
            while True:
                if next_task is None and not intake_done and len(pending) < STREAM_SYNTH_LOOKAHEAD:
                    next_task = asyncio.ensure_future(intake.next_text())
                waiting: set = set()
                if pending:
                    waiting.add(pending[0][1])
                if next_task is not None:
                    waiting.add(next_task)
                if not waiting:
                    break
                await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                if next_task is not None and next_task.done():
                    text = next_task.result()
                    next_task = None
                    if text is None:
                        intake_done = True
                    else:
                        pending.append((text, asyncio.ensure_future(_synth(text))))
                    continue
                text, head = pending[0]
                result = head.result()
                segment = SpeechSegment(
                    index=count,
                    text=text,
                    audio_base64=base64.b64encode(result.audio).decode("ascii"),
                    audio_format=result.mime_format,
                    duration_ms=_duration_ms(result.audio, result.mime_format, result.duration_s),
                )
                await self._send_frame(
                    ctx.ws, {"type": "speech_segment", "request_id": request_id, **segment.model_dump()}
                )
                pending.popleft()
                count += 1
            if count == 0:
                await self.send_error(
                    ctx.ws, "BAD_REQUEST", "Text contains no speakable content.", request_id=request_id, field="text"
                )
                return
            complete: Dict[str, Any] = {"type": "speech_complete", "request_id": request_id, "segments": count}
            if intake.truncated:
                complete["truncated"] = True
            await self._send_frame(ctx.ws, complete)
        except asyncio.CancelledError:
            await self._send_frame(ctx.ws, {"type": "speech_cancelled", "request_id": request_id})
            raise
        except Exception as exc:  # noqa: BLE001 - the client must always learn that its narration ended
            await self._send_narration_error(ctx, request_id, exc)
        finally:
            intake.close()
            leftovers = [task for _, task in pending] + ([next_task] if next_task is not None else [])
            for task in leftovers:
                task.cancel()
            if leftovers:
                await asyncio.wait(leftovers)
                for task in leftovers:
                    if not task.cancelled():
                        task.exception()  # retrieved on purpose: never logged, it may carry provider text
            if synthesizer is not None and not shared:
                with contextlib.suppress(Exception):
                    await synthesizer.close()
