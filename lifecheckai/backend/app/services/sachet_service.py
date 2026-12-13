from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from hashlib import sha256
from html import unescape
import re
from time import monotonic
from xml.etree import ElementTree

import httpx

from lifecheckai.backend.app.config import SACHET_RSS_URL

IMD_RSS_URL = "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml"
CACHE_TTL_SECONDS = 10 * 60


def _field(node: ElementTree.Element, *names: str) -> str:
    for name in names:
        element = node.find(name)
        if element is not None:
            value = unescape(" ".join(element.itertext()))
            value = " ".join(re.sub(r"<[^>]+>", " ", value).split())
            if value:
                return value
    return ""


def _timestamp(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)


def parse_sachet_xml(contents: bytes | str, now: datetime | None = None) -> list[dict]:
    root = ElementTree.fromstring(contents)
    root_type = root.tag.rsplit("}", 1)[-1]
    if root_type not in {"alert", "rss", "RDF", "feed"}:
        raise ValueError("Unsupported alert feed format")

    now = now or datetime.now(timezone.utc)
    entries = [root] if root_type == "alert" else root.findall(".//{*}item") + root.findall(".//{*}entry")
    alerts = {}
    for entry in entries:
        cap = entry if root_type == "alert" else entry.find(".//{*}alert")
        envelope = cap if cap is not None else entry
        if _field(envelope, "{*}status").lower() not in {"", "actual"}:
            continue
        if _field(envelope, "{*}msgType").lower() in {"cancel", "ack", "error"}:
            continue

        info = envelope.findall("{*}info")
        details = next((node for node in info if _field(node, "{*}language").lower().startswith("en")), None)
        if details is None:
            details = info[0] if info else envelope
        expires = _timestamp(_field(details, "{*}expires"))
        if expires is not None and expires <= now:
            continue

        title = (
            _field(details, "{*}headline", "{*}event", "{*}title")
            or _field(entry, "{*}title")
        )
        description = _field(details, "{*}description", "{*}summary") or _field(entry, "{*}description")
        instruction = _field(details, "{*}instruction")
        message = " ".join(part for part in (description or title, instruction) if part)
        if not message:
            continue
        event = _field(details, "{*}event").lower()
        severity = _field(details, "{*}severity").lower()
        area = _field(details, ".//{*}areaDesc", "{*}area")
        published = _timestamp(_field(envelope, "{*}sent") or _field(entry, "{*}pubDate", "{*}updated"))
        identifier = (
            _field(envelope, "{*}identifier", "{*}guid", "{*}id", "{*}link")
            or sha256(f"{message}|{published}".encode()).hexdigest()
        )
        alerts[identifier] = {
            "id": identifier,
            "title": title or message,
            "type": "air" if "air quality" in event else "weather",
            "level": {"extreme": "critical", "severe": "high", "moderate": "watch", "minor": "info"}.get(
                severity, "watch"
            ),
            "message": message,
            "city": area or None,
            "timestamp": published.isoformat() if published else None,
            "expires_at": expires.isoformat() if expires else None,
            "source": "NDMA SACHET",
        }
    return list(alerts.values())


@lru_cache(maxsize=1)
def _load_feed(primary_url: str, _cache_interval: int) -> tuple[list[dict], str] | None:
    for url in dict.fromkeys((primary_url, IMD_RSS_URL)):
        if not url:
            continue
        try:
            response = httpx.get(url, timeout=4.0, follow_redirects=True)
            response.raise_for_status()
            alerts = parse_sachet_xml(response.content)
            if url == IMD_RSS_URL:
                alerts = [{**alert, "source": "IMD"} for alert in alerts]
            return alerts, datetime.now(timezone.utc).isoformat()
        except (httpx.HTTPError, ElementTree.ParseError, ValueError):
            continue
    return None


def get_sachet_feed() -> tuple[list[dict], str | None]:
    interval = int(monotonic() // CACHE_TTL_SECONDS)
    now = datetime.now(timezone.utc)
    response = _load_feed(SACHET_RSS_URL, interval)
    if response is None:
        return [], None
    alerts, fetched_at = response
    return [
        alert
        for alert in alerts
        if not alert["expires_at"] or datetime.fromisoformat(alert["expires_at"]) > now
    ], fetched_at


def get_sachet_alerts() -> list[dict]:
    return get_sachet_feed()[0]
