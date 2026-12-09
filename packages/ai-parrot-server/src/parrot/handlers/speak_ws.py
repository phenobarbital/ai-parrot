"""``/ws/speak/{agent_id}`` — streamed narration over a WebSocket (FEAT-941).

Streams one ``speech_segment`` frame (subtitle text + audio) per sentence as soon as it is synthesized. One
narration in flight per connection: a new ``speak`` supersedes the running one; ``cancel`` stops it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Any, Dict, Optional, Tuple

from aiohttp import WSMsgType
from pydantic import ValidationError

from .agent_speak import SpeakRequest, resolve_tts_config, split_speech_segments, synthesize_segments
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext

_MSG_UNAVAILABLE: str = "Narration is not available."
_MSG_FAILED: str = "Narration failed."


class SpeakWSHandler(AuthenticatedVoiceWS):
    """GET /ws/speak/{agent_id} — streams ``speech_segment`` frames as ``synthesize_segments`` yields them."""

    _logger_name: str = "Parrot.SpeakWSHandler"

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Message loop for the frames in spec §2.

        Args:
            ctx: Authenticated connection context supplied by the shared voice WebSocket base.
        """
        running: Optional[Tuple[str, asyncio.Task]] = None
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

                frame_type = data.get("type")
                if frame_type == "ping":
                    await self._send_frame(ctx.ws, {"type": "pong"})
                elif frame_type == "cancel":
                    await self._stop(running)
                    running = None
                elif frame_type == "speak":
                    request_id, speak = await self._parse_speak(ctx, data)
                    if speak is None:
                        continue
                    await self._stop(running)
                    running = (request_id, asyncio.create_task(self._narrate(ctx, request_id, speak)))
                    # Let the task enter its ``try``: a task cancelled before its first step would never
                    # emit ``speech_cancelled``.
                    await asyncio.sleep(0)
                else:
                    await self.send_error(ctx.ws, "BAD_REQUEST", "Unknown frame type.")
        finally:
            await self._stop(running)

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
