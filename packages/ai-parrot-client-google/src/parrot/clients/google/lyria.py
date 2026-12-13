"""Google Lyria music generation helpers and interactive Live Music session.

Supports the full Google Lyria family on Gemini API / Google AI Studio:
- **Lyria 3.5** (``lyria-3.5``): GA full-length songs (~3 min), vocals, timed lyrics, multimodal images.
- **Lyria 3 Pro** (``lyria-3-pro-preview``): Full-length structured compositions via Interactions API.
- **Lyria 3 Clip** (``lyria-3-clip-preview``): Fast fixed 30-second audio clips via Interactions API.
- **Lyria RealTime** (``models/lyria-realtime-exp``): Interactive bidirectional streaming via Gemini Live Music WebSocket API.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import logging
import re
import struct
import time
import uuid
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Tuple, Union

import aiofiles
import aiohttp
from navconfig import BASE_DIR
from PIL import Image
from pydantic import BaseModel, Field

from ...models import CompletionUsage
from ...models.google import (
    LyriaAudioFormat,
    LyriaAudioMimeType,
    LyriaGenerationRequest,
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    LyriaWeightedPrompt,
    MusicGenre,
    MusicMood,
)
from .models import GoogleModel

# Lazy SDK guard: module must remain importable even when google-genai is absent.
try:
    from google.genai import types
except ImportError:  # pragma: no cover - exercised when google extra is missing
    types = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from .client import GoogleGenAIClient

logger = logging.getLogger(__name__)

LYRIA_DEFAULT_MODEL: str = LyriaModel.LYRIA_3_5.value
LYRIA_PRO_MODEL: str = LyriaModel.LYRIA_3_PRO.value
LYRIA_CLIP_MODEL: str = LyriaModel.LYRIA_3_CLIP.value
LYRIA_REALTIME_MODEL: str = "models/lyria-realtime-exp"
LYRIA_CLIP_DURATION_SECONDS: float = 30.0
LYRIA_MAX_REFERENCE_IMAGES: int = 10

# Interaction statuses verified from google-genai 3.6.1 InteractionStatus literal.
INTERACTION_TERMINAL_FAILURE_STATUSES = frozenset({"failed", "cancelled", "incomplete", "budget_exceeded"})
INTERACTION_IN_PROGRESS_STATUSES = frozenset({"in_progress", "requires_action", "queued"})

AUDIO_EXTENSION_BY_MIME: Dict[str, str] = {
    "audio/mp3": ".mp3",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg_opus": ".ogg",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/flac": ".flac",
    "audio/aac": ".aac",
    "audio/m4a": ".m4a",
    "audio/webm": ".webm",
    "audio/l16": ".pcm",
    "audio/alaw": ".alaw",
    "audio/mulaw": ".mulaw",
    "audio/aiff": ".aiff",
}

IMAGE_MIME_BY_SUFFIX: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

_DATA_URI_RE = re.compile(r"^data:(?P<mime>[^;]+);base64,(?P<data>.+)$", re.DOTALL)


class LyriaStreamEvent(BaseModel):
    """Normalized SSE event yielded while streaming Lyria Interactions responses."""

    event_type: Literal["audio", "text", "status", "completed", "error"]
    audio_bytes: Optional[bytes] = Field(None, description="Decoded audio chunk bytes for 'audio' events.")
    text: Optional[str] = Field(None, description="Lyrics or structure text delta for 'text' events.")
    mime_type: Optional[str] = Field(None, description="Audio MIME type reported on audio deltas.")
    sample_rate: Optional[int] = Field(None, description="Audio sample rate in Hz, if reported.")
    channels: Optional[int] = Field(None, description="Audio channel count, if reported.")
    interaction_id: Optional[str] = Field(None, description="Interaction identifier when available.")
    status: Optional[str] = Field(None, description="Interaction status string for status/completed events.")
    error: Optional[str] = Field(None, description="Error message for 'error' events.")


def normalize_lyria_model(
    model: Optional[Union[str, LyriaModel, GoogleModel]], default: str = LYRIA_DEFAULT_MODEL
) -> str:
    """Resolve a Lyria model enum or string into its canonical wire identifier.

    Args:
        model: Model enum member, string ID, or ``None``.
        default: Fallback model ID when ``model`` is ``None``.

    Returns:
        Canonical model identifier string.
    """
    if model is None:
        return default
    if isinstance(model, (LyriaModel, GoogleModel)):
        return model.value
    cleaned = str(model).strip()
    return cleaned or default


def build_wav_header(
    sample_rate: int = 48000,
    channels: int = 2,
    sample_width: int = 2,
    data_size: int = 0xFFFFFFFF,
) -> bytes:
    """Build a standard 44-byte RIFF/WAV header for PCM audio streaming or framing.

    Args:
        sample_rate: PCM sample rate in Hz (default 48000 for Lyria RealTime).
        channels: Number of channels (default 2 = stereo).
        sample_width: Bytes per sample (default 2 = 16-bit signed PCM).
        data_size: Byte length of PCM payload, or ``0xFFFFFFFF`` for open-ended streaming.

    Returns:
        44-byte RIFF/WAV header.
    """
    byte_rate = sample_rate * channels * sample_width
    block_align = channels * sample_width
    bits_per_sample = sample_width * 8
    riff_size = 0xFFFFFFFF if data_size >= 0xFFFFFFFF - 36 else 36 + data_size
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )


def pcm_to_wav_bytes(
    pcm_bytes: bytes,
    sample_rate: int = 48000,
    channels: int = 2,
    sample_width: int = 2,
) -> bytes:
    """Wrap raw PCM bytes in a complete in-memory WAV container.

    Args:
        pcm_bytes: Raw interleaved PCM audio bytes.
        sample_rate: PCM sample rate in Hz.
        channels: Number of channels (2 = stereo).
        sample_width: Bytes per sample (2 = 16-bit).

    Returns:
        Complete WAV-formatted audio bytes.
    """
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def compose_lyria_prompt(
    prompt: str,
    *,
    genre: Optional[Union[str, MusicGenre]] = None,
    mood: Optional[Union[str, MusicMood]] = None,
    bpm: Optional[int] = None,
    lyrics: Optional[str] = None,
    instrumental: bool = False,
    duration_hint: Optional[str] = None,
    timeline: Optional[Sequence[str]] = None,
    language: Optional[str] = None,
    negative_prompt: Optional[str] = None,
    model: str = LYRIA_DEFAULT_MODEL,
) -> str:
    """Compose a rich text brief for Lyria 3.5 / 3 Pro / 3 Clip from structured controls.

    Args:
        prompt: Core natural-language description of the track.
        genre: Optional genre hint.
        mood: Optional mood hint.
        bpm: Optional tempo conditioning in BPM.
        lyrics: Optional custom lyrics or section markers (``[Verse]``, ``[Chorus]``, etc.).
        instrumental: If True, instructs the model to produce instrumental-only audio.
        duration_hint: Optional song length or timeline cues (ignored on ``lyria-3-clip-preview``).
        timeline: Optional list of timestamped structure cues (e.g. ``"[0:00 - 0:10] Intro: ..."``).
        language: Optional vocal/lyric language.
        negative_prompt: Optional elements or instruments to avoid.
        model: Target Lyria model ID.

    Returns:
        Enriched prompt string preserving the caller's original wording.
    """
    base = prompt.strip()
    directives: List[str] = []

    if genre:
        genre_str = genre.value if isinstance(genre, MusicGenre) else str(genre)
        directives.append(f"Genre: {genre_str}")
    if mood:
        mood_str = mood.value if isinstance(mood, MusicMood) else str(mood)
        directives.append(f"Mood: {mood_str}")
    if bpm is not None:
        directives.append(f"Tempo: {bpm} BPM")
    if language:
        directives.append(f"Language: {language}")
    if instrumental:
        directives.append("Instrumental only, no vocals")
    if duration_hint:
        if model.removeprefix("models/") == LYRIA_CLIP_MODEL:
            logger.debug("Ignoring duration_hint=%r for fixed 30s model %s", duration_hint, model)
        else:
            directives.append(f"Duration / Structure: {duration_hint}")
    if negative_prompt:
        directives.append(f"Avoid: {negative_prompt}")

    parts = [base]
    if directives:
        parts.append(". ".join(directives) + ".")
    if timeline:
        cleaned_timeline = [line.strip() for line in timeline if line and line.strip()]
        if cleaned_timeline:
            parts.append("\n".join(cleaned_timeline))
    if lyrics and not instrumental:
        parts.append(f"Lyrics:\n{lyrics.strip()}")

    return "\n\n".join(parts)


async def _encode_image_item(item: Union[str, Path, Image.Image, bytes, Dict[str, Any]]) -> Dict[str, Any]:
    """Encode a single multimodal reference image into an Interactions ``ImageContent`` dict."""
    if isinstance(item, dict):
        return item

    if isinstance(item, Image.Image):

        def _pil_to_b64(img: Image.Image) -> str:
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return base64.b64encode(buf.getvalue()).decode("ascii")

        encoded = await asyncio.to_thread(_pil_to_b64, item)
        return {"type": "image", "data": encoded, "mime_type": "image/png"}

    if isinstance(item, bytes):
        encoded = base64.b64encode(item).decode("ascii")
        return {"type": "image", "data": encoded, "mime_type": "image/png"}

    raw_str = str(item).strip()
    if raw_str.startswith(("http://", "https://", "gs://")):
        return {"type": "image", "uri": raw_str}

    data_match = _DATA_URI_RE.match(raw_str)
    if data_match:
        return {
            "type": "image",
            "data": data_match.group("data").strip(),
            "mime_type": data_match.group("mime").strip(),
        }

    def _resolve_existing_path(raw: str) -> Path:
        p = Path(raw).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"Reference image not found: {p}")
        return p

    path = await asyncio.to_thread(_resolve_existing_path, raw_str)

    async with aiofiles.open(path, "rb") as fh:
        raw_bytes = await fh.read()
    mime_type = IMAGE_MIME_BY_SUFFIX.get(path.suffix.lower(), "image/png")
    return {
        "type": "image",
        "data": base64.b64encode(raw_bytes).decode("ascii"),
        "mime_type": mime_type,
    }


async def build_interactions_input(
    prompt_text: str,
    reference_images: Optional[Sequence[Union[str, Path, Image.Image, bytes, Dict[str, Any]]]] = None,
) -> Union[str, List[Dict[str, Any]]]:
    """Build the ``input`` payload for ``client.aio.interactions.create``.

    Returns a plain string when no reference images are provided, or a multimodal
    list of ``TextContent`` + ``ImageContent`` blocks (up to 10 stills) when images
    are supplied.

    Args:
        prompt_text: Composed prompt text.
        reference_images: Optional sequence of up to 10 reference images (paths, URIs,
            data URLs, bytes, PIL Images, or pre-built Interactions content dicts).

    Returns:
        String or list of Interactions content dicts.

    Raises:
        ValueError: If more than 10 reference images are supplied.
    """
    if not reference_images:
        return prompt_text

    if len(reference_images) > LYRIA_MAX_REFERENCE_IMAGES:
        raise ValueError(
            f"Lyria supports at most {LYRIA_MAX_REFERENCE_IMAGES} reference images, got {len(reference_images)}."
        )

    blocks: List[Dict[str, Any]] = [{"type": "text", "text": prompt_text}]
    for img in reference_images:
        blocks.append(await _encode_image_item(img))
    return blocks


def extract_interaction_audio_and_text(
    interaction: Any,
) -> Tuple[Any, Optional[str], CompletionUsage]:
    """Validate an Interaction object and extract its audio block, lyrics/text, and usage.

    Args:
        interaction: Completed ``google.genai.interactions.Interaction`` (or duck-typed mock).

    Returns:
        Tuple of ``(audio_content, lyrics_text, completion_usage)``.

    Raises:
        RuntimeError: If the interaction ended in a terminal failure status or produced no audio.
    """
    status = getattr(interaction, "status", None)
    status_val = getattr(status, "value", status)
    if status_val in INTERACTION_TERMINAL_FAILURE_STATUSES:
        errors = getattr(interaction, "errors", None) or []
        detail = "; ".join(getattr(err, "message", None) or str(err) for err in errors) or f"status={status_val}"
        raise RuntimeError(f"Lyria interaction failed ({status_val}): {detail}")

    audio_content = getattr(interaction, "output_audio", None)
    text_output = getattr(interaction, "output_text", None)

    # Per Google's Lyria 3.5 docs ("Interleaved lyrics and music"), complex responses
    # may interleave multiple text blocks (structural breakdown + lyrics) and audio
    # blocks inside `steps`; always inspect `model_output` steps so nothing is lost.
    steps = getattr(interaction, "steps", None) or []
    collected_texts: List[str] = []
    step_audio = None
    for step in steps:
        if getattr(step, "type", None) != "model_output":
            continue
        for item in getattr(step, "content", None) or []:
            item_type = getattr(item, "type", None)
            if item_type == "audio":
                step_audio = item
            elif item_type == "text" and getattr(item, "text", None):
                collected_texts.append(item.text)

    if audio_content is None:
        audio_content = step_audio
    if collected_texts:
        joined = "\n".join(collected_texts)
        if not text_output or len(joined) > len(text_output):
            text_output = joined

    if audio_content is None:
        raise RuntimeError("Lyria interaction returned no audio output.")

    usage_obj = getattr(interaction, "usage", None)
    usage = CompletionUsage(
        prompt_tokens=getattr(usage_obj, "total_input_tokens", None) or 0,
        completion_tokens=getattr(usage_obj, "total_output_tokens", None) or 0,
        total_tokens=getattr(usage_obj, "total_tokens", None) or 0,
    )
    return audio_content, text_output, usage


async def materialize_interaction_audio(
    audio_content: Any,
    *,
    output_directory: Optional[Union[str, Path]] = None,
    save_to_disk: bool = True,
    api_key: Optional[str] = None,
    timeout: float = 60.0,
) -> Tuple[bytes, Optional[Path], str]:
    """Decode inline base64 audio or fetch URI-delivered audio and optionally persist to disk.

    Args:
        audio_content: ``AudioContent`` object with ``data`` (base64 str/bytes) and/or ``uri``.
        output_directory: Target directory for saved audio file (defaults to ``BASE_DIR/tmp/lyria``).
        save_to_disk: When True, writes the decoded audio to disk.
        api_key: Optional Gemini API key sent as ``x-goog-api-key`` when fetching authenticated URIs.
        timeout: HTTP download timeout in seconds for URI delivery.

    Returns:
        Tuple of ``(raw_audio_bytes, saved_file_path_or_none, resolved_mime_type)``.

    Raises:
        RuntimeError: If neither inline data nor URI is available, or decoding/downloading fails.
    """
    mime_type = getattr(audio_content, "mime_type", None) or "audio/mp3"
    data = getattr(audio_content, "data", None)
    uri = getattr(audio_content, "uri", None)

    raw_bytes: bytes
    if data is not None:
        if isinstance(data, bytes):
            raw_bytes = data
        elif isinstance(data, str):
            try:
                raw_bytes = base64.b64decode(data)
            except Exception as exc:
                raise RuntimeError(f"Failed to decode base64 Lyria audio payload: {exc}") from exc
        else:
            raise RuntimeError(f"Unsupported Lyria audio data type: {type(data).__name__}")
        if not raw_bytes:
            raise RuntimeError("Lyria inline audio payload decoded to zero bytes.")
    elif uri:
        headers: Dict[str, str] = {}
        if api_key:
            headers["x-goog-api-key"] = api_key
        async with aiohttp.ClientSession() as session:
            async with session.get(uri, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    err_body = await resp.text()
                    raise RuntimeError(f"Failed to download Lyria audio URI ({resp.status}): {err_body[:300]}")
                raw_bytes = await resp.read()
                if not mime_type and resp.content_type:
                    mime_type = resp.content_type
        if not raw_bytes:
            raise RuntimeError("Downloaded Lyria audio URI was empty.")
    else:
        raise RuntimeError("Lyria AudioContent contains neither inline data nor a downloadable URI.")

    saved_path: Optional[Path] = None
    if save_to_disk:
        out_dir = Path(output_directory) if output_directory else Path(BASE_DIR) / "tmp" / "lyria"
        await asyncio.to_thread(out_dir.mkdir, parents=True, exist_ok=True)
        ext = AUDIO_EXTENSION_BY_MIME.get(mime_type.lower(), ".mp3")
        saved_path = out_dir / f"lyria_{uuid.uuid4().hex[:10]}{ext}"
        async with aiofiles.open(saved_path, "wb") as fh:
            await fh.write(raw_bytes)

    return raw_bytes, saved_path, mime_type


def normalize_weighted_prompts(
    prompt: Optional[str] = None,
    *,
    genre: Optional[Union[str, MusicGenre]] = None,
    mood: Optional[Union[str, MusicMood]] = None,
    weighted_prompts: Optional[
        Sequence[Union[str, Tuple[str, float], LyriaWeightedPrompt, Dict[str, Any], Any]]
    ] = None,
) -> List[Any]:
    """Convert flexible prompt arguments into a list of ``google.genai.types.WeightedPrompt``.

    Args:
        prompt: Optional primary prompt string (weight 1.0).
        genre: Optional genre hint (weight 0.8).
        mood: Optional mood hint (weight 0.8).
        weighted_prompts: Optional sequence of weighted prompt specs.

    Returns:
        List of ``types.WeightedPrompt`` instances.

    Raises:
        RuntimeError: If ``google-genai`` is not installed.
        ValueError: If no prompts are provided or a prompt has invalid weight/text.
    """
    if types is None:
        raise RuntimeError("google-genai is not installed.")

    result: List[Any] = []
    if prompt and prompt.strip():
        result.append(types.WeightedPrompt(text=prompt.strip(), weight=1.0))
    if genre:
        genre_str = genre.value if isinstance(genre, MusicGenre) else str(genre)
        result.append(types.WeightedPrompt(text=f"Genre: {genre_str}", weight=0.8))
    if mood:
        mood_str = mood.value if isinstance(mood, MusicMood) else str(mood)
        result.append(types.WeightedPrompt(text=f"Mood: {mood_str}", weight=0.8))

    if weighted_prompts:
        for item in weighted_prompts:
            if isinstance(item, types.WeightedPrompt):
                result.append(item)
            elif isinstance(item, LyriaWeightedPrompt):
                result.append(types.WeightedPrompt(text=item.text, weight=item.weight))
            elif isinstance(item, tuple) and len(item) == 2:
                text_val, weight_val = item
                validated = LyriaWeightedPrompt(text=str(text_val), weight=float(weight_val))
                result.append(types.WeightedPrompt(text=validated.text, weight=validated.weight))
            elif isinstance(item, dict):
                validated = LyriaWeightedPrompt(**item)
                result.append(types.WeightedPrompt(text=validated.text, weight=validated.weight))
            elif isinstance(item, str):
                validated = LyriaWeightedPrompt(text=item, weight=1.0)
                result.append(types.WeightedPrompt(text=validated.text, weight=validated.weight))
            else:
                raise ValueError(f"Unsupported weighted prompt entry: {item!r}")

    if not result:
        raise ValueError("At least one prompt or weighted_prompts entry is required.")
    return result


def build_live_music_config(
    *,
    bpm: Optional[int] = None,
    temperature: Optional[float] = None,
    density: Optional[float] = None,
    brightness: Optional[float] = None,
    guidance: Optional[float] = None,
    top_k: Optional[int] = None,
    seed: Optional[int] = None,
    scale: Optional[Union[str, LyriaScale, Any]] = None,
    mute_bass: Optional[bool] = None,
    mute_drums: Optional[bool] = None,
    only_bass_and_drums: Optional[bool] = None,
    music_generation_mode: Optional[Union[str, LyriaMusicMode, Any]] = None,
) -> Any:
    """Build a ``google.genai.types.LiveMusicGenerationConfig`` from Lyria Live parameters.

    Only non-``None`` fields are forwarded so unset fields defer cleanly to server defaults.

    Returns:
        Configured ``types.LiveMusicGenerationConfig`` instance.

    Raises:
        RuntimeError: If ``google-genai`` is not installed.
        ValueError: If ``scale`` or ``music_generation_mode`` is unrecognized.
    """
    if types is None:
        raise RuntimeError("google-genai is not installed.")

    kwargs: Dict[str, Any] = {}
    if bpm is not None:
        kwargs["bpm"] = bpm
    if temperature is not None:
        kwargs["temperature"] = temperature
    if density is not None:
        kwargs["density"] = density
    if brightness is not None:
        kwargs["brightness"] = brightness
    if guidance is not None:
        kwargs["guidance"] = guidance
    if top_k is not None:
        kwargs["top_k"] = top_k
    if seed is not None:
        kwargs["seed"] = seed
    if mute_bass is not None:
        kwargs["mute_bass"] = mute_bass
    if mute_drums is not None:
        kwargs["mute_drums"] = mute_drums
    if only_bass_and_drums is not None:
        kwargs["only_bass_and_drums"] = only_bass_and_drums

    if scale is not None:
        if isinstance(scale, types.Scale):
            kwargs["scale"] = scale
        else:
            scale_str = scale.value if isinstance(scale, LyriaScale) else str(scale).upper()
            try:
                kwargs["scale"] = types.Scale(scale_str)
            except ValueError as exc:
                raise ValueError(f"Unsupported Lyria scale: {scale!r}") from exc

    if music_generation_mode is not None:
        if isinstance(music_generation_mode, types.MusicGenerationMode):
            kwargs["music_generation_mode"] = music_generation_mode
        else:
            mode_str = (
                music_generation_mode.value
                if isinstance(music_generation_mode, LyriaMusicMode)
                else str(music_generation_mode).upper()
            )
            try:
                kwargs["music_generation_mode"] = types.MusicGenerationMode(mode_str)
            except ValueError as exc:
                raise ValueError(f"Unsupported Lyria music_generation_mode: {music_generation_mode!r}") from exc

    return types.LiveMusicGenerationConfig(**kwargs)


def parse_interactions_sse_event(event: Any) -> Optional[LyriaStreamEvent]:
    """Normalize a raw ``google.genai.interactions`` SSE event into a :class:`LyriaStreamEvent`."""
    event_type = getattr(event, "event_type", None)

    if event_type == "step.delta":
        delta = getattr(event, "delta", None)
        delta_type = getattr(delta, "type", None)
        if delta_type == "audio":
            raw_data = getattr(delta, "data", None)
            audio_bytes = (
                base64.b64decode(raw_data)
                if isinstance(raw_data, str) and raw_data
                else (raw_data if isinstance(raw_data, bytes) else None)
            )
            return LyriaStreamEvent(
                event_type="audio",
                audio_bytes=audio_bytes,
                mime_type=getattr(delta, "mime_type", None),
                sample_rate=getattr(delta, "sample_rate", None) or getattr(delta, "rate", None),
                channels=getattr(delta, "channels", None),
            )
        if delta_type == "text":
            return LyriaStreamEvent(
                event_type="text",
                text=getattr(delta, "text", None),
            )
        return None

    if event_type == "interaction.completed":
        inter = getattr(event, "interaction", None)
        return LyriaStreamEvent(
            event_type="completed",
            interaction_id=getattr(inter, "id", None),
            status=getattr(inter, "status", "completed"),
        )

    if event_type in ("interaction.created", "interaction.status_update"):
        inter = getattr(event, "interaction", None)
        return LyriaStreamEvent(
            event_type="status",
            interaction_id=getattr(inter, "id", None),
            status=getattr(inter, "status", None) or getattr(event, "status", None),
        )

    if event_type == "error":
        err = getattr(event, "error", None)
        msg = getattr(err, "message", None) or str(err) if err is not None else "Unknown Lyria streaming error"
        return LyriaStreamEvent(event_type="error", error=msg)

    return None


class LyriaLiveSession:
    """Interactive async context manager for the Gemini Lyria RealTime Live Music API.

    Wraps ``client.aio.live.music.connect(...)`` with full real-time controls matching
    Google's Live API reference: dynamic weighted prompt steering, live config updates
    (BPM, density, brightness, guidance, scale, stem muting, generation mode), playback
    controls (``play``, ``pause``, ``stop``, ``reset_context``), filtered prompt capture,
    and deterministic client cleanup.

    Example::

        async with client.live_music_session() as session:
            await session.set_weighted_prompts([("minimal techno", 1.0), ("warm analog bass", 0.6)])
            await session.set_config(bpm=124, density=0.6, scale=LyriaScale.C_MAJOR_A_MINOR)
            await session.play()
            async for pcm_bytes, mime_type in session.receive_audio_chunks(max_seconds=15):
                ...
    """

    def __init__(
        self,
        owner: "GoogleGenAIClient",
        *,
        model: str = LYRIA_REALTIME_MODEL,
        client: Optional[Any] = None,
        api_version: Optional[str] = None,
    ) -> None:
        self._owner = owner
        self._model = model if model.startswith("models/") else f"models/{model}"
        self._injected_client = client
        self._api_version = api_version or "v1beta"
        self._owned_client: Optional[Any] = None
        self._connect_cm: Optional[Any] = None
        self._session: Optional[Any] = None
        self._current_config: Dict[str, Any] = {}
        self._is_playing: bool = False
        self.filtered_prompts: List[Dict[str, Any]] = []
        self.logger = logging.getLogger(self.__class__.__name__)

    async def __aenter__(self) -> "LyriaLiveSession":
        if types is None:
            raise RuntimeError("google-genai is not installed.")
        if self._injected_client is not None:
            music_client = self._injected_client
        else:
            music_client = await self._owner.get_client(http_options={"api_version": self._api_version})
            self._owned_client = music_client

        self._connect_cm = music_client.aio.live.music.connect(model=self._model)
        try:
            self._session = await self._connect_cm.__aenter__()
        except Exception:
            if self._owned_client is not None:
                with contextlib.suppress(Exception):
                    await self._owned_client.aio.aclose()
                self._owned_client = None
            raise
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._connect_cm is not None:
            with contextlib.suppress(Exception):
                await self._connect_cm.__aexit__(exc_type, exc_val, exc_tb)
            self._connect_cm = None
            self._session = None
        if self._owned_client is not None:
            with contextlib.suppress(Exception):
                await self._owned_client.aio.aclose()
            self._owned_client = None

    def _require_session(self) -> Any:
        if self._session is None:
            raise RuntimeError("LyriaLiveSession is not connected. Use 'async with client.live_music_session():'.")
        return self._session

    async def set_weighted_prompts(
        self,
        prompts: Sequence[Union[str, Tuple[str, float], LyriaWeightedPrompt, Dict[str, Any], Any]],
    ) -> None:
        """Dynamically steer the live music stream with one or more weighted prompts."""
        session = self._require_session()
        normalized = normalize_weighted_prompts(weighted_prompts=prompts)
        await session.set_weighted_prompts(prompts=normalized)

    async def set_config(
        self,
        *,
        bpm: Optional[int] = None,
        temperature: Optional[float] = None,
        density: Optional[float] = None,
        brightness: Optional[float] = None,
        guidance: Optional[float] = None,
        top_k: Optional[int] = None,
        seed: Optional[int] = None,
        scale: Optional[Union[str, LyriaScale, Any]] = None,
        mute_bass: Optional[bool] = None,
        mute_drums: Optional[bool] = None,
        only_bass_and_drums: Optional[bool] = None,
        music_generation_mode: Optional[Union[str, LyriaMusicMode, Any]] = None,
        auto_reset_context: bool = False,
    ) -> None:
        """Replace the full live music generation configuration.

        Note: Per Google's Live Music API specification, omitted fields reset to
        server defaults. Use :meth:`update_config` to merge a partial update onto
        the current configuration. When ``auto_reset_context=True`` and ``bpm``
        or ``scale`` changed while playing, ``reset_context()`` is invoked
        automatically so the change takes effect immediately.
        """
        session = self._require_session()
        prev_bpm = self._current_config.get("bpm")
        prev_scale = self._current_config.get("scale")

        raw_fields = {
            "bpm": bpm,
            "temperature": temperature,
            "density": density,
            "brightness": brightness,
            "guidance": guidance,
            "top_k": top_k,
            "seed": seed,
            "scale": scale,
            "mute_bass": mute_bass,
            "mute_drums": mute_drums,
            "only_bass_and_drums": only_bass_and_drums,
            "music_generation_mode": music_generation_mode,
        }
        config = build_live_music_config(**raw_fields)
        await session.set_music_generation_config(config=config)
        self._current_config = {k: v for k, v in raw_fields.items() if v is not None}

        if auto_reset_context and self._is_playing:
            bpm_changed = bpm is not None and bpm != prev_bpm
            scale_changed = scale is not None and scale != prev_scale
            if bpm_changed or scale_changed:
                await self.reset_context()

    async def update_config(
        self,
        *,
        auto_reset_context: bool = True,
        **changes: Any,
    ) -> None:
        """Merge partial config updates onto the current config and resend the full config.

        Prevents unintended resets of previously configured Live Music parameters,
        and automatically calls ``reset_context()`` when ``bpm`` or ``scale`` changes
        while playing (unless ``auto_reset_context=False``).
        """
        merged = dict(self._current_config)
        for key, value in changes.items():
            if value is not None:
                merged[key] = value
        await self.set_config(auto_reset_context=auto_reset_context, **merged)

    async def play(self) -> None:
        """Start or resume real-time music generation."""
        await self._require_session().play()
        self._is_playing = True

    async def pause(self) -> None:
        """Pause real-time music generation while keeping context."""
        await self._require_session().pause()
        self._is_playing = False

    async def stop(self) -> None:
        """Stop real-time music generation and reset context while retaining config."""
        await self._require_session().stop()
        self._is_playing = False

    async def reset_context(self) -> None:
        """Reset musical context (e.g. after major BPM or scale changes) without stopping."""
        await self._require_session().reset_context()

    async def receive(self) -> AsyncIterator[Any]:
        """Yield raw ``LiveMusicServerMessage`` objects from the WebSocket session."""
        session = self._require_session()
        async for message in session.receive():
            filtered = getattr(message, "filtered_prompt", None)
            if filtered is not None:
                entry = {
                    "text": getattr(filtered, "text", None),
                    "reason": getattr(filtered, "filtered_reason", None),
                }
                self.filtered_prompts.append(entry)
                self.logger.warning(
                    "Lyria RealTime filtered prompt %r: %s",
                    entry["text"],
                    entry["reason"],
                )
            yield message

    async def receive_audio_chunks(
        self,
        *,
        max_seconds: Optional[float] = None,
    ) -> AsyncIterator[Tuple[bytes, Optional[str]]]:
        """Yield ``(pcm_bytes, mime_type)`` tuples from the live music stream.

        Args:
            max_seconds: Optional wall-clock duration bound in seconds.

        Yields:
            Tuples of ``(raw_pcm_bytes, mime_type)``.
        """
        start = time.monotonic()
        async for message in self.receive():
            if max_seconds is not None and (time.monotonic() - start) >= max_seconds:
                break
            content = getattr(message, "server_content", None)
            chunks = getattr(content, "audio_chunks", None) if content else None
            if not chunks:
                continue
            for chunk in chunks:
                if chunk.data:
                    yield chunk.data, getattr(chunk, "mime_type", None)


def resolve_lyria_generation_request(
    prompt: Union[str, LyriaGenerationRequest],
    *,
    model: Optional[Union[str, LyriaModel, GoogleModel]] = None,
    genre: Optional[Union[str, MusicGenre]] = None,
    mood: Optional[Union[str, MusicMood]] = None,
    bpm: Optional[int] = None,
    lyrics: Optional[str] = None,
    instrumental: Optional[bool] = None,
    duration_hint: Optional[str] = None,
    timeline: Optional[Sequence[str]] = None,
    language: Optional[str] = None,
    negative_prompt: Optional[str] = None,
    reference_images: Optional[Sequence[Any]] = None,
    response_modalities: Optional[List[Literal["audio", "text"]]] = None,
    audio_format: Optional[Union[LyriaAudioFormat, Dict[str, Any], LyriaAudioMimeType, str]] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    seed: Optional[int] = None,
    system_instruction: Optional[str] = None,
    previous_interaction_id: Optional[str] = None,
    store: Optional[bool] = None,
    background: Optional[bool] = None,
    service_tier: Optional[Literal["flex", "standard", "priority", "deferred"]] = None,
    timeout: Optional[int] = None,
    client_model: Optional[Union[str, LyriaModel, GoogleModel]] = None,
) -> Tuple[LyriaGenerationRequest, Optional[List[Any]]]:
    """Merge a plain prompt or :class:`LyriaGenerationRequest` with explicit kwargs.

    Individual keyword arguments always take precedence over fields in ``prompt`` when
    ``prompt`` is a :class:`LyriaGenerationRequest`.

    Returns:
        Tuple of ``(resolved_request, raw_reference_images)`` where ``raw_reference_images``
        may contain non-string items such as ``PIL.Image.Image``, ``Path``, or ``bytes``.
    """
    if isinstance(prompt, LyriaGenerationRequest):
        base_data = prompt.model_dump()
        base_refs = list(prompt.reference_images) if prompt.reference_images else None
    else:
        base_data = {"prompt": prompt}
        base_refs = None

    resolved_model_arg: Optional[str] = None
    if model is not None:
        resolved_model_arg = normalize_lyria_model(model)
    elif "model" in base_data and base_data["model"]:
        resolved_model_arg = normalize_lyria_model(base_data["model"])
    elif client_model is not None:
        cm = normalize_lyria_model(client_model)
        if LyriaModel.is_interactions_model(cm):
            resolved_model_arg = cm

    if resolved_model_arg:
        base_data["model"] = resolved_model_arg

    overrides: Dict[str, Any] = {
        "genre": genre,
        "mood": mood,
        "bpm": bpm,
        "lyrics": lyrics,
        "instrumental": instrumental,
        "duration_hint": duration_hint,
        "timeline": list(timeline) if timeline is not None else None,
        "language": language,
        "negative_prompt": negative_prompt,
        "response_modalities": response_modalities,
        "temperature": temperature,
        "top_p": top_p,
        "seed": seed,
        "system_instruction": system_instruction,
        "previous_interaction_id": previous_interaction_id,
        "store": store,
        "background": background,
        "service_tier": service_tier,
        "timeout": timeout,
    }
    for key, value in overrides.items():
        if value is not None:
            base_data[key] = value

    if audio_format is not None:
        if isinstance(audio_format, LyriaAudioFormat):
            base_data["audio_format"] = audio_format
        elif isinstance(audio_format, dict):
            base_data["audio_format"] = LyriaAudioFormat(**audio_format)
        elif isinstance(audio_format, LyriaAudioMimeType):
            base_data["audio_format"] = LyriaAudioFormat(mime_type=audio_format)
        elif isinstance(audio_format, str):
            base_data["audio_format"] = LyriaAudioFormat(mime_type=LyriaAudioMimeType(audio_format))
        else:
            raise ValueError(f"Unsupported audio_format: {audio_format!r}")

    raw_refs: Optional[List[Any]] = list(reference_images) if reference_images is not None else base_refs
    # Keep string-only refs on the Pydantic model; arbitrary objects (PIL/Path/bytes) stay in raw_refs.
    if raw_refs is not None:
        if len(raw_refs) > LYRIA_MAX_REFERENCE_IMAGES:
            raise ValueError(
                f"Lyria supports at most {LYRIA_MAX_REFERENCE_IMAGES} reference images, got {len(raw_refs)}."
            )
        base_data["reference_images"] = [
            item if isinstance(item, str) else f"<{type(item).__name__}>" for item in raw_refs
        ]

    req = LyriaGenerationRequest(**base_data)
    return req, raw_refs


__all__ = [
    "AUDIO_EXTENSION_BY_MIME",
    "IMAGE_MIME_BY_SUFFIX",
    "INTERACTION_IN_PROGRESS_STATUSES",
    "INTERACTION_TERMINAL_FAILURE_STATUSES",
    "LYRIA_CLIP_DURATION_SECONDS",
    "LYRIA_CLIP_MODEL",
    "LYRIA_DEFAULT_MODEL",
    "LYRIA_MAX_REFERENCE_IMAGES",
    "LYRIA_PRO_MODEL",
    "LYRIA_REALTIME_MODEL",
    "LyriaLiveSession",
    "LyriaStreamEvent",
    "build_interactions_input",
    "build_live_music_config",
    "build_wav_header",
    "compose_lyria_prompt",
    "extract_interaction_audio_and_text",
    "materialize_interaction_audio",
    "normalize_lyria_model",
    "normalize_weighted_prompts",
    "parse_interactions_sse_event",
    "pcm_to_wav_bytes",
    "resolve_lyria_generation_request",
]
