import os
from pathlib import Path
from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(dotenv_path=ENV_PATH)

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
OPENAQ_API_KEY = os.getenv("OPENAQ_API_KEY")
NASA_FIRMS_MAP_KEY = os.getenv("NASA_FIRMS_MAP_KEY")
SACHET_RSS_URL = os.getenv(
    "SACHET_RSS_URL", "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")
ENABLE_GEMINI_TTS = os.getenv("ENABLE_GEMINI_TTS", "false").lower() == "true"
LLM_FREE_TIER_CONFIRMED = os.getenv("LLM_FREE_TIER_CONFIRMED", "false").lower() == "true"
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY") if os.getenv("ENABLE_DEEPSEEK", "false").lower() == "true" else None
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
GEOCODING_COUNTRY = os.getenv("GEOCODING_COUNTRY", "IN")
GEOCODING_REGION = os.getenv("GEOCODING_REGION", "in")
UPSTASH_REDIS_REST_URL = os.getenv("UPSTASH_REDIS_REST_URL")
UPSTASH_REDIS_REST_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN")
REDIS_URL = os.getenv("REDIS_URL")
AUTO_TRAIN_ON_STARTUP = os.getenv("AUTO_TRAIN_ON_STARTUP", "false").lower() == "true"
ENABLE_SCHEDULER = os.getenv("ENABLE_SCHEDULER", "true").lower() == "true"
SCHEDULER_INTERVAL_SECONDS = int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "300"))
SCHEDULER_CITIES = [
    city.strip()
    for city in os.getenv(
        "SCHEDULER_CITIES",
        "Delhi,Mumbai,Bangalore,Chennai",
    ).split(",")
    if city.strip()
]
