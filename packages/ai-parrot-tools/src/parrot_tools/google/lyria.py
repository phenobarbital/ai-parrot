"""LyriaToolkit — Google Lyria music generation toolkit for ai-parrot."""

from __future__ import annotations

import asyncio
import logging
import uuid
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Union

from parrot.models.google import (
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    MusicGenre,
    MusicMood,
)
from parrot.tools.toolkit import AbstractToolkit

from .audio_utils import (
    BYTES_PER_SECOND,
    DEFAULT_CHANNELS,
    DEFAULT_SAMPLE_RATE,
    async_save_pcm_to_wav,
    async_slice_wav_file,
    seconds_to_pcm_bytes,
)
from .lyria_models import (
    LyriaMusicParameters,
    LyriaMusicResult,
    parse_natural_music_request,
)

if TYPE_CHECKING:
    from parrot.clients.google.client import GoogleGenAIClient

logger = logging.getLogger(__name__)


class LyriaToolkit(AbstractToolkit):
    """Toolkit for converting natural language descriptions into Google Lyria music generation.

    Exposes tools for:
    - generate_music: Generate audio from a prompt and musical parameters (RealTime, Interactions, or Batch).
    - generate_song: Generate a full-length song with vocals/lyrics via Lyria 3.5 or Lyria 3 Pro.
    - generate_clip: Generate a fast 30-second audio clip via Lyria 3 Clip.
    - list_genres_and_moods: Discover supported models, genres, moods, scales, and modes.
    - parse_music_prompt: Parse raw natural language into structured parameters.
    """

    tool_prefix: str = "lyria"
    #: FEAT-391: eagerly resolve (or lazily construct) the client on first
    #: tool call via _open(), so ToolManager.cleanup_toolkits() can release
    #: it through _close() on bot shutdown. Without this, _opened never
    #: flips to True and _close() is unreachable via the automatic path.
    auto_open: bool = True

    def __init__(
        self,
        client: Optional[Any] = None,
        output_dir: Optional[Union[str, Path]] = None,
        default_duration: int = 10,
        mode: Literal["stream", "interactions", "batch"] = "stream",
        model: str = "models/lyria-realtime-exp",
        **kwargs: Any,
    ) -> None:
        """Initialize the Lyria music generation toolkit.

        Args:
            client: Optional pre-constructed `GoogleGenAIClient` (or
                compatible mock). When omitted, a client is lazily
                instantiated on first use and owned (and closed) by the
                toolkit.
            output_dir: Directory where generated audio files are written.
                Defaults to `tmp/music` relative to the current working
                directory.
            default_duration: Default audio duration in seconds when the
                caller does not supply one (default: 10).
            mode: Generation mode — `"stream"` (Lyria RealTime, default),
                `"interactions"` (Lyria 3.5 / 3 Pro / 3 Clip via Gemini Interactions API),
                or `"batch"` (Vertex AI `lyria-002`).
            model: Model identifier used when lazily constructing the
                client (default: `"models/lyria-realtime-exp"`).
            **kwargs: Additional configuration forwarded to
                `AbstractToolkit.__init__`.
        """
        super().__init__(**kwargs)
        self._client = client
        self._owns_client = client is None
        self.output_dir = Path(output_dir or "tmp/music").resolve()
        self.default_duration = default_duration
        self.mode = mode
        self.model = model
        self.logger = logging.getLogger(self.__class__.__name__)

    async def _get_client(self) -> "GoogleGenAIClient":
        """Lazy-resolve or instantiate the GoogleGenAIClient.

        Returns:
            The active `GoogleGenAIClient` instance (injected or lazily
            constructed).

        Raises:
            RuntimeError: If `ai-parrot-client-google` is not installed.
        """
        if self._client is not None:
            return self._client
        try:
            from parrot.clients.google.client import GoogleGenAIClient

            # Batch mode (Vertex AI lyria-002) requires vertexai=True; stream
            # mode (Gemini Live lyria-realtime-exp) does not use Vertex AI.
            self._client = GoogleGenAIClient(model=self.model, vertexai=(self.mode == "batch"))
            return self._client
        except ImportError as exc:
            raise RuntimeError(
                "GoogleGenAIClient is not available. Ensure ai-parrot-client-google is installed: " f"{exc}"
            ) from exc

    async def _open(self) -> None:
        """Eagerly resolve (or lazily construct) the client on first tool call.

        FEAT-391: with ``auto_open = True``, this is invoked at most once by
        ``_ensure_open()`` before the first tool call, which flips
        ``_opened`` to True so ``ToolManager.cleanup_toolkits()`` can later
        release the client via :meth:`_close`.
        """
        await self._get_client()

    async def _close(self) -> None:
        """Release the client if it was created (owned) by this toolkit."""
        if self._client is not None and self._owns_client:
            if hasattr(self._client, "close"):
                await self._client.close()
            self._client = None
        await super()._close()

    async def generate_music(
        self,
        prompt: str,
        duration_seconds: int = 10,
        genre: Optional[str] = None,
        mood: Optional[str] = None,
        bpm: int = 90,
        temperature: float = 1.0,
        density: float = 0.5,
        brightness: float = 0.5,
        negative_prompt: Optional[str] = None,
        seed: Optional[int] = None,
        model: Optional[str] = None,
        lyrics: Optional[str] = None,
        instrumental: bool = False,
        language: Optional[str] = None,
        guidance: Optional[float] = None,
        scale: Optional[str] = None,
        mute_bass: Optional[bool] = None,
        mute_drums: Optional[bool] = None,
        only_bass_and_drums: Optional[bool] = None,
        music_generation_mode: Optional[str] = None,
        reference_images: Optional[List[str]] = None,
        previous_interaction_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate music using Google Lyria from a prompt and structured musical parameters.

        Dispatches to Lyria 3.5 / 3 Pro / 3 Clip (Interactions API) when ``mode="interactions"``
        or a Lyria 3 / 3.5 ``model`` is specified, Lyria RealTime when ``mode="stream"``,
        or Vertex AI ``lyria-002`` when ``mode="batch"``.

        Args:
            prompt: Text description of the desired music (instruments, style, feel).
            duration_seconds: Duration of the generated audio in seconds (1 to 120, default 10).
            genre: Music genre hint (e.g. 'Ambient', 'Chillout', 'Lo-Fi Hip Hop', 'Classical').
            mood: Music mood hint (e.g. 'Ambient', 'Chill', 'Dreamy', 'Ethereal Ambience').
            bpm: Tempo in beats per minute (60-200, default 90). Slow=60-80, Medium=90-110, Fast=120-160.
            temperature: Creativity/randomness parameter (0.0 to 3.0, default 1.0).
            density: Note density (0.0 to 1.0). Use 0.2-0.4 for soft/sparse, 0.7-0.9 for dense.
            brightness: Tonal brightness (0.0 to 1.0). Use 0.2-0.4 for warm/mellow, 0.7-0.9 for bright.
            negative_prompt: Musical elements or sounds to exclude (e.g. 'drums, vocals').
            seed: Deterministic integer seed for reproducible generation.
            model: Optional Lyria model ID (e.g. 'lyria-3.5', 'lyria-3-pro-preview', 'lyria-3-clip-preview').
            lyrics: Optional custom lyrics or section markers (Lyria 3 / 3.5).
            instrumental: When True, generates instrumental-only audio without vocals (Lyria 3 / 3.5).
            language: Optional vocal/lyric language (Lyria 3 / 3.5).
            guidance: Prompt adherence guidance 0.0-6.0 (Lyria RealTime).
            scale: Musical key/scale e.g. 'C_MAJOR_A_MINOR' (Lyria RealTime).
            mute_bass: Mute bass stem (Lyria RealTime).
            mute_drums: Mute drums stem (Lyria RealTime).
            only_bass_and_drums: Isolate bass and drums stems only (Lyria RealTime).
            music_generation_mode: RealTime mode ('QUALITY', 'DIVERSITY', 'VOCALIZATION').
            reference_images: Up to 10 reference image paths/URIs (Lyria 3 / 3.5).
            previous_interaction_id: Previous interaction ID for multi-turn refinement (Lyria 3 / 3.5).

        Returns:
            Dict containing status, file_path, duration_seconds, sample_rate, channels, and parameters.
        """
        duration = max(1, min(120, duration_seconds or self.default_duration))
        params = LyriaMusicParameters(
            prompt=prompt,
            duration_seconds=duration,
            genre=genre,
            mood=mood,
            bpm=bpm,
            temperature=temperature,
            density=density,
            brightness=brightness,
            negative_prompt=negative_prompt,
            seed=seed,
            model=model,
            lyrics=lyrics,
            instrumental=instrumental,
            language=language,
            guidance=guidance,
            scale=scale,
            mute_bass=mute_bass,
            mute_drums=mute_drums,
            only_bass_and_drums=only_bass_and_drums,
            music_generation_mode=music_generation_mode,
            reference_images=reference_images,
            previous_interaction_id=previous_interaction_id,
        )

        try:
            client = await self._get_client()
        except RuntimeError as exc:
            self.logger.error(f"Lyria client unavailable: {exc}")
            return {"status": "error", "error": str(exc), "parameters": params.model_dump()}

        self.output_dir.mkdir(parents=True, exist_ok=True)
        file_id = uuid.uuid4().hex[:10]
        out_path = self.output_dir / f"lyria_{file_id}.wav"

        effective_model = model or self.model
        if self.mode == "interactions" or (model and LyriaModel.is_interactions_model(model)):
            return await self._generate_interactions(client, params, model_id=effective_model)
        if self.mode == "stream":
            return await self._generate_stream(client, params, out_path)
        return await self._generate_batch(client, params, out_path)

    async def generate_song(
        self,
        prompt: str,
        model: str = LyriaModel.LYRIA_3_5.value,
        genre: Optional[str] = None,
        mood: Optional[str] = None,
        bpm: Optional[int] = None,
        lyrics: Optional[str] = None,
        instrumental: bool = False,
        duration_hint: Optional[str] = None,
        language: Optional[str] = None,
        negative_prompt: Optional[str] = None,
        reference_images: Optional[List[str]] = None,
        audio_mime_type: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a full-length song using Lyria 3.5 or Lyria 3 Pro via the Gemini Interactions API.

        Args:
            prompt: Natural language description of the song, instrumentation, and vocal style.
            model: Target model ID ('lyria-3.5' default, or 'lyria-3-pro-preview').
            genre: Optional music genre hint.
            mood: Optional mood hint.
            bpm: Optional tempo in beats per minute (60-200).
            lyrics: Optional custom lyrics or section markers ('[Verse]', '[Chorus]', '[Bridge]').
            instrumental: When True, produces an instrumental track with no vocals.
            duration_hint: Optional duration or timeline cues (e.g. '2 minutes', '[0:00-0:30] Intro').
            language: Optional vocal/lyric language (e.g. 'English', 'Spanish', 'Japanese').
            negative_prompt: Elements or instruments to avoid.
            reference_images: Up to 10 reference image paths or URIs for visual mood conditioning.
            audio_mime_type: Optional output MIME type ('audio/mp3', 'audio/wav', 'audio/ogg_opus').
            previous_interaction_id: Previous interaction ID to refine an existing track.

        Returns:
            Dict with status, file_path, mime_type, lyrics, interaction_id, model, and size_bytes.
        """
        params = LyriaMusicParameters(
            prompt=prompt,
            genre=genre,
            mood=mood,
            bpm=bpm or 90,
            negative_prompt=negative_prompt,
            model=model,
            lyrics=lyrics,
            instrumental=instrumental,
            language=language,
            reference_images=reference_images,
            previous_interaction_id=previous_interaction_id,
        )
        try:
            client = await self._get_client()
        except RuntimeError as exc:
            self.logger.error(f"Lyria client unavailable: {exc}")
            return {"status": "error", "error": str(exc), "parameters": params.model_dump()}

        self.output_dir.mkdir(parents=True, exist_ok=True)
        return await self._generate_interactions(
            client,
            params,
            model_id=model,
            duration_hint=duration_hint,
            audio_mime_type=audio_mime_type,
        )

    async def generate_clip(
        self,
        prompt: str,
        genre: Optional[str] = None,
        mood: Optional[str] = None,
        bpm: Optional[int] = None,
        lyrics: Optional[str] = None,
        instrumental: bool = False,
        language: Optional[str] = None,
        negative_prompt: Optional[str] = None,
        reference_images: Optional[List[str]] = None,
        audio_mime_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a fast fixed 30-second music clip using Lyria 3 Clip (``lyria-3-clip-preview``).

        Args:
            prompt: Text description of the 30-second audio clip or loop.
            genre: Optional music genre hint.
            mood: Optional mood hint.
            bpm: Optional tempo in beats per minute (60-200).
            lyrics: Optional custom lyrics for the clip.
            instrumental: When True, produces an instrumental-only 30s clip.
            language: Optional vocal/lyric language.
            negative_prompt: Elements or instruments to avoid.
            reference_images: Up to 10 reference image paths or URIs for visual mood inspiration.
            audio_mime_type: Optional output MIME type ('audio/mp3', 'audio/wav', 'audio/ogg_opus').

        Returns:
            Dict with status, file_path, duration_seconds (30.0), mime_type, lyrics, and interaction_id.
        """
        return await self.generate_song(
            prompt=prompt,
            model=LyriaModel.LYRIA_3_CLIP.value,
            genre=genre,
            mood=mood,
            bpm=bpm,
            lyrics=lyrics,
            instrumental=instrumental,
            language=language,
            negative_prompt=negative_prompt,
            reference_images=reference_images,
            audio_mime_type=audio_mime_type,
        )

    async def _generate_interactions(
        self,
        client: Any,
        params: LyriaMusicParameters,
        *,
        model_id: Optional[str] = None,
        duration_hint: Optional[str] = None,
        audio_mime_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a full song or 30-second clip via ``client.generate_music`` (Interactions API)."""
        resolved_model = model_id if (model_id and LyriaModel.is_interactions_model(model_id)) else LyriaModel.LYRIA_3_5.value
        try:
            call_kwargs: Dict[str, Any] = {
                "prompt": params.prompt,
                "model": resolved_model,
                "genre": params.genre,
                "mood": params.mood,
                "bpm": params.bpm,
                "lyrics": params.lyrics,
                "instrumental": params.instrumental,
                "duration_hint": duration_hint,
                "language": params.language,
                "negative_prompt": params.negative_prompt,
                "reference_images": params.reference_images,
                "previous_interaction_id": params.previous_interaction_id,
                "seed": params.seed,
                "output_directory": self.output_dir,
            }
            if audio_mime_type:
                call_kwargs["audio_format"] = audio_mime_type

            msg = await client.generate_music(**call_kwargs)
            meta = (getattr(msg, "metadata", None) or {}).get("lyria", {})
            files = getattr(msg, "files", None) or []
            file_path = meta.get("file_path") or (str(files[0]) if files else "")
            if not file_path:
                return {"status": "error", "error": "Lyria Interactions API returned no saved audio file."}

            mime_type = meta.get("mime_type") or "audio/mp3"
            ext = Path(file_path).suffix.lstrip(".") or ("mp3" if "mp3" in mime_type else "wav")
            size_bytes = meta.get("size_bytes")
            if not size_bytes:
                size_bytes = await asyncio.to_thread(lambda p: p.stat().st_size if p.exists() else 0, Path(file_path))

            res = LyriaMusicResult(
                status="success",
                file_path=str(file_path),
                duration_seconds=meta.get("duration_seconds"),
                sample_rate=meta.get("sample_rate"),
                channels=meta.get("channels"),
                format=ext,
                mime_type=mime_type,
                size_bytes=size_bytes,
                model=meta.get("model") or resolved_model,
                interaction_id=meta.get("interaction_id"),
                lyrics=meta.get("lyrics"),
                audio_uri=meta.get("audio_uri"),
                parameters=params,
            )
            return res.model_dump()
        except Exception as exc:
            self.logger.error(f"Lyria interactions generation failed: {exc}", exc_info=True)
            return {
                "status": "error",
                "error": str(exc),
                "parameters": params.model_dump(),
            }

    async def _generate_stream(
        self,
        client: Any,
        params: LyriaMusicParameters,
        out_path: Path,
    ) -> Dict[str, Any]:
        """Stream PCM chunks from Lyria RealTime and truncate to the exact target duration.

        Args:
            client: Active `GoogleGenAIClient` (or compatible mock).
            params: Resolved music generation parameters.
            out_path: Destination WAV file path.

        Returns:
            Structured result dict (`LyriaMusicResult.model_dump()`), or an
            error dict on failure.
        """
        target_bytes = seconds_to_pcm_bytes(params.duration_seconds)
        pcm_chunks: list[bytes] = []
        collected = 0

        try:
            stream_kwargs: Dict[str, Any] = {
                "prompt": params.prompt,
                "genre": params.genre,
                "mood": params.mood,
                "bpm": params.bpm,
                "temperature": params.temperature,
                "density": params.density,
                "brightness": params.brightness,
                "timeout": max(30, params.duration_seconds * 3),
            }
            for opt_key in ("guidance", "seed", "scale", "mute_bass", "mute_drums", "only_bass_and_drums", "music_generation_mode"):
                opt_val = getattr(params, opt_key, None)
                if opt_val is not None:
                    stream_kwargs[opt_key] = opt_val

            stream = client.generate_music_stream(**stream_kwargs)
            async for chunk in stream:
                if chunk:
                    pcm_chunks.append(chunk)
                    collected += len(chunk)
                    if collected >= target_bytes:
                        break

            all_pcm = b"".join(pcm_chunks)
            if not all_pcm:
                return {
                    "status": "error",
                    "error": "No audio data received from Lyria stream.",
                }

            # Truncate to exact required bytes
            final_pcm = all_pcm[:target_bytes]
            saved_file = await async_save_pcm_to_wav(final_pcm, out_path)
            actual_duration = len(final_pcm) / BYTES_PER_SECOND

            res = LyriaMusicResult(
                status="success",
                file_path=str(saved_file),
                duration_seconds=round(actual_duration, 2),
                sample_rate=DEFAULT_SAMPLE_RATE,
                channels=DEFAULT_CHANNELS,
                format="wav",
                mime_type="audio/wav",
                size_bytes=saved_file.stat().st_size,
                model=self.model,
                parameters=params,
            )
            return res.model_dump()

        except Exception as exc:
            self.logger.error(f"Lyria stream generation failed: {exc}", exc_info=True)
            return {
                "status": "error",
                "error": str(exc),
                "parameters": params.model_dump(),
            }

    async def _generate_batch(
        self,
        client: Any,
        params: LyriaMusicParameters,
        out_path: Path,
    ) -> Dict[str, Any]:
        """Generate music via Vertex AI Lyria batch and slice to the target duration.

        Args:
            client: Active `GoogleGenAIClient` (or compatible mock).
            params: Resolved music generation parameters.
            out_path: Destination WAV file path.

        Returns:
            Structured result dict (`LyriaMusicResult.model_dump()`), or an
            error dict on failure.
        """
        try:
            files = await client.generate_music_batch(
                prompt=params.prompt,
                negative_prompt=params.negative_prompt,
                seed=params.seed,
                genre=params.genre,
                mood=params.mood,
                output_directory=self.output_dir,
            )
            if not files:
                return {"status": "error", "error": "Lyria batch returned no files."}

            raw_file = files[0]
            saved_file = await async_slice_wav_file(raw_file, out_path, params.duration_seconds)

            # Read back the ACTUAL written duration/sample_rate/channels
            # rather than trusting the request: the source batch WAV can be
            # shorter than the requested duration_seconds (readframes()
            # silently returns fewer frames when the source runs out), so
            # reporting the requested value would misreport the real file.
            actual_rate, actual_channels, actual_duration = await asyncio.to_thread(self._read_wav_metadata, saved_file)

            return LyriaMusicResult(
                status="success",
                file_path=str(saved_file),
                duration_seconds=round(actual_duration, 2),
                sample_rate=actual_rate,
                channels=actual_channels,
                format="wav",
                size_bytes=saved_file.stat().st_size,
                parameters=params,
            ).model_dump()
        except Exception as exc:
            self.logger.error(f"Lyria batch generation failed: {exc}", exc_info=True)
            return {"status": "error", "error": str(exc), "parameters": params.model_dump()}

    @staticmethod
    def _read_wav_metadata(path: Path) -> tuple[int, int, float]:
        """Read (sample_rate, channels, duration_seconds) back from a WAV file.

        Blocking helper — always invoke via ``asyncio.to_thread`` from async
        code.

        Args:
            path: Path to a WAV file written by `audio_utils.save_pcm_to_wav`
                or `audio_utils.slice_wav_file`.

        Returns:
            Tuple of `(sample_rate, channels, duration_seconds)` reflecting
            what was actually written to disk.
        """
        with wave.open(str(path), "rb") as wf:
            rate = wf.getframerate()
            channels = wf.getnchannels()
            frames = wf.getnframes()
        duration = (frames / rate) if rate else 0.0
        return rate, channels, duration

    async def list_genres_and_moods(self) -> Dict[str, Any]:
        """Return the catalog of models, genres, moods, scales, and modes supported by Google Lyria.

        Returns:
            Dict with `models`, `genres`, `moods`, `scales`, `music_generation_modes`, and `defaults`.
        """
        return {
            "models": [m.value for m in LyriaModel],
            "genres": [g.value for g in MusicGenre],
            "moods": [m.value for m in MusicMood],
            "scales": [s.value for s in LyriaScale],
            "music_generation_modes": [m.value for m in LyriaMusicMode],
            "defaults": {
                "duration_seconds": self.default_duration,
                "bpm": 90,
                "temperature": 1.0,
                "density": 0.5,
                "brightness": 0.5,
            },
        }

    async def parse_music_prompt(self, request: str) -> Dict[str, Any]:
        """Parse a natural language request into structured Lyria parameters.

        Args:
            request: Free-form natural language music description.

        Returns:
            Dict matching `LyriaMusicParameters` fields.
        """
        parsed = parse_natural_music_request(request, default_duration=self.default_duration)
        return parsed.model_dump()
