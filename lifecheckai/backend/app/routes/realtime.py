from time import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address

from lifecheckai.backend.app.services.redis_service import get_all_cities, state_store
from lifecheckai.backend.app.services.maps_service import public_city_center
from lifecheckai.backend.app.utils.rules import haversine_km

router = APIRouter(prefix="/realtime", tags=["Realtime"])
limiter = Limiter(key_func=get_remote_address)
PRESENCE_TTL = 30
REPORT_TTL = 86400


class PresencePayload(BaseModel):
    sessionId: str = Field(min_length=1, max_length=128)
    city: str = Field(default="Unknown", max_length=128)
    avatar: str = Field(default="🛡️", max_length=20)


class CrowdReportPayload(BaseModel):
    sessionId: str = Field(min_length=1, max_length=128)
    city: str = Field(default="Unknown", max_length=128)
    lat: float = Field(ge=6, le=38)
    lon: float = Field(ge=68, le=98)
    type: str = Field(default="road_block", max_length=40)
    description: str = Field(default="", max_length=280)


def _now_ms() -> int:
    return int(time() * 1000)


def _add_activity(event_type: str, city: str, session_id: str, avatar: str, message: str):
    state_store.append("activity", {
        "id": str(uuid4()), "type": event_type, "city": city, "sessionId": session_id,
        "avatar": avatar, "message": message, "timestamp": _now_ms(),
    }, 100, REPORT_TTL)


@router.post("/presence")
def post_presence(payload: PresencePayload):
    key = "presence:" + payload.sessionId
    prior = state_store.get(key)
    city_center = public_city_center(payload.city)
    public_center = {key: city_center[key] for key in ("lat", "lon")} if city_center else {}
    state_store.put(key, {**payload.model_dump(), **public_center, "timestamp": _now_ms()}, PRESENCE_TTL)
    if not prior or prior["city"] != payload.city:
        _add_activity("city_check", payload.city, payload.sessionId, payload.avatar, f"{payload.city} checked")
    return {"ok": True}


@router.get("/presence")
def get_presence():
    rows = state_store.items("presence")
    result = []
    for row in rows:
        center = public_city_center(row["city"])
        result.append({**row, "lat": center["lat"] if center else None, "lon": center["lon"] if center else None})
    return result


@router.post("/crowd-report")
@limiter.limit("5/minute")
def post_crowd_report(request: Request, payload: CrowdReportPayload):
    report = {**payload.model_dump(), "id": str(uuid4()), "upvotes": 0, "timestamp": _now_ms()}
    state_store.put("report:" + report["id"], report, REPORT_TTL)
    _add_activity("crowd_report", payload.city, payload.sessionId, "⚡", f"Crowd report in {payload.city} ({payload.type})")
    return report


@router.get("/crowd-reports")
def get_crowd_reports(
    lat: float | None = Query(None, ge=-90, le=90),
    lon: float | None = Query(None, ge=-180, le=180),
    radius_km: float = Query(50, gt=0),
):
    reports = sorted(state_store.items("report"), key=lambda row: row["timestamp"], reverse=True)
    return [
        {**row, "upvotes": state_store.vote_count(row["id"])}
        for row in reports
        if lat is None or lon is None or haversine_km(lat, lon, row["lat"], row["lon"]) <= radius_km
    ]


@router.get("/activity")
def get_activity(limit: int = Query(20, ge=1, le=100)):
    return list(reversed(state_store.history("activity", limit)))


@router.put("/crowd-report/{report_id}/upvote")
@limiter.limit("20/minute")
def upvote_crowd_report(
    request: Request,
    report_id: str = Path(..., max_length=64),
    session_id: str = Query(..., alias="sessionId", min_length=1, max_length=128),
):
    row = state_store.vote(report_id, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Crowd report expired or not found.")
    return row


@router.get("/snapshot")
def snapshot():
    return {"cities": get_all_cities()}
