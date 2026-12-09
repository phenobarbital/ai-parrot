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


def _speech_pieces(text: str, *, mid_line: bool = False) -> List[str]:
    """Return the unpacked speech pieces of ``text`` (the piece loop of ``split_speech_segments``, moved as is).

    Flattens markdown, splits on blank lines and sentence ends, cuts pieces longer than ``MAX_SEGMENT_CHARS`` at their
    last whitespace (hard cut when there is none) and drops pieces without a letter or digit.

    ``mid_line`` says ``text`` continues a line that began earlier (a streamed sentence chunk): line-anchored markdown
    (bullets, headings, quotes, tables) must not be recognised at its start, so it is flattened behind a sentinel.
    """
    pieces: List[str] = []
    plain = markdown_to_plain(text)
    if mid_line and text.strip():
        flattened = markdown_to_plain(_MID_LINE_SENTINEL + text)
        plain = flattened[len(_MID_LINE_SENTINEL) :] if flattened.startswith(_MID_LINE_SENTINEL) else plain
    for block in _BLANK_LINE_RE.split(plain):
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
    return [piece for piece in pieces if any(char.isalnum() for char in piece)]


def split_speech_segments(text: str) -> List[str]:
    """Flatten markdown and split text into bounded, non-empty speech segments.

    Sentence endings and blank lines start a new segment. Long segments split at their last whitespace before
    ``MAX_SEGMENT_CHARS``; a word longer than that limit is split at the limit itself. Pieces with no letter or digit
    are dropped, and a text yielding more than ``_MAX_SEGMENTS`` pieces has neighbours packed up to the length limit.
    """
    pieces = _speech_pieces(text)
    return _pack_segments(pieces) if len(pieces) > _MAX_SEGMENTS else pieces


MIN_STREAM_SEGMENT_CHARS: int = 40  # streamed mode joins shorter sentences to bound TTS calls (spec §2.2)
MAX_PENDING_CHARS: int = 2000  # raw chars buffered without a safe cut point before a forced cut
_TERMINATORS = ".!?…"
_MID_LINE_SENTINEL = "x "  # plain word: no markdown rule fires on it or on what follows a space


class SpeechSegmenter:
    """Incremental, chunking-independent segmentation for text that arrives in chunks (FEAT-997 §2.2).

    ``feed`` buffers raw markdown and returns the segments that became final: everything up to a *safe* cut point
    (the end of a blank line, or the whitespace after ``[.!?…]``, outside an open code fence, not on a pipe-table line
    and with no open inline construct) goes through ``_speech_pieces`` and the greedy short-piece joiner. No count
    packing. Past ``MAX_PENDING_CHARS`` with no safe cut point it force-cuts; that is the only case where
    chunking-independence may not hold. Without a forced cut, any chunking of ``text`` followed by ``flush`` yields
    exactly ``stream_speech_segments(text)``; every segment is at most ``MAX_SEGMENT_CHARS`` long.

    Whether a position is a safe cut point depends only on the text before it, so the scanner is a resumable state
    machine: each character is examined once and the cut points found do not depend on where chunks ended.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._held: str = ""  # a joined piece still shorter than MIN_STREAM_SEGMENT_CHARS
        self._mid_line: bool = False  # the buffer continues a line that began in an earlier unit
        self._reset_scan()

    # ------------------------------------------------------------------ public API
    def feed(self, chunk: str) -> List[str]:
        """Append ``chunk`` and return the newly final segments (possibly empty)."""
        self._buffer += chunk
        out: List[str] = []
        while True:
            cuts = self._scan()
            if cuts:
                start = 0
                for cut in cuts:
                    out += self._flatten_unit(self._buffer[start:cut], final=False)
                    start = cut
                self._buffer = self._buffer[start:]
                self._pos -= start
                self._loose, self._sentence, self._space = (
                    None if mark is None else mark - start for mark in (self._loose, self._sentence, self._space)
                )
            if len(self._buffer) <= MAX_PENDING_CHARS:
                return out
            forced = self._loose or self._sentence or self._space or MAX_PENDING_CHARS
            logger.debug("SpeechSegmenter forced cut at %d of %d buffered chars", forced, len(self._buffer))
            prefix, self._buffer = self._buffer[:forced], self._buffer[forced:]
            out += self._flatten_unit(prefix, final=False)
            self._reset_scan()

    def flush(self) -> List[str]:
        """Return the segments of the remaining buffer (held piece included) and reset."""
        rest, self._buffer = self._buffer, ""
        self._reset_scan()
        out = self._flatten_unit(rest, final=True)
        self._mid_line = False
        return out

    def _flatten_unit(self, unit: str, *, final: bool) -> List[str]:
        """Pieces of one unit, flattened with the line context it had in the full text, then joined."""
        pieces = _speech_pieces(unit, mid_line=self._mid_line)
        if unit:
            self._mid_line = not unit.endswith("\n")
        return self._join(pieces, final=final)

    # ------------------------------------------------------------------ scanner
    def _reset_scan(self) -> None:
        """Scanner state of a position at the start of a paragraph, outside any fence or inline construct."""
        self._pos = 0
        self._in_fence = False
        self._line_pending = True  # no non-space character seen yet on the current line
        self._line_table = False
        self._newlines = 0  # newlines in the current run of whitespace
        self._reset_inline()
        self._loose: Optional[int] = None  # last cut ignoring inline balance (fence / table rule applied)
        self._sentence: Optional[int] = None  # last whitespace after a terminator
        self._space: Optional[int] = None  # last whitespace

    def _reset_inline(self) -> None:
        self._code = False
        self._bracket = 0  # 1: inside ``[...``, 2: inside ``](...``
        self._tag = False
        self._emphasis: List[str] = []

    def _inline_closed(self) -> bool:
        return not (self._code or self._bracket or self._tag or self._emphasis)

    def _scan(self) -> List[int]:
        """Advance over the unscanned buffer; return the safe cut indices found (indices into the buffer).

        Stops early, resuming on the next call, where the next character decides the meaning of the current one.
        """
        buf = self._buffer
        size = len(buf)
        cuts: List[int] = []
        i = self._pos
        while i < size:
            ch = buf[i]
            if self._line_pending and not ch.isspace():
                if ch == "`":
                    if "```".startswith(buf[i:]):
                        break  # could still become a fence marker
                    if buf.startswith("```", i):
                        self._in_fence = not self._in_fence
                        self._line_pending = False
                        self._newlines = 0
                        i += 3
                        continue
                elif ch == "|":
                    self._line_table = True
                self._line_pending = False
            if ch.isspace():
                if ch == "\n":
                    self._newlines += 1
                self._space = i + 1
                sentence = i > 0 and buf[i - 1] in _TERMINATORS
                if sentence:
                    self._sentence = i + 1
                if not self._in_fence:
                    blank = ch == "\n" and self._newlines >= 2
                    if (blank or sentence) and not self._line_table:
                        self._loose = i + 1
                        if blank or self._inline_closed():
                            cuts.append(i + 1)
                            self._loose = self._sentence = self._space = None
                            if blank:
                                self._reset_inline()
                if ch == "\n":
                    self._line_pending = True
                    self._line_table = False
                    self._code = False  # code spans do not cross a line (as the markdown flattener sees them)
                i += 1
                continue
            self._newlines = 0
            if self._in_fence:
                i += 1
                continue
            step = self._inline(buf, i, size)
            if step == 0:
                break
            i += step
        self._pos = i
        return cuts

    def _inline(self, buf: str, i: int, size: int) -> int:
        """Apply the non-space character at ``i`` to the inline state; return the characters consumed (0: wait)."""
        ch = buf[i]
        if self._code:
            if ch == "`":
                self._code = False
            return 1
        if self._bracket == 2:
            if ch == ")":
                self._bracket = 0
            return 1
        if self._tag:
            if ch == ">":
                self._tag = False
            return 1
        if ch == "\\":
            if i + 1 >= size:
                return 0
            return 1 if buf[i + 1].isspace() else 2
        if ch == "`":
            self._code = True
        elif ch in "*_~":
            end = i
            while end < size and buf[end] == ch:
                end += 1
            if end == size:
                return 0
            if ch == "~" and end - i < 2:
                return end - i
            before = buf[i - 1] if i > 0 else " "
            after = buf[end]
            can_open = not after.isspace()
            can_close = not before.isspace()
            if ch == "_":  # intraword underscores (snake_case) are not emphasis
                can_open = can_open and not before.isalnum()
                can_close = can_close and not after.isalnum()
            if can_close and self._emphasis and self._emphasis[-1] == ch:
                self._emphasis.pop()
            elif can_open:
                self._emphasis.append(ch)
            return end - i
        elif ch == "[":
            self._bracket = self._bracket or 1
        elif ch == "]":
            if self._bracket == 1:
                if i + 1 >= size:
                    return 0
                if buf[i + 1] == "(":
                    self._bracket = 2
                    return 2
                self._bracket = 0
        elif ch == "<":
            if i + 1 >= size:
                return 0
            self._tag = buf[i + 1].isalpha() or buf[i + 1] in "/!"
        return 1

    # ------------------------------------------------------------------ joiner
    def _join(self, pieces: List[str], *, final: bool) -> List[str]:
        """Greedy joiner: hold pieces under MIN_STREAM_SEGMENT_CHARS; never exceed MAX_SEGMENT_CHARS."""
        out: List[str] = []
        for piece in pieces:
            if self._held:
                joined = f"{self._held} {piece}"
                if len(joined) > MAX_SEGMENT_CHARS:
                    out.append(self._held)
                    joined = piece
            else:
                joined = piece
            if len(joined) >= MIN_STREAM_SEGMENT_CHARS:
                out.append(joined)
                self._held = ""
            else:
                self._held = joined
        if final and self._held:
            out.append(self._held)
            self._held = ""
        return out


def stream_speech_segments(text: str) -> List[str]:
    """Reference segmentation of streamed mode: ``SpeechSegmenter().feed(text) + flush()``."""
    segmenter = SpeechSegmenter()
    return segmenter.feed(text) + segmenter.flush()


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
