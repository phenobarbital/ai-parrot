from __future__ import annotations
from typing import TYPE_CHECKING, Any, AsyncIterator, Dict, List, Literal, Optional, Union, Sequence
import logging
import asyncio
import contextlib
from datetime import datetime
from functools import partial
import time
import json
from pathlib import Path
import base64
import io
import tempfile
import uuid
import os
import shutil
import aiohttp
import aiofiles
from PIL import Image
from navconfig import BASE_DIR

# Lazy SDK guard: see ``client.py`` for the rationale. The mixin must import
# even when google-genai is not installed; instantiating
# ``GoogleGenAIClient`` is what raises the actionable ImportError.
try:
    from google.genai import types
    from google.genai.types import (
        Part,
        ModelContent,
        UserContent,
    )
except ImportError:  # pragma: no cover - exercised when extra is missing
    types = None  # type: ignore[assignment]
    Part = None  # type: ignore[assignment]
    ModelContent = None  # type: ignore[assignment]
    UserContent = None  # type: ignore[assignment]
from ...memory.render import HistoryMessage
from ...models import (
    AIMessage,
    AIMessageFactory,
    CompletionUsage,
    ImageGenerationPrompt,
    SpeakerConfig,
    SpeechGenerationPrompt,
    VideoGenerationPrompt,
    VideoGenInput,
    VideoResolution,
)
from ...models.google import (
    TTSVoice,
    MusicGenre,
    MusicMood,
    LyriaModel,
    LyriaScale,
    LyriaMusicMode,
    LyriaAudioMimeType,
    LyriaAudioFormat,
    LyriaWeightedPrompt,
    LyriaGenerationRequest,
    LyriaGenerationResult,
    AspectRatio,
    ImageResolution,
    ConversationalScriptConfig,
    FictionalSpeaker,
    ALL_VOICE_PROFILES,
    VideoReelRequest,
    VideoReelScene,
    ReelArtifact,
    ReelResult,
    ReelSceneResult,
)
from .lyria import (
    INTERACTION_IN_PROGRESS_STATUSES,
    LYRIA_CLIP_DURATION_SECONDS,
    LYRIA_CLIP_MODEL,
    LYRIA_REALTIME_MODEL,
    LyriaLiveSession,
    LyriaStreamEvent,
    build_interactions_input,
    build_live_music_config,
    compose_lyria_prompt,
    extract_interaction_audio_and_text,
    materialize_interaction_audio,
    normalize_lyria_model,
    normalize_weighted_prompts,
    parse_interactions_sse_event,
    resolve_lyria_generation_request,
)
from .models import GoogleModel
from ...exceptions import SpeechGenerationError
from parrot.interfaces.file import FileManagerInterface
from parrot.tools.filemanager import FileManagerFactory
import importlib.util

# moviepy is heavy (~3-5s, pulls FFmpeg detection + audio FX chain). Only
# the _strip_audio / video assembly methods use it. We probe availability
# at import time and import the actual symbols lazily at point of use.
MOVIEPY_AVAILABLE = importlib.util.find_spec("moviepy") is not None

if TYPE_CHECKING:
    # Type-hint-only imports (FEAT-564 TASK-3330) — never imported at
    # runtime, so no eager provider-module import happens at class-load time.
    from .reel.clip import GeneratedReelClip
    from .reel.errors import ReelError


def _reel_scene_deadline_seconds() -> float:
    """Server-configurable per-scene generation deadline (spec §2 item 10, default 600s)."""
    return float(os.environ.get("VIDEO_REEL_SCENE_DEADLINE_SECONDS", "600"))


def _reel_job_deadline_seconds() -> float:
    """Server-configurable job deadline (spec §2 item 10, default 3600s)."""
    return float(os.environ.get("VIDEO_REEL_JOB_DEADLINE_SECONDS", "3600"))


class _ReelRunContext:
    """Internal per-job context threaded through scene processing (FEAT-564 TASK-3330/3331).

    Not part of any public interface — a plain container so ``_process_scene``
    doesn't need a dozen positional parameters, and so the generated clip/
    narration paths it produces (needed by the caller's timeline-planning
    step, but not part of ``ReelSceneResult``'s typed shape) have somewhere
    to live.

    Args:
        request: The reel request being processed.
        registry: The resolved ``VideoProfileRegistry`` for this job.
        api_surface: The API surface (``"gemini_developer"`` or ``"vertex"``).
        output_directory: Per-job local working directory.
        job_deadline: Absolute ``time.monotonic()``-comparable job deadline —
            every per-scene budget shares what remains of it (TASK-3331:
            "transport budgets share remaining absolute deadline").
        scene_deadline_seconds: Per-scene generation deadline ceiling (spec
            §2 item 10); the EFFECTIVE budget for any given scene is never
            more than what remains of ``job_deadline`` either.
    """

    def __init__(
        self,
        *,
        request: VideoReelRequest,
        registry: Any,
        api_surface: str,
        output_directory: Path,
        job_deadline: float,
        scene_deadline_seconds: Optional[float] = None,
    ) -> None:
        self.request = request
        self.registry = registry
        self.api_surface = api_surface
        self.output_directory = output_directory
        self.job_deadline = job_deadline
        self.scene_deadline_seconds = (
            scene_deadline_seconds if scene_deadline_seconds is not None else _reel_scene_deadline_seconds()
        )
        self.clips: dict = {}
        # Resolved VideoModelProfile per scene index, stashed as soon as
        # profile resolution succeeds in `_process_scene` — BEFORE any
        # paid provider call. Lets `_failed_scene_result` report the real
        # backend/model for a scene that failed AFTER resolution instead
        # of a hardcoded placeholder (code-review finding, TASK-3331).
        self.resolved_profiles: dict = {}
        self.narration_paths: dict = {}
        self.narration_durations: dict = {}

    def effective_scene_timeout_seconds(self) -> float:
        """The scene deadline, clamped to whatever remains of the shared job deadline.

        Never more than ``scene_deadline_seconds`` even early in a job, and
        never more than the job's own remaining budget late in a job — this
        is the "transport budgets share remaining absolute deadline"
        requirement (TASK-3331).
        """
        remaining_job_seconds = max(0.0, self.job_deadline - time.monotonic())
        return min(self.scene_deadline_seconds, remaining_job_seconds)


class GoogleGeneration:
    """
    Mixin class for Google Generative AI generation capabilities (Image, Video, Audio).
    """

    logger: logging.Logger

    async def generate_images(
        self,
        prompt: Union[str, ImageGenerationPrompt],
        model: Optional[Union[str, GoogleModel]] = None,
        reference_image: Optional[Path] = None,
        output_directory: Optional[Path] = None,
        aspect_ratio: Optional[str] = None,
        resolution: Optional[str] = None,
        number_of_images: Optional[int] = None,
        negative_prompt: Optional[str] = None,
        person_generation: Optional[str] = None,
        safety_filter_level: Optional[str] = None,
        seed: Optional[int] = None,
        add_watermark: Optional[bool] = None,
        output_mime_type: Optional[str] = None,
        service_tier: Optional[str] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        **kwargs: Any,
    ) -> AIMessage:
        """
        Generates images using Google's Imagen models.

        Accepts either a plain ``str`` prompt or a fully-specified
        :class:`~parrot.models.ImageGenerationPrompt`. Individual kwargs always
        take precedence over fields inside ``ImageGenerationPrompt``.

        This method is homologated with :meth:`generate_image` (the Gemini
        backend): both share the same attribute surface. ``service_tier`` is
        accepted here for signature parity but ignored with a debug log, since
        the Imagen ``generate_images`` API does not support it.

        Args:
            prompt: Text prompt or ``ImageGenerationPrompt`` describing the image.
            model: Imagen model to use (default: imagen-4).
            reference_image: Optional reference image for guidance.
            output_directory: Directory to save generated images.
            aspect_ratio: Aspect ratio (e.g., '1:1', '16:9').
            resolution: Desired image size (e.g., '1K', '2K').
            number_of_images: Number of images to generate.
            negative_prompt: Description of what to avoid in the image.
            person_generation: Person generation policy ('allow_all',
                'allow_adult', 'dont_allow').
            safety_filter_level: Safety filter threshold.
            seed: Optional seed for reproducible generation.
            add_watermark: Whether to add a SynthID watermark.
            output_mime_type: Output image MIME type.
            service_tier: Gemini-only; ignored by the Imagen backend.
            user_id: Conversation user id (reserved).
            session_id: Conversation session id (reserved).

        Returns:
            AIMessage containing the generated image(s).
        """
        # --- Unpack ImageGenerationPrompt; explicit kwargs win -----------------
        vin: Optional[ImageGenerationPrompt] = None
        styles: List[str] = []
        if isinstance(prompt, ImageGenerationPrompt):
            vin = prompt
            prompt_text = vin.prompt
            styles = vin.styles or []
        else:
            prompt_text = prompt

        def _resolve(value, field: str, default):
            if value is not None:
                return value
            if vin is not None:
                return getattr(vin, field)
            return default

        model = _resolve(model, "model", GoogleModel.IMAGEN_4)
        aspect_ratio = _resolve(aspect_ratio, "aspect_ratio", "1:1")
        resolution = _resolve(resolution, "resolution", None)
        number_of_images = _resolve(number_of_images, "number_of_images", 1)
        negative_prompt = _resolve(negative_prompt, "negative_prompt", None)
        person_generation = _resolve(person_generation, "person_generation", "allow_adult")
        safety_filter_level = _resolve(safety_filter_level, "safety_filter_level", "BLOCK_ONLY_HIGH")
        # In Gemini Developer API mode, Imagen only supports "BLOCK_LOW_AND_ABOVE" for safety settings.
        if not getattr(self, "vertexai", False):
            if safety_filter_level != "BLOCK_LOW_AND_ABOVE":
                self.logger.warning(
                    f"safety_filter_level={safety_filter_level!r} is not supported by "
                    "Imagen under Gemini Developer API mode. Forcing 'BLOCK_LOW_AND_ABOVE'."
                )
                safety_filter_level = "BLOCK_LOW_AND_ABOVE"
        seed = _resolve(seed, "seed", None)
        add_watermark = bool(_resolve(add_watermark, "add_watermark", False))
        output_mime_type = _resolve(output_mime_type, "output_mime_type", "image/png")
        service_tier = _resolve(service_tier, "service_tier", None)

        model = model.value if isinstance(model, GoogleModel) else model
        if service_tier:
            self.logger.debug(
                f"service_tier={service_tier!r} is ignored by generate_images "
                "(Imagen backend); use generate_image (Gemini) for that attribute."
            )

        # Ensure client is fully initialized and cached for the current loop
        await self._ensure_client(model=model)

        image_provider = "google_imagen"
        self.logger.info(f"Starting image generation with model: {model}")

        full_prompt = prompt_text
        if styles:
            full_prompt += ", " + ", ".join(styles)

        if reference_image:
            self.logger.info(f"Using reference image: {reference_image}")
            if not await asyncio.to_thread(reference_image.exists):
                raise FileNotFoundError(f"Reference image not found: {reference_image}")
            # Load the reference image
            ref_image = Image.open(reference_image)
            full_prompt = [full_prompt, ref_image]

        config_kwargs: dict = {
            "number_of_images": number_of_images,
            "output_mime_type": output_mime_type,
            "safety_filter_level": safety_filter_level,
            "person_generation": person_generation,
            "aspect_ratio": aspect_ratio,
        }
        if resolution is not None:
            config_kwargs["image_size"] = resolution

        # add_watermark, negative_prompt, and seed are only supported in Vertex AI (Enterprise) mode
        # inside GenerateImagesConfig; Gemini Developer API raises ValueError if passed.
        if getattr(self, "vertexai", False):
            config_kwargs["add_watermark"] = add_watermark
            if negative_prompt:
                config_kwargs["negative_prompt"] = negative_prompt
            if seed is not None:
                config_kwargs["seed"] = seed
        else:
            if add_watermark:
                self.logger.warning(
                    "add_watermark parameter is only supported in Gemini Enterprise "
                    "Agent Platform mode (Vertex AI) and is ignored in Developer API mode."
                )
            if negative_prompt:
                self.logger.warning(
                    "negative_prompt parameter is only supported in Gemini Enterprise "
                    "Agent Platform mode (Vertex AI) and is ignored in Developer API mode."
                )
            if seed is not None:
                self.logger.warning(
                    "seed parameter is only supported in Gemini Enterprise "
                    "Agent Platform mode (Vertex AI) and is ignored in Developer API mode."
                )
        config = types.GenerateImagesConfig(**config_kwargs)

        try:
            start_time = time.time()
            # Use the asynchronous client for image generation
            image_response = await self.client.aio.models.generate_images(
                model=model, prompt=full_prompt, config=config
            )

            pil_images = []
            saved_image_paths = []
            raw_response = {}  # Initialize an empty dict for the raw response

            if image_response.generated_images:
                self.logger.info(f"Successfully generated {len(image_response.generated_images)} image(s).")
                raw_response["generated_images"] = []
                for _, generated_image in enumerate(image_response.generated_images):
                    pil_image = generated_image.image
                    pil_images.append(pil_image)

                    raw_response["generated_images"].append(
                        {"uri": getattr(generated_image, "uri", None), "seed": getattr(generated_image, "seed", None)}
                    )

                    if output_directory:
                        file_path = self._save_image(pil_image, output_directory)
                        saved_image_paths.append(file_path)
            total_time = time.time() - start_time
            usage = CompletionUsage(total_time=total_time)
            # The primary 'output' is the list of raw PIL.Image objects
            # The new 'images' attribute holds the file paths
            ai_message = AIMessageFactory.from_imagen(
                output=pil_images,
                images=saved_image_paths,
                input=full_prompt,
                model=model,
                user_id=user_id,
                session_id=session_id,
                provider=image_provider,
                usage=usage,
                raw_response=raw_response,
            )
            return ai_message

        except Exception as e:
            self.logger.error(f"Image generation failed: {e}")
            raise

    def _find_voice_for_speaker(self, speaker: FictionalSpeaker) -> str:
        """
        Find the best voice for a speaker based on their characteristics and gender.

        Args:
            speaker: The fictional speaker configuration

        Returns:
            Voice name string
        """
        if not self.voice_db:
            self.logger.warning("Voice database not available, using default voice")
            return "erinome"  # Default fallback

        try:
            # First, try to find voices by characteristic
            characteristic_voices = self.voice_db.get_voices_by_characteristic(speaker.characteristic)

            if characteristic_voices:
                # Filter by gender if possible
                gender_filtered = [v for v in characteristic_voices if v.gender == speaker.gender]
                if gender_filtered:
                    return gender_filtered[0].voice_name.lower()
                else:
                    # Use first voice with matching characteristic regardless of gender
                    return characteristic_voices[0].voice_name.lower()

            # Fallback: find by gender only
            gender_voices = self.voice_db.get_voices_by_gender(speaker.gender)
            if gender_voices:
                self.logger.info(f"Found voice by gender '{speaker.gender}': {gender_voices[0].voice_name}")
                return gender_voices[0].voice_name.lower()

            # Ultimate fallback
            self.logger.warning(f"No voice found for speaker {speaker.name}, using default")
            return "erinome"

        except Exception as e:
            self.logger.error(f"Error finding voice for speaker {speaker.name}: {e}")
            return "erinome"

    async def create_conversation_script(
        self,
        report_data: ConversationalScriptConfig,
        model: Union[str, GoogleModel] = GoogleModel.GEMINI_3_8_FLASH,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        temperature: float = 0.7,
        use_structured_output: bool = False,
        max_lines: int = 20,
    ) -> AIMessage:
        """
        Creates a conversation script using Google's Generative AI.
        Generates a fictional conversational script from a text report using a generative model.
        Generates a complete, TTS-ready prompt for a two-person conversation
        based on a source text report.

        This method is designed to create a script that can be used with Google's TTS system.

        Returns:
            A string formatted for Google's TTS `generate_content` method.
            Example:
            "Make Speaker1 sound tired and bored, and Speaker2 sound excited and happy:

            Speaker1: So... what's on the agenda today?
            Speaker2: You're never going to guess!"
        """
        model = model.value if isinstance(model, GoogleModel) else model
        self.logger.info(f"Starting Conversation Script with model: {model}")
        turn_id = str(uuid.uuid4())

        report_text = report_data.report_text
        if not report_text:
            raise ValueError("Report text is required for generating a conversation script.")
        # Calculate conversation length
        conversation_length = min(report_data.length // 50, max_lines)
        if conversation_length < 4:
            conversation_length = max_lines
        system_prompt = (
            report_data.system_prompt
            or "Create a natural and engaging conversation script based on the provided report."
        )
        context = (
            report_data.context
            or "This conversation is based on a report about a specific topic. The characters will discuss the key findings and insights from the report."
        )
        interviewer = None
        interviewee = None
        for speaker in report_data.speakers:
            if not speaker.name or not speaker.role or not speaker.characteristic:
                raise ValueError("Each speaker must have a name, role, and characteristic.")
            # role (interviewer or interviewee) and characteristic (e.g., friendly, professional)
            if speaker.role == "interviewer":
                interviewer = speaker
            elif speaker.role == "interviewee":
                interviewee = speaker

        # The interviewer/interviewee requirement only applies to the
        # auto-generated two-person template below. A caller-supplied
        # system_instruction (e.g. a single-narrator monologue prompt) fully
        # determines the script format on its own, so it's exempt.
        if report_data.system_instruction:
            system_instruction = report_data.system_instruction
        else:
            if not interviewer or not interviewee:
                raise ValueError("Must have exactly one interviewer and one interviewee.")
            system_instruction = f"""
You are a scriptwriter. Your task is {system_prompt} for a conversation between {interviewer.name} and {interviewee.name}. "

**Source Report:**"
---
{report_text}
---

**context:**
{context}


**Characters:**
1.  **{interviewer.name}**: The {interviewer.role}. Their personality is **{interviewer.characteristic}**.
2.  **{interviewee.name}**: The {interviewee.role}. Their personality is **{interviewee.characteristic}**.

**Conversation Length:** {conversation_length} lines.
**Instructions:**
- The conversation must be based on the key findings, data, and conclusions of the source report.
- The interviewer should ask insightful questions to guide the conversation.
- The interviewee should provide answers and explanations derived from the report.
- The dialogue should reflect the specified personalities of the characters.
- The conversation should be engaging, natural, and suitable for a TTS system.
- The script should be formatted for TTS, with clear speaker lines.

**Gender–Neutral Output (Strict)**
- Do NOT infer anyone's gender or use third-person gendered pronouns or titles: he, him, his, she, her, hers, Mr., Mrs., Ms., sir, ma’am, etc.
- If a third person must be referenced, use singular they/them/their or repeat the name/role (e.g., “the manager”, “Alex”).
- Do not include gendered stage directions (“in a feminine/masculine voice”).
- First/second person is fine inside dialogue (“I”, “you”), but NEVER use gendered third-person forms.

Before finalizing, scan and fix any gendered terms. If any banned term appears, rewrite that line to comply.

- **IMPORTANT**: Generate ONLY the dialogue script. Do not include headers, titles, or any text other than the speaker lines. The format must be exactly:
{interviewer.name}: [dialogue]
{interviewee.name}: [dialogue]
        """
        generation_config = {
            "temperature": temperature or self.temperature,
        }
        if self.max_tokens:
            generation_config["max_output_tokens"] = self.max_tokens

        # Build contents for the stateless API call
        contents = [{"role": "user", "parts": [{"text": report_text}]}]

        final_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            safety_settings=[
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                    threshold=types.HarmBlockThreshold.BLOCK_NONE,
                ),
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                    threshold=types.HarmBlockThreshold.BLOCK_NONE,
                ),
            ],
            tools=None,  # No tools needed for conversation script:
            **generation_config,
        )

        # Make a stateless call to the model
        await self._ensure_client()

        sync_generate_content = partial(
            self.client.models.generate_content, model=model, contents=contents, config=final_config
        )
        # Run the synchronous function in a separate thread
        response = await asyncio.to_thread(sync_generate_content)
        # Extract the generated script text
        script_text = response.text if hasattr(response, "text") else str(response)
        structured_output = script_text
        if use_structured_output:
            self.logger.info("Creating structured output for TTS system...")
            try:
                # Map speakers to voices
                speaker_configs = []
                for speaker in report_data.speakers:
                    voice = self._find_voice_for_speaker(speaker)
                    speaker_configs.append(SpeakerConfig(name=speaker.name, voice=voice))
                    self.logger.notice(f"Assigned voice '{voice}' to speaker '{speaker.name}'")
                structured_output = SpeechGenerationPrompt(prompt=script_text, speakers=speaker_configs)
            except Exception as e:
                self.logger.error(f"Failed to create structured output: {e}")
                # Continue without structured output rather than failing

        # Create the AIMessage response using the factory
        ai_message = AIMessageFactory.from_gemini(
            response=response,
            input_text=report_text,
            model=model,
            user_id=user_id,
            session_id=session_id,
            turn_id=turn_id,
            structured_output=structured_output,
            tool_calls=[],
        )
        ai_message.provider = "google_genai"

        return ai_message

    async def generate_speech(
        self,
        prompt_data: SpeechGenerationPrompt,
        model: Union[str, GoogleModel] = GoogleModel.GEMINI_3_8_FLASH_TTS,
        output_directory: Optional[Path] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        mime_format: str = "audio/wav",  # or "audio/mpeg", "audio/webm"
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ) -> AIMessage:
        """
        Generates speech from text using either a single voice or multiple voices.
        """
        start_time = time.time()
        if prompt_data.model:
            model = prompt_data.model
        model = model.value if isinstance(model, GoogleModel) else model
        self.logger.info(f"Starting Speech generation with model: {model}")

        # Validation of voices and fallback logic before creating the SpeechConfig:
        valid_voices = {v.value for v in TTSVoice}
        processed_speakers = []
        for speaker in prompt_data.speakers:
            final_voice = speaker.voice
            if speaker.voice not in valid_voices:
                self.logger.warning(
                    f"Invalid voice '{speaker.voice}' for speaker '{speaker.name}'. " "Using default voice instead."
                )
                gender = speaker.gender.lower() if speaker.gender else "female"
                final_voice = "zephyr" if gender == "female" else "charon"
            processed_speakers.append(SpeakerConfig(name=speaker.name, voice=final_voice, gender=speaker.gender))

        speech_config = None
        if len(processed_speakers) == 1:
            # Single-speaker configuration
            speaker = processed_speakers[0]
            gender = speaker.gender or "female"
            default_voice = "Charon" if gender == "female" else "Puck"
            voice = speaker.voice or default_voice
            self.logger.info(f"Using single voice: {voice}")
            speech_config = types.SpeechConfig(
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)),
                language_code=prompt_data.language or "en-US",  # Default to US English
            )
        else:
            # Multi-speaker configuration
            self.logger.info(f"Using multiple voices: {[s.voice for s in processed_speakers]}")
            speaker_voice_configs = [
                types.SpeakerVoiceConfig(
                    speaker=s.name,
                    voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=s.voice)),
                )
                for s in processed_speakers
            ]
            speech_config = types.SpeechConfig(
                multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(speaker_voice_configs=speaker_voice_configs),
                language_code=prompt_data.language or "en-US",  # Default to US English
            )

        config = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=speech_config,
            system_instruction=system_prompt,
            temperature=temperature,
        )
        # Retry logic for network errors
        await self._ensure_client()
        # chat = self.client.aio.chats.create(model=model, history=None, config=config)
        for attempt in range(max_retries + 1):

            try:
                if attempt > 0:
                    delay = retry_delay * (2 ** (attempt - 1))  # Exponential backoff
                    self.logger.info(
                        f"Retrying speech (attempt {attempt + 1}/{max_retries + 1}) after {delay}s delay..."
                    )
                    await asyncio.sleep(delay)

                sync_generate_content = partial(
                    self.client.models.generate_content, model=model, contents=prompt_data.prompt, config=config
                )
                # Run the synchronous function in a separate thread
                response = await asyncio.to_thread(sync_generate_content)
                # Robust audio data extraction with proper validation
                audio_data = self._extract_audio_data(response)
                if audio_data is None:
                    # Log the response structure for debugging
                    self.logger.error("Failed to extract audio data from response")
                    self.logger.debug(f"Response type: {type(response)}")
                    if hasattr(response, "candidates"):
                        self.logger.debug(f"Candidates count: {len(response.candidates) if response.candidates else 0}")
                        if response.candidates and len(response.candidates) > 0:
                            candidate = response.candidates[0]
                            self.logger.debug(f"Candidate type: {type(candidate)}")
                            self.logger.debug(f"Candidate has content: {hasattr(candidate, 'content')}")
                            if hasattr(candidate, "content"):
                                content = candidate.content
                                self.logger.debug(f"Content is None: {content is None}")
                                if content:
                                    self.logger.debug(f"Content has parts: {hasattr(content, 'parts')}")
                                    if hasattr(content, "parts"):
                                        self.logger.debug(f"Parts count: {len(content.parts) if content.parts else 0}")

                    raise SpeechGenerationError(
                        "No audio data found in response. The speech generation may have failed or "
                        "the model may not support speech generation for this request."
                    )

                saved_file_paths = []

                if output_directory:
                    await asyncio.to_thread(output_directory.mkdir, parents=True, exist_ok=True)
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    file_path = output_directory / f"generated_speech_{timestamp}.wav"

                    self._save_audio_file(audio_data, file_path, mime_format)
                    saved_file_paths.append(file_path)
                    self.logger.info(f"Saved speech to {file_path}")

                total_time = time.time() - start_time
                usage = CompletionUsage(
                    total_time=total_time,
                    # Speech API does not return token counts
                    input_tokens=len(prompt_data.prompt),  # Approximation
                )

                ai_message = AIMessageFactory.from_speech(
                    output=audio_data,  # The raw PCM audio data
                    files=saved_file_paths,
                    input=prompt_data.prompt,
                    model=model,
                    provider="google_genai",
                    usage=usage,
                    user_id=user_id,
                    session_id=session_id,
                    raw_response=None,  # Response object isn't easily serializable
                )
                return ai_message

            except (
                aiohttp.ClientPayloadError,
                aiohttp.ClientConnectionError,
                aiohttp.ClientResponseError,
                aiohttp.ServerTimeoutError,
                ConnectionResetError,
                TimeoutError,
                asyncio.TimeoutError,
            ) as network_error:
                error_msg = str(network_error)

                # Specific handling for differnet network errors
                if "TransferEncodingError" in error_msg:
                    self.logger.warning(f"Transfer encoding error on attempt {attempt + 1}: {error_msg}")
                elif "Connection reset by peer" in error_msg:
                    self.logger.warning(f"Connection reset on attempt {attempt + 1}: Server closed connection")
                elif "timeout" in error_msg.lower():
                    self.logger.warning(f"Timeout error on attempt {attempt + 1}: {error_msg}")
                else:
                    self.logger.warning(f"Network error on attempt {attempt + 1}: {error_msg}")

                if attempt < max_retries:
                    self.logger.debug(f"Will retry in {retry_delay * (2 ** attempt)}s...")
                    continue
                else:
                    # Max retries exceeded
                    self.logger.error(f"Speech generation failed after {max_retries + 1} attempts")
                    raise SpeechGenerationError(
                        f"Speech generation failed after {max_retries + 1} attempts. "
                        f"Last error: {error_msg}. This is typically a temporary network issue - please try again."
                    ) from network_error

            except Exception as e:
                # Non-network errors - don't retry
                error_msg = str(e)
                self.logger.error(f"Speech generation failed with non-retryable error: {error_msg}")

                # Provide helpful error messages based on error type
                if "quota" in error_msg.lower() or "rate limit" in error_msg.lower():
                    raise SpeechGenerationError(
                        f"API quota or rate limit exceeded: {error_msg}. Please try again later."
                    ) from e
                elif "permission" in error_msg.lower() or "unauthorized" in error_msg.lower():
                    raise SpeechGenerationError(
                        f"Authorization error: {error_msg}. Please check your API credentials."
                    ) from e
                elif "model" in error_msg.lower():
                    raise SpeechGenerationError(
                        f"Model error: {error_msg}. The model '{model}' may not support speech generation."
                    ) from e
                else:
                    raise SpeechGenerationError(f"Speech generation failed: {error_msg}") from e

    def _extract_audio_data(self, response):
        """
        Robustly extract audio data from Google GenAI response.
        Similar to the text extraction pattern used elsewhere in the codebase.
        """
        try:
            # First attempt: Direct access to expected structure
            if (
                hasattr(response, "candidates")
                and response.candidates
                and len(response.candidates) > 0
                and hasattr(response.candidates[0], "content")
                and response.candidates[0].content
                and hasattr(response.candidates[0].content, "parts")
                and response.candidates[0].content.parts
                and len(response.candidates[0].content.parts) > 0
            ):

                for part in response.candidates[0].content.parts:
                    # Check for inline_data with audio data
                    if (
                        hasattr(part, "inline_data")
                        and part.inline_data
                        and hasattr(part.inline_data, "data")
                        and part.inline_data.data
                    ):
                        self.logger.debug("Found audio data in inline_data.data")
                        return part.inline_data.data

                    # Alternative: Check for direct data attribute
                    if hasattr(part, "data") and part.data:
                        self.logger.debug("Found audio data in part.data")
                        return part.data

                    # Alternative: Check for binary data
                    if hasattr(part, "binary") and part.binary:
                        self.logger.debug("Found audio data in part.binary")
                        return part.binary

            self.logger.warning("No audio data found in expected response structure")
            return None

        except Exception as e:
            self.logger.error(f"Audio data extraction failed: {e}")
            return None

    async def create_speech(
        self,
        prompt: str,
        voice: Union[str, SpeakerConfig] = "Puck",
        output_path: Optional[Union[str, Path]] = None,
        generate_script: bool = True,
        speaker_count: int = 1,
        language: str = "en-US",
        prompt_instruction: Optional[str] = None,
    ) -> AIMessage:
        """
        Generates speech from text, optionally creating a script first.

        Args:
            prompt: Text to speak or topic for script generation.
            voice: Voice name or SpeakerConfig for single-speaker TTS.
            output_path: Directory or file path to save audio.
            generate_script: If True, uses LLM to generate a conversational
                script from the prompt before synthesizing.
            speaker_count: Number of speakers (1 or 2) for script generation.
            language: BCP-47 language code (e.g. 'en-US').
            prompt_instruction: Optional system prompt passed to the script
                generator to guide tone/style.

        Returns:
            AIMessage with audio data and optional saved file path.
        """
        # 1. Resolve the voice name string for later use.
        voice_name: str = voice.voice if isinstance(voice, SpeakerConfig) else str(voice)

        # Look up additional metadata from the voice registry (best-effort).
        voice_profile = next(
            (p for p in ALL_VOICE_PROFILES if p.voice_name.lower() == voice_name.lower()),
            None,
        )
        voice_gender: str = voice_profile.gender if voice_profile else "neutral"

        # 2. Generate Script (if requested).
        if generate_script:
            self.logger.info(f"Generating conversation script for: {prompt}")

            # Build the required FictionalSpeaker list.
            if speaker_count >= 2:
                speakers = [
                    FictionalSpeaker(
                        name="Alex",
                        characteristic="curious and engaging",
                        role="interviewer",
                        gender="neutral",
                    ),
                    FictionalSpeaker(
                        name="Jordan",
                        characteristic="knowledgeable and clear",
                        role="interviewee",
                        gender="neutral",
                    ),
                ]
            else:
                # Single-speaker: still needs two speakers for the script model,
                # but we will only synthesise the first speaker's lines.
                speakers = [
                    FictionalSpeaker(
                        name="Narrator",
                        characteristic="clear and informative",
                        role="interviewer",
                        gender=voice_gender,
                    ),
                    FictionalSpeaker(
                        name="Guest",
                        characteristic="thoughtful",
                        role="interviewee",
                        gender="neutral",
                    ),
                ]

            script_config = ConversationalScriptConfig(
                report_text=prompt,
                speakers=speakers,
                context=f"A spoken presentation about: {prompt}",
                system_prompt=prompt_instruction,
            )

            script_response = await self.create_conversation_script(
                report_data=script_config,
            )
            text_to_speak = script_response.response
            self.logger.info(f"Script generated ({len(text_to_speak)} chars)")
        else:
            text_to_speak = prompt

        # 3. Build SpeechGenerationPrompt for generate_speech.
        #    Single voice TTS: wrap voice in a one-element speakers list.
        speaker_cfg = SpeakerConfig(name="Speaker", voice=voice_name)
        prompt_data = SpeechGenerationPrompt(
            prompt=text_to_speak,
            speakers=[speaker_cfg],
            language=language,
        )

        # Resolve output_directory from output_path.
        output_directory: Optional[Path] = None
        if output_path is not None:
            p = Path(output_path)
            output_directory = p if await asyncio.to_thread(p.is_dir) else p.parent

        self.logger.info(f"Synthesising speech with voice: {voice_name}")

        try:
            return await self.generate_speech(
                prompt_data=prompt_data,
                output_directory=output_directory,
            )
        except Exception as e:
            self.logger.error(f"Speech creation failed: {e}")
            raise SpeechGenerationError(f"Failed to create speech: {e}") from e

    async def video_generation(
        self,
        prompt: Union[str, VideoGenInput],
        output_directory: Optional[Union[str, Path]] = None,
        model: Optional[str] = None,
        aspect_ratio: Union[str, AspectRatio] = AspectRatio.RATIO_16_9,
        negative_prompt: Optional[str] = None,
        number_of_videos: int = 1,
        reference_image: Optional[Union[str, Path, Image.Image]] = None,
        generate_image_first: bool = False,
        image_prompt: Optional[str] = None,
        duration: Optional[int] = None,
        resolution: Optional[str] = None,
        person_generation: str = "allow_adult",
        include_audio: bool = True,
        last_frame: Optional[Union[str, Path, Image.Image]] = None,
        reference_images: Optional[List[Union[str, Path, Image.Image]]] = None,
        reference_type: str = "asset",
        extend_video: Optional[Any] = None,
        seed: Optional[int] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        **kwargs: Any,
    ) -> AIMessage:
        """Generate videos through the FEAT-564 profile registry.

        ``model`` None resolves to the registry default for this client's API
        surface. Unsupported options fail validation before a provider call.
        """
        # --- Unpack VideoGenInput when given as structured input -----------------
        if isinstance(prompt, VideoGenInput):
            vin = prompt
            prompt_text = vin.prompt
            # kwargs supplied explicitly override VideoGenInput fields
            negative_prompt = negative_prompt if negative_prompt is not None else vin.negative_prompt
            # VideoGenInput.duration defaults to 8 (a Veo value), so 8 there means "unset".
            duration = duration if duration is not None else (vin.duration if vin.duration != 8 else None)
            aspect_ratio = aspect_ratio if aspect_ratio != AspectRatio.RATIO_16_9 else vin.aspect_ratio
            resolution = resolution if resolution is not None else vin.resolution
            person_generation = person_generation if person_generation != "allow_adult" else vin.person_generation
            include_audio = include_audio if not include_audio else vin.include_audio
            number_of_videos = number_of_videos if number_of_videos != 1 else vin.number_of_videos
            seed = seed if seed is not None else vin.seed
            reference_type = reference_type if reference_type != "asset" else vin.reference_type
            extend_video = extend_video if extend_video is not None else vin.extend_video
            if not generate_image_first:
                generate_image_first = vin.generate_image_first
            if image_prompt is None:
                image_prompt = vin.image_prompt
            # Image paths from VideoGenInput (only when not already given as kwargs)
            if reference_image is None and vin.image_path:
                reference_image = Path(vin.image_path)
            if last_frame is None and vin.last_frame_path:
                last_frame = Path(vin.last_frame_path)
            if reference_images is None and vin.reference_image_paths:
                reference_images = [Path(p) for p in vin.reference_image_paths]
        else:
            prompt_text = prompt

        from .reel.download import ProviderMediaDownloader
        from .reel.omni import OmniClipAdapter
        from .reel.profiles import VideoProfileRegistry, VideoRequestOptions
        from .reel.veo import VeoClipAdapter

        api_surface = "vertex" if getattr(self, "vertexai", False) else "gemini_developer"
        registry = VideoProfileRegistry.default()
        model_id = getattr(model, "value", model) or registry.default_video_model(api_surface)
        profile = registry.resolve(model_id, api_surface)

        # ``duration`` None means "provider default"; an explicit value (8 included)
        # is validated against the profile and rejected when unsupported (Omni).
        duration_seconds = duration
        options = VideoRequestOptions(
            resolution=resolution.value if isinstance(resolution, VideoResolution) else resolution,
            duration_seconds=duration_seconds,
            number_of_videos=number_of_videos,
            has_starting_frame=generate_image_first or reference_image is not None,
            has_last_frame=last_frame is not None,
            reference_image_count=len(reference_images or []),
            extends_video=extend_video is not None,
            audio_mode="native" if include_audio else "muted",
        )
        registry.validate_request(profile, request=options)

        # --- Output directory ---------------------------------------------------
        if output_directory:
            out_dir = Path(output_directory)
            await asyncio.to_thread(out_dir.mkdir, parents=True, exist_ok=True)
        else:
            out_dir = BASE_DIR.joinpath("static", "generated_videos")
            await asyncio.to_thread(out_dir.mkdir, parents=True, exist_ok=True)

        # --- Aspect ratio normalisation ----------------------------------------
        ar_str = aspect_ratio.value if isinstance(aspect_ratio, AspectRatio) else str(aspect_ratio)
        starting_frame: Optional[Path] = None
        if generate_image_first:
            self.logger.info("Generating reference image for video...")
            img_response = await self.generate_image(
                prompt=image_prompt or prompt_text, aspect_ratio=ar_str, output_directory=str(out_dir)
            )
            if img_response.images:
                starting_frame = Path(img_response.images[0])
                self.logger.info(f"Generated reference image: {img_response.images[0]}")
            else:
                self.logger.warning("Failed to generate reference image, proceeding without it.")
        elif reference_image:
            starting_frame = Path(reference_image)

        deadline = time.monotonic() + _reel_scene_deadline_seconds()
        from .reel.errors import ReelErrorCode, ReelValidationError

        def _reject(option: str) -> None:
            raise ReelValidationError(
                ReelErrorCode.UNSUPPORTED_OPTION,
                f"Model {profile.model_id!r} does not support option {option!r}.",
            )

        if profile.backend == "omni":
            # Options the Omni Interactions path cannot honour are rejected, never dropped silently.
            if negative_prompt:
                _reject("negative_prompt")
            if seed is not None:
                _reject("seed")
            if person_generation != "allow_adult":
                _reject("person_generation")
            if reference_type != "asset":
                _reject("reference_type")
            if image_prompt:
                _reject("image_prompt")
            clips = await OmniClipAdapter(self, ProviderMediaDownloader()).generate_many(
                profile=profile,
                prompt=prompt_text,
                output_directory=out_dir,
                aspect_ratio=ar_str,
                number_of_videos=number_of_videos,
                deadline=deadline,
            )
        else:
            for name, value in (
                ("last_frame", last_frame),
                ("reference_images", reference_images),
                ("extend_video", extend_video),
                ("seed", seed),
                ("negative_prompt", negative_prompt),
            ):
                if value:
                    _reject(name)
            adapter = VeoClipAdapter(self)
            clips = [
                await adapter.generate(
                    profile=profile,
                    prompt=prompt_text,
                    output_directory=out_dir,
                    aspect_ratio=ar_str,
                    resolution=options.resolution or "",
                    target_duration_seconds=float(duration or 8),
                    starting_frame=starting_frame,
                    deadline=deadline,
                )
                for _ in range(number_of_videos)
            ]

        generated_paths = [clip.local_path for clip in clips]
        if not include_audio:
            generated_paths = [await self._strip_audio(path) for path in generated_paths]
        return AIMessageFactory.from_video(
            output=None,
            files=generated_paths,
            input=prompt_text,
            model=model_id,
            provider="google_genai",
            usage=CompletionUsage(),
            user_id=user_id,
            session_id=session_id,
        )

    async def _async_save_video_file(
        self, video_bytes: bytes, output_directory: Path, video_number: int = 0, mime_format: str = "video/mp4"
    ) -> Path:
        """Helper to save video bytes efficiently."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"video_{timestamp}_{video_number}.mp4"
        video_path = output_directory / filename

        async with aiofiles.open(video_path, "wb") as f:
            await f.write(video_bytes)

        self.logger.info(f"Saved video to {video_path}")
        return video_path

    async def _strip_audio(self, video_path: Path) -> Path:
        """Remove the audio track from a video file using moviepy.

        Returns the path to the muted video (overwrites the original file in-place).
        Skips silently if moviepy is not installed.
        """
        if not MOVIEPY_AVAILABLE:
            self.logger.warning("moviepy not available; could not strip audio from video.")
            return video_path
        from moviepy import VideoFileClip  # lazy: see top of file

        def _do_strip(src: Path) -> None:
            clip = VideoFileClip(str(src))
            muted = clip.without_audio()
            tmp = src.with_suffix(".muted.mp4")
            muted.write_videofile(str(tmp), logger=None)
            clip.close()
            muted.close()
            tmp.replace(src)  # atomic rename

        await asyncio.get_running_loop().run_in_executor(None, _do_strip, video_path)
        self.logger.info(f"Stripped audio from {video_path}")
        return video_path

    def live_music_session(
        self,
        *,
        model: Union[str, LyriaModel, GoogleModel] = LYRIA_REALTIME_MODEL,
        client: Optional[Any] = None,
        api_version: Optional[str] = None,
    ) -> LyriaLiveSession:
        """Create an interactive Lyria RealTime Live Music WebSocket session.

        Returns an async context manager (:class:`LyriaLiveSession`) exposing the
        full Gemini Live Music API: dynamic ``set_weighted_prompts()``,
        ``set_config()`` (BPM, density, brightness, guidance, scale, stem muting,
        generation mode), ``play()``, ``pause()``, ``stop()``, ``reset_context()``,
        and ``receive_audio_chunks()``.

        Args:
            model: RealTime Lyria model ID (default ``"models/lyria-realtime-exp"``).
            client: Optional caller-owned ``genai.Client`` (never closed by the session).
            api_version: API version for internally created client (default ``"v1alpha"``).

        Returns:
            An unconnected :class:`LyriaLiveSession` async context manager.
        """
        resolved = normalize_lyria_model(model, default=LYRIA_REALTIME_MODEL)
        return LyriaLiveSession(
            self,
            model=resolved,
            client=client,
            api_version=api_version,
        )

    async def generate_music_stream(
        self,
        prompt: str,
        genre: Optional[Union[str, MusicGenre]] = None,
        mood: Optional[Union[str, MusicMood]] = None,
        bpm: int = 90,
        temperature: float = 1.0,
        density: float = 0.5,
        brightness: float = 0.5,
        timeout: int = 300,
        *,
        weighted_prompts: Optional[
            Sequence[Union[str, tuple[str, float], LyriaWeightedPrompt, Dict[str, Any], Any]]
        ] = None,
        guidance: Optional[float] = None,
        top_k: Optional[int] = None,
        seed: Optional[int] = None,
        scale: Optional[Union[str, LyriaScale, Any]] = None,
        mute_bass: Optional[bool] = None,
        mute_drums: Optional[bool] = None,
        only_bass_and_drums: Optional[bool] = None,
        music_generation_mode: Optional[Union[str, LyriaMusicMode, Any]] = None,
        model: Union[str, LyriaModel, GoogleModel] = LYRIA_REALTIME_MODEL,
        client: Optional[Any] = None,
        api_version: Optional[str] = None,
    ) -> AsyncIterator[bytes]:
        """Stream music using the Lyria RealTime Live Music API.

        Yields raw 48 kHz stereo 16-bit PCM audio chunks. Use :meth:`generate_music`
        for Lyria 3.5 / Lyria 3 Pro / Lyria 3 Clip tracks with vocals and lyrics, or
        :meth:`live_music_session` for interactive real-time steering.

        Args:
            prompt: Text description of the music.
            genre: Music genre (see :class:`MusicGenre`).
            mood: Mood description (see :class:`MusicMood`).
            bpm: Beats per minute (60-200).
            temperature: Creativity (0.0-3.0).
            density: Note density (0.0-1.0).
            brightness: Tonal brightness (0.0-1.0).
            timeout: Max duration in seconds to keep the stream open.
            weighted_prompts: Additional weighted prompts blended with ``prompt``.
            guidance: Prompt adherence guidance (0.0-6.0).
            top_k: Top-K sampling limit (1-1000).
            seed: Random seed for reproducible RealTime generation.
            scale: Musical key/scale (:class:`LyriaScale` or ``types.Scale``).
            mute_bass: Mute bass stem in the real-time mix.
            mute_drums: Mute drums stem in the real-time mix.
            only_bass_and_drums: Output only bass and drums stems.
            music_generation_mode: Generation mode (``QUALITY``, ``DIVERSITY``, ``VOCALIZATION``).
            model: RealTime model ID (default ``"models/lyria-realtime-exp"``).
            client: Optional caller-owned ``genai.Client`` (never closed by this method).
            api_version: Overrides API version when this method builds its own client
                (defaults to ``"v1alpha"``).

        Yields:
            Raw PCM audio chunk bytes.
        """
        prompts = normalize_weighted_prompts(
            prompt=prompt,
            genre=genre,
            mood=mood,
            weighted_prompts=weighted_prompts,
        )
        config = build_live_music_config(
            bpm=bpm,
            temperature=temperature,
            density=density,
            brightness=brightness,
            guidance=guidance,
            top_k=top_k,
            seed=seed,
            scale=scale,
            mute_bass=mute_bass,
            mute_drums=mute_drums,
            only_bass_and_drums=only_bass_and_drums,
            music_generation_mode=music_generation_mode,
        )

        resolved_model = normalize_lyria_model(model, default=LYRIA_REALTIME_MODEL)
        if not resolved_model.startswith("models/"):
            resolved_model = f"models/{resolved_model}"

        owned_client = None
        if client is not None:
            music_client = client
        else:
            music_client = await self.get_client(http_options={"api_version": api_version or "v1beta"})
            owned_client = music_client

        try:
            async with music_client.aio.live.music.connect(model=resolved_model) as session:
                queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue()

                async def receive_audio() -> None:
                    """Background task to receive audio chunks and log filtered prompts."""
                    msg_count = 0
                    chunk_count = 0
                    try:
                        async for message in session.receive():
                            msg_count += 1
                            filtered = getattr(message, "filtered_prompt", None)
                            if filtered is not None:
                                self.logger.warning(
                                    "Lyria RealTime filtered prompt %r: %s",
                                    getattr(filtered, "text", None),
                                    getattr(filtered, "filtered_reason", None),
                                )
                            if msg_count <= 3:
                                self.logger.debug(
                                    "Lyria msg #%d: type=%s",
                                    msg_count,
                                    type(message).__name__,
                                )
                            sc = getattr(message, "server_content", None)
                            if sc and getattr(sc, "audio_chunks", None):
                                for chunk in sc.audio_chunks:
                                    if chunk.data:
                                        chunk_count += 1
                                        await queue.put(chunk.data)
                            await asyncio.sleep(0.001)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        self.logger.error(f"Error receiving music audio: {exc}")
                    finally:
                        self.logger.info(
                            f"Lyria receive_audio done: {msg_count} messages, {chunk_count} chunks extracted"
                        )
                        await queue.put(None)

                receiver_task = asyncio.create_task(receive_audio())

                try:
                    await session.set_weighted_prompts(prompts=prompts)
                    await session.set_music_generation_config(config=config)
                    self.logger.info("Lyria: prompts and config sent, starting playback...")

                    await session.play()
                    self.logger.info("Lyria: playback started, waiting for audio chunks...")

                    start_time = time.monotonic()
                    chunks_received = 0
                    while True:
                        elapsed = time.monotonic() - start_time
                        if elapsed > timeout:
                            self.logger.info(
                                f"Music generation complete: {elapsed:.1f}s "
                                f"({chunks_received} chunks, ~{chunks_received * 2}s audio)"
                            )
                            break

                        try:
                            chunk = await asyncio.wait_for(queue.get(), timeout=min(5.0, max(0.1, timeout - elapsed)))
                        except asyncio.TimeoutError:
                            continue

                        if chunk is None:
                            self.logger.info(f"Lyria: stream ended after {chunks_received} chunks")
                            break
                        chunks_received += 1
                        yield chunk
                finally:
                    with contextlib.suppress(Exception):
                        await session.stop()
                    receiver_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await receiver_task

        except Exception as e:
            self.logger.error(f"Music generation failed: {e}")
            raise
        finally:
            if owned_client is not None:
                with contextlib.suppress(Exception):
                    await owned_client.aio.aclose()

    async def generate_music(
        self,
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
        output_directory: Optional[Union[str, Path]] = None,
        save_to_disk: bool = True,
        as_base64: bool = False,
        timeout: Optional[int] = None,
        poll_interval: float = 2.0,
        client: Optional[Any] = None,
    ) -> AIMessage:
        """Generate music using Google Lyria 3.5, Lyria 3 Pro, or Lyria 3 Clip via Interactions API.

        Supports full-length songs with expressive vocals and time-aligned lyrics
        (``lyria-3.5`` / ``lyria-3-pro-preview``), fixed 30-second clips
        (``lyria-3-clip-preview``), multimodal image inspiration (up to 10 stills),
        custom audio output formats (``AudioResponseFormat``), multi-turn refinement
        via ``previous_interaction_id``, and optional background polling.

        For low-latency interactive WebSocket streaming, use :meth:`generate_music_stream`
        or :meth:`live_music_session`. For legacy Vertex AI ``lyria-002``, use
        :meth:`generate_music_batch`.

        Args:
            prompt: Natural-language prompt string or :class:`LyriaGenerationRequest`.
            model: Lyria model ID (default ``"lyria-3.5"``; also ``"lyria-3-pro-preview"``
                and ``"lyria-3-clip-preview"``).
            genre: Optional music genre hint.
            mood: Optional mood hint.
            bpm: Optional tempo conditioning in BPM.
            lyrics: Optional custom lyrics or section markers (``[Verse]``, ``[Chorus]``, etc.).
            instrumental: When True, instructs Lyria to omit vocals.
            duration_hint: Optional song length / timeline hint (ignored on 30s Clip model).
            language: Optional vocal/lyric language.
            negative_prompt: Musical elements or instruments to avoid.
            reference_images: Up to 10 reference images (paths, URIs, data URLs, bytes, or PIL Images).
            response_modalities: Output modalities (e.g. ``["audio", "text"]`` or ``["audio"]``).
            audio_format: Output container/codec preferences (:class:`LyriaAudioFormat`, dict, or MIME string).
            temperature: Sampling temperature (0.0-3.0).
            top_p: Nucleus sampling probability (0.0-1.0).
            seed: Optional random seed.
            system_instruction: Optional system instruction.
            previous_interaction_id: Previous interaction ID for multi-turn refinement.
            store: Whether Gemini persists the interaction server-side.
            background: Run asynchronously and poll ``interactions.get`` until completion.
            service_tier: Optional Gemini service tier.
            output_directory: Directory to save the generated audio file.
            save_to_disk: When True (default), writes the audio file to disk.
            as_base64: When True, includes base64-encoded audio in ``AIMessage.data``.
            timeout: Max request / polling timeout in seconds.
            poll_interval: Polling interval in seconds when ``background=True``.
            client: Optional caller-owned ``genai.Client`` (never closed by this method).

        Returns:
            :class:`AIMessage` whose ``output`` is :class:`LyriaGenerationResult`,
            ``response`` contains generated lyrics/structure text (when returned),
            ``files`` / ``media`` list the saved audio path, and ``metadata["lyria"]``
            holds the serialized result dict.
        """
        req, raw_refs = resolve_lyria_generation_request(
            prompt,
            model=model,
            genre=genre,
            mood=mood,
            bpm=bpm,
            lyrics=lyrics,
            instrumental=instrumental,
            duration_hint=duration_hint,
            timeline=timeline,
            language=language,
            negative_prompt=negative_prompt,
            reference_images=reference_images,
            response_modalities=response_modalities,
            audio_format=audio_format,
            temperature=temperature,
            top_p=top_p,
            seed=seed,
            system_instruction=system_instruction,
            previous_interaction_id=previous_interaction_id,
            store=store,
            background=background,
            service_tier=service_tier,
            timeout=timeout,
            client_model=self.model,
        )

        composed_prompt = compose_lyria_prompt(
            req.prompt,
            genre=req.genre,
            mood=req.mood,
            bpm=req.bpm,
            lyrics=req.lyrics,
            instrumental=req.instrumental,
            duration_hint=req.duration_hint,
            timeline=req.timeline,
            language=req.language,
            negative_prompt=req.negative_prompt,
            model=req.model,
        )
        interactions_input = await build_interactions_input(composed_prompt, reference_images=raw_refs)

        body: Dict[str, Any] = {
            "model": req.model,
            "input": interactions_input,
        }
        if req.response_modalities is not None:
            body["response_modalities"] = list(req.response_modalities)
        if req.audio_format is not None:
            body["response_format"] = req.audio_format.to_response_format()

        gen_config: Dict[str, Any] = {}
        if req.temperature is not None:
            gen_config["temperature"] = req.temperature
        if req.top_p is not None:
            gen_config["top_p"] = req.top_p
        if req.seed is not None:
            gen_config["seed"] = req.seed
        if gen_config:
            body["generation_config"] = gen_config

        if req.system_instruction is not None:
            body["system_instruction"] = req.system_instruction
        if req.previous_interaction_id is not None:
            body["previous_interaction_id"] = req.previous_interaction_id
        if req.store is not None:
            body["store"] = req.store
        if req.background:
            body["background"] = True
        if req.service_tier is not None:
            body["service_tier"] = req.service_tier

        owned_client = None
        if client is not None:
            music_client = client
        else:
            music_client = await self.get_client(model=req.model)
            owned_client = music_client

        start_time = time.monotonic()
        try:
            if not hasattr(music_client.aio, "interactions"):
                raise RuntimeError(
                    "The installed google-genai SDK does not expose 'aio.interactions'. "
                    "Upgrade google-genai to use Lyria 3 / 3.5."
                )

            self.logger.info(f"Generating music via Lyria Interactions API: model={req.model}")
            interaction = await music_client.aio.interactions.create(
                timeout=float(req.timeout),
                **body,
            )

            # Poll if background mode returned an in-progress interaction.
            status = getattr(interaction, "status", None)
            status_val = getattr(status, "value", status)
            if status_val in INTERACTION_IN_PROGRESS_STATUSES:
                inter_id = getattr(interaction, "id", None)
                if not inter_id:
                    raise RuntimeError(f"Lyria interaction returned status={status_val!r} without an interaction id.")
                deadline = start_time + req.timeout
                while status_val in INTERACTION_IN_PROGRESS_STATUSES:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(
                            f"Lyria background interaction {inter_id!r} timed out after {req.timeout}s."
                        )
                    await asyncio.sleep(min(poll_interval, remaining))
                    interaction = await music_client.aio.interactions.get(inter_id)
                    status = getattr(interaction, "status", None)
                    status_val = getattr(status, "value", status)

            audio_content, lyrics_text, usage = extract_interaction_audio_and_text(interaction)
            raw_bytes, saved_path, mime_type = await materialize_interaction_audio(
                audio_content,
                output_directory=output_directory,
                save_to_disk=save_to_disk,
                api_key=getattr(self, "api_key", None),
                timeout=max(10.0, float(req.timeout) - (time.monotonic() - start_time)),
            )
        finally:
            if owned_client is not None:
                with contextlib.suppress(Exception):
                    await owned_client.aio.aclose()

        elapsed = round(time.monotonic() - start_time, 3)
        interaction_id = getattr(interaction, "id", None) or None
        final_status = getattr(getattr(interaction, "status", None), "value", getattr(interaction, "status", "completed"))
        is_clip = req.model.removeprefix("models/") == LYRIA_CLIP_MODEL

        result = LyriaGenerationResult(
            interaction_id=interaction_id,
            model=req.model,
            status=str(final_status or "completed"),
            file_path=str(saved_path) if saved_path is not None else None,
            audio_uri=getattr(audio_content, "uri", None),
            mime_type=mime_type,
            sample_rate=getattr(audio_content, "sample_rate", None),
            channels=getattr(audio_content, "channels", None),
            size_bytes=len(raw_bytes),
            lyrics=lyrics_text,
            duration_seconds=LYRIA_CLIP_DURATION_SECONDS if is_clip else None,
            prompt_used=composed_prompt,
        )

        paths = [saved_path] if saved_path is not None else []
        data_payload: Optional[Dict[str, Any]] = None
        if as_base64:
            data_payload = {
                "audio_base64": base64.b64encode(raw_bytes).decode("ascii"),
                "mime_type": mime_type,
            }

        return AIMessage(
            input=req.prompt,
            output=result,
            response=lyrics_text or "Music generated successfully.",
            data=data_payload,
            files=paths,
            media=paths,
            media_urls=[result.audio_uri] if result.audio_uri else [],
            model=req.model,
            provider="google",
            usage=usage,
            response_time=elapsed,
            metadata={
                "lyria": result.model_dump(),
                "interaction_id": interaction_id,
                "mime_type": mime_type,
                "lyrics": lyrics_text,
            },
        )

    async def generate_music_clip(
        self,
        prompt: Union[str, LyriaGenerationRequest],
        **kwargs: Any,
    ) -> AIMessage:
        """Generate a fast fixed 30-second music clip using Lyria 3 Clip (``lyria-3-clip-preview``).

        Convenience wrapper around :meth:`generate_music` that pins
        ``model="lyria-3-clip-preview"``. All keyword arguments accepted by
        :meth:`generate_music` are forwarded.
        """
        kwargs["model"] = LYRIA_CLIP_MODEL
        return await self.generate_music(prompt, **kwargs)

    async def generate_music_interactions_stream(
        self,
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
        service_tier: Optional[Literal["flex", "standard", "priority", "deferred"]] = None,
        timeout: Optional[int] = None,
        client: Optional[Any] = None,
    ) -> AsyncIterator[LyriaStreamEvent]:
        """Stream music and lyrics events from Lyria 3.5 / 3 Pro / 3 Clip via Interactions SSE.

        Yields :class:`LyriaStreamEvent` items for audio chunks (``event_type="audio"``),
        lyric/structure text deltas (``event_type="text"``), lifecycle updates, and completion.
        """
        req, raw_refs = resolve_lyria_generation_request(
            prompt,
            model=model,
            genre=genre,
            mood=mood,
            bpm=bpm,
            lyrics=lyrics,
            instrumental=instrumental,
            duration_hint=duration_hint,
            timeline=timeline,
            language=language,
            negative_prompt=negative_prompt,
            reference_images=reference_images,
            response_modalities=response_modalities,
            audio_format=audio_format,
            temperature=temperature,
            top_p=top_p,
            seed=seed,
            system_instruction=system_instruction,
            previous_interaction_id=previous_interaction_id,
            store=store,
            service_tier=service_tier,
            timeout=timeout,
            client_model=self.model,
        )

        composed_prompt = compose_lyria_prompt(
            req.prompt,
            genre=req.genre,
            mood=req.mood,
            bpm=req.bpm,
            lyrics=req.lyrics,
            instrumental=req.instrumental,
            duration_hint=req.duration_hint,
            timeline=req.timeline,
            language=req.language,
            negative_prompt=req.negative_prompt,
            model=req.model,
        )
        interactions_input = await build_interactions_input(composed_prompt, reference_images=raw_refs)

        body: Dict[str, Any] = {
            "model": req.model,
            "input": interactions_input,
            "stream": True,
        }
        if req.response_modalities is not None:
            body["response_modalities"] = list(req.response_modalities)
        if req.audio_format is not None:
            body["response_format"] = req.audio_format.to_response_format()
        gen_config: Dict[str, Any] = {}
        if req.temperature is not None:
            gen_config["temperature"] = req.temperature
        if req.top_p is not None:
            gen_config["top_p"] = req.top_p
        if req.seed is not None:
            gen_config["seed"] = req.seed
        if gen_config:
            body["generation_config"] = gen_config
        if req.system_instruction is not None:
            body["system_instruction"] = req.system_instruction
        if req.previous_interaction_id is not None:
            body["previous_interaction_id"] = req.previous_interaction_id
        if req.store is not None:
            body["store"] = req.store
        if req.service_tier is not None:
            body["service_tier"] = req.service_tier

        owned_client = None
        if client is not None:
            music_client = client
        else:
            music_client = await self.get_client(model=req.model)
            owned_client = music_client

        try:
            if not hasattr(music_client.aio, "interactions"):
                raise RuntimeError(
                    "The installed google-genai SDK does not expose 'aio.interactions'. "
                    "Upgrade google-genai to use Lyria 3 / 3.5."
                )

            stream = await music_client.aio.interactions.create(
                timeout=float(req.timeout),
                **body,
            )
            async for raw_event in stream:
                parsed = parse_interactions_sse_event(raw_event)
                if parsed is not None:
                    yield parsed
        finally:
            if owned_client is not None:
                with contextlib.suppress(Exception):
                    await owned_client.aio.aclose()

    async def generate_music_batch(
        self,
        prompt: str,
        negative_prompt: Optional[str] = None,
        seed: Optional[int] = None,
        sample_count: int = 1,
        output_directory: Optional[Path] = None,
        genre: Optional[Union[str, MusicGenre]] = None,
        mood: Optional[Union[str, MusicMood]] = None,
        timeout: int = 120,
        model: Union[str, LyriaModel] = LyriaModel.LYRIA_002,
    ) -> List[Path]:
        """
        Generate music using Vertex AI Lyria batch API.

        Returns complete 30-second WAV files (48kHz stereo). This method uses
        the Vertex AI REST API for batch generation, as opposed to
        generate_music() (Lyria 3.5 / 3 Pro / 3 Clip via Interactions API) and
        generate_music_stream() (Lyria RealTime via Live Music WebSocket API).

        Args:
            prompt: Text description of desired music in US English.
            negative_prompt: Elements to exclude from generation (e.g., 'drums, vocals').
            seed: Deterministic seed for reproducible output. Cannot combine with sample_count > 1.
            sample_count: Number of audio samples to generate (1-4).
            output_directory: Where to save files (default: temp dir).
            genre: Music genre hint (appended to prompt).
            mood: Music mood hint (appended to prompt).
            timeout: Request timeout in seconds.
            model: Vertex AI Lyria model ID (default ``LyriaModel.LYRIA_002``).

        Returns:
            List of Paths to generated WAV files.

        Raises:
            ValueError: If prompt is empty or seed used with sample_count > 1.
            RuntimeError: If Vertex AI is not configured.

        Note:
            Requires Vertex AI credentials. Set vertexai=True when initializing
            GoogleGenAIClient, and configure VERTEX_PROJECT_ID, VERTEX_REGION.
        """
        # 1. Validation
        if not prompt or not prompt.strip():
            raise ValueError("Prompt cannot be empty")
        if seed is not None and sample_count > 1:
            raise ValueError("Cannot combine seed with sample_count > 1")
        if sample_count < 1 or sample_count > 4:
            raise ValueError("sample_count must be between 1 and 4")

        # Check Vertex AI is configured
        if not getattr(self, "vertexai", False):
            raise RuntimeError("generate_music_batch requires Vertex AI. Initialize client with vertexai=True")

        # 2. Build prompt with genre/mood
        full_prompt = prompt.strip()
        if genre:
            genre_str = genre.value if isinstance(genre, MusicGenre) else str(genre)
            full_prompt += f", Genre: {genre_str}"
        if mood:
            mood_str = mood.value if isinstance(mood, MusicMood) else str(mood)
            full_prompt += f", Mood: {mood_str}"

        self.logger.info(f"Generating music batch: '{full_prompt[:50]}...'")

        # 3. Build request payload
        instance: Dict[str, Any] = {"prompt": full_prompt}
        if negative_prompt:
            instance["negative_prompt"] = negative_prompt
        if seed is not None:
            instance["seed"] = seed

        payload: Dict[str, Any] = {"instances": [instance], "parameters": {}}
        if sample_count > 1:
            payload["parameters"]["sample_count"] = sample_count

        # 4. Build endpoint URL (Vertex AI Lyria :predict is regional; 'global' is invalid)
        location = getattr(self, "vertex_location", None) or "us-central1"
        if location == "global":
            self.logger.warning(
                "Vertex AI Lyria batch (:predict) does not support location='global'; falling back to 'us-central1'."
            )
            location = "us-central1"
        project = getattr(self, "vertex_project", None)
        if not project:
            raise RuntimeError("VERTEX_PROJECT_ID not configured")

        model_id = model.value if isinstance(model, LyriaModel) else str(model)
        endpoint_url = (
            f"https://{location}-aiplatform.googleapis.com/v1/"
            f"projects/{project}/locations/{location}/"
            f"publishers/google/models/{model_id}:predict"
        )

        # 5. Get credentials
        credentials_file = getattr(self, "_credentials_file", None)
        if credentials_file and await asyncio.to_thread(Path(credentials_file).exists):
            from google.oauth2 import service_account
            from google.auth.transport.requests import Request

            credentials = service_account.Credentials.from_service_account_file(
                str(credentials_file), scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            # Refresh if needed
            if not credentials.valid:
                credentials.refresh(Request())
            auth_token = credentials.token
        else:
            # Try default credentials
            try:
                import google.auth
                from google.auth.transport.requests import Request

                credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
                if not credentials.valid:
                    credentials.refresh(Request())
                auth_token = credentials.token
            except Exception as e:
                raise RuntimeError(f"Failed to get Vertex AI credentials: {e}") from e

        # 6. Make HTTP request
        headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}

        self.logger.debug(f"Calling Lyria batch API: {endpoint_url}")

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(
                    endpoint_url, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=timeout)
                ) as response:
                    if response.status == 200:
                        result = await response.json()
                    elif response.status == 400:
                        error_text = await response.text()
                        # Content safety rejection - return empty, don't raise
                        if "safety" in error_text.lower() or "blocked" in error_text.lower():
                            self.logger.warning(f"Music generation blocked by content safety: {error_text[:200]}")
                            return []
                        raise RuntimeError(f"Lyria API error (400): {error_text[:500]}")
                    elif response.status == 401 or response.status == 403:
                        raise RuntimeError(
                            f"Authentication failed ({response.status}). "
                            "Check Vertex AI credentials and permissions."
                        )
                    elif response.status == 429:
                        raise RuntimeError("Rate limit exceeded. Please try again later.")
                    else:
                        error_text = await response.text()
                        raise RuntimeError(f"Lyria API error ({response.status}): {error_text[:500]}")
            except asyncio.TimeoutError:
                raise RuntimeError(f"Lyria API request timed out after {timeout}s") from None

        # 7. Setup output directory
        if output_directory:
            output_dir = Path(output_directory)
        else:
            output_dir = Path(BASE_DIR) / "tmp" / "lyria_batch"
        output_dir.mkdir(parents=True, exist_ok=True)

        # 8. Parse response and save files
        output_paths = []
        predictions = result.get("predictions", [])

        if not predictions:
            self.logger.warning("Lyria API returned no predictions")
            return []

        for i, prediction in enumerate(predictions):
            audio_b64 = prediction.get("audioContent")
            if not audio_b64:
                self.logger.warning(f"Prediction {i} has no audioContent")
                continue

            try:
                audio_data = base64.b64decode(audio_b64)
                filename = f"lyria_batch_{uuid.uuid4().hex}_{i}.wav"
                file_path = output_dir / filename

                async with aiofiles.open(file_path, "wb") as f:
                    await f.write(audio_data)

                output_paths.append(file_path)
                self.logger.info(f"Saved music file: {file_path} ({len(audio_data) / 1024:.1f} KB)")
            except Exception as e:
                self.logger.error(f"Failed to save prediction {i}: {e}")
                continue

        self.logger.info(f"Generated {len(output_paths)} music file(s)")
        return output_paths

    def _load_image(self, image: Union[str, Path, Image.Image]) -> Image.Image:
        """Helper to load image from path or return PIL Image."""
        if isinstance(image, Image.Image):
            return image
        if isinstance(image, (str, Path)):
            path = Path(image).expanduser()
            if path.exists():
                return Image.open(path)
            # handle URL if needed later
        raise ValueError(f"Invalid image input: {image}")

    async def generate_image(
        self,
        prompt: Union[str, ImageGenerationPrompt],
        model: Optional[Union[str, GoogleModel]] = None,
        reference_images: Optional[List[Union[str, Path, Image.Image]]] = None,
        google_search: bool = False,
        aspect_ratio: Optional[Union[str, AspectRatio]] = None,
        resolution: Optional[Union[str, ImageResolution]] = None,
        number_of_images: Optional[int] = None,
        negative_prompt: Optional[str] = None,
        person_generation: Optional[str] = None,
        safety_filter_level: Optional[str] = None,
        seed: Optional[int] = None,
        add_watermark: Optional[bool] = None,
        output_mime_type: Optional[str] = None,
        service_tier: Optional[str] = None,
        temperature: Optional[float] = None,
        prompt_instruction: Optional[str] = None,
        output_directory: Optional[str] = None,
        as_base64: bool = False,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        stateless: bool = True,
        history: Optional[Sequence[HistoryMessage]] = None,
        **kwargs: Any,
    ) -> AIMessage:
        """
        Generate images using Google's Gemini image models (a.k.a. Nano-Banana).

        Accepts either a plain ``str`` prompt or a fully-specified
        :class:`~parrot.models.ImageGenerationPrompt`. Individual kwargs always
        take precedence over fields inside ``ImageGenerationPrompt``.

        This method is homologated with :meth:`generate_images` (the Imagen
        backend): both share the same attribute surface. Attributes that only
        apply to the Imagen backend (``negative_prompt``, ``seed``,
        ``add_watermark``) are accepted here for signature parity but ignored
        with a debug log, since the Gemini ``generate_content`` API does not
        support them.

        Args:
            prompt: Text prompt or ``ImageGenerationPrompt`` describing the image.
            model: Model to use (default: gemini-3.1-flash-image-preview).
            reference_images: List of reference images (path or PIL.Image).
            google_search: Whether to use Google Search grounding (if supported).
            aspect_ratio: Aspect ratio for the generated image.
            resolution: Desired image size (e.g., '1K', '2K', '4K').
            number_of_images: Number of candidate images to request.
            negative_prompt: Imagen-only; ignored by the Gemini backend.
            person_generation: Person generation policy (ImageConfig).
            safety_filter_level: Safety threshold mapped to safety_settings.
            seed: Imagen-only; ignored by the Gemini backend.
            add_watermark: Imagen-only; ignored by the Gemini backend.
            output_mime_type: Output image MIME type.
            service_tier: Optional service tier (e.g., 'flex').
            temperature: Optional sampling temperature.
            prompt_instruction: Optional system instruction.
            output_directory: Directory to save generated images.
            as_base64: Whether to include base64 encoded strings in the response.
            user_id: Conversation user id (only used when ``stateless=False``).
            session_id: Conversation session id (only used when ``stateless=False``).
            stateless: When False, runs a stateful chat with conversation memory.

        Returns:
            AIMessage containing the generated image(s).
        """
        # --- Unpack ImageGenerationPrompt; explicit kwargs win -----------------
        vin: Optional[ImageGenerationPrompt] = None
        styles: List[str] = []
        if isinstance(prompt, ImageGenerationPrompt):
            vin = prompt
            prompt_text = vin.prompt
            styles = vin.styles or []
        else:
            prompt_text = prompt

        def _resolve(value, field: str, default):
            if value is not None:
                return value
            if vin is not None:
                return getattr(vin, field)
            return default

        model = _resolve(model, "model", GoogleModel.GEMINI_3_1_FLASH_IMAGE)
        aspect_ratio = _resolve(aspect_ratio, "aspect_ratio", AspectRatio.RATIO_16_9)
        resolution = _resolve(resolution, "resolution", ImageResolution.RES_2K)
        number_of_images = _resolve(number_of_images, "number_of_images", 1)
        person_generation = _resolve(person_generation, "person_generation", None)
        safety_filter_level = _resolve(safety_filter_level, "safety_filter_level", "BLOCK_ONLY_HIGH")
        output_mime_type = _resolve(output_mime_type, "output_mime_type", "image/png")
        service_tier = _resolve(service_tier, "service_tier", None)
        negative_prompt = _resolve(negative_prompt, "negative_prompt", None)
        seed = _resolve(seed, "seed", None)
        add_watermark = bool(_resolve(add_watermark, "add_watermark", False))
        auto_upscale = bool(kwargs.get("auto_upscale", _resolve(None, "auto_upscale", False)))

        # Imagen-only attributes are not supported by the Gemini backend.
        for name, val in (
            ("negative_prompt", negative_prompt),
            ("seed", seed),
            ("add_watermark", add_watermark or None),
        ):
            if val:
                self.logger.debug(
                    f"{name}={val!r} is ignored by generate_image (Gemini backend); "
                    "use generate_images (Imagen) for that attribute."
                )

        model_str = model.value if isinstance(model, GoogleModel) else model

        # --- Prepare prompt + reference content --------------------------------
        full_prompt = prompt_text
        if styles:
            full_prompt += ", " + ", ".join(styles)

        contents = [full_prompt]
        if reference_images:
            for img in reference_images:
                try:
                    contents.append(self._load_image(img))
                except Exception as e:
                    self.logger.warning(f"Failed to load reference image {img}: {e}")

        # FEAT-524: the bot supplies the rendered history. Two shapes are
        # needed here: `history` as google.genai Content objects for
        # chats.create(history=...), and `messages` dict-shaped for the HITL
        # resume accumulator (resume() re-parses state["messages"] with
        # msg.get("role"), so typed Content objects would break it).
        _rendered = (history or ()) if not stateless else ()
        history = self._format_history(_rendered)

        # --- Build config ------------------------------------------------------
        tools = [{"google_search": {}}] if google_search else []

        ar_str = aspect_ratio.value if isinstance(aspect_ratio, AspectRatio) else aspect_ratio
        image_size = resolution.value if isinstance(resolution, ImageResolution) else resolution

        image_config_kwargs: dict = {
            "aspect_ratio": ar_str,
            "image_size": image_size,
        }
        # output_mime_type and person_generation are only supported in Vertex AI (Enterprise) mode
        # inside GenerateContentConfig's ImageConfig; Gemini Developer API raises ValueError if passed.
        if getattr(self, "vertexai", False):
            if output_mime_type:
                image_config_kwargs["output_mime_type"] = output_mime_type
            if person_generation:
                image_config_kwargs["person_generation"] = person_generation
        else:
            if person_generation:
                self.logger.warning(
                    "person_generation parameter is only supported in Gemini Enterprise "
                    "Agent Platform mode (Vertex AI) and is ignored in Developer API mode."
                )
            if output_mime_type and output_mime_type != "image/png":
                self.logger.warning(
                    f"output_mime_type={output_mime_type!r} is only supported in Gemini Enterprise "
                    "Agent Platform mode (Vertex AI) and is ignored in Developer API mode."
                )

        threshold = getattr(types.HarmBlockThreshold, safety_filter_level, types.HarmBlockThreshold.BLOCK_ONLY_HIGH)
        safety_settings = [
            types.SafetySetting(category=cat, threshold=threshold)
            for cat in (
                types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
                types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            )
        ]

        config_kwargs: dict = {
            "response_modalities": ["TEXT", "IMAGE"],
            "image_config": types.ImageConfig(**image_config_kwargs),
            "safety_settings": safety_settings,
            "tools": tools,
            "service_tier": service_tier,
        }
        if temperature is not None:
            config_kwargs["temperature"] = temperature
        if prompt_instruction:
            config_kwargs["system_instruction"] = prompt_instruction
        if number_of_images and number_of_images > 1:
            config_kwargs["candidate_count"] = number_of_images

        config = types.GenerateContentConfig(**config_kwargs)

        # FEAT-564 TASK-3331 (code-review finding — the client used to be
        # acquired ~80 lines earlier, before all of the fallible
        # prompt/history/config-building above; an exception in that window
        # leaked it since it predated the try/finally below): "Directly
        # created clients require explicit ownership" (client.py's
        # get_client docstring) — acquired right before first use so every
        # remaining exit path is covered by the `finally` below.
        client = await self.get_client(model=model_str)
        try:
            # --- Call API ------------------------------------------------------
            if stateless:
                response = await client.aio.models.generate_content(model=model_str, contents=contents, config=config)
            else:
                chat = client.aio.chats.create(model=model_str, history=history, config=config)
                response = await chat.send_message(message=contents)

            # --- Process response ---------------------------------------------
            generated_images = []
            image_paths = []
            base64_images = []
            text_output = ""

            if output_directory:
                out_dir = Path(output_directory)
                await asyncio.to_thread(out_dir.mkdir, parents=True, exist_ok=True)

            if response.parts:
                for part in response.parts:
                    if part.text:
                        text_output += part.text + "\n"

                    img = None
                    if hasattr(part, "as_image"):
                        try:
                            img = part.as_image()
                        except Exception:
                            pass

                    if img:
                        if auto_upscale:
                            img = await self._maybe_upscale(client, img)

                        generated_images.append(img)
                        if output_directory:
                            filename = f"gen_{uuid.uuid4().hex[:8]}.png"
                            save_path = out_dir / filename
                            await asyncio.get_running_loop().run_in_executor(None, img.save, save_path)
                            image_paths.append(str(save_path))

                        if as_base64:
                            b64 = self._image_to_base64(img)
                            if b64:
                                base64_images.append(b64)

            if not text_output.strip():
                text_output = "Image generated successfully."

            raw_output = generated_images[0] if generated_images else None

            # FEAT-524: no memory write — AbstractBot.save_conversation_turn is the
            # single writer; the `if not stateless` guard around it went with it.

            return AIMessage(
                input=prompt_text,
                output=raw_output,
                response=text_output,
                model=model_str,
                provider="google",
                usage=CompletionUsage(total_tokens=0),
                images=[Path(p) for p in image_paths],
                data={"base64_images": base64_images} if base64_images else None,
            )

        except Exception as e:
            self.logger.error(f"Image generation failed: {e}")
            raise
        finally:
            await client.aio.aclose()

    async def _maybe_upscale(self, client, img):
        """Best-effort x2 upscale of a generated image via Google's upscaler."""
        try:
            self.logger.info("Auto upscaling generated image using Google upscaler...")
            buffered = io.BytesIO()
            if isinstance(img, Image.Image):
                img.save(buffered, format="PNG")
            else:
                img.save(buffered)
            google_image = types.Image(image_bytes=buffered.getvalue(), mime_type="image/png")
            upscale_resp = await client.aio.models.upscale_image(
                model="imagen-3.0-generate-002", image=google_image, upscale_factor="x2"
            )
            if upscale_resp.generated_images:
                self.logger.info("Image upscaled successfully!")
                return upscale_resp.generated_images[0].image
        except Exception as ue:
            self.logger.warning(
                f"Auto-upscaling failed (upscaler may require Vertex AI or is " f"unsupported in this region): {ue}"
            )
        return img

    @staticmethod
    def _image_to_base64(img) -> Optional[str]:
        """Encode a PIL image (or Google image wrapper) to a base64 string."""
        buffered = io.BytesIO()
        if isinstance(img, Image.Image):
            img.save(buffered, format="PNG")
        else:
            try:
                img.save(buffered)
            except Exception:
                if hasattr(img, "image_bytes"):
                    buffered.write(img.image_bytes)
                elif hasattr(img, "data"):
                    buffered.write(img.data)
                else:
                    return None
        if buffered.tell() > 0:
            return base64.b64encode(buffered.getvalue()).decode("utf-8")
        return None

    async def _await_with_progress(
        self,
        coro,
        *,
        label: str,
        timeout: Optional[int],
        log_interval: int = 10,
    ):
        """Await a coroutine while periodically logging progress."""
        if log_interval <= 0:
            log_interval = 10
        task = asyncio.create_task(coro)
        start = time.monotonic()
        try:
            while True:
                if timeout is None:
                    done, _ = await asyncio.wait({task}, timeout=log_interval)
                else:
                    elapsed = time.monotonic() - start
                    remaining = timeout - elapsed
                    if remaining <= 0:
                        raise asyncio.TimeoutError()
                    done, _ = await asyncio.wait({task}, timeout=min(log_interval, remaining))
                if task in done:
                    return await task
                elapsed = time.monotonic() - start
                self.logger.debug(f"{label} still running... {elapsed:.1f}s elapsed")
        except asyncio.TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise

    async def generate_videos(
        self,
        prompt: Union[str, VideoGenerationPrompt],
        reference_image: Optional[Path] = None,
        output_directory: Optional[Path] = None,
        mime_format: str = "video/mp4",
        model: Optional[str] = None,
    ) -> AIMessage:
        """
        Generate a video using the specified model and prompt (handler-facing method).

        Delegates to :meth:`video_generation` for the actual generation logic.
        Accepts a :class:`~parrot.models.VideoGenerationPrompt` for structured input.
        """
        if isinstance(prompt, VideoGenerationPrompt) and prompt.model:
            model = prompt.model

        prompt_text = prompt.prompt if isinstance(prompt, VideoGenerationPrompt) else prompt
        aspect_ratio = prompt.aspect_ratio if isinstance(prompt, VideoGenerationPrompt) else "16:9"
        negative_prompt = prompt.negative_prompt if isinstance(prompt, VideoGenerationPrompt) else None
        resolution = prompt.resolution if isinstance(prompt, VideoGenerationPrompt) else None
        duration = prompt.duration if isinstance(prompt, VideoGenerationPrompt) else None
        seed = prompt.seed if isinstance(prompt, VideoGenerationPrompt) else None
        include_audio = prompt.include_audio if isinstance(prompt, VideoGenerationPrompt) else True

        return await self.video_generation(
            prompt=prompt_text,
            model=model,
            output_directory=output_directory,
            reference_image=reference_image,
            aspect_ratio=aspect_ratio,
            negative_prompt=negative_prompt or None,
            resolution=resolution,
            duration=duration,
            seed=seed,
            include_audio=include_audio,
        )

    async def generate_video_clip(
        self,
        *,
        prompt: str,
        model: str,
        output_directory: Path,
        aspect_ratio: str,
        resolution: str,
        target_duration_seconds: float,
        starting_frame: Optional[Path] = None,
        audio_mode: str = "separate",
        timeout_seconds: float = 600.0,
    ) -> "GeneratedReelClip":
        """Resolves ``model`` against the capability registry, then dispatches to the
        matching backend adapter (Veo or Omni) for exactly one clip.

        FEAT-564 TASK-3330. Registry resolve -> VeoClipAdapter | OmniClipAdapter.

        Args:
            prompt: The scene's video prompt.
            model: The exact, already-resolved video model id (never a bare
                alias or unverified string — callers resolve stage
                precedence before calling this).
            output_directory: Directory the generated clip is written into.
            aspect_ratio: Requested aspect ratio.
            resolution: Requested resolution.
            target_duration_seconds: The scene's edit target duration.
            starting_frame: Optional starting-frame image path.
            audio_mode: ``"separate"``, ``"native"`` or ``"muted"``.
            timeout_seconds: Per-scene generation deadline.

        Returns:
            The generated, measured, locally-saved clip.

        Raises:
            ReelError: Unknown/wrong-surface/disabled model, unsupported
                option for this profile, or any adapter-level failure.
        """
        from .reel.download import ProviderMediaDownloader
        from .reel.omni import OmniClipAdapter
        from .reel.profiles import VideoProfileRegistry
        from .reel.veo import VeoClipAdapter

        api_surface = "vertex" if getattr(self, "vertexai", False) else "gemini_developer"
        registry = VideoProfileRegistry.default()
        profile = registry.resolve(model, api_surface)
        registry.validate_scene(
            profile,
            resolution=resolution,
            audio_mode=audio_mode,
            has_starting_frame=starting_frame is not None,
        )

        deadline = time.monotonic() + timeout_seconds

        if profile.backend == "veo":
            adapter = VeoClipAdapter(self)
        else:
            adapter = OmniClipAdapter(self, ProviderMediaDownloader())

        return await adapter.generate(
            profile=profile,
            prompt=prompt,
            output_directory=output_directory,
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            target_duration_seconds=target_duration_seconds,
            starting_frame=starting_frame,
            deadline=deadline,
        )

    def _validate_known_video_profiles(self, request: VideoReelRequest, registry, api_surface: str) -> None:
        """Validates every video-model choice KNOWN before paying for generation.

        Called twice by ``generate_video_reel``: once before the director
        runs (validates the reel-level ``video_model`` and, if the caller
        already supplied ``scenes``, each scene's override — "request-known
        profiles"), and again right after the director produces scenes (now
        THEIR overrides are "known" too) — but never for scenes that do not
        exist yet ("keep the director cost boundary explicit rather than
        promising impossible validation of nonexistent scenes").

        Raises:
            ReelValidationError: Unknown/wrong-surface/disabled model.
        """
        if request.video_model:
            registry.resolve(request.video_model, api_surface)
        for scene in request.scenes or []:
            if scene.video_model:
                registry.resolve(scene.video_model, api_surface)

    async def generate_video_reel(
        self,
        request: VideoReelRequest,
        output_directory: Optional[Path] = None,
        file_manager: Optional[FileManagerInterface] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> AIMessage:
        """
        Generates a complete video reel from a high-level request.
        Orchestrates:
        1. Scene breakdown (if not provided)
        2. Apply user-provided speech texts to scenes (if provided; otherwise no narration)
        3. Parallel generation of Music and Scenes (Image -> Video, Audio)
        4. Assembly via the managed process (reel.assembly.assemble_reel)

        Args:
            request: The video reel request configuration.
            output_directory: Legacy local output path (used when file_manager is None
                and storage_backend is "fs").
            file_manager: Optional FileManagerInterface instance. When provided,
                all artifact storage goes through this manager. When None, a
                manager is created from request.storage_backend.
            user_id: Optional user identifier for the response.
            session_id: Optional session identifier for the response.

        Returns:
            AIMessage with ``metadata["video_reel"]`` set to a JSON-mode
            ``ReelResult`` and ``artifacts`` set to the single final
            ``ReelArtifact`` (both FEAT-564 TASK-3321 models). ``files``
            holds only real local paths (empty for cloud-only storage).
        """
        from .reel.errors import ReelError, ReelErrorCode
        from .reel.music import ReelMusicService
        from .reel.profiles import VideoProfileRegistry
        from .reel.assembly import assemble_reel
        from .reel.timeline import TimelineEntry, check_measured_duration, check_narration_fits, plan_timeline

        self.logger.info(f"Starting Video Reel Generation: {request.prompt}")
        start_time = time.time()
        job_deadline = time.monotonic() + _reel_job_deadline_seconds()

        api_surface = "vertex" if getattr(self, "vertexai", False) else "gemini_developer"
        registry = VideoProfileRegistry.default()

        # Initialize FileManager if not provided
        if file_manager is None:
            if request.storage_backend == "fs":
                base_path = output_directory or BASE_DIR.joinpath("static", "generated_reels")
                base_path.mkdir(parents=True, exist_ok=True)
                file_manager = FileManagerFactory.create("fs", base_path=base_path)
            else:
                fm_kwargs = dict(request.storage_config or {})
                file_manager = FileManagerFactory.create(request.storage_backend, **fm_kwargs)

        # Generate a unique job id for organizing this reel's artifacts — the
        # SAME id names both the storage prefix and the LOCAL working
        # directory, so two concurrent jobs (whether or not the caller
        # passed the same base output_directory) can never overwrite or
        # clean up each other's files (TASK-3331).
        job_id = uuid.uuid4().hex
        job_prefix = f"reels/{job_id}"

        base_output_directory = output_directory or BASE_DIR.joinpath("static", "generated_reels")
        output_directory = base_output_directory / job_id
        output_directory.mkdir(parents=True, exist_ok=True)

        # Validate request-known profiles BEFORE any director (paid) work.
        self._validate_known_video_profiles(request, registry, api_surface)

        warnings_list: List[str] = list(request.deprecation_warnings())
        director_unused = bool(request.scenes)
        director_model: Optional[str] = None

        # 1. Breakdown scenes if needed
        if not request.scenes:
            director_model = request.effective_director_model()
            self.logger.info("Breaking down prompt into scenes...")
            request.scenes = await self._breakdown_prompt_to_scenes(request.prompt, director_model)
            # Validate director-PRODUCED scenes before spending on image/video work.
            self._validate_known_video_profiles(request, registry, api_surface)

        # 2. Apply user-provided speech texts to scenes (if provided)
        # This overrides any narration_text that might exist in scenes
        if request.speech:
            for i, scene in enumerate(request.scenes):
                if i < len(request.speech):
                    scene.narration_text = request.speech[i]
                else:
                    # No speech provided for this scene
                    scene.narration_text = None
        else:
            # No speech provided at all - clear all narration
            for scene in request.scenes:
                scene.narration_text = None

        # 3. Sparse reference-image correspondence, via TASK-3321's own
        # index-preserving accessor (never a raw list-index loop).
        for i, scene in enumerate(request.scenes):
            image_for_scene = request.image_for_scene(i)
            if image_for_scene:
                scene.reference_image = image_for_scene

        # 4. Parallel Generation
        # Task 1: Music (isolated, owned Lyria session — TASK-3327)
        music_service = ReelMusicService(self, api_version="v1beta")
        approx_reel_duration = sum(s.duration for s in request.scenes) + 5.0
        music_task = asyncio.create_task(
            music_service.generate(
                request, duration_seconds=approx_reel_duration, output_directory=output_directory, deadline=job_deadline
            )
        )

        # Task 2: Scenes — sequential, to preserve order and bound concurrent
        # provider rate limits (unchanged policy from the legacy pipeline).
        run_context = _ReelRunContext(
            request=request,
            registry=registry,
            api_surface=api_surface,
            output_directory=output_directory,
            job_deadline=job_deadline,
        )
        try:
            scene_results: List["ReelSceneResult"] = []
            partial = False
            for i, scene in enumerate(request.scenes):
                try:
                    result = await self._process_scene(scene, i, context=run_context)
                    scene_results.append(result)
                except ReelError as exc:
                    if request.partial_failure_policy == "fail":
                        raise
                    partial = True
                    self.logger.warning("Scene %d failed under partial_failure_policy='skip': %s", i, exc)
                    scene_results.append(self._failed_scene_result(scene, i, exc, context=run_context))

            if all(r.status == "failed" for r in scene_results):
                raise ReelError(
                    ReelErrorCode.PROVIDER_FAILURE,
                    "All scene generations failed.",
                    stage="reel_scenes",
                    retryable=False,
                )

            music_outcome = await music_task

            # Build the ONE explicit TimelinePlan from succeeded scenes only,
            # preserving original indices (TASK-3328).
            entries: List[TimelineEntry] = []
            for result in scene_results:
                if result.status != "succeeded":
                    continue
                clip = run_context.clips[result.index]
                scene = request.scenes[result.index]
                check_measured_duration(scene.duration, clip.measured_duration_seconds, fps=24.0)
                narration_path = run_context.narration_paths.get(result.index)
                if narration_path is not None:
                    narration_clip_seconds = run_context.narration_durations.get(result.index)
                    if narration_clip_seconds is not None:
                        check_narration_fits(scene.duration, narration_clip_seconds)
                entries.append(
                    TimelineEntry(
                        scene_index=result.index,
                        clip_path=clip.local_path,
                        edit_seconds=scene.duration,
                        narration_path=narration_path,
                    )
                )

            plan = plan_timeline(entries, transition=request.transition_type, fps=24.0)

            assembled_path = await assemble_reel(
                plan,
                music_path=music_outcome.local_path if music_outcome.status == "succeeded" else None,
                audio_mode=request.audio_mode,
                output_format=request.output_format,
                work_dir=output_directory,
                deadline=job_deadline,
            )
        except BaseException:
            # Any failure past this point — a raised ReelError, a genuine
            # asyncio.CancelledError from the caller, or anything else —
            # must cancel-and-await the still-owned music task (a no-op if
            # it is already done) and remove this job's isolated working
            # directory before propagating. Never runs on the success path:
            # local storage backends still need this directory for the
            # persisted final artifact below (TASK-3331).
            if not music_task.done():
                music_task.cancel()
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await music_task
            await self._cleanup_reel_job_directory(output_directory)
            raise

        # Persist the final artifact through FileManager (only the final
        # artifact — intermediates were already local-only, per TASK-3329).
        final_key = f"{job_prefix}/final/final_reel.{request.output_format}"
        async with aiofiles.open(assembled_path, "rb") as f:
            final_bytes = await f.read()
        await file_manager.create_from_bytes(final_key, final_bytes)
        download_url = await file_manager.get_file_url(final_key)

        mime_type = "video/mp4" if request.output_format == "mp4" else "video/webm"
        artifact = ReelArtifact(
            artifact_id=uuid.uuid4().hex,
            storage_backend=request.storage_backend,
            storage_key=final_key,
            mime_type=mime_type,
            size_bytes=assembled_path.stat().st_size,
            download_url=download_url,
        )

        # Cloud-only backends have now persisted the final artifact through
        # FileManager above — the local per-job working directory (raw
        # scene clips, narration/music WAVs, the assembled video itself)
        # is pure redundant disk usage from here on and is removed.
        # "fs"/"temp" backends still need it: their `files` entry below
        # points directly at `assembled_path` inside it (code-review
        # finding, TASK-3331).
        if request.storage_backend not in ("fs", "temp"):
            await self._cleanup_reel_job_directory(output_directory)

        effective_video_model = request.video_model or registry.default_video_model(api_surface)
        reel_result = ReelResult(
            final_artifact=artifact,
            requested_models={
                "director": request.director_model,
                "image": request.image_model,
                "video": request.video_model,
            },
            effective_models={
                "director": None if director_unused else director_model,
                "image": request.image_model,
                "video": effective_video_model,
            },
            director_unused=director_unused,
            api_surface=api_surface,
            sdk_version=self._reel_sdk_version(),
            audio_mode=request.audio_mode,
            music_status=music_outcome.status,
            scenes=scene_results,
            partial=partial,
            warnings=warnings_list,
            final_duration_seconds=plan.final_duration_seconds,
        )

        execution_time = time.time() - start_time

        # `files` holds only durable LOCAL paths — empty for cloud-only
        # storage backends (spec §2 item 8).
        files = [assembled_path] if request.storage_backend in ("fs", "temp") else []

        ai_message = AIMessageFactory.from_video(
            output=None,  # No single raw output object
            files=files,
            input=request.prompt,
            model="google-reel-pipeline",
            provider="google_genai",
            usage=CompletionUsage(total_time=execution_time),
            user_id=user_id,
            session_id=session_id,
        )
        ai_message.metadata["video_reel"] = reel_result.model_dump(mode="json")
        ai_message.artifacts = [artifact.model_dump(mode="json")]
        return ai_message

    @staticmethod
    async def _cleanup_reel_job_directory(directory: Path) -> None:
        """Removes a job's isolated local working directory after abort/cancellation.

        Never called on the success path — local storage backends ("fs"/"temp")
        still need this directory for the persisted final artifact (TASK-3331).
        The blocking removal runs off the event loop and never raises: a
        best-effort cleanup failure must not mask the original error the
        caller is already propagating.
        """
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, lambda: shutil.rmtree(directory, ignore_errors=True))
        except Exception:
            logging.getLogger(__name__).warning("Failed to clean up reel job directory: %s", directory)

    @staticmethod
    def _reel_sdk_version() -> str:
        """Returns the installed google-genai SDK version, never a claim about a live surface."""
        try:
            import google.genai

            return getattr(google.genai, "__version__", "unknown")
        except Exception:
            return "unknown"

    @staticmethod
    def _failed_scene_result(
        scene: VideoReelScene, index: int, exc: "ReelError", *, context: "_ReelRunContext"
    ) -> "ReelSceneResult":
        """Builds a failed ReelSceneResult from a caught ReelError, preserving the original index.

        ``video_model``/``backend`` are required, non-optional fields on
        ``ReelSceneResult`` (TASK-3321). The scene's profile is resolved in
        `_process_scene` BEFORE any paid provider call and stashed on
        ``context.resolved_profiles`` — used here to report the REAL
        backend/model the failed attempt used, instead of a hardcoded
        placeholder (code-review finding, TASK-3331). Only when resolution
        itself failed (nothing stashed) does this fall back to a
        best-effort label rather than leaving the field unset.
        ``provider_operation_id`` is threaded from ``exc.operation_id`` so a
        failed scene under `partial_failure_policy="skip"` still preserves
        its operation id for reconciliation (AC17).
        """
        from .reel.errors import ReelErrorCode

        code = getattr(exc, "code", None)
        operation_id = getattr(exc, "operation_id", None)
        profile = context.resolved_profiles.get(index)
        return ReelSceneResult(
            index=index,
            video_model=profile.model_id if profile is not None else (scene.video_model or "unknown"),
            backend=profile.backend if profile is not None else "veo",
            status="failed",
            requested_duration_seconds=scene.duration,
            provider_operation_id=operation_id,
            error_code=code.value if isinstance(code, ReelErrorCode) else None,
            error_message=str(exc)[:500],
        )

    async def _breakdown_prompt_to_scenes(self, prompt: str, model: str) -> List[VideoReelScene]:
        """Uses the given director model to parse the user prompt into structured scenes.

        Args:
            prompt: The reel's high-level prompt.
            model: The director model to use (FEAT-564 TASK-3330: was
                hardcoded to ``GoogleModel.GEMINI_3_8_FLASH``; now forwarded
                from ``VideoReelRequest.effective_director_model()``).
        """
        system_instruction = """
        You are a professional video director. Break down the user's request into a series of 3-5 distinct scenes for a short video reel (9:16 vertical format).
        For each scene, provide:
        - `background_prompt`: Detailed visual description for the background image.
        - `foreground_prompt`: (Optional) Text describing a chart, KPI, or specific object to overlay. If not needed, omit.
        - `video_prompt`: Instructions for animating the scene (e.g., "Slow pan up", "Cinematic zoom").
        - `duration`: Duration in seconds (usually 3-5s).

        Note: Do NOT generate narration text. Narration/speech is provided separately by the user.

        Return the result as a JSON array of objects matching this schema.
        """

        # We need structured output
        schema = {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "background_prompt": {"type": "string"},
                    "foreground_prompt": {"type": "string"},
                    "video_prompt": {"type": "string"},
                    "duration": {"type": "number"},
                },
                "required": ["background_prompt", "video_prompt", "duration"],
            },
        }

        config = types.GenerateContentConfig(
            system_instruction=system_instruction, response_mime_type="application/json", response_schema=schema
        )

        model_str = model.value if isinstance(model, GoogleModel) else str(model)
        # FEAT-564 TASK-3331: "Directly created clients require explicit
        # ownership" (client.py's get_client docstring) — this director
        # client is owned solely by this call and closed on every exit.
        client = await self.get_client(model=model_str)
        try:
            response = await client.aio.models.generate_content(model=model_str, contents=prompt, config=config)
        finally:
            await client.aio.aclose()

        try:
            scenes_data = json.loads(response.text)
            scenes = [VideoReelScene(**s) for s in scenes_data]
            return scenes
        except Exception as e:
            self.logger.error(f"Failed to parse scenes from LLM: {e}")
            # Fallback: create one generic scene
            return [VideoReelScene(background_prompt=prompt, video_prompt="Cinematic movement", duration=5.0)]

    async def _process_scene(
        self,
        scene: VideoReelScene,
        index: int,
        *,
        context: "_ReelRunContext",
    ) -> "ReelSceneResult":
        """Process a single scene end to end: background/foreground image, video
        clip (via ``generate_video_clip``'s registry dispatch) and narration.

        FEAT-564 TASK-3330: replaces the legacy tuple/None return with a
        typed ``ReelSceneResult``, and removes the text-to-video safety-block
        retry entirely (adapters never resubmit after a safety block).

        Raises:
            ReelError: Any stage failure — the caller applies the
                fail/skip policy around this call; this method never
                swallows a failure into a "skipped" result itself.

        Returns:
            The scene's ``ReelSceneResult`` on success. The generated clip
            and any narration path are stashed on ``context`` (not part of
            this typed return) for the caller's timeline-planning step.
        """
        from .reel.errors import ReelError, ReelErrorCode

        request = context.request

        # Resolve the effective video model: scene override -> reel value -> surface default.
        video_model = (
            scene.video_model or request.video_model or context.registry.default_video_model(context.api_surface)
        )
        profile = context.registry.resolve(video_model, context.api_surface)
        context.resolved_profiles[index] = profile

        has_starting_frame = bool(scene.reference_image)
        context.registry.validate_scene(
            profile,
            resolution=request.resolution,
            audio_mode=request.audio_mode,
            has_starting_frame=has_starting_frame,
        )

        # 1. Generate Background — image_model is passed EXPLICITLY (Q4: no
        # silent substitution; an invalid id surfaces as a real provider
        # error, never silently mapped to another id).
        ref_images = [Path(scene.reference_image)] if scene.reference_image else None
        try:
            bg_message = await self.generate_image(
                prompt=scene.background_prompt,
                model=request.image_model,
                reference_images=ref_images,
                aspect_ratio=request.aspect_ratio,
                output_directory=str(context.output_directory),
            )
        except Exception as exc:
            raise ReelError(
                ReelErrorCode.PROVIDER_FAILURE,
                f"Background image generation failed: {exc}",
                stage="scene_background",
                scene_index=index,
            ) from exc
        if not bg_message.images:
            raise ReelError(
                ReelErrorCode.PROVIDER_FAILURE,
                f"Failed to generate background for scene {index}",
                stage="scene_background",
                scene_index=index,
            )
        bg_path = Path(bg_message.images[0])

        # 2. Composite Foreground if needed
        final_image_path = bg_path
        if scene.foreground_prompt:
            fg_message = await self.generate_image(
                prompt=scene.foreground_prompt,
                model=request.image_model,
                aspect_ratio=request.aspect_ratio,
                output_directory=str(context.output_directory),
            )
            if fg_message.images:
                final_image_path = await self._composite_images(
                    bg_path, fg_message.images[0], context.output_directory, index
                )

        # 3. Generate the video clip via the registry-backed dispatcher —
        # never resubmitted on a safety block (the legacy retry is removed).
        starting_frame = final_image_path if (has_starting_frame or profile.supports_starting_frame) else None
        clip = await self.generate_video_clip(
            prompt=scene.video_prompt,
            model=profile.model_id,
            output_directory=context.output_directory,
            aspect_ratio=str(request.aspect_ratio),
            resolution=request.resolution,
            target_duration_seconds=scene.duration,
            starting_frame=starting_frame,
            audio_mode=request.audio_mode,
            timeout_seconds=context.effective_scene_timeout_seconds(),
        )
        context.clips[index] = clip

        # 4. Generate Narration (if needed) — kept local-only; assembly
        # consumes the local path directly.
        narration_path: Optional[Path] = None
        if scene.narration_text:
            speech_message = await self.generate_speech(
                prompt_data=SpeechGenerationPrompt(
                    prompt=scene.narration_text, speakers=[SpeakerConfig(name="Narrator", voice="zephyr")]
                ),
                output_directory=context.output_directory,
            )
            if speech_message.files:
                narration_path = Path(speech_message.files[0])
                context.narration_paths[index] = narration_path
                context.narration_durations[index] = await self._measure_audio_duration(narration_path)

        return ReelSceneResult(
            index=index,
            video_model=profile.model_id,
            backend=profile.backend,
            status="succeeded",
            requested_duration_seconds=scene.duration,
            submitted_duration_seconds=clip.submitted_duration_seconds,
            measured_duration_seconds=clip.measured_duration_seconds,
            final_duration_seconds=scene.duration,
            provider_operation_id=clip.provider_operation_id,
        )

    @staticmethod
    async def _measure_audio_duration(path: Path) -> Optional[float]:
        """Measures a narration audio file's real duration (never trusted from the request)."""
        if not MOVIEPY_AVAILABLE:
            return None

        def _do() -> Optional[float]:
            try:
                from moviepy import AudioFileClip

                clip = AudioFileClip(str(path))
                try:
                    return clip.duration
                finally:
                    clip.close()
            except Exception:
                return None

        return await asyncio.to_thread(_do)

    def _merge_video_audio(self, video_path: Path, audio_path: Path, output_path: Path):
        """Merges specific narration audio into the video clip."""
        try:
            from moviepy import VideoFileClip, AudioFileClip

            video = VideoFileClip(str(video_path))
            audio = AudioFileClip(str(audio_path))

            final_clip = video.with_audio(audio)
            final_clip.write_videofile(str(output_path), codec="libx264", audio_codec="aac")

            video.close()
            audio.close()
            final_clip.close()
        except ImportError:
            self.logger.error("MoviePy not installed.")
        except Exception as e:
            self.logger.error(f"Failed to merge audio/video: {e}")

    async def _composite_images(self, bg_path: Path, fg_path: Path, output_dir: Path, index: int) -> Path:
        """Overlays foreground image onto background."""

        def _do_composite():
            try:
                bg = Image.open(bg_path).convert("RGBA")
                fg = Image.open(fg_path).convert("RGBA")

                # Let's resize FG to be slightly smaller and centered.
                bg_w, bg_h = bg.size
                target_w = int(bg_w * 0.8)
                ratio = target_w / fg.width
                target_h = int(fg.height * ratio)
                fg = fg.resize((target_w, target_h), Image.Resampling.LANCZOS)

                x = (bg_w - target_w) // 2
                y = (bg_h - target_h) // 2

                bg.paste(fg, (x, y), fg)  # Use fg alpha as mask

                out_path = output_dir / f"composite_{index}.png"
                bg.save(out_path, format="PNG")
                return out_path
            except Exception as e:
                self.logger.error(f"Composition failed: {e}")
                return bg_path  # Fallback to background only

        return await asyncio.to_thread(_do_composite)

    async def _generate_reel_music(
        self,
        request: VideoReelRequest,
        output_dir: Path,
        file_manager: Optional[FileManagerInterface] = None,
        job_prefix: Optional[str] = None,
    ) -> Optional[str]:
        """Generates background music matching the reel duration.

        Returns:
            Storage key (string) for the music file, or None if generation
            was skipped or failed.
        """
        try:
            prompt = request.music_prompt or f"Background music for {request.prompt}"
            if request.music_genre:
                prompt += f", Genre: {request.music_genre}"
            if request.music_mood:
                prompt += f", Mood: {request.music_mood}"

            # Calculate needed duration from scenes + buffer for transitions.
            if request.scenes:
                reel_duration = sum(s.duration for s in request.scenes) + 5.0
            else:
                reel_duration = 30.0  # Default if scenes not yet generated

            self.logger.info(f"Generating {reel_duration:.0f}s of background music")

            # Use generate_music_stream which yields raw PCM bytes
            # We need to collect them and use _save_audio_file to create a valid WAV
            filename = f"music_{uuid.uuid4().hex}"
            file_path = output_dir / filename
            audio_chunks = bytearray()

            async for chunk in self.generate_music_stream(
                prompt=prompt, genre=request.music_genre, mood=request.music_mood, timeout=int(reel_duration)
            ):
                audio_chunks.extend(chunk)

            if not audio_chunks or len(audio_chunks) < 100:
                self.logger.warning("Generated music was empty or too short. Skipping.")
                return None

            # Properly encode raw PCM to WAV (saves locally)
            self._save_audio_file(bytes(audio_chunks), file_path, "audio/wav")
            wav_path = file_path.with_suffix(".wav")

            # Persist via FileManager
            music_key = f"{job_prefix}/music/bg_music.mp3" if job_prefix else str(wav_path)
            if file_manager and job_prefix:
                async with aiofiles.open(wav_path, "rb") as f:
                    music_bytes = await f.read()
                await file_manager.create_from_bytes(music_key, music_bytes)

            return music_key
        except Exception as e:
            self.logger.error(f"Music generation failed: {e}")
            return None

    async def _create_reel_assembly(
        self,
        scene_outputs: List[tuple[str, Optional[str]]],
        music_key: Optional[str],
        output_dir: Path,
        transition: str,
        output_format: str,
        file_manager: Optional[FileManagerInterface] = None,
        job_prefix: Optional[str] = None,
    ) -> str:
        """Stitches everything together using MoviePy with hybrid storage.

        Implements the download→assemble→upload pattern:
        1. Download all intermediate artifacts from storage to a temp directory
        2. Run MoviePy assembly on local temp files
        3. Upload the final assembled video back to storage
        4. Temp directory is automatically cleaned up

        Args:
            scene_outputs: List of (video_storage_key, narration_storage_key) tuples.
            music_key: Storage key for the background music, or None.
            output_dir: Local fallback directory when no file_manager is provided.
            transition: Transition type between scenes (e.g. "crossfade").
            output_format: Output video format ("mp4" or "webm").
            file_manager: FileManagerInterface for storage operations.
            job_prefix: Storage prefix for organizing artifacts.

        Returns:
            Storage key (string) for the final assembled video.
        """
        with tempfile.TemporaryDirectory(prefix="reel_assembly_") as tmp_dir:
            tmp_path = Path(tmp_dir)

            # --- Download phase: resolve storage keys to local temp files ---
            local_scenes: List[tuple[Path, Optional[Path]]] = []
            for idx, (vid_key, narr_key) in enumerate(scene_outputs):
                # Download video
                local_vid = tmp_path / f"scene_{idx}_video.mp4"
                if file_manager:
                    await file_manager.download_file(vid_key, local_vid)
                else:
                    # Fallback: key is already a local path
                    local_vid = Path(vid_key)

                # Download narration (if present)
                local_narr: Optional[Path] = None
                if narr_key:
                    local_narr = tmp_path / f"scene_{idx}_narration.wav"
                    if file_manager:
                        await file_manager.download_file(narr_key, local_narr)
                    else:
                        local_narr = Path(narr_key)

                local_scenes.append((local_vid, local_narr))

            # Download music (if present)
            local_music: Optional[Path] = None
            if music_key:
                local_music = tmp_path / "bg_music.wav"
                if file_manager:
                    await file_manager.download_file(music_key, local_music)
                else:
                    local_music = Path(music_key)

            # --- Assembly phase: delegate to reel.assembly.assemble_reel ---
            # (FEAT-564 TASK-3329). This legacy signature has no explicit
            # per-scene edit-target duration, so each clip's OWN measured
            # duration is used as its edit_seconds (i.e. "keep the whole
            # clip") — TASK-3330 replaces this call site with a real
            # TimelinePlan built from VideoReelScene.duration targets and a
            # genuine job deadline/audio_mode.
            from .reel.assembly import assemble_reel
            from .reel.timeline import TimelineEntry, plan_timeline

            def _measure_clip_duration(path: Path) -> float:
                """Blocking: opens the clip just to read its duration."""
                from moviepy import VideoFileClip

                clip = VideoFileClip(str(path))
                try:
                    return clip.duration
                finally:
                    clip.close()

            entries: List[TimelineEntry] = []
            for idx, (vid_p, narr_p) in enumerate(local_scenes):
                measured = await asyncio.to_thread(_measure_clip_duration, vid_p)
                effective_narr = narr_p if (narr_p and narr_p.exists()) else None
                entries.append(
                    TimelineEntry(
                        scene_index=idx, clip_path=vid_p, edit_seconds=measured, narration_path=effective_narr
                    )
                )

            plan = plan_timeline(
                entries,
                transition="crossfade" if transition == "crossfade" else "cut",
                fps=24.0,
            )
            assembled_path = await assemble_reel(
                plan,
                music_path=local_music if (local_music and local_music.exists()) else None,
                audio_mode="separate",
                output_format=output_format,
                work_dir=tmp_path,
                deadline=time.monotonic() + 600.0,
            )

            # --- Upload phase: persist final video to storage ---
            final_key = f"{job_prefix}/final/final_reel.{output_format}" if job_prefix else str(assembled_path)
            if file_manager:
                await file_manager.upload_file(assembled_path, final_key)

            return final_key

    async def generate_image_batch(
        self,
        requests: List[Dict[str, Any]],
        use_flex: bool = False,
        persist_results: bool = True,
        batch_id: Optional[str] = None,
        save_dir: Optional[Union[str, Path]] = None,
        **kwargs,
    ) -> List[Union[AIMessage, Exception]]:
        """
        Generate multiple images in batch using Google's image models.

        Args:
            requests: List of request dicts matching `generate_image` parameters.
            use_flex: If True, set service_tier='flex' for Nano Banana models.
            persist_results: If True, persist results to a local folder.
            batch_id: Optional unique batch name/ID.
            save_dir: Optional custom save directory path.
            **kwargs: Extra defaults to apply to each request.
        """
        self.logger.info(f"Processing {len(requests)} image generation requests in batch...")
        tasks = []
        for req in requests:
            req_copy = req.copy()
            if use_flex:
                req_copy["service_tier"] = "flex"
            for k, v in kwargs.items():
                req_copy.setdefault(k, v)
            tasks.append(self.generate_image(**req_copy))
        results = await asyncio.gather(*tasks, return_exceptions=True)

        if persist_results:
            b_id = batch_id or f"image_batch_{int(time.time())}"
            try:
                if hasattr(self, "persist_batch_results"):
                    await self.persist_batch_results(results, batch_id=b_id, save_dir=save_dir)
            except Exception as e:
                self.logger.error(f"Failed to persist image batch results: {e}")

        return results

    async def generate_video_batch(
        self,
        requests: List[Dict[str, Any]],
        persist_results: bool = True,
        batch_id: Optional[str] = None,
        save_dir: Optional[Union[str, Path]] = None,
        **kwargs,
    ) -> List[Union[AIMessage, Exception]]:
        """
        Generate multiple videos in batch using Google's Veo models.

        Args:
            requests: List of request dicts matching `video_generation` parameters.
            persist_results: If True, persist results to a local folder.
            batch_id: Optional unique batch name/ID.
            save_dir: Optional custom save directory path.
            **kwargs: Extra defaults to apply to each request.
        """
        self.logger.info(f"Processing {len(requests)} video generation requests in batch...")
        tasks = []
        for req in requests:
            req_copy = req.copy()
            for k, v in kwargs.items():
                req_copy.setdefault(k, v)
            tasks.append(self.video_generation(**req_copy))
        results = await asyncio.gather(*tasks, return_exceptions=True)

        if persist_results:
            b_id = batch_id or f"video_batch_{int(time.time())}"
            try:
                if hasattr(self, "persist_batch_results"):
                    await self.persist_batch_results(results, batch_id=b_id, save_dir=save_dir)
            except Exception as e:
                self.logger.error(f"Failed to persist video batch results: {e}")

        return results
