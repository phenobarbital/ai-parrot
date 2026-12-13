"""HTTP handler for Lyria music generation."""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any

from aiohttp import web
from navigator.views import BaseView
from pydantic import ValidationError

from parrot.models.google import (
    LyriaAudioMimeType,
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    MusicGenerationRequest,
    MusicGenre,
    MusicMood,
)

if TYPE_CHECKING:
    # FEAT-523 (TASK-2846): type-check-only — core must not import a
    # provider module at module scope (AC-3); the real import is deferred
    # to LyriaMusicHandler.post().
    from parrot.clients.google import GoogleGenAIClient


class LyriaMusicHandler(BaseView):
    """REST handler for Google Lyria music generation.

    Supports both:
    - **Lyria 3.5 / Lyria 3 Pro / Lyria 3 Clip** via the Gemini Interactions API
      (full songs with vocals/lyrics, 30-second clips, multimodal reference images,
      multi-turn refinement, configurable MP3/WAV/Opus output).
    - **Lyria RealTime** (``lyria-realtime-exp``) via the Gemini Live Music WebSocket API
      (low-latency streaming WAV or buffered WAV download).

    Endpoints:
        POST /api/v1/google/generation/music — Generate music via Lyria.
        GET  /api/v1/google/generation/music — Catalog of models, genres, moods, scales, and schema.
    """

    _logger_name = "Parrot.LyriaMusicHandler"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger = logging.getLogger(self._logger_name)

    async def post(self) -> web.StreamResponse:
        """Generate music from a :class:`MusicGenerationRequest` payload.

        Control keys:
        - ``model``: Target Lyria model (default ``"lyria-3.5"``; also ``"lyria-3-pro-preview"``,
          ``"lyria-3-clip-preview"``, or ``"lyria-realtime-exp"``).
        - ``stream``: Stream audio chunks (default ``False`` for Interactions models, ``True``
          for RealTime models when omitted, or explicit boolean).
        - ``response_type``: ``"audio"`` (default) or ``"json"`` (returns metadata, lyrics,
          ``interaction_id``, and optional ``as_base64`` audio for Lyria 3 / 3.5).
        - ``as_base64``: Include base64 audio in JSON responses (default ``False``).
        """
        try:
            data: dict[str, Any] = await self.request.json()
        except Exception:
            return self.error("Invalid JSON body.", status=400)

        model = str(data.get("model") or LyriaModel.LYRIA_3_5.value)
        is_realtime = LyriaModel.is_realtime_model(model)
        stream_mode = bool(data.get("stream", is_realtime))
        response_type = str(data.get("response_type", "audio")).lower().strip()
        as_base64 = bool(data.get("as_base64", False))

        _control_keys = {"stream", "response_type", "as_base64"}
        model_data = {k: v for k, v in data.items() if k not in _control_keys}
        model_data["model"] = model

        try:
            req = MusicGenerationRequest(**model_data)
        except ValidationError as exc:
            return self.error(str(exc), status=400)

        # FEAT-523 (TASK-2846): lazy import — core must not import a
        # provider module at module scope (AC-3).
        from parrot.clients.google import GoogleGenAIClient

        client = GoogleGenAIClient(model=model)
        async with client:
            try:
                if is_realtime:
                    if stream_mode:
                        return await self._stream_realtime_music(client, req)
                    return await self._download_realtime_music(client, req)

                if response_type == "json":
                    return await self._generate_interactions_json(client, req, as_base64=as_base64)
                if stream_mode:
                    return await self._stream_interactions_music(client, req)
                return await self._download_interactions_music(client, req)
            except Exception as exc:
                self.logger.error("Music generation failed: %s", exc)
                return self.error(f"Music generation failed: {exc}", status=500)

    async def get(self) -> web.Response:
        """Return catalog of models, genres, moods, scales, parameter ranges, and JSON schema."""
        schema = MusicGenerationRequest.model_json_schema()
        props = schema["properties"]
        param_names = ("bpm", "temperature", "density", "brightness", "timeout")
        parameters = {
            name: {
                "min": props[name].get("minimum"),
                "max": props[name].get("maximum"),
                "default": props[name].get("default"),
            }
            for name in param_names
        }
        payload: dict[str, Any] = {
            "models": [m.value for m in LyriaModel],
            "default_model": LyriaModel.LYRIA_3_5.value,
            "genres": [g.value for g in MusicGenre],
            "moods": [m.value for m in MusicMood],
            "scales": [s.value for s in LyriaScale],
            "music_generation_modes": [m.value for m in LyriaMusicMode],
            "audio_mime_types": [mt.value for mt in LyriaAudioMimeType],
            "parameters": parameters,
            "schema": schema,
        }
        return self.json_response(payload)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _realtime_kwargs(req: MusicGenerationRequest) -> dict[str, Any]:
        """Build kwargs dict for ``GoogleGenAIClient.generate_music_stream``."""
        kwargs: dict[str, Any] = {
            "prompt": req.prompt,
            "genre": req.genre,
            "mood": req.mood,
            "bpm": req.bpm,
            "temperature": req.temperature,
            "density": req.density,
            "brightness": req.brightness,
            "timeout": req.timeout,
        }
        for field in (
            "weighted_prompts",
            "guidance",
            "top_k",
            "seed",
            "scale",
            "mute_bass",
            "mute_drums",
            "only_bass_and_drums",
            "music_generation_mode",
        ):
            val = getattr(req, field, None)
            if val is not None:
                kwargs[field] = val
        return kwargs

    @staticmethod
    def _interactions_kwargs(req: MusicGenerationRequest) -> dict[str, Any]:
        """Build kwargs dict for ``GoogleGenAIClient.generate_music`` (Interactions API)."""
        kwargs: dict[str, Any] = {
            "prompt": req.prompt,
            "model": req.model or LyriaModel.LYRIA_3_5.value,
            "genre": req.genre,
            "mood": req.mood,
            "bpm": req.bpm,
            "lyrics": req.lyrics,
            "instrumental": req.instrumental,
            "duration_hint": req.duration_hint,
            "timeline": req.timeline,
            "language": req.language,
            "negative_prompt": req.negative_prompt,
            "reference_images": req.reference_images,
            "audio_format": req.audio_format,
            "temperature": req.temperature,
            "seed": req.seed,
            "system_instruction": req.system_instruction,
            "previous_interaction_id": req.previous_interaction_id,
            "timeout": req.timeout,
        }
        return {k: v for k, v in kwargs.items() if v is not None}

    async def _stream_realtime_music(
        self, client: GoogleGenAIClient, req: MusicGenerationRequest
    ) -> web.StreamResponse:
        """Stream Lyria RealTime audio as chunked WAV with a valid RIFF/WAV header."""
        from parrot.clients.google.lyria import build_wav_header

        stream = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "audio/wav",
                "Transfer-Encoding": "chunked",
                "X-Lyria-Model": req.model or LyriaModel.LYRIA_REALTIME.value,
            },
        )
        await stream.prepare(self.request)
        await stream.write(build_wav_header())

        async for chunk in client.generate_music_stream(**self._realtime_kwargs(req)):
            await stream.write(chunk)

        await stream.write_eof()
        return stream

    async def _download_realtime_music(self, client: GoogleGenAIClient, req: MusicGenerationRequest) -> web.Response:
        """Buffer Lyria RealTime PCM audio, frame as WAV, and return with Content-Length."""
        from parrot.clients.google.lyria import pcm_to_wav_bytes

        audio_chunks: list[bytes] = []
        async for chunk in client.generate_music_stream(**self._realtime_kwargs(req)):
            audio_chunks.append(chunk)

        wav_bytes = pcm_to_wav_bytes(b"".join(audio_chunks))
        return web.Response(
            body=wav_bytes,
            content_type="audio/wav",
            headers={
                "Content-Length": str(len(wav_bytes)),
                "Content-Disposition": 'attachment; filename="music.wav"',
                "X-Lyria-Model": req.model or LyriaModel.LYRIA_REALTIME.value,
            },
        )

    async def _generate_interactions_json(
        self,
        client: GoogleGenAIClient,
        req: MusicGenerationRequest,
        *,
        as_base64: bool = False,
    ) -> web.Response:
        """Generate music via Lyria 3.5 / 3 Pro / 3 Clip and return structured JSON metadata."""
        msg = await client.generate_music(**self._interactions_kwargs(req), as_base64=as_base64)
        lyria_meta = (msg.metadata or {}).get("lyria", {})
        payload: dict[str, Any] = {
            "status": lyria_meta.get("status", "completed"),
            "model": msg.model,
            "interaction_id": lyria_meta.get("interaction_id"),
            "file_path": lyria_meta.get("file_path"),
            "audio_uri": lyria_meta.get("audio_uri"),
            "mime_type": lyria_meta.get("mime_type", "audio/mp3"),
            "size_bytes": lyria_meta.get("size_bytes", 0),
            "duration_seconds": lyria_meta.get("duration_seconds"),
            "lyrics": lyria_meta.get("lyrics"),
        }
        if as_base64 and isinstance(msg.data, dict):
            payload["audio_base64"] = msg.data.get("audio_base64")
        return self.json_response(payload)

    async def _download_interactions_music(
        self, client: GoogleGenAIClient, req: MusicGenerationRequest
    ) -> web.Response:
        """Generate music via Lyria 3.5 / 3 Pro / 3 Clip and return the binary audio payload."""
        from parrot.clients.google.lyria import AUDIO_EXTENSION_BY_MIME

        msg = await client.generate_music(**self._interactions_kwargs(req), save_to_disk=False, as_base64=True)
        lyria_meta = (msg.metadata or {}).get("lyria", {})
        mime_type = lyria_meta.get("mime_type") or "audio/mp3"
        b64_data = (msg.data or {}).get("audio_base64", "") if isinstance(msg.data, dict) else ""
        audio_bytes = base64.b64decode(b64_data) if b64_data else b""
        ext = AUDIO_EXTENSION_BY_MIME.get(mime_type.lower(), ".mp3")

        headers: dict[str, str] = {
            "Content-Length": str(len(audio_bytes)),
            "Content-Disposition": f'attachment; filename="music{ext}"',
            "X-Lyria-Model": msg.model,
        }
        if lyria_meta.get("interaction_id"):
            headers["X-Lyria-Interaction-Id"] = str(lyria_meta["interaction_id"])

        return web.Response(
            body=audio_bytes,
            content_type=mime_type,
            headers=headers,
        )

    async def _stream_interactions_music(
        self, client: GoogleGenAIClient, req: MusicGenerationRequest
    ) -> web.StreamResponse:
        """Stream audio chunks from Lyria 3.5 / 3 Pro / 3 Clip via Interactions SSE."""
        mime_type = req.audio_format.mime_type.value if req.audio_format and req.audio_format.mime_type else "audio/mp3"
        stream = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": mime_type,
                "Transfer-Encoding": "chunked",
                "X-Lyria-Model": req.model or LyriaModel.LYRIA_3_5.value,
            },
        )
        await stream.prepare(self.request)

        async for event in client.generate_music_interactions_stream(**self._interactions_kwargs(req)):
            if event.event_type == "error":
                raise RuntimeError(event.error or "Lyria Interactions streaming error")
            if event.event_type == "audio" and event.audio_bytes:
                await stream.write(event.audio_bytes)

        await stream.write_eof()
        return stream
