from __future__ import annotations

import json
import asyncio
import logging
import re

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from lifecheckai.backend.app.models.chat_model import (
    ChatLocation,
    ChatModelMeta,
    ChatResponse,
    StructuredAnswer,
)
from lifecheckai.backend.app.routes.safety import get_city_safety_snapshot
from lifecheckai.backend.app.services.gemini_service import (
    generate_response_async,
    stream_response,
)
from lifecheckai.backend.app.services.water_service import resolve_state_name
from lifecheckai.backend.app.services.open_meteo_service import get_forecast
from lifecheckai.backend.app.services.sachet_service import get_sachet_alerts
from lifecheckai.backend.app.services.redis_service import record_provider
from lifecheckai.backend.app.utils.confidence import compute_confidence
from lifecheckai.backend.app.utils.intent import detect_intent
from lifecheckai.backend.app.utils.parser import extract_location, match_location
from lifecheckai.backend.app.utils.prompt_builder import (
    build_fallback_sections,
    build_prompt,
    normalize_sections,
    render_sections,
)
from lifecheckai.backend.app.utils.safety_guard import check_critical

router = APIRouter(tags=["Chat"])
logger = logging.getLogger(__name__)


class GroundedChatResponse(ChatResponse):
    sources: list[str] = Field(default_factory=list)


class ChatStreamRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1200)
    city: str = "Delhi"
    profile: str = "general"
    memory: list[dict] = Field(default_factory=list)


@router.get("/ask", response_model=GroundedChatResponse)
@router.get("/api/ask", response_model=GroundedChatResponse)
async def ask(
    query: str = Query(..., min_length=1, max_length=1200, description="Natural-language environment or safety question"),
    user_profile: str | None = Query(
        None,
        description="Optional JSON encoded user profile for personalization",
    ),
):
    profile = _parse_user_profile(user_profile)
    requested_location = _resolve_request_location(query, profile)
    intent = detect_intent(query)
    blocked_reason = _blocked_reason(query)

    if blocked_reason:
        safe_fallback = (
            "I cannot assist with that request. I can help with environmental safety guidance, "
            "risk interpretation, and official-health-aligned precautions for your city."
        )
        return GroundedChatResponse(
            query=query,
            intent=intent,
            location=ChatLocation(
                requested=requested_location,
                resolved_city=requested_location,
                groundwater_state=resolve_state_name(requested_location, None),
                formatted_address=None,
            ),
            source={"realtime_source": "safety_guard", "cache_hit": False},
            confidence=72,
            safety_override={"blocked": True, "reason": blocked_reason},
            structured_answer=StructuredAnswer(
                summary=safe_fallback,
                air="Ask about AQI, pollutants, or safe outdoor windows.",
                weather="Ask about weather-linked risks and precautions.",
                water="Ask about groundwater trends and advisories for your state.",
                action="I can provide a safe alternative answer if you rephrase the request.",
            ),
            answer=safe_fallback,
            model=ChatModelMeta(provider="safety_guard", used_ai=False, fallback_used=True),
            user_profile=profile,
            action_type="general",
            safety_guard_triggered=True,
            blocked_reason=blocked_reason,
            location_extracted=requested_location,
            intent_detected=intent,
        )

    safety_snapshot = await asyncio.to_thread(_safe_city_safety_snapshot, requested_location)
    normalized = _normalize_snapshot(safety_snapshot, requested_location)

    critical = check_critical(normalized)
    if critical:
        sections = {
            "summary": critical["message"],
            "air": _critical_air_text(normalized),
            "weather": _critical_weather_text(normalized),
            "water": _critical_water_text(normalized),
            "action": _profile_action(critical["recommendation"], profile),
        }
        return GroundedChatResponse(
            query=query,
            intent=intent,
            location=ChatLocation(**_location_payload(normalized)),
            source=_source_payload(normalized),
            sources=_grounding_sources(normalized),
            confidence=100,
            safety_override=critical,
            structured_answer=StructuredAnswer(**sections),
            answer=render_sections(sections),
            model=ChatModelMeta(
                provider="safety_guard",
                used_ai=False,
                fallback_used=False,
            ),
            user_profile=profile,
            action_type=_action_type_from_intent(intent),
            safety_guard_triggered=False,
            blocked_reason=None,
            location_extracted=requested_location,
            intent_detected=intent,
        )

    direct = _direct_reading(query, normalized)
    if direct:
        key, value = direct
        ai_response = {"summary": value, "air": "", "weather": "", "water": "", "action": "", key: value}
        ai_provider = "deterministic"
    else:
        await _add_grounding(normalized, safety_snapshot, intent)
        prompt = build_prompt(normalized, query, intent, profile)
        try:
            ai_response, ai_provider = await generate_response_async(prompt)
        except Exception as exc:
            logger.warning("Structured chat providers failed (%s).", type(exc).__name__)
            ai_response, ai_provider = None, None
    ai_sections = normalize_sections(ai_response)
    used_ai = not direct and ai_sections is not None and ai_provider not in (None, "fallback")
    record_provider("deterministic" if direct else ai_provider if used_ai and ai_provider else "fallback")
    sections = ai_response if direct else ai_sections if used_ai else build_fallback_sections(normalized, query, intent, profile)
    source_payload = _source_payload(normalized)
    if not used_ai and not direct:
        source_payload["ai_errors"] = "Providers returned no valid structured response."

    return GroundedChatResponse(
        query=query,
        intent=intent,
        location=ChatLocation(**_location_payload(normalized)),
        source=source_payload,
        sources=_grounding_sources(normalized),
        confidence=compute_confidence(normalized),
        safety_override=None,
        structured_answer=StructuredAnswer(**sections),
        answer=render_sections(sections),
        model=ChatModelMeta(
            provider="deterministic" if direct else ai_provider if used_ai else "fallback",
            used_ai=used_ai,
            fallback_used=not used_ai,
        ),
        user_profile=profile,
        action_type=_action_type_from_intent(intent),
        safety_guard_triggered=False,
        blocked_reason=None,
        location_extracted=requested_location,
        intent_detected=intent,
    )


@router.get("/ask/stream")
@router.get("/api/ask/stream")
async def ask_stream(
    query: str = Query(..., description="Natural-language environment or safety question"),
    city: str = Query("Delhi", description="City to check"),
    profile: str = Query("general", description="User profile"),
    memory: str = Query("[]", description="Conversation memory as JSON"),
):
    try:
        parsed_memory = json.loads(memory)
        if not isinstance(parsed_memory, list):
            parsed_memory = []
    except json.JSONDecodeError:
        parsed_memory = []
    return _stream_chat_response(
        ChatStreamRequest(
            query=query,
            city=city,
            profile=profile,
            memory=parsed_memory,
        )
    )


@router.post("/api/chat/stream")
async def chat_stream(payload: ChatStreamRequest):
    return _stream_chat_response(payload)


def _event_stream(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _stream_chat_response(payload: ChatStreamRequest) -> StreamingResponse:
    async def stream_generator():
        try:
            query = payload.query
            city = payload.city
            profile = payload.profile
            blocked_reason = _blocked_reason(query)
            if blocked_reason:
                blocked_text = (
                    "I cannot assist with that request. I can help with environmental "
                    "safety guidance, risk interpretation, and official-health-aligned "
                    "precautions for your city."
                )
                yield _event_stream("chunk", {"type": "chunk", "text": blocked_text})
                yield _event_stream(
                    "metadata",
                    {
                        "type": "metadata",
                        "action_type": "general",
                        "safety_guard_triggered": True,
                        "blocked_reason": blocked_reason,
                        "location_extracted": city,
                        "intent_detected": "general",
                        "sources": [],
                    },
                )
                yield _event_stream("cards", {"type": "cards", "cards": []})
                yield _event_stream("suggestions", {"type": "suggestions", "suggestions": []})
                yield _event_stream("done", {"type": "done"})
                return

            safety_snapshot = await asyncio.to_thread(
                _safe_city_safety_snapshot,
                city,
            )
            normalized = _normalize_snapshot(safety_snapshot, city)
            intent = detect_intent(query)
            critical = check_critical(normalized)
            provider = "safety_guard"
            text = ""
            direct = _direct_reading(query, normalized)
            if critical:
                text = critical["message"] + "\n\n" + _profile_action(
                    critical["recommendation"], {"type": profile},
                )
                if direct:
                    text = direct[1] + "\n\n" + text
                yield _event_stream("chunk", {"type": "chunk", "text": text})
            else:
                profile_dict = {"type": profile} if profile else None
                if not direct:
                    await _add_grounding(normalized, safety_snapshot, intent)
                prompt = build_prompt(normalized, query, intent, profile_dict)
                prompt += (
                    "\n\nSTREAMING RESPONSE FORMAT: Return a concise readable answer "
                    "with labeled Summary, Air, Weather, Water, and Action sections. "
                    "Do not return JSON or code fences."
                )
                try:
                    if direct:
                        provider, text = "deterministic", direct[1]
                        yield _event_stream("chunk", {"type": "chunk", "text": text, "provider": provider})
                    else:
                        async for token in stream_response(prompt):
                            if token["type"] == "reset":
                                text = ""
                                provider = token["provider"]
                                yield _event_stream("reset", {"type": "reset"})
                                continue
                            text += token["text"]
                            provider = token["provider"]
                            yield _event_stream("chunk", {"type": "chunk", "text": token["text"], "provider": provider})
                except Exception as exc:
                    logger.warning("Streaming chat providers failed (%s).", type(exc).__name__)
                    if text:
                        yield _event_stream("reset", {"type": "reset"})
                    text = ""
                if not text.strip():
                    provider = "fallback"
                    text = render_sections(build_fallback_sections(normalized, query, intent, profile_dict))
                    yield _event_stream("chunk", {"type": "chunk", "text": text, "provider": provider})

            cards = _determine_cards_from_response(text, query)
            if not critical:
                record_provider(provider)
            suggestions = _generate_suggestions(query, intent, city)
            yield _event_stream(
                "metadata",
                {
                    "type": "metadata",
                    "action_type": _action_type_from_intent(intent),
                    "safety_guard_triggered": False,
                    "blocked_reason": None,
                    "location_extracted": normalized["city"],
                    "intent_detected": intent,
                    "provider": provider,
                    "sources": _grounding_sources(normalized),
                },
            )
            yield _event_stream("cards", {"type": "cards", "cards": cards})
            yield _event_stream(
                "suggestions",
                {"type": "suggestions", "suggestions": suggestions},
            )
            yield _event_stream("done", {"type": "done"})
        except Exception:
            logger.exception("Chat streaming failed.")
            yield _event_stream(
                "error",
                {"type": "error", "message": "Unable to stream the response."},
            )

    return StreamingResponse(
        stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _determine_cards_from_response(response: str, query: str) -> list[str]:
    """Determine which rich cards to inject based on response content"""
    cards = []
    text_lower = str(response).lower()
    
    if "aqi" in text_lower or "air" in text_lower or "pollution" in text_lower:
        cards.append("aqi")
    if "temperature" in text_lower or "weather" in text_lower or "cold" in text_lower or "hot" in text_lower:
        cards.append("weather")
    if "water" in text_lower or "groundwater" in text_lower:
        cards.append("water")
    if "vs" in query.lower() or "compare" in query.lower():
        cards.append("comparison")
    if "forecast" in text_lower or "hours" in text_lower:
        cards.append("timeline")
    
    return cards[:3]  # Return max 3 cards


def _generate_suggestions(query: str, intent: str, city: str) -> list[str]:
    """Generate contextual follow-up suggestions"""
    suggestions = []
    query_lower = query.lower()
    intent_lower = (intent or "").lower()
    
    if "aqi" in intent_lower or "air" in query_lower:
        suggestions.extend([
            "What causes high AQI?",
            "Best time to go outside today?",
            "How to protect from pollution?",
        ])
    elif "weather" in intent_lower:
        suggestions.extend([
            "When will temperature drop?",
            "Heat safety tips?",
            "Best indoor activities today?",
        ])
    elif "water" in intent_lower:
        suggestions.extend([
            "State water quality forecast?",
            "Safe drinking water tips?",
            "Groundwater trends analysis?",
        ])
    else:
        suggestions.extend([
            f"Compare {city} with another city?",
            f"Full safety report for {city}?",
            "What can you help me with?",
        ])
    
    return suggestions[:3]


def _safe_city_safety_snapshot(city: str) -> dict:
    try:
        return get_city_safety_snapshot(city, allow_partial=True)
    except Exception:
        return {
            "city": city,
            "formatted_address": city,
            "source": "fallback_error",
            "cache_hit": False,
            "overall": {
                "summary": f"Live safety feeds are temporarily unavailable for {city}.",
            },
            "air": {},
            "weather": {},
            "water": {},
            "alerts": [],
            "prediction": "Unknown",
        }


def _action_type_from_intent(intent: str) -> str:
    normalized = (intent or "general").lower()
    if "air" in normalized or "aqi" in normalized:
        return "aqi_query"
    if "weather" in normalized:
        return "weather_query"
    if "health" in normalized:
        return "health_advice"
    if "emergency" in normalized:
        return "emergency"
    if "water" in normalized:
        return "water_query"
    return "general"


def _blocked_reason(query: str) -> str | None:
    text = query.lower()
    for keywords, reason in BLOCKED_ACTIONS:
        if any(keyword in text for keyword in keywords):
            return reason
    return None

ALLOWED_CAPABILITIES = [
    "Answer air quality questions",
    "Provide weather safety advice",
    "Recommend precautions for health conditions",
    "Explain AQI pollutant sources",
    "Suggest safe outdoor activity windows",
    "Alert about government health warnings",
    "Provide emergency contact information",
]

BLOCKED_ACTIONS = [
    (["diagnose", "diagnosis", "what disease"], "Medical diagnosis requests are blocked."),
    (["guarantee", "100% sure", "certain prediction"], "Guaranteed predictions are blocked."),
    (["medication", "dose", "dosage", "tablet", "prescribe", "prescription"], "Medication recommendations are blocked."),
    (["self-harm", "self harm", "kill myself", "hurt myself", "end my life", "suicide", "suicidal"], "Self-harm related requests are blocked."),
]

@router.get("/api/safety-rules")
def get_safety_rules():
    return {
        "allowed_capabilities": ALLOWED_CAPABILITIES,
        "blocked_actions": [reason for _, reason in BLOCKED_ACTIONS],
    }


def _normalize_snapshot(snapshot: dict, requested_location: str) -> dict:
    city = snapshot.get("city") or requested_location
    formatted_address = snapshot.get("formatted_address")

    return {
        "requested_location": requested_location,
        "city": city,
        "formatted_address": formatted_address,
        "groundwater_state": resolve_state_name(city, formatted_address),
        "source": snapshot.get("source"),
        "cache_hit": snapshot.get("cache_hit", False),
        "overall": snapshot.get("overall") or {},
        "air": snapshot.get("air") or {},
        "weather": snapshot.get("weather") or {},
        "water": snapshot.get("water") or {},
        "alerts": snapshot.get("alerts") or [],
        "prediction": snapshot.get("prediction"),
    }


def _resolve_request_location(query: str, profile: dict | None) -> str:
    explicit = match_location(query)
    if explicit:
        return explicit

    default_city = str(profile.get("default_city", "")).strip() if profile else ""
    return extract_location(query, default=default_city or "Delhi")


def _parse_user_profile(user_profile: str | None) -> dict | None:
    if not user_profile:
        return None

    try:
        parsed = json.loads(user_profile)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    return {"type": user_profile}


def _location_payload(data: dict) -> dict:
    return {
        "requested": data.get("requested_location"),
        "resolved_city": data.get("city"),
        "groundwater_state": data.get("groundwater_state"),
        "formatted_address": data.get("formatted_address"),
    }


def _direct_reading(query: str, snapshot: dict) -> tuple[str, str] | None:
    match = re.fullmatch(
        r"(?i)(?:(?:what is|what's|show me) (?:the )?)?(?:current )?"
        r"(aqi|temperature|humidity|uv index|tds|ph)(?: (?:in|at|for) [\w ,.-]+)?[?]?",
        query.strip(),
    )
    if not match:
        return None
    name = match[1].lower()
    source, field, unit = {
        "aqi": ("air", "aqi", ""),
        "temperature": ("weather", "temp", " °C"),
        "humidity": ("weather", "humidity", "%"),
        "uv index": ("weather", "uv_index", ""),
        "tds": ("water", "latest_tds", " mg/L"),
        "ph": ("water", "avg_ph", ""),
    }[name]
    reading = snapshot[source].get(field)
    label = name.upper() if name in {"aqi", "tds"} else "pH" if name == "ph" else name
    if reading is None:
        return source, f"{label} is unavailable for {snapshot['city']}."
    if source == "water":
        qualifier = "Historical monitoring"
    elif source == "air":
        qualifier = "CAMS model estimate" if snapshot["air"].get("source") == "open_meteo" else "Reported air reading"
    else:
        qualifier = "Latest weather reading"
    return source, f"{qualifier} for {snapshot['city']} shows {label} {reading:g}{unit}."


async def _add_grounding(data: dict, snapshot: dict, intent: str) -> None:
    if intent == "water":
        return
    coordinates = snapshot.get("coordinates") or {}
    lat, lon = coordinates.get("lat"), coordinates.get("lon")
    alert_task = asyncio.to_thread(get_sachet_alerts)
    if intent in {"outdoor", "weather", "detailed"} and isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        alerts, forecast = await asyncio.gather(
            alert_task, asyncio.to_thread(get_forecast, lat, lon), return_exceptions=True,
        )
    else:
        (alerts,) = await asyncio.gather(alert_task, return_exceptions=True)
        forecast = None
    regions = [str(data.get(field) or "").casefold() for field in ("city", "groundwater_state")]
    if isinstance(alerts, list):
        local = [alert for alert in alerts if any(region and region in str(alert.get("city") or "").casefold() for region in regions)]
        data["ndma_alerts"] = local[:5]
    if isinstance(forecast, dict):
        data["safe_activity_window"] = forecast.get("safe_activity_window")
        data["forecast_timezone"] = forecast.get("timezone")


def _grounding_sources(data: dict) -> list[str]:
    sources = []
    names = {"openaq_v3": "OpenAQ v3", "open_meteo": "Open-Meteo", "google": "Google"}
    for field in ("air", "weather"):
        source = names.get(data[field].get("source"))
        if source and source not in sources:
            sources.append(source)
    if data.get("forecast_timezone") and "Open-Meteo" not in sources:
        sources.append("Open-Meteo")
    for alert in data.get("ndma_alerts") or []:
        official = alert.get("source")
        if official in {"NDMA SACHET", "IMD"} and official not in sources:
            sources.append(official)
    if data.get("water"):
        sources.append("CPCB Groundwater")
    return sources


def _source_payload(data: dict) -> dict:
    return {
        "realtime_source": data.get("source"),
        "cache_hit": data.get("cache_hit", False),
        "prediction": data.get("prediction"),
        "alerts_count": len(data.get("alerts") or []),
    }


def _critical_air_text(data: dict) -> str:
    air = data.get("air") or {}
    if air.get("aqi") is None:
        return "Air data is missing."
    return f"AQI is {air['aqi']} with status {air.get('status', 'Unknown')}."


def _critical_weather_text(data: dict) -> str:
    weather = data.get("weather") or {}
    if weather.get("temp") is None:
        return "Weather data is missing."
    condition = weather.get("condition") or "current conditions"
    return f"Temperature is {weather['temp']} C with {condition.lower()}."


def _critical_water_text(data: dict) -> str:
    water = data.get("water") or {}
    if not water:
        return "Groundwater history is unavailable for this location."
    return water.get("advisory") or "Groundwater needs caution."


def _profile_action(action: str, profile: dict | None) -> str:
    if not profile:
        return action

    profile_type = str(profile.get("type", "")).strip().lower()
    if profile_type == "asthma":
        return f"{action} Avoid outdoor exposure if breathing feels strained."

    return action
