from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote_plus

import httpx

log = logging.getLogger(__name__)
GOOGLE_RSS = "https://news.google.com/rss/search"
QUERIES = [
    'India stock market Nifty Bank Nifty F&O derivatives',
    '(NSE OR BSE) (buyback OR bonus OR "stock split" OR dividend OR results OR "board meeting") India',
    '(SEBI OR RBI OR inflation OR GDP OR rupee OR crude oil) India markets',
]
EVENT_TERMS = (
    "buyback", "open offer", "bonus", "stock split", "dividend", "record date",
    "board meeting", "quarterly results", "earnings", "order win", "acquisition",
    "merger", "block deal", "bulk deal", "pledge", "insolvency", "default",
    "sebi", "rbi", "rate decision", "policy", "ban period", "mwpl", "fii", "fpi",
)

# In-memory dedupe is deliberately backed by a short publication-time window. Render's free
# filesystem is ephemeral, so correctness must not depend on local files surviving restarts.
_seen: dict[str, float] = {}


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


async def fetch_news(hours: int = 24, max_items: int = 15) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    collected: dict[str, dict[str, Any]] = {}
    headers = {"User-Agent": "MarketPulseBot/1.0 (personal market-news reader)"}
    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        for query in QUERIES:
            try:
                response = await client.get(
                    GOOGLE_RSS,
                    params={"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"},
                )
                response.raise_for_status()
                root = ET.fromstring(response.content)
                for item in root.findall(".//item"):
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    published = _parse_date(item.findtext("pubDate"))
                    source_el = item.find("source")
                    source = (source_el.text or "Google News") if source_el is not None else "Google News"
                    if not title or not link or not published or published < cutoff:
                        continue
                    key = hashlib.sha256((title.lower() + link).encode("utf-8")).hexdigest()
                    collected[key] = {
                        "title": title,
                        "link": link,
                        "source": source.strip(),
                        "published_at": published,
                        "is_event": any(term in title.lower() for term in EVENT_TERMS),
                        "key": key,
                    }
            except (httpx.HTTPError, ET.ParseError) as exc:
                log.warning("News feed fetch failed for query %r: %s", query, exc)
    items = sorted(collected.values(), key=lambda item: item["published_at"], reverse=True)
    return items[:max_items]


async def fetch_new_event_alerts(window_minutes: int = 20) -> list[dict[str, Any]]:
    items = await fetch_news(hours=2, max_items=30)
    now = time.time()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    alerts: list[dict[str, Any]] = []
    for item in items:
        if item["published_at"] < cutoff or not item["is_event"]:
            continue
        key = item["key"]
        last_seen = _seen.get(key)
        if last_seen is not None and now - last_seen < 24 * 3600:
            continue
        _seen[key] = now
        alerts.append(item)
    # Trim the process-local cache so it cannot grow without bound.
    for key, timestamp in list(_seen.items()):
        if now - timestamp > 24 * 3600:
            _seen.pop(key, None)
    return alerts[:6]
