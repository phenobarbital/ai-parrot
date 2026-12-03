"""Text-to-speech narration for agents (FEAT-941): ``POST /api/v1/agents/speak/{agent_id}``.

Text is split into speakable sentences, then synthesized one sentence at a time. The response pairs each sentence
with its audio so narration UIs can display a synchronized subtitle. ``/ws/speak`` reuses these pure components.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import traceback
import wave
from typing import TYPE_CHECKING, Any, AsyncIterator, List, Literal, Optional, Sequence, Tuple

from aiohttp import web
from navconfig.logging import logging
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from parrot.auth.agent_guard import AgentAccessDenied
from parrot.bots.agent import _SPEECH_TO_TTS_BACKEND
from parrot.outputs.formats.text import markdown_to_plain

from .agent_voice import _LANGUAGE_TAG_RE, VoiceBackendUnavailable, VoiceOptionError, _json_error

if TYPE_CHECKING:  # annotation only: the voice stack stays a lazy import at runtime
    from parrot.voice.tts.models import TTSConfig

MAX_SPEAK_CHARS: int = 5000
MAX_SEGMENT_CHARS: int = 400
TTS_BACKENDS: frozenset = frozenset({"google", "supertonic", "polly"})
_MAX_SEGMENTS: int = 60  # each segment is one TTS call; above this, short neighbours are packed together
_SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+")
_BLANK_LINE_RE = re.compile(r"\n\s*\n")
logger = logging.getLogger("Parrot.AgentSpeak")


class SpeakRequest(BaseModel):
    """Body of POST /api/v1/agents/speak/{agent_id} and a /ws/speak ``speak`` frame."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_SPEAK_CHARS)
    tts_backend: Optional[Literal["google", "supertonic", "polly"]] = None
    voice: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    language: Optional[str] = None
    audio_format: Optional[Literal["audio/wav", "audio/mpeg", "audio/ogg"]] = None

    @field_validator("language")
    @classmethod
    def _check_language(cls, value: Optional[str]) -> Optional[str]:
        """Reject values that are not language tags such as ``es`` or ``en-US``."""
        if value is not None and not _LANGUAGE_TAG_RE.match(value):
            raise ValueError("expected a language tag such as 'es' or 'en-US'")
        return value


class SpeechSegment(BaseModel):
    """One narrated sentence: its subtitle and encoded audio."""

    index: int
    text: str
    audio_base64: str
    audio_format: str
    duration_ms: Optional[int] = None


class SpeakResponse(BaseModel):
    """The full speakable text, the output format, and ordered segments."""

    text: str
    audio_format: str
    segments: List[SpeechSegment]


def split_speech_segments(text: str) -> List[str]:
    """Flatten markdown and split text into bounded, non-empty speech segments.

    Sentence endings and blank lines start a new segment. Long segments split at their last whitespace before
    ``MAX_SEGMENT_CHARS``; a word longer than that limit is split at the limit itself. Pieces with no letter or digit
    are dropped, and a text yielding more than ``_MAX_SEGMENTS`` pieces has neighbours packed up to the length limit.
    """
    pieces: List[str] = []
    for block in _BLANK_LINE_RE.split(markdown_to_plain(text)):
        for sentence in _SENTENCE_END_RE.split(block.strip()):
            current = " ".join(sentence.split())
            while len(current) > MAX_SEGMENT_CHARS:
                cut = current.rfind(" ", 0, MAX_SEGMENT_CHARS + 1)
                if cut <= 0:
                    cut = MAX_SEGMENT_CHARS
                head = current[:cut].strip()
                if head:
                    pieces.append(head)
                current = current[cut:].strip()
            if current:
                pieces.append(current)
    pieces = [piece for piece in pieces if any(char.isalnum() for char in piece)]
    return _pack_segments(pieces) if len(pieces) > _MAX_SEGMENTS else pieces


def _pack_segments(pieces: Sequence[str]) -> List[str]:
    """Join neighbouring pieces, in order, while the result stays within ``MAX_SEGMENT_CHARS``."""
    packed: List[str] = []
    for piece in pieces:
        if packed and len(packed[-1]) + 1 + len(piece) <= MAX_SEGMENT_CHARS:
            packed[-1] = f"{packed[-1]} {piece}"
        else:
            packed.append(piece)
    return packed


def resolve_tts_config(request: SpeakRequest, agent: Any) -> Tuple["TTSConfig", bool]:
    """Resolve request and agent voice options into a TTS configuration.

    Request options take priority over compatible agent defaults, then ``TTSConfig`` defaults. ``gemini`` and unknown
    agent backends map to Google TTS. The agent's voice applies only to its own backend (a ``gemini`` voice is a
    Google TTS voice). The accompanying flag indicates whether no request option overrode the agent.
    """
    from parrot.voice.tts.models import TTSConfig

    agent_speech = getattr(agent, "speech_backend", None)
    agent_backend = _SPEECH_TO_TTS_BACKEND.get(agent_speech or "", "google")
    backend = request.tts_backend or agent_backend
    if backend not in TTS_BACKENDS:
        raise VoiceOptionError("tts_backend", f"Unknown tts_backend '{str(backend)[:64]}'.", sorted(TTS_BACKENDS))

    kwargs: dict = {"backend": backend}
    voice = request.voice
    known_agent_backend = agent_speech == "gemini" or agent_speech in _SPEECH_TO_TTS_BACKEND
    if voice is None and known_agent_backend and backend == agent_backend:
        voice = getattr(agent, "speech_voice", None)
    language = request.language or getattr(agent, "speech_language", None)
    mime_format = request.audio_format or getattr(agent, "speech_format", None)
    if voice:
        kwargs["voice"] = voice
    if language:
        kwargs["language"] = language
    if mime_format:
        kwargs["mime_format"] = mime_format

    is_agent_default = all(
        value is None for value in (request.tts_backend, request.voice, request.language, request.audio_format)
    )
    return TTSConfig(**kwargs), is_agent_default


def _duration_ms(audio: bytes, mime_format: str, duration_s: Optional[float]) -> Optional[int]:
    """Return backend duration or derive it from a WAV header when possible."""
    if duration_s is not None:
        return round(duration_s * 1000)
    if mime_format != "audio/wav":
        return None
    try:
        with wave.open(io.BytesIO(audio)) as wav:
            rate = wav.getframerate()
            return round(wav.getnframes() / rate * 1000) if rate else None
    except (wave.Error, EOFError):
        return None


async def synthesize_segments(
    texts: Sequence[str], config: "TTSConfig", *, shared: bool, language: Optional[str] = None
) -> AsyncIterator[SpeechSegment]:
    """Yield ordered speech segments sequentially, closing only ephemeral synthesizers."""
    from parrot.voice.tts.synthesizer import VoiceSynthesizer, get_shared_synthesizer

    synthesizer = await get_shared_synthesizer(config) if shared else VoiceSynthesizer(config)
    try:
        for index, text in enumerate(texts):
            result = await synthesizer.synthesize(text, language=language)
            if not result.audio:
                raise RuntimeError("The text-to-speech backend returned no audio.")
            yield SpeechSegment(
                index=index,
                text=text,
                audio_base64=base64.b64encode(result.audio).decode("ascii"),
                audio_format=result.mime_format,
                duration_ms=_duration_ms(result.audio, result.mime_format, result.duration_s),
            )
    finally:
        if not shared:
            with contextlib.suppress(Exception):
                await synthesizer.close()


async def _speak(request: web.Request) -> web.Response:
    """Validate, resolve an agent, narrate text, and return ``SpeakResponse``."""
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        raise _json_error(web.HTTPBadRequest, "Invalid JSON request body.") from None

    try:
        speak_request = SpeakRequest.model_validate(body)
    except ValidationError as exc:
        first_error = exc.errors()[0]
        location = first_error["loc"]
        field = location[0] if location else "body"
        raise _json_error(web.HTTPBadRequest, first_error["msg"], field=field) from None

    manager = request.app.get("bot_manager")
    if manager is None:
        raise _json_error(web.HTTPServiceUnavailable, "The bot manager is unavailable.")
    try:
        agent = await manager.get_bot(request.match_info["agent_id"], request=request)
    except AgentAccessDenied as exc:
        raise _json_error(web.HTTPForbidden, str(exc)) from None
    if agent is None:
        raise _json_error(web.HTTPNotFound, "Agent not found.")

    try:
        config, shared = resolve_tts_config(speak_request, agent)
        texts = split_speech_segments(speak_request.text)
        if not texts:
            raise VoiceOptionError("text", "Text contains no speakable content.")
        segments = [
            segment
            async for segment in synthesize_segments(texts, config, shared=shared, language=speak_request.language)
        ]
    except VoiceOptionError as exc:
        extra: dict[str, Any] = {"field": exc.field}
        if exc.valid:
            extra["valid"] = list(exc.valid)
        raise _json_error(web.HTTPBadRequest, str(exc), **extra) from None
    except ValueError as exc:
        logger.warning("Narration rejected (%s)", type(exc).__name__)
        raise _json_error(web.HTTPBadRequest, str(exc)) from None
    except (ImportError, VoiceBackendUnavailable) as exc:
        logger.warning("Narration unavailable (%s)", type(exc).__name__)
        raise _json_error(web.HTTPServiceUnavailable, str(exc)) from None
    except RuntimeError as exc:
        logger.warning("Narration failed (%s)", type(exc).__name__)
        raise _json_error(web.HTTPBadGateway, str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - provider SDK errors are a backend failure (502), not a server bug
        # Such errors may echo the narrated text: log the type and the call frames, never the message.
        frames = "".join(traceback.format_tb(exc.__traceback__))
        logger.warning("Narration failed (%s)\n%s", type(exc).__name__, frames)
        raise _json_error(web.HTTPBadGateway, "Narration failed.") from None

    response = SpeakResponse(
        text=" ".join(segment.text for segment in segments),
        audio_format=segments[0].audio_format,
        segments=segments,
    )
    logger.debug("Narrated %d segment(s), %d character(s).", len(segments), len(response.text))
    return web.json_response(response.model_dump())


@is_authenticated()
@user_session()
class AgentSpeak(BaseView):
    """POST /api/v1/agents/speak/{agent_id} — narrate text with an agent voice."""

    async def post(self) -> web.Response:
        """Return ``SpeakResponse`` as JSON."""
        return await _speak(self.request)
