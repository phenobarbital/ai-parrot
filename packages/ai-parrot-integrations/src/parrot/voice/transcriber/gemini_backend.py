"""
Gemini Backend for Voice Transcription.

Cloud-based speech to text with a Gemini model. The call goes through
``GoogleGenAIClient.transcribe_audio`` (never the SDK directly), so it uses the
server's Google credentials the same way every other Gemini call does:
``GOOGLE_API_KEY``, or Vertex AI when the client is configured for it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from .backend import AbstractTranscriberBackend, primary_language_subtag
from .models import TranscriptionResult

if TYPE_CHECKING:
    from parrot.clients.google import GoogleGenAIClient

# Reported when no language hint was given: Gemini returns only the transcript,
# never the language it heard.
_UNDETERMINED_LANGUAGE = "und"


class GeminiTranscriberBackend(AbstractTranscriberBackend):
    """
    Transcription backend that wraps ``GoogleGenAIClient.transcribe_audio``.

    Args:
        client: An already-instantiated ``GoogleGenAIClient``. When ``None``
            (default), one is created lazily on first use from ``**kwargs``.
            Injecting a client is the recommended pattern for unit tests.
        model: Gemini model id (e.g. ``"gemini-3.8-flash"``). ``None`` uses the
            client method's default model.
        **kwargs: Forwarded verbatim to ``GoogleGenAIClient(**kwargs)`` during
            lazy creation (e.g. ``api_key=``, ``vertexai=``).

    Example::

        backend = GeminiTranscriberBackend()
        try:
            result = await backend.transcribe(Path("/path/to/audio.wav"), language="es-ES")
            print(result.text)
        finally:
            await backend.close()
    """

    def __init__(
        self,
        client: Optional["GoogleGenAIClient"] = None,
        *,
        model: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the Gemini transcription backend."""
        self._client = client
        self._owns_client = client is None
        self.model = model
        self._client_kwargs: dict = kwargs
        self.logger = logging.getLogger(__name__)

    def _get_client(self) -> "GoogleGenAIClient":
        """Get or lazily create the ``GoogleGenAIClient``.

        Returns:
            A ``GoogleGenAIClient`` instance.
        """
        if self._client is None:
            from parrot.clients.google import GoogleGenAIClient

            self._client = GoogleGenAIClient(**self._client_kwargs)
            self._owns_client = True
        return self._client

    async def transcribe(
        self,
        audio_path: Path,
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        """
        Transcribe an audio file with Gemini.

        Args:
            audio_path: Path to the audio file (WAV, MP3, OGG, FLAC, AAC, M4A, WebM).
            language: Optional language hint, as an ISO 639-1 code (``"es"``) or
                a BCP-47 tag (``"es-ES"``). ``None`` lets Gemini detect it.

        Returns:
            TranscriptionResult with the transcript. ``language`` is the primary
            subtag of the hint, or ``"und"`` when no hint was given;
            ``duration_seconds`` is ``0.0`` because Gemini does not report it.

        Raises:
            FileNotFoundError: If the audio file does not exist.
            ValueError: If the language hint is not a language tag or the audio
                is empty.
            RuntimeError: If the Gemini call fails.
        """
        if not await asyncio.to_thread(audio_path.exists):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        client = self._get_client()
        call_kwargs: dict = {"language": language}
        if self.model:
            call_kwargs["model"] = self.model

        start_time = time.perf_counter()
        try:
            message = await client.transcribe_audio(audio_path, **call_kwargs)
        except (ValueError, FileNotFoundError):
            raise
        except Exception as exc:  # noqa: BLE001 - provider errors surface as RuntimeError (backend contract)
            raise RuntimeError(f"Gemini transcription failed: {exc}") from exc
        processing_time_ms = int((time.perf_counter() - start_time) * 1000)

        output = getattr(message, "output", None)
        text = output.strip() if isinstance(output, str) else ""
        self.logger.debug(
            "GeminiTranscriberBackend: transcribed %d chars in %dms",
            len(text),
            processing_time_ms,
        )
        return TranscriptionResult(
            text=text,
            language=primary_language_subtag(language) or _UNDETERMINED_LANGUAGE,
            duration_seconds=0.0,
            confidence=None,
            processing_time_ms=processing_time_ms,
        )

    async def close(self) -> None:
        """Close the Google client when this backend created it."""
        client, self._client = self._client, None
        if client is not None and self._owns_client:
            close = getattr(client, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception as exc:  # noqa: BLE001 - best-effort teardown
                    self.logger.debug("GeminiTranscriberBackend: client close failed: %s", exc)
