import asyncio
import base64
import io
import logging
import os
import re
from contextlib import asynccontextmanager, suppress
from time import monotonic
import wave

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, Field
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from lifecheckai.backend.app.config import (
    AUTO_TRAIN_ON_STARTUP,
    ELEVENLABS_API_KEY,
    ELEVENLABS_VOICE_ID,
    ENABLE_SCHEDULER,
    ENABLE_GEMINI_TTS,
    ENVIRONMENT,
    GEMINI_API_KEY,
    GEMINI_TTS_MODEL,
    LLM_FREE_TIER_CONFIRMED,
)
from lifecheckai.backend.app.routes import alerts
from lifecheckai.backend.app.routes import chat
from lifecheckai.backend.app.routes import history
from lifecheckai.backend.app.routes import realtime
from lifecheckai.backend.app.routes import safety
from lifecheckai.backend.app.routes import water
from lifecheckai.backend.app.services.scheduler import scheduler
from lifecheckai.backend.app.services.ml_service import get_metrics, train_model, warm_up_model
from lifecheckai.backend.app.services.open_meteo_service import load_aqi_bias_model
from lifecheckai.backend.app.services.redis_service import state_metrics
from lifecheckai.backend.app.services.firms_service import firms_status
from lifecheckai.backend.app.services.air_service import air_provider_status
from lifecheckai.backend.app.services.domestic_water_service import prewarm_domestic_water
from lifecheckai.backend.app.services.maps_service import warm_gazetteer, warm_postcodes
from lifecheckai.backend.app.services.water_service import STATIONS_PATH, _load_station_coordinates

logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if AUTO_TRAIN_ON_STARTUP:
        await asyncio.to_thread(train_model)
    task = asyncio.create_task(scheduler()) if ENABLE_SCHEDULER else None
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(
    title="LifeCheck AI API",
    description="Real-time safety and environment assistant",
    version="1.0.0",
    lifespan=lifespan,
)

limiter = realtime.limiter
started_at = monotonic()
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

ALLOWED_ORIGINS = [
    origin.strip() 
    for origin in os.getenv("ALLOWED_ORIGINS", "https://life-check-ai.vercel.app").split(",")
    if origin.strip()
]
DEV_ORIGIN_REGEX = None
if ENVIRONMENT != "production":
    ALLOWED_ORIGINS.extend(("http://localhost:3000", "http://127.0.0.1:3000"))
    DEV_ORIGIN_REGEX = r"^http://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+):3000$"

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=DEV_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routes
app.include_router(safety.router)
app.include_router(alerts.router)
app.include_router(history.router)
app.include_router(chat.router)
app.include_router(realtime.router)
app.include_router(water.router)


class VoiceSpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=600)


def _pcm_to_wav(audio_data: bytes, mime_type: str) -> bytes:
    rate_match = re.search(r"rate=(\d+)", mime_type)
    sample_rate = int(rate_match.group(1)) if rate_match else 24000
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(audio_data)
    return output.getvalue()


async def _generate_gemini_audio(text: str) -> Response:
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini API key is not configured.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    try:
        response = await client.aio.models.generate_content(
            model=GEMINI_TTS_MODEL,
            contents=text,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Kore")
                    )
                ),
            ),
        )
    finally:
        await client.aio.aclose()

    for candidate in response.candidates or []:
        for part in candidate.content.parts or []:
            inline_data = part.inline_data
            if not inline_data or not inline_data.data:
                continue

            audio_data = inline_data.data
            if isinstance(audio_data, str):
                audio_data = base64.b64decode(audio_data)
            mime_type = inline_data.mime_type or "audio/pcm;rate=24000"
            if "pcm" in mime_type.lower() or "l16" in mime_type.lower():
                return Response(
                    content=_pcm_to_wav(audio_data, mime_type),
                    media_type="audio/wav",
                )
            return Response(content=audio_data, media_type=mime_type)

    raise RuntimeError("Gemini returned no audio content.")


async def _generate_elevenlabs_audio(text: str) -> Response:
    if not ELEVENLABS_API_KEY:
        raise RuntimeError("ElevenLabs API key is not configured.")

    async with httpx.AsyncClient(timeout=30.0) as client:
        headers = {"xi-api-key": ELEVENLABS_API_KEY}
        subscription = await client.get("https://api.elevenlabs.io/v1/user/subscription", headers=headers)
        if subscription.status_code in (401, 403):
            reason = "missing_user_read" if "user_read" in subscription.text else "access_denied"
            logger.warning("ElevenLabs subscription check failed: %s", reason)
            raise HTTPException(status_code=503, detail="Unable to verify free speech quota.")
        subscription.raise_for_status()
        budget = subscription.json()
        if budget.get("tier") != "free" or budget.get("character_limit", 0) - budget.get("character_count", 0) < len(text):
            raise HTTPException(status_code=503, detail="Free speech quota is unavailable.")
        response = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}",
            headers=headers,
            json={
                "text": text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {
                    "stability": 0.45,
                    "similarity_boost": 0.85,
                    "style": 0.25,
                    "use_speaker_boost": True,
                },
            },
        )
        response.raise_for_status()
        return Response(content=response.content, media_type="audio/mpeg")


_speech_lock = asyncio.Lock()


@app.post("/api/voice/speak")
@limiter.limit("10/minute")
async def voice_speak(request: Request, payload: VoiceSpeakRequest) -> Response:
    gemini_enabled = ENABLE_GEMINI_TTS and LLM_FREE_TIER_CONFIRMED and GEMINI_API_KEY
    if not (gemini_enabled or ELEVENLABS_API_KEY):
        raise HTTPException(status_code=503, detail="Speech generation is not configured.")
    if gemini_enabled:
        try:
            return await asyncio.wait_for(_generate_gemini_audio(payload.text), timeout=3.5)
        except Exception:
            logger.warning("Gemini speech generation failed.")
    if ELEVENLABS_API_KEY:
        try:
            async with asyncio.timeout(6):
                async with _speech_lock:
                    return await _generate_elevenlabs_audio(payload.text)
        except HTTPException:
            raise
        except Exception:
            logger.warning("ElevenLabs speech generation failed.")
    raise HTTPException(status_code=502, detail="Speech generation is unavailable.")


@app.get("/")
def home():
    return {"message": "LifeCheck AI Backend Running 🚀"}

@app.get("/health")
def health():
    readiness()
    return {
        "status": "ok",
        "version": "1.0.0",
        "scheduler": "enabled" if ENABLE_SCHEDULER else "disabled",
    }


@app.get("/api/health/metrics")
def health_metrics():
    water_metrics = get_metrics(load=False)
    return {
        "uptime_seconds": int(monotonic() - started_at),
        "water_model_version": water_metrics.get("model_version"),
        "water_temporal_roc_auc": (water_metrics.get("temporal_metrics") or {}).get("roc_auc"),
        "aqi_bias_model_loaded": bool(load_aqi_bias_model.cache_info().currsize),
        "providers": {"nasa_firms": firms_status(), "air_quality": air_provider_status()},
        **state_metrics(),
    }


@app.get("/ready", include_in_schema=False)
def readiness():
    available = STATIONS_PATH.is_file() and STATIONS_PATH.with_name("borewell_latest_index.parquet").is_file()
    if not available:
        raise HTTPException(status_code=503, detail="Water station indexes are missing.")
    return {"status": "ready"}


def _warm_assets():
    if AUTO_TRAIN_ON_STARTUP:
        train_model()
    warm_up_model()
    load_aqi_bias_model()
    try:
        _load_station_coordinates(STATIONS_PATH.stat().st_mtime_ns)
    except (OSError, ValueError):
        logger.warning("Prebuilt station coordinates unavailable.")
    for name, warm in (("domestic water", prewarm_domestic_water), ("CGWB gazetteer", warm_gazetteer),
                       ("India Post PINs", warm_postcodes)):
        try:
            warm()
        except (OSError, ValueError, KeyError):
            logger.exception("Could not pre-warm %s assets.", name)
