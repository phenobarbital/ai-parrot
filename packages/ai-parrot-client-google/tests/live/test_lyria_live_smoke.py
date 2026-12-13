"""Opt-in live smoke tests for Google Lyria (3.5, 3 Clip, RealTime).

Run explicitly with::

    pytest packages/ai-parrot-client-google/tests/live/test_lyria_live_smoke.py -m live -v

Skipped automatically when no Gemini API key is configured.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from navconfig import config

from parrot.clients.google import GoogleGenAIClient
from parrot.models import AIMessage
from parrot.models.google import LyriaModel, LyriaScale


def _resolve_gemini_api_key() -> str | None:
    return (
        os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or config.get("GEMINI_API_KEY")
        or config.get("GOOGLE_API_KEY")
    )


_HAS_API_KEY = bool(_resolve_gemini_api_key())

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not _HAS_API_KEY, reason="GEMINI_API_KEY / GOOGLE_API_KEY not configured"),
]


@pytest.mark.asyncio
async def test_live_lyria_3_clip_30s(tmp_path: Path):
    """Smoke test: generate a 30-second instrumental clip with lyria-3-clip-preview."""
    client = GoogleGenAIClient(api_key=_resolve_gemini_api_key(), vertexai=False)
    try:
        msg = await client.generate_music_clip(
            prompt="Warm acoustic guitar arpeggio with gentle ambient pad",
            bpm=95,
            instrumental=True,
            output_directory=tmp_path,
            timeout=120,
        )
        assert isinstance(msg, AIMessage)
        assert msg.model == LyriaModel.LYRIA_3_CLIP.value
        assert msg.files and msg.files[0].exists()
        assert msg.files[0].stat().st_size > 10_000
        assert msg.output.duration_seconds == 30.0
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_live_lyria_3_5_song(tmp_path: Path):
    """Smoke test: generate a short song with lyrics using lyria-3.5."""
    client = GoogleGenAIClient(api_key=_resolve_gemini_api_key(), vertexai=False)
    try:
        msg = await client.generate_music(
            prompt="Upbeat indie folk track with acoustic guitar and light percussion",
            model=LyriaModel.LYRIA_3_5,
            bpm=112,
            duration_hint="45 seconds",
            output_directory=tmp_path,
            timeout=180,
        )
        assert isinstance(msg, AIMessage)
        assert msg.model == LyriaModel.LYRIA_3_5.value
        assert msg.files and msg.files[0].exists()
        assert msg.files[0].stat().st_size > 10_000
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_live_lyria_realtime_session():
    """Smoke test: connect to Lyria RealTime via live_music_session and receive PCM chunks."""
    client = GoogleGenAIClient(api_key=_resolve_gemini_api_key(), vertexai=False)
    try:
        received_bytes = 0
        async with client.live_music_session() as session:
            await session.set_weighted_prompts([("Minimal lo-fi piano", 1.0)])
            await session.set_config(bpm=85, density=0.4, scale=LyriaScale.C_MAJOR_A_MINOR)
            await session.play()
            async for chunk, _mime in session.receive_audio_chunks(max_seconds=10.0):
                received_bytes += len(chunk)
                if received_bytes >= 192_000:  # >= 1 second of 48kHz stereo 16-bit PCM
                    break
            await session.stop()
        assert received_bytes >= 192_000
    finally:
        await client.close()
