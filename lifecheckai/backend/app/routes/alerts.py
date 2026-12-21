from fastapi import APIRouter
from pydantic import BaseModel

from lifecheckai.backend.app.models.safety_model import AlertItem
from lifecheckai.backend.app.services.redis_service import get_all_cities
from lifecheckai.backend.app.services.runtime_state import get_alert_history
from lifecheckai.backend.app.services.sachet_service import get_sachet_feed

router = APIRouter(prefix="/api", tags=["Alerts"])


class LiveAlertItem(AlertItem):
    id: str | None = None
    title: str | None = None
    expires_at: str | None = None
    source: str = "LifeCheck condition flag"


class LiveAlertFeed(BaseModel):
    active: list[LiveAlertItem]
    history: list[LiveAlertItem]
    official_available: bool
    official_fetched_at: str | None = None


@router.get("/alerts/live", response_model=LiveAlertFeed, response_model_exclude_none=True)
def live_alerts() -> LiveAlertFeed:
    official, fetched_at = get_sachet_feed()
    active = [LiveAlertItem(**alert) for alert in official]

    for city_entry in get_all_cities():
        data = city_entry.get("data", {})
        for alert in data.get("alerts", []):
            active.append(
                LiveAlertItem(
                    city=data.get("city") or city_entry.get("city"),
                    type=alert.get("type", "general"),
                    level=alert.get("level", "info"),
                    message=alert.get("message", ""),
                    timestamp=alert.get("timestamp") or data.get("assembled_at"),
                )
            )

    history = [LiveAlertItem(**alert) for alert in get_alert_history()]
    return LiveAlertFeed(active=active, history=history, official_available=fetched_at is not None, official_fetched_at=fetched_at)
