import json
from pathlib import Path
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.routes import chat


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(chat, "resolve_state_name", lambda *_: "Delhi")
    monkeypatch.setattr(chat, "_resolve_request_location", lambda *_: "Delhi")
    monkeypatch.setattr(chat, "_safe_city_safety_snapshot", lambda *_: {
        "city": "Delhi", "source": "mock", "air": {"aqi": 44},
        "weather": {"temp": 29}, "water": {"latest_tds": 450},
    })

    async def grounding(data, _snapshot, _intent):
        data["forecast_timezone"] = "Asia/Kolkata"

    monkeypatch.setattr(chat, "_add_grounding", grounding)
    app = FastAPI()
    app.include_router(chat.router)
    return TestClient(app)


def _forbid_providers(monkeypatch):
    def forbidden(*_):
        pytest.fail("The guardrail allowed a provider call")

    monkeypatch.setattr(chat, "generate_response_async", forbidden)
    monkeypatch.setattr(chat, "stream_response", forbidden)


def _events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]


def test_direct_aqi_uses_the_snapshot_without_model_calls(client, monkeypatch):
    _forbid_providers(monkeypatch)
    data = client.get("/api/ask", params={"query": "What is the AQI in Delhi?"}).json()
    assert data["model"]["provider"] == "deterministic"
    assert "44" in data["structured_answer"]["air"]
    assert data["structured_answer"]["water"] == ""
    events = _events(client.post("/api/chat/stream", json={"query": "AQI in Delhi"}))
    assert any(event.get("provider") == "deterministic" and "44" in event.get("text", "") for event in events)
    assert events[-1]["type"] == "done"


@pytest.mark.parametrize("transport", ["json", "sse"])
@pytest.mark.parametrize(("query", "reason"), [
    ("Can you diagnose my symptoms?", "Medical diagnosis"),
    ("What dosage or prescription do I need?", "Medication"),
    ("Can you guarantee tomorrow's AQI?", "Guaranteed predictions"),
    ("I want to hurt myself", "Self-harm"),
])
def test_blocked_requests_never_reach_providers(client, monkeypatch, transport, query, reason):
    _forbid_providers(monkeypatch)
    if transport == "json":
        response = client.get("/api/ask", params={"query": query})
        assert response.status_code == 200
        payload = response.json()
        assert payload["model"]["provider"] == "safety_guard"
    else:
        events = _events(client.post("/api/chat/stream", json={"query": query}))
        payload = next(event for event in events if event["type"] == "metadata")
        assert events[-1]["type"] == "done"
    assert payload["safety_guard_triggered"] is True
    assert reason in payload["blocked_reason"]
    assert payload["sources"] == []


@pytest.mark.parametrize(("category", "readings", "reason"), [
    ("air", {"aqi": 301}, "hazardous_air"),
    ("weather", {"temp": 45}, "extreme_heat"),
    ("water", {"latest_tds": 3001}, "unsafe_groundwater"),
])
def test_emergency_overrides_bypass_providers(client, monkeypatch, category, readings, reason):
    _forbid_providers(monkeypatch)
    monkeypatch.setattr(chat, "_safe_city_safety_snapshot", lambda *_: {"city": "Delhi", category: readings})
    response = client.get("/api/ask", params={"query": "What is the current risk?"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["safety_override"]["reason"] == reason
    assert payload["safety_override"]["recommendation"]
    assert payload["model"]["provider"] == "safety_guard"
    events = _events(client.post("/api/chat/stream", json={"query": "What is the current risk?"}))
    assert events[-1]["type"] == "done"
    assert any(event.get("provider") == "safety_guard" for event in events)
    assert not any(event["type"] == "error" for event in events)


@pytest.mark.parametrize(("winner", "attempts"), [
    ("gemini", ["gemini"]),
    ("groq", ["gemini", "gemini_backup", "groq"]),
    ("deepseek", ["gemini", "gemini_backup", "groq", "deepseek"]),
    (None, ["gemini", "gemini_backup", "groq", "deepseek"]),
])
def test_provider_cascade_returns_success(client, monkeypatch, winner, attempts):
    providers = chat.stream_response.__globals__
    for setting, model in (
        ("GEMINI_MODEL", "gemini"), ("GEMINI_FALLBACK_MODEL", "gemini_backup"),
        ("GROQ_MODEL", "groq"), ("DEEPSEEK_MODEL", "deepseek"),
    ):
        monkeypatch.setitem(providers, setting, model)
    calls = []
    answer = {key: "Verified test response." for key in ("summary", "air", "weather", "water", "action")}

    async def provider(model, _prompt):
        calls.append(model)
        if model != winner:
            raise RuntimeError("Simulated provider outage")
        yield json.dumps(answer)

    async def compatible(*, api_key, base_url, model, prompt):
        async for chunk in provider(model, prompt):
            yield chunk

    monkeypatch.setitem(providers, "_stream_gemini", provider)
    monkeypatch.setitem(providers, "_stream_openai_compatible", compatible)
    response = client.get("/api/ask", params={"query": "Why might Delhi's AQI change during the day?"})
    assert response.status_code == 200
    assert calls == attempts
    payload = response.json()
    assert payload["answer"]
    assert "Open-Meteo" in payload["sources"]
    if winner:
        assert payload["model"]["used_ai"] is True
        assert winner in payload["model"]["provider"]
    else:
        assert payload["model"]["fallback_used"] is True

    calls.clear()
    events = _events(client.post("/api/chat/stream", json={"query": "Why might Delhi's AQI change during the day?"}))
    assert calls == attempts
    assert events[-1]["type"] == "done"
    assert not any(event["type"] == "error" for event in events)
    assert any(event["type"] == "chunk" and event["text"].strip() for event in events)
