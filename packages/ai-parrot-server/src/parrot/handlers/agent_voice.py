"""HTTP handler for voice agent interaction (FEAT-231).

``AgentVoiceTalk`` is a thin REST subclass of :class:`AgentTalk` that adds a
voice I/O adapter around the **unchanged** text dispatch:

    audio note  ──STT──▶  query: str  ──bot.ask()──▶  AIMessage
                                                          │
    audio + content  ◀──TTS──  AIMessage.response  ◀──────┘

It inherits agent resolution, PBAC, HITL, auth envelopes, session handling and
output negotiation from :class:`AgentTalk`, mirroring the existing
``InfographicTalk(AgentTalk)`` precedent, and overrides only the two voice
seams:

1. **Inbound (STT).** ``handle_upload`` is overridden: after the inherited
   multipart parse, an audio attachment (if present) is transcribed via a
   lazily-imported :class:`VoiceTranscriber` and the transcript is injected as
   ``data['query']`` so the inherited ``post()`` text path runs unchanged.
2. **Outbound (TTS).** ``post`` is overridden to wrap ``super().post()``: when
   the request carried voice input, ``AIMessage.response`` (str only) is
   synthesized via a lazily-imported :class:`VoiceSynthesizer` and
   ``audio_base64`` + ``audio_format`` are attached to the inherited JSON
   envelope. ``output`` / ``data`` / ``media`` stay in ``content`` and never
   pass through the synthesizer.

The voice stack (``parrot.voice.*``, shipped by ``ai-parrot-integrations``) is
imported **lazily inside the voice code path** so server boot never hard-requires
the satellite distribution. TTS failures degrade gracefully to text-only.

Added by FEAT-231 (AgentTalk Voice Support).
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional, Sequence, Tuple

from aiohttp import web
from navconfig.logging import logging
from navigator_auth.decorators import is_authenticated, user_session
from pydantic import BaseModel
from datamodel.parsers.json import json_encoder  # noqa  pylint: disable=E0611

from .agent import AgentTalk
from parrot.handlers.caller_context import with_request_caller

if TYPE_CHECKING:  # annotation only: the voice stack stays a lazy import at runtime
    from parrot.voice.transcriber.models import VoiceTranscriberConfig

# Audio container extensions the voice transcriber understands (mirrors
# VoiceTranscriber.SUPPORTED_FORMATS in ai-parrot-integrations).
_AUDIO_EXTS = {".ogg", ".mp3", ".wav", ".m4a", ".webm", ".mp4", ".flac"}

# Extension for an audio MIME type, for uploads whose filename carries none (a
# browser Blob arrives as "blob", which the multipart parser saves as ".csv").
_AUDIO_MIME_EXTS: Dict[str, str] = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/vnd.wave": ".wav",
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
}

# Default output audio container (spec U5 — web-player friendly).
_DEFAULT_AUDIO_FORMAT = "audio/wav"

# Short ``stt_backend`` spellings clients send, mapped to TranscriberBackend values.
_STT_BACKEND_ALIASES: Dict[str, str] = {
    "openai": "openai_whisper",
    "google": "gemini",
}

# A BCP-47-style language tag ("es", "es-ES", "zh-Hant-TW").
_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8}){0,3}$")

#: Gemini models accepted as ``stt_model`` (FEAT-941).
GEMINI_STT_MODELS: frozenset = frozenset({"gemini-3.6-flash", "gemini-3.8-flash"})
#: Used for ``stt_backend=gemini`` without ``stt_model``: ~2.5x lower time-to-first-token than 3.8.
DEFAULT_GEMINI_STT_MODEL: str = "gemini-3.6-flash"


class VoiceOptionError(ValueError):
    """A client-supplied voice option is invalid (HTTP 400 / WS error ``BAD_REQUEST``).

    Attributes:
        message: Client-safe description, authored by this module.
        field: The offending option (``stt_backend``, ``stt_model``, ``language``, ``tts_backend``, ``voice``…).
        valid: Sorted accepted values when the option is an enumeration, else an empty tuple.
    """

    def __init__(self, field: str, message: str, valid: Sequence[str] = ()) -> None:
        """Store the field, message and accepted values."""
        super().__init__(message)
        self.message = message
        self.field = field
        self.valid = tuple(valid)


class VoiceBackendUnavailable(RuntimeError):
    """The selected backend is not installed or not configured (HTTP 503 / WS ``STT_UNAVAILABLE``).

    Attributes:
        message: Client-safe description, authored by this module.
    """

    def __init__(self, message: str) -> None:
        """Store the client-safe message."""
        super().__init__(message)
        self.message = message


class STTOptions(BaseModel):
    """Validated speech-to-text options shared by the HTTP and WebSocket transcribers."""

    backend: Optional[str] = None
    model: Optional[str] = None
    language: Optional[str] = None


def resolve_stt_options(stt_backend: Optional[str], stt_model: Optional[str], language: Optional[str]) -> STTOptions:
    """Validate STT options at the trust boundary (see spec §3 Module 1 for the full contract).

    Raises:
        VoiceOptionError: unknown backend (``valid`` = backend values + aliases), unknown model (``valid`` =
            models), ``stt_model`` with a non-gemini or absent backend, invalid language, non-string value.
        ImportError: the voice stack is not installed.
    """
    from parrot.voice.transcriber.models import TranscriberBackend

    valid_backends = sorted({member.value for member in TranscriberBackend} | set(_STT_BACKEND_ALIASES))
    if stt_backend is None or (isinstance(stt_backend, str) and not stt_backend.strip()):
        backend: Optional[str] = None
    elif not isinstance(stt_backend, str):
        raise VoiceOptionError("stt_backend", "Invalid 'stt_backend': expected a string.", valid_backends)
    else:
        raw = stt_backend.strip()
        name = _STT_BACKEND_ALIASES.get(raw.lower(), raw.lower())
        try:
            backend = TranscriberBackend(name).value
        except ValueError:
            raise VoiceOptionError(
                "stt_backend",
                f"Unknown stt_backend '{raw[:64]}'.",
                valid_backends,
            ) from None

    valid_models = sorted(GEMINI_STT_MODELS)
    if stt_model is None or (isinstance(stt_model, str) and not stt_model.strip()):
        model = DEFAULT_GEMINI_STT_MODEL if backend == TranscriberBackend.GEMINI.value else None
    elif not isinstance(stt_model, str):
        raise VoiceOptionError("stt_model", "Invalid 'stt_model': expected a string.", valid_models)
    else:
        model = stt_model.strip().lower()
        if backend != TranscriberBackend.GEMINI.value:
            raise VoiceOptionError("stt_model", "stt_model requires stt_backend=gemini.", valid_models)
        if model not in GEMINI_STT_MODELS:
            raise VoiceOptionError("stt_model", f"Unknown stt_model '{model[:64]}'.", valid_models)

    if language is None or (isinstance(language, str) and not language.strip()):
        lang: Optional[str] = None
    elif not isinstance(language, str) or not _LANGUAGE_TAG_RE.match(language.strip()):
        raise VoiceOptionError(
            "language",
            "Invalid 'language': expected a language tag such as 'es' or 'en-US'.",
        )
    else:
        lang = language.strip()

    return STTOptions(backend=backend, model=model, language=lang)


def build_transcriber_config(options: STTOptions) -> "VoiceTranscriberConfig":
    """Build the ``VoiceTranscriberConfig`` (backend, model, OpenAI key for ``openai_whisper``).

    Raises:
        VoiceBackendUnavailable: ``openai_whisper`` without ``OPENAI_API_KEY``.
        ImportError: the voice stack is not installed.
    """
    from parrot.voice.transcriber.models import TranscriberBackend, VoiceTranscriberConfig

    kwargs: Dict[str, Any] = {}
    if options.backend is not None:
        backend = TranscriberBackend(options.backend)
        kwargs["backend"] = backend
        if backend == TranscriberBackend.OPENAI_WHISPER:
            kwargs["openai_api_key"] = _require_openai_api_key()
    if options.model is not None:
        kwargs["model"] = options.model
    return VoiceTranscriberConfig(**kwargs)


def _require_openai_api_key() -> str:
    """Return the server's OpenAI API key for the ``openai_whisper`` backend.

    Raises:
        VoiceBackendUnavailable: If ``OPENAI_API_KEY`` is not configured.
    """
    from parrot.conf import OPENAI_API_KEY

    if not OPENAI_API_KEY:
        raise VoiceBackendUnavailable("The openai_whisper backend is not configured on this server (OPENAI_API_KEY).")
    return OPENAI_API_KEY


def _json_error(exc_class: type, message: str, **extra: Any) -> web.HTTPException:
    """Build an aiohttp HTTP error whose body is ``{"error": message, **extra}``.

    Args:
        exc_class: The ``web.HTTPException`` subclass to instantiate.
        message: Human-readable error message.
        **extra: Additional JSON fields.

    Returns:
        The exception, ready to raise.
    """
    return exc_class(text=json.dumps({"error": message, **extra}), content_type="application/json")


@is_authenticated()
@user_session()
class AgentVoiceTalk(AgentTalk):
    """Voice-capable REST handler: audio → STT → text agent → TTS → audio.

    Endpoint: ``POST /api/v1/agents/voice/{agent_id}``

    Inherits everything from :class:`AgentTalk` (agent resolution, PBAC, HITL,
    auth envelopes, session and output negotiation) and overrides only the two
    voice seams (``handle_upload`` inbound, ``post`` outbound). The text path
    (``AgentTalk.post``) is reused unchanged.
    """

    _logger_name: str = "Parrot.AgentVoiceTalk"

    def post_init(self, *args, **kwargs) -> None:
        """Initialise the logger and per-request voice state."""
        self.logger = logging.getLogger(self._logger_name)
        # True once an inbound audio attachment has been transcribed; gates the
        # outbound TTS so a plain text request behaves like the inherited path.
        self._did_transcribe: bool = False
        # TTS backend + container, optionally overridden per request body.
        self._tts_backend: str = "google"
        self._tts_format: str = _DEFAULT_AUDIO_FORMAT
        # STT backend and language hint, optionally set per request body.
        self._stt_backend: Optional[str] = None
        self._stt_language: Optional[str] = None
        # Gemini STT model, optionally set per request body (FEAT-941); validated at transcription time.
        self._stt_model: Optional[str] = None
        # ── Avatar mode flag (FEAT-242 Phase A — TASK-007) ─────────────────
        # Set to True when the request body carries ``"avatar": true``.
        # When True the turn triggers avatar speech via the active LITE/FULL
        # session speaker; gated by the per-tenant opt-in hook from TASK-008.
        # Absent or False → unchanged text/voice behaviour (no avatar session).
        self._avatar_mode: bool = False
        # Tenant ID for opt-in gating; extracted from the request body.
        # Not threaded through the existing chat path (spec §6 Anti-Hallucination);
        # TASK-008 wires this explicitly.
        self._avatar_tenant_id: Optional[str] = None

    # ── Inbound seam (STT) ─────────────────────────────────────────────

    async def handle_upload(self, *args, **kwargs) -> Tuple[Dict[str, Any], dict]:
        """Override the inherited multipart parse to transcribe voice input.

        Calls the inherited ``handle_upload`` to parse the multipart body, then
        — if an audio attachment is present and no explicit ``query`` was sent
        — transcribes it and injects the transcript as ``data['query']`` so the
        inherited ``post()`` text dispatch runs unchanged. The consumed audio
        attachment is removed from the attachment map and its tempfile is always
        unlinked.

        Returns:
            ``(attachments, data)`` with ``data['query']`` populated from the
            transcript when an audio note was supplied.
        """
        attachments, data = await super().handle_upload(*args, **kwargs)

        # Pick up optional per-request backend selectors before consuming data.
        self._read_voice_options(data)

        audio_info, field = self._find_audio_attachment(attachments)
        if audio_info is not None:
            if not data.get("query"):
                # Voice-in: transcribe and inject the transcript as the query.
                # _transcribe_attachment unlinks the audio tempfile itself.
                transcript = await self._transcribe_attachment(audio_info)
                data["query"] = transcript
                self._did_transcribe = True
            else:
                # An explicit text 'query' wins; discard the audio note and
                # clean up its tempfile so it is not left on disk or ingested
                # as a RAG document by the inherited _handle_attachments path.
                self.logger.info("AgentVoiceTalk: explicit 'query' present; " "ignoring audio attachment.")
                self._unlink_attachment(audio_info)
            # Remove the consumed/ignored audio entry from the attachment map.
            attachments[field].remove(audio_info)
            if not attachments[field]:
                del attachments[field]

        return attachments, data

    def _read_voice_options(self, data: dict) -> None:
        """Read optional per-request voice backend selectors from the body.

        Args:
            data: The parsed form fields. ``stt_backend``, ``stt_model``, ``tts_backend`` and
                ``audio_format`` are consumed (popped) when present.
                ``language`` is read but left in place, since the agent may use
                it too; it is validated when the audio is transcribed.
        """
        stt = data.pop("stt_backend", None)
        if isinstance(stt, str) and stt.strip():
            self._stt_backend = stt.strip()
        model = data.pop("stt_model", None)
        if model is not None and (not isinstance(model, str) or model.strip()):
            # A non-string value is kept (stringified) so validation rejects it instead of silently defaulting.
            self._stt_model = model.strip() if isinstance(model, str) else str(model)
        language = data.get("language")
        if isinstance(language, str) and language.strip():
            self._stt_language = language.strip()
        tts = data.pop("tts_backend", None)
        if isinstance(tts, str) and tts:
            self._tts_backend = tts
        fmt = data.pop("audio_format", None)
        if isinstance(fmt, str) and fmt:
            self._tts_format = fmt
        # ── Avatar mode flag (FEAT-242 Phase A — TASK-007) ─────────────────
        # ``avatar=true`` in the request body opts the turn into avatar mode.
        # The opt-in hook from TASK-008 gates the actual orchestration.
        avatar_flag = data.pop("avatar", None)
        if avatar_flag is True or (isinstance(avatar_flag, str) and avatar_flag.lower() == "true"):
            self._avatar_mode = True
        tenant_id = data.pop("tenant_id", None)
        if isinstance(tenant_id, str) and tenant_id:
            self._avatar_tenant_id = tenant_id

    def _find_audio_attachment(self, attachments: Dict[str, Any]) -> Tuple[Optional[dict], Optional[str]]:
        """Locate the first audio attachment among the uploaded files.

        Args:
            attachments: ``handle_upload`` output — a mapping of form field
                name to a list of ``{'file_path', 'file_name', 'mime_type'}``
                dicts.

        Returns:
            ``(file_info, field_name)`` for the first audio attachment, or
            ``(None, None)`` if none is present.
        """
        for field, files in (attachments or {}).items():
            for file_info in files:
                if self._is_audio(file_info):
                    return file_info, field
        return None, None

    @staticmethod
    def _is_audio(file_info: dict) -> bool:
        """Return True if the uploaded file looks like a transcribable audio note."""
        mime = (file_info.get("mime_type") or "").lower()
        if mime.startswith("audio/") or mime == "video/webm":
            return True
        name = file_info.get("file_name") or ""
        return Path(name).suffix.lower() in _AUDIO_EXTS

    async def _transcribe_attachment(self, file_info: dict) -> str:
        """Transcribe an audio attachment to text via the voice stack.

        Lazily imports :class:`VoiceTranscriber` (so server boot never requires
        ``ai-parrot-integrations``), transcribes the persisted audio tempfile
        with the requested backend and language, and always unlinks the
        tempfile afterwards, on every path.

        Args:
            file_info: An attachment dict from ``handle_upload`` with a
                ``file_path`` (Path) to the persisted audio tempfile.

        Returns:
            The transcribed text.

        Raises:
            web.HTTPBadRequest: If ``stt_backend`` or ``language`` is invalid,
                or the audio cannot be transcribed (e.g. duration guard).
            web.HTTPServiceUnavailable: If the voice stack or the selected
                backend is not installed or not configured.
            web.HTTPBadGateway: If the speech-to-text backend fails.
        """
        transcriber = None
        try:
            try:
                from parrot.voice.transcriber.transcriber import VoiceTranscriber
            except ImportError as exc:
                self.logger.warning("Voice transcriber stack unavailable: %s", exc)
                raise _json_error(
                    web.HTTPServiceUnavailable,
                    "Voice transcription is unavailable; install ai-parrot-integrations[voice].",
                ) from exc

            try:
                options = resolve_stt_options(self._stt_backend, self._stt_model, self._stt_language)
                config = build_transcriber_config(options)
            except VoiceOptionError as exc:
                extra: Dict[str, Any] = {"field": exc.field}
                if exc.field == "stt_backend":
                    extra["valid_backends"] = list(exc.valid)
                elif exc.field == "stt_model":
                    extra["valid_models"] = list(exc.valid)
                raise _json_error(web.HTTPBadRequest, exc.message, **extra) from None
            except VoiceBackendUnavailable as exc:
                raise _json_error(web.HTTPServiceUnavailable, exc.message) from None
            language = options.language
            transcriber = VoiceTranscriber(config)

            self._ensure_audio_suffix(file_info)
            audio_path: Path = file_info["file_path"]
            # Without a hint the call is unchanged, so the configured language applies.
            transcribe_kwargs: Dict[str, Any] = {"language": language} if language else {}
            result = await transcriber.transcribe_file(audio_path, **transcribe_kwargs)
            self.logger.info(
                "AgentVoiceTalk: transcribed %s (%d chars)",
                getattr(audio_path, "name", audio_path),
                len(result.text),
            )
            return result.text
        except web.HTTPException:
            raise
        except ImportError as exc:
            # Selected STT backend's extra is not installed — clean 503, never
            # a 500. Mirrors the top-level guard above.
            self.logger.warning("AgentVoiceTalk: STT backend unavailable: %s", exc)
            raise _json_error(
                web.HTTPServiceUnavailable,
                "The selected speech-to-text backend is not installed; install ai-parrot-integrations[voice].",
            ) from exc
        except (ValueError, FileNotFoundError) as exc:
            self.logger.warning("AgentVoiceTalk: transcription failed: %s", exc)
            raise _json_error(web.HTTPBadRequest, "Could not transcribe audio. Check server logs for details.") from exc
        except RuntimeError as exc:
            self.logger.warning("AgentVoiceTalk: speech-to-text backend error: %s", exc)
            raise _json_error(
                web.HTTPBadGateway, "The speech-to-text backend failed. Check server logs for details."
            ) from exc
        finally:
            if transcriber is not None:
                with contextlib.suppress(Exception):
                    await transcriber.close()
            self._unlink_attachment(file_info)

    def _resolve_stt_backend(self, backend_enum: Any) -> Optional[Any]:
        """Map the requested ``stt_backend`` to a ``TranscriberBackend`` member.

        Accepts the enum values (``faster_whisper``, ``openai_whisper``,
        ``moonshine``, ``gemini``) and the aliases in ``_STT_BACKEND_ALIASES``,
        case-insensitively.

        Args:
            backend_enum: The ``TranscriberBackend`` enum class.

        Returns:
            The enum member, or ``None`` when no backend was requested (the
            transcriber's configured default is used).

        Raises:
            web.HTTPBadRequest: If the requested backend is unknown. It is never
                silently replaced by the default.
        """
        try:
            backend = resolve_stt_options(self._stt_backend, None, None).backend
        except VoiceOptionError as exc:
            self.logger.warning("AgentVoiceTalk: unknown STT backend %r", str(self._stt_backend)[:64])
            raise _json_error(web.HTTPBadRequest, exc.message, valid_backends=list(exc.valid)) from None
        return None if backend is None else backend_enum(backend)

    def _openai_api_key(self) -> str:
        """Return the server's OpenAI API key for the ``openai_whisper`` backend.

        Returns:
            The ``OPENAI_API_KEY`` setting.

        Raises:
            web.HTTPServiceUnavailable: If no key is configured.
        """
        try:
            return _require_openai_api_key()
        except VoiceBackendUnavailable as exc:
            raise _json_error(web.HTTPServiceUnavailable, exc.message) from None

    def _ensure_audio_suffix(self, file_info: dict) -> None:
        """Give an audio tempfile the extension its MIME type implies.

        Backends pick the container format from the file extension, so an
        upload saved without one (``blob`` → ``.csv``) is renamed in place and
        ``file_info['file_path']`` updated. Files that already carry an audio
        extension, or whose MIME type is unknown, are left alone.

        Args:
            file_info: An attachment dict with ``file_path`` (Path) and
                ``mime_type``.
        """
        path = file_info.get("file_path")
        if not isinstance(path, Path) or path.suffix.lower() in _AUDIO_EXTS:
            return
        mime = (file_info.get("mime_type") or "").split(";", 1)[0].strip().lower()
        ext = _AUDIO_MIME_EXTS.get(mime)
        if not ext:
            return
        target = path.with_name(path.name + ext)
        try:
            path.rename(target)
        except OSError as exc:
            self.logger.warning("AgentVoiceTalk: could not rename %s to %s: %s", path, target.name, exc)
            return
        file_info["file_path"] = target

    def _unlink_attachment(self, file_info: dict) -> None:
        """Best-effort removal of an uploaded attachment's tempfile.

        Args:
            file_info: An attachment dict with a ``file_path`` (Path).
        """
        path = file_info.get("file_path")
        if isinstance(path, Path) and path.exists():
            with contextlib.suppress(Exception):
                path.unlink()
                self.logger.debug("AgentVoiceTalk: cleaned up audio tempfile %s", path)

    # ── Outbound seam (TTS) ────────────────────────────────────────────

    @with_request_caller
    async def post(self) -> web.Response:
        """Run the inherited text dispatch, then attach synthesized audio.

        Delegates the entire request to ``AgentTalk.post`` (which calls our
        overridden ``handle_upload`` for STT injection), then — only when the
        request carried voice input — synthesizes ``AIMessage.response`` and
        attaches ``audio_base64`` + ``audio_format`` to the JSON envelope.

        When ``_avatar_mode`` is True the opt-in hook from TASK-008 is
        consulted; if avatar mode is enabled for the tenant, the avatar
        session is expected to have been pre-started via the
        ``/api/v1/agents/avatar/{agent_id}/start`` endpoint.  The reply is
        spoken through that session by the inherited ``AgentTalk.post`` path
        (``_speak_text_to_avatar`` for the non-stream reply, or
        ``_handle_stream_response`` per-sentence when streaming).

        Returns:
            The inherited response, augmented with audio when applicable.
        """
        # ── Avatar mode gate (FEAT-242 TASK-007 / TASK-008) ───────────────
        # If the request carries avatar=true, check the opt-in gate and attach
        # avatar metadata to the response.  The actual PCM push happens via the
        # /api/v1/agents/avatar/{agent_id}/start endpoint, not here — keeping
        # this path non-blocking.
        if self._avatar_mode:
            try:
                from parrot.integrations.liveavatar.optin import is_avatar_enabled

                if not is_avatar_enabled(
                    tenant_id=self._avatar_tenant_id,
                    agent_name=self.request.match_info.get("agent_id", ""),
                ):
                    self.logger.info(
                        "AgentVoiceTalk: avatar mode requested but tenant opt-in "
                        "is off; falling through to text/voice path."
                    )
                    self._avatar_mode = False
            except ImportError:
                self._avatar_mode = False

        response = await super().post()
        if not self._did_transcribe:
            # Plain text request to the voice endpoint → behave like AgentTalk.
            return response
        return await self._augment_with_audio(response)

    async def _augment_with_audio(self, response: web.Response) -> web.Response:
        """Attach base64 TTS audio to a successful JSON response envelope.

        Synthesizes **only** the ``response`` field of the inherited JSON
        envelope (which is ``AIMessage.response`` — the speakable text);
        ``output`` / ``data`` / ``media`` are left untouched. On any synthesizer
        failure the original (text-only) response is returned unchanged.

        Args:
            response: The web.Response produced by the inherited ``post()``.

        Returns:
            A new JSON response with ``audio_base64`` + ``audio_format`` added,
            or the original response when augmentation is not possible.
        """
        if response.content_type != "application/json" or response.status != 200:
            return response

        body = response.body
        if not body:
            return response
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            return response
        if not isinstance(payload, dict):
            return response

        # The inherited JSON envelope carries AIMessage.response under "response".
        text = payload.get("response")
        if not isinstance(text, str) or not text.strip():
            return response

        try:
            audio_b64, audio_format = await self._synthesize(text)
        except (ValueError, RuntimeError, ImportError) as exc:
            self.logger.warning("AgentVoiceTalk: TTS unavailable, returning text-only (%s)", exc)
            return response

        payload["audio_base64"] = audio_b64
        payload["audio_format"] = audio_format
        return web.json_response(payload, dumps=json_encoder, content_type="application/json")

    async def _synthesize(self, text: str) -> Tuple[str, str]:
        """Synthesize speech for ``text`` and return base64 audio + format.

        Lazily imports :class:`VoiceSynthesizer` (so server boot never requires
        ``ai-parrot-integrations``) and synthesizes the agent's reply.

        Args:
            text: The speakable reply text (``AIMessage.response``).

        Returns:
            ``(audio_base64, audio_format)`` where ``audio_base64`` is the
            base64-encoded ``SynthesisResult.audio`` and ``audio_format`` is the
            truthful ``SynthesisResult.mime_format``.

        Raises:
            ImportError: If the voice TTS stack is not installed.
            ValueError / RuntimeError: If synthesis fails.
        """
        from parrot.voice.tts.synthesizer import VoiceSynthesizer
        from parrot.voice.tts.models import TTSConfig

        synthesizer = VoiceSynthesizer(TTSConfig(backend=self._tts_backend, mime_format=self._tts_format))
        try:
            result = await synthesizer.synthesize(text)
        finally:
            with contextlib.suppress(Exception):
                await synthesizer.close()

        audio_b64 = base64.b64encode(result.audio).decode("ascii")
        return audio_b64, result.mime_format


@is_authenticated()
@user_session()
class AgentTranscribeOnly(AgentVoiceTalk):
    """Transcribe-only endpoint for Mode B internal STT (FEAT-249 TASK-1608).

    Exposes ``POST /api/v1/agents/transcribe/{agent_id}`` — accepts a multipart
    audio upload, runs STT via :class:`VoiceTranscriber`, and returns
    ``{"text": "<transcript>"}`` without invoking the agent.

    This allows a frontend to obtain a transcript from ai-parrot's internal STT
    instead of relying on the LiveAvatar data-channel ``user.transcription``
    events.  LiveAvatar STT remains the *documented default*; internal STT is
    opt-in via this endpoint.

    Multipart form fields:
        ``audio`` (file): the recording (WAV, WebM, OGG, MP3, M4A, FLAC). Any
            file field with an audio MIME type or extension is accepted.
        ``stt_backend`` (optional): ``faster_whisper`` (local, the default),
            ``openai_whisper`` (alias ``openai``; needs ``OPENAI_API_KEY``),
            ``moonshine`` (local, English only) or ``gemini`` (alias
            ``google``; uses the server's Google credentials). Case-insensitive.
            An unknown value is rejected with HTTP 400; it never falls back to
            the default silently.
        ``stt_model`` (optional, ``gemini`` only): ``gemini-3.6-flash`` (the default for
            ``gemini``) or ``gemini-3.8-flash``. Any other value, or a model with another
            backend, is rejected with HTTP 400 and ``valid_models``.
        ``language`` (optional): language hint as an ISO 639-1 code (``es``)
            or a BCP-47 tag (``es-ES``). Whisper backends use the primary
            subtag; Gemini gets the full tag. Omit it to auto-detect.

    Returns:
        JSON ``{"text": "<transcript>"}`` on success (``""`` when nothing was said).
        HTTP 400 for a missing audio file, an unknown ``stt_backend``, an
        invalid ``language`` or audio that cannot be transcribed.
        HTTP 502 when the speech-to-text backend fails.
        HTTP 503 when the voice stack (``ai-parrot-integrations[voice]``) or the
        selected backend is not installed or not configured.
    """

    _logger_name: str = "Parrot.AgentTranscribeOnly"

    @with_request_caller
    async def post(self) -> web.Response:
        """Handle POST: parse multipart, transcribe audio, return transcript."""
        try:
            # AgentTalk's plain multipart parse, not AgentVoiceTalk.handle_upload
            # (that one transcribes the audio itself to build an agent query).
            # Random tempfile names: the client's filename never becomes a path,
            # so concurrent uploads named "audio.wav" cannot overwrite each other.
            attachments, data = await super(AgentVoiceTalk, self).handle_upload(preserve_filenames=False)
        except (web.HTTPUnsupportedMediaType, FileNotFoundError) as exc:
            raise _json_error(
                web.HTTPBadRequest,
                "Send the audio as multipart/form-data (file field 'audio').",
            ) from exc

        try:
            self._read_voice_options(data)
            audio_info, field = self._find_audio_attachment(attachments)
            if audio_info is None:
                raise _json_error(web.HTTPBadRequest, "No audio attachment found in the request.")
            attachments[field].remove(audio_info)
            # _transcribe_attachment unlinks the audio tempfile on every path.
            text = await self._transcribe_attachment(audio_info)
        finally:
            # Any other uploaded file is never used here; do not leave it on disk.
            for files in attachments.values():
                for file_info in files:
                    self._unlink_attachment(file_info)

        return web.Response(
            text=json.dumps({"text": text}),
            content_type="application/json",
        )
