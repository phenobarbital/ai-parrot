"""``/ws/transcribe/{agent_id}`` — speech-to-text over a WebSocket (FEAT-941).

PCM16LE mono 16 kHz binary frames; the client's VAD closes each utterance with ``stop_recording``; one
``transcription`` frame per utterance, in arrival order. Transcription only — the agent is never called.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Tuple

from aiohttp import WSMsgType

from .agent_voice import (
    STTOptions,
    VoiceBackendUnavailable,
    VoiceOptionError,
    build_transcriber_config,
    resolve_stt_options,
)
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext

INPUT_SAMPLE_RATE: int = 16000
MIN_UTTERANCE_MS: int = 500


@dataclass
class _TranscribeState:
    """Per-connection state (private)."""

    transcriber: Any = None
    options: Optional[STTOptions] = None
    max_bytes: int = 0
    buffer: bytearray = field(default_factory=bytearray)
    utterance_id: int = 0
    recording: bool = False
    overflowed: bool = False
    queue: "asyncio.Queue[Tuple[int, bytes]]" = field(default_factory=asyncio.Queue)
    worker: Optional[asyncio.Task] = None


class TranscribeWSHandler(AuthenticatedVoiceWS):
    """GET /ws/transcribe/{agent_id} — transcription only; never calls the agent (protocol: spec §2)."""

    _logger_name: str = "Parrot.TranscribeWSHandler"

    async def serve(self, ctx: VoiceWSContext) -> None:
        """Message loop for the frames in spec §2.

        Args:
            ctx: Authenticated connection context supplied by the shared voice WebSocket base.
        """
        state = _TranscribeState()
        try:
            async for msg in ctx.ws:
                if msg.type == WSMsgType.BINARY:
                    await self._on_audio(ctx, state, msg.data)
                elif msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except (json.JSONDecodeError, TypeError):
                        await self.send_error(ctx.ws, "BAD_REQUEST", "Expected a JSON object.")
                        continue
                    if not isinstance(data, dict):
                        await self.send_error(ctx.ws, "BAD_REQUEST", "Expected a JSON object.")
                        continue

                    frame_type = data.get("type")
                    if frame_type == "ping":
                        await self._send_frame(ctx.ws, {"type": "pong"})
                    elif frame_type == "start_session":
                        await self._start_session(ctx, state, data)
                    elif frame_type == "start_recording":
                        if state.transcriber is None:
                            await self.send_error(ctx.ws, "SESSION_NOT_STARTED", "Start a session before recording.")
                        elif not state.recording:
                            self._open_utterance(state)
                    elif frame_type == "stop_recording":
                        if state.transcriber is None:
                            await self.send_error(ctx.ws, "SESSION_NOT_STARTED", "Start a session before recording.")
                        else:
                            await self._stop_utterance(ctx, state)
                    elif frame_type == "cancel_recording":
                        if state.transcriber is None:
                            await self.send_error(ctx.ws, "SESSION_NOT_STARTED", "Start a session before recording.")
                        else:
                            self._reset_utterance(state)
                    elif frame_type == "end_session":
                        await state.queue.join()
                        await self._send_frame(ctx.ws, {"type": "session_ended"})
                        return
                    else:
                        await self.send_error(ctx.ws, "BAD_REQUEST", "Unknown frame type.")
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
        finally:
            if state.worker is not None:
                state.worker.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await state.worker
            if state.transcriber is not None:
                with contextlib.suppress(Exception):
                    await state.transcriber.close()

    @staticmethod
    def pcm_to_wav(pcm: bytes, sample_rate: int = INPUT_SAMPLE_RATE) -> bytes:
        """Wrap PCM16LE mono in a WAV container (stdlib ``wave``).

        Args:
            pcm: Raw PCM16LE mono audio samples.
            sample_rate: Samples per second in the supplied PCM stream.

        Returns:
            A complete WAV file encoded as bytes.
        """
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm)
        return buffer.getvalue()

    async def _start_session(self, ctx: VoiceWSContext, state: _TranscribeState, data: dict) -> None:
        """Validate STT options, start the connection transcriber and its ordered worker.

        Args:
            ctx: Authenticated connection context.
            state: Mutable state for this connection.
            data: Client's ``start_session`` JSON frame.
        """
        if state.transcriber is not None:
            await self.send_error(ctx.ws, "BAD_REQUEST", "A transcription session is already started.")
            return

        try:
            options = resolve_stt_options(
                data.get("stt_backend"),
                data.get("stt_model"),
                data.get("language"),
            )
            config = build_transcriber_config(options)
            from parrot.voice.transcriber.transcriber import VoiceTranscriber

            transcriber = VoiceTranscriber(config)
        except VoiceOptionError as exc:
            await self.send_error(
                ctx.ws,
                "BAD_REQUEST",
                str(exc),
                field=exc.field,
                valid=list(exc.valid),
            )
            return
        except (VoiceBackendUnavailable, ImportError) as exc:
            await self.send_error(ctx.ws, "STT_UNAVAILABLE", str(exc))
            return

        state.transcriber = transcriber
        state.options = options
        state.max_bytes = config.max_audio_duration_seconds * INPUT_SAMPLE_RATE * 2
        state.worker = asyncio.create_task(self._worker(ctx, state))
        await self._send_frame(
            ctx.ws,
            {
                "type": "session_started",
                "session_id": ctx.session_id,
                "input_format": "audio/pcm;rate=16000",
                "stt_backend": config.backend.value,
                "stt_model": config.model,
                "language": options.language,
            },
        )

    async def _on_audio(self, ctx: VoiceWSContext, state: _TranscribeState, chunk: bytes) -> None:
        """Buffer one binary frame, opening an utterance where necessary.

        Args:
            ctx: Authenticated connection context.
            state: Mutable state for this connection.
            chunk: PCM16LE bytes received in a binary WebSocket frame.
        """
        if state.transcriber is None:
            await self.send_error(ctx.ws, "SESSION_NOT_STARTED", "Start a session before sending audio.")
            return
        if not state.recording:
            self._open_utterance(state)
        if state.overflowed:
            return

        state.buffer.extend(chunk)
        if len(state.buffer) > state.max_bytes:
            state.buffer.clear()
            state.overflowed = True
            await self.send_error(
                ctx.ws,
                "AUDIO_TOO_LONG",
                "Audio exceeds the configured maximum duration.",
                utterance_id=state.utterance_id,
            )

    async def _stop_utterance(self, ctx: VoiceWSContext, state: _TranscribeState) -> None:
        """Close an utterance, ignoring short audio or queuing it for transcription.

        Args:
            ctx: Authenticated connection context.
            state: Mutable state for this connection.
        """
        if not state.recording:
            return
        if state.overflowed:
            self._reset_utterance(state)
            return

        pcm = bytes(state.buffer)
        duration_ms = int(len(pcm) * 1000 / (2 * INPUT_SAMPLE_RATE))
        utterance_id = state.utterance_id
        self._reset_utterance(state)
        if duration_ms < MIN_UTTERANCE_MS:
            await self._send_frame(
                ctx.ws,
                {
                    "type": "recording_ignored",
                    "utterance_id": utterance_id,
                    "reason": "too_short",
                },
            )
            return
        state.queue.put_nowait((utterance_id, pcm))

    @staticmethod
    def _open_utterance(state: _TranscribeState) -> None:
        """Open the next utterance in a connection state.

        Args:
            state: Mutable state for this connection.
        """
        state.utterance_id += 1
        state.recording = True
        state.overflowed = False
        state.buffer.clear()

    @staticmethod
    def _reset_utterance(state: _TranscribeState) -> None:
        """Discard the current utterance buffer without changing its identifier.

        Args:
            state: Mutable state for this connection.
        """
        state.buffer.clear()
        state.recording = False
        state.overflowed = False

    async def _worker(self, ctx: VoiceWSContext, state: _TranscribeState) -> None:
        """Transcribe queued utterances one at a time, preserving arrival order.

        Args:
            ctx: Authenticated connection context.
            state: Mutable state for this connection.
        """
        while True:
            utterance_id, pcm = await state.queue.get()
            try:
                await self._transcribe_one(ctx, state, utterance_id, pcm)
            finally:
                state.queue.task_done()

    async def _transcribe_one(
        self,
        ctx: VoiceWSContext,
        state: _TranscribeState,
        utterance_id: int,
        pcm: bytes,
    ) -> None:
        """Write a temporary WAV, transcribe it and return the result frame.

        Args:
            ctx: Authenticated connection context.
            state: Mutable state for this connection.
            utterance_id: Identifier assigned when the utterance began.
            pcm: Complete PCM16LE mono utterance.
        """
        handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        handle.close()
        path = Path(handle.name)
        duration_ms = int(len(pcm) * 1000 / (2 * INPUT_SAMPLE_RATE))
        try:
            await asyncio.to_thread(path.write_bytes, self.pcm_to_wav(pcm))
            started = time.monotonic()
            kwargs = {"language": state.options.language} if state.options and state.options.language else {}
            result = await state.transcriber.transcribe_file(path, **kwargs)
            processing_ms = int((time.monotonic() - started) * 1000)
            await self._send_frame(
                ctx.ws,
                {
                    "type": "transcription",
                    "utterance_id": utterance_id,
                    "text": result.text,
                    "is_final": True,
                    "duration_ms": duration_ms,
                    "processing_ms": processing_ms,
                },
            )
            self.logger.debug(
                "Transcribed utterance %s (%s bytes, %s ms processing)",
                utterance_id,
                len(pcm),
                processing_ms,
            )
        except ImportError as exc:
            await self.send_error(ctx.ws, "STT_UNAVAILABLE", str(exc), utterance_id=utterance_id)
        except (RuntimeError, ValueError) as exc:
            await self.send_error(ctx.ws, "STT_FAILED", str(exc), utterance_id=utterance_id)
        except Exception as exc:  # noqa: BLE001 - a dead worker would stall the queue and hang end_session
            # Provider SDK errors may echo request data: report and log the type only.
            self.logger.warning("Transcription of utterance %s failed (%s)", utterance_id, type(exc).__name__)
            await self.send_error(ctx.ws, "STT_FAILED", "Transcription failed.", utterance_id=utterance_id)
        finally:
            # Synchronous on purpose: an await here could be cancelled and leave user audio on disk.
            path.unlink(missing_ok=True)  # noqa: ASYNC240
