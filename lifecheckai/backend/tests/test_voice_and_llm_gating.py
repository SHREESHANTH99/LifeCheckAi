import asyncio
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app import config, main
from lifecheckai.backend.app.services import gemini_service


def test_default_elevenlabs_voice_id_and_free_tier_defaults(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    monkeypatch.delenv("LLM_FREE_TIER_CONFIRMED", raising=False)
    monkeypatch.delenv("ENABLE_DEEPSEEK", raising=False)
    assert config.ELEVENLABS_VOICE_ID == "JBFqnCBsd6RMkjVDRZzb"
    assert config.LLM_FREE_TIER_CONFIRMED is False
    assert config.DEEPSEEK_API_KEY is None


def _patch_elevenlabs_client(monkeypatch, handler):
    real_async_client = httpx.AsyncClient

    def make_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(main.httpx, "AsyncClient", make_client)


@pytest.mark.parametrize(
    ("sub_status", "sub_payload", "expected_detail"),
    [
        (401, {"detail": {"status": "missing_permissions", "message": "missing user_read"}}, "Unable to verify free speech quota."),
        (403, {"detail": {"status": "forbidden"}}, "Unable to verify free speech quota."),
        (200, {"tier": "starter", "character_limit": 30000, "character_count": 0}, "Free speech quota is unavailable."),
        (200, {"tier": "free", "character_limit": 10000, "character_count": 9995}, "Free speech quota is unavailable."),
    ],
)
def test_elevenlabs_blocks_synthesis_on_permission_tier_or_quota_failure(
    monkeypatch, sub_status, sub_payload, expected_detail
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/v1/user/subscription":
            return httpx.Response(sub_status, json=sub_payload)
        pytest.fail("Synthesis endpoint must not be called when subscription check fails")

    _patch_elevenlabs_client(monkeypatch, handler)
    monkeypatch.setattr(main, "ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr(main, "ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
    monkeypatch.setattr(main, "ENABLE_GEMINI_TTS", False)
    monkeypatch.setattr(main, "LLM_FREE_TIER_CONFIRMED", False)

    client = TestClient(main.app)
    response = client.post("/api/voice/speak", json={"text": "LifeCheck voice test."})
    assert response.status_code == 503
    assert response.json()["detail"] == expected_detail
    assert calls == [("GET", "/v1/user/subscription")]


def test_elevenlabs_synthesizes_when_free_tier_and_quota_verified(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/v1/user/subscription":
            return httpx.Response(
                200,
                json={"tier": "free", "character_limit": 10000, "character_count": 20},
            )
        if request.url.path == "/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb":
            return httpx.Response(200, content=b"ID3-mock-mp3", headers={"content-type": "audio/mpeg"})
        return httpx.Response(404)

    _patch_elevenlabs_client(monkeypatch, handler)
    monkeypatch.setattr(main, "ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr(main, "ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
    monkeypatch.setattr(main, "ENABLE_GEMINI_TTS", True)
    monkeypatch.setattr(main, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(main, "LLM_FREE_TIER_CONFIRMED", False)
    monkeypatch.setattr(
        main,
        "_generate_gemini_audio",
        lambda *_: pytest.fail("Gemini TTS must stay disabled when LLM_FREE_TIER_CONFIRMED is false"),
    )

    client = TestClient(main.app)
    response = client.post("/api/voice/speak", json={"text": "LifeCheck voice is ready."})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert response.content == b"ID3-mock-mp3"
    assert calls == [
        ("GET", "/v1/user/subscription"),
        ("POST", "/v1/text-to-speech/JBFqnCBsd6RMkjVDRZzb"),
    ]


def test_llm_stream_stays_offline_when_free_tier_unconfirmed(monkeypatch):
    monkeypatch.setattr(gemini_service, "LLM_FREE_TIER_CONFIRMED", False)
    monkeypatch.setattr(gemini_service, "GEMINI_API_KEY", "test-gemini")
    monkeypatch.setattr(gemini_service, "GROQ_API_KEY", "test-groq")
    monkeypatch.setattr(gemini_service, "DEEPSEEK_API_KEY", None)

    def forbid_network(*args, **kwargs):
        pytest.fail("No outbound LLM network request is allowed when LLM_FREE_TIER_CONFIRMED is false")

    monkeypatch.setattr(gemini_service.httpx, "AsyncClient", forbid_network)

    async def collect():
        return [event async for event in gemini_service.stream_response("Explain Delhi air quality")]

    events = asyncio.run(collect())
    assert events
    assert all(event["provider"] == "fallback" for event in events)
    combined = "".join(event["text"] for event in events)
    assert "temporarily unavailable" in combined


def test_llm_stream_emits_reset_and_falls_back_on_partial_failure(monkeypatch):
    async def broken_gemini(model, _prompt):
        yield "Partial answer"
        raise RuntimeError("Simulated mid-stream drop")

    async def working_groq(*, api_key, base_url, model, prompt):
        yield "Complete Groq answer."

    monkeypatch.setattr(gemini_service, "_stream_gemini", broken_gemini)
    monkeypatch.setattr(gemini_service, "_stream_openai_compatible", working_groq)

    async def collect():
        return [event async for event in gemini_service.stream_response("Explain Delhi AQI")]

    events = asyncio.run(collect())
    assert any(event["type"] == "reset" and event["provider"] == "gemini" for event in events)
    assert events[-1] == {"type": "chunk", "provider": "groq", "text": "Complete Groq answer."}
