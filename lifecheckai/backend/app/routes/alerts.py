from fastapi import APIRouter
from pydantic import BaseModel

from lifecheckai.backend.app.models.safety_model import AlertItem
from lifecheckai.backend.app.services.redis_service import get_all_cities
from lifecheckai.backend.app.services.runtime_state import get_alert_history
from lifecheckai.backend.app.services.sachet_service import get_sachet_alerts

router = APIRouter(prefix="/api", tags=["Alerts"])


class LiveAlertItem(AlertItem):
    id: str | None = None
    title: str | None = None
    expires_at: str | None = None
    source: str = "Live Monitor"


class LiveAlertFeed(BaseModel):
    active: list[LiveAlertItem]
    history: list[LiveAlertItem]


@router.get("/alerts/live", response_model=LiveAlertFeed)
def live_alerts() -> LiveAlertFeed:
    active = [LiveAlertItem(**alert) for alert in get_sachet_alerts()]

    for city_entry in get_all_cities():
        data = city_entry.get("data", {})
        for alert in data.get("alerts", []):
            active.append(
                LiveAlertItem(
                    city=data.get("city") or city_entry.get("city"),
                    type=alert.get("type", "general"),
                    level=alert.get("level", "info"),
                    message=alert.get("message", ""),
                    timestamp=alert.get("timestamp"),
                )
            )

    history = [LiveAlertItem(**alert) for alert in get_alert_history()]
    return LiveAlertFeed(active=active, history=history)
