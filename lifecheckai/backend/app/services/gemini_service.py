from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator

import httpx

from lifecheckai.backend.app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_BASE_URL,
    GROQ_MODEL,
    LLM_FREE_TIER_CONFIRMED,
)

logger = logging.getLogger(__name__)


async def _stream_gemini(model: str, prompt: str) -> AsyncIterator[str]:
    if not GEMINI_API_KEY or not LLM_FREE_TIER_CONFIRMED:
        raise RuntimeError("Gemini free-tier access is not configured.")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    try:
        stream = await client.aio.models.generate_content_stream(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.3, top_p=0.9, max_output_tokens=768),
        )
        async for response in stream:
            text = response.text
            if text:
                yield text
    finally:
        await client.aio.aclose()


async def _stream_openai_compatible(
    *,
    api_key: str | None,
    base_url: str,
    model: str,
    prompt: str,
) -> AsyncIterator[str]:
    if not api_key or not LLM_FREE_TIER_CONFIRMED:
        raise RuntimeError("Provider free-tier access is not configured.")

    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=4.0)) as client:
        async with client.stream(
            "POST",
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "temperature": 0.7,
                "top_p": 0.9,
                "stream": True,
                "max_completion_tokens": 768,
                "messages": [
                    {"role": "system", "content": "Follow the user instructions and respond accurately."},
                    {"role": "user", "content": prompt},
                ],
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                payload = json.loads(data)
                choices = payload.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if isinstance(content, str) and content:
                    yield content
                elif isinstance(content, list):
                    for part in content:
                        text = part.get("text") if isinstance(part, dict) else None
                        if text:
                            yield text


def _deterministic_template(prompt: str) -> str:
    if "contamination_causes" in prompt.lower():
        return json.dumps(
            {
                "summary": "AI analysis providers are unavailable. The available measurements should be confirmed with a current accredited laboratory test.",
                "contamination_causes": [],
                "health_risks": ["The health significance cannot be determined reliably without verified measurements and local context."],
                "remediation": ["Use a verified safe water source until the measurements have been reviewed."],
                "regional_factors": "No regional cause is inferred because an analysis provider was unavailable.",
            }
        )

    if "streaming response format" in prompt.lower():
        return (
            "AI providers are temporarily unavailable. Review the displayed environmental measurements "
            "and follow the listed safety guidance; try again for a generated explanation."
        )

    return json.dumps(
        {
            "summary": "AI providers are temporarily unavailable. Use the current environmental measurements and their rule-based safety guidance.",
            "air": "Air-quality guidance is based on the latest available snapshot.",
            "weather": "Weather guidance is based on the latest available snapshot.",
            "water": "Water guidance depends on the available monitoring history.",
            "action": "Try again later for an AI-generated explanation.",
        }
    )


async def stream_response(prompt: str) -> AsyncIterator[dict[str, str]]:
    providers = [
        ("gemini", GEMINI_MODEL, lambda: _stream_gemini(GEMINI_MODEL, prompt)),
        (
            "gemini",
            GEMINI_FALLBACK_MODEL,
            lambda: _stream_gemini(GEMINI_FALLBACK_MODEL, prompt),
        ),
        (
            "groq",
            GROQ_MODEL,
            lambda: _stream_openai_compatible(
                api_key=GROQ_API_KEY,
                base_url=GROQ_BASE_URL,
                model=GROQ_MODEL,
                prompt=prompt,
            ),
        ),
        (
            "deepseek",
            DEEPSEEK_MODEL,
            lambda: _stream_openai_compatible(
                api_key=DEEPSEEK_API_KEY,
                base_url=DEEPSEEK_BASE_URL,
                model=DEEPSEEK_MODEL,
                prompt=prompt,
            ),
        ),
    ]
    for provider, model, stream_factory in providers:
        emitted = False
        try:
            async with asyncio.timeout(12.0):
                async for text in stream_factory():
                    if text:
                        emitted = True
                        yield {"type": "chunk", "provider": provider, "text": text}
            if emitted:
                return
            logger.warning("LLM provider %s model %s returned no text.", provider, model)
        except Exception as exc:
            logger.warning(
                "LLM provider %s model %s failed: %s",
                provider,
                model,
                type(exc).__name__,
            )
            if emitted:
                yield {"type": "reset", "provider": provider}

    template = _deterministic_template(prompt)
    for index in range(0, len(template), 32):
        yield {
            "type": "chunk",
            "provider": "fallback",
            "text": template[index : index + 32],
        }


def _parse_json_object(raw_text: str) -> dict | None:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None


async def generate_response_async(prompt: str) -> tuple[dict | None, str | None]:
    text = ""
    provider: str | None = None
    async for event in stream_response(prompt):
        if event["type"] == "reset":
            text = ""
            continue
        text += event["text"]
        provider = event["provider"]
    return _parse_json_object(text), provider


def generate_response(prompt: str) -> dict | None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        result, _ = asyncio.run(generate_response_async(prompt))
        return result
    raise RuntimeError("Use generate_response_async inside an active event loop.")


def analyze_water_quality(state: str, params: dict, violations: list) -> dict | None:
    violations_text = (
        "\n".join(
            f"- {violation['param']}: {violation['value']} (limit: {violation['limit']})"
            for violation in violations
        )
        if violations
        else "No BIS limit violations detected."
    )
    params_text = "\n".join(
        f"- {name}: {value}" for name, value in params.items() if value is not None
    )
    prompt = f"""Analyze the groundwater quality for {state}, India.

Water quality parameters:
{params_text}

BIS IS 10500:2012 violations:
{violations_text}

Return JSON with summary, contamination_causes, health_risks, remediation, and regional_factors."""
    return generate_response(prompt)
