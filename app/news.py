from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .config import settings

log = logging.getLogger(__name__)
GOOGLE_RSS = "https://news.google.com/rss/search"
BASE_QUERIES = [
    'India stock market Nifty Bank Nifty derivatives F&O stocks',
    '(NSE OR BSE) (buyback OR bonus OR "stock split" OR "open offer" OR "rights issue" OR delisting OR dividend OR "record date") India',
    'India listed companies (quarterly results OR earnings OR merger OR acquisition OR insolvency OR default OR "large order win")',
    '(SEBI OR RBI OR inflation OR GDP OR rupee OR crude oil OR gold OR silver OR tariffs) India markets',
]

# Tickers are expanded to common company names for Google News discovery. The configured
# WATCHLIST remains user-editable through Render environment variables.
WATCHLIST_ALIASES = {
    "RELIANCE": "Reliance Industries",
    "HDFCBANK": "HDFC Bank",
    "ICICIBANK": "ICICI Bank",
    "SBIN": "State Bank of India",
    "INFY": "Infosys",
    "TCS": "Tata Consultancy Services",
    "AXISBANK": "Axis Bank",
    "BHARTIARTL": "Bharti Airtel",
    "LT": "Larsen Toubro",
    "ITC": "ITC Limited",
    "BAJFINANCE": "Bajaj Finance",
    "TATAMOTORS": "Tata Motors",
    "MARUTI": "Maruti Suzuki",
    "ADANIENT": "Adani Enterprises",
}

# A high-impact score is deliberately conservative. Routine market commentary, daily FII
# flow recaps and generic price targets are not pushed as breaking alerts.
EVENT_RULES: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("INSOLVENCY / DEFAULT", 95, (
        r"\binsolvenc\w*\b", r"\bdefault(?:s|ed)?\b", r"\bbankruptcy\b", r"\bliquidation\b",
        r"\bcreditor\w*\b.*\baction\b", r"\bloan account declared fraud\b",
    )),
    ("BUYBACK / OPEN OFFER", 92, (
        r"\bbuy[ -]?back\b", r"\bshare repurchase\b", r"\bopen offer\b", r"\btakeover offer\b",
    )),
    ("BONUS / STOCK SPLIT", 90, (
        r"\bbonus issue\b", r"\bbonus shares?\b", r"\bstock split\b", r"\bshare split\b", r"\bsplit of shares\b",
    )),
    ("RIGHTS ISSUE / DELISTING", 88, (
        r"\bright(?:s)? issue\b", r"\bdelist(?:ing|ed)?\b", r"\bvoluntary delisting\b",
    )),
    ("MERGER / ACQUISITION", 84, (
        r"\bmerger\b", r"\bdemerger\b", r"\bacquisition\b", r"\bacquires?\b", r"\btakeover\b",
        r"\bsubstantial stake\b", r"\bstake sale\b", r"\bstrategic sale\b",
    )),
    ("QUARTERLY / ANNUAL RESULTS", 82, (
        r"\bquarterly results?\b", r"\bannual results?\b", r"\bfinancial results?\b",
        r"\bq[1-4] results?\b", r"\bresults declared\b", r"\bresults announced\b",
        r"\bboard to consider.*results\b", r"\bearnings results?\b",
    )),
    ("REGULATORY / EXCHANGE ACTION", 80, (
        r"\bsebi\b.*\b(order|ban|penalt|fine|debar|action|probe|investigat)\w*\b",
        r"\b(rbi|reserve bank)\b.*\b(repo rate|policy rate|monetary policy|restriction|penalt|action)\b",
        r"\btrading ban\b", r"\bban period\b", r"\bdebarred\b", r"\bsurveillance list\b",
        r"\bexchange order\b", r"\bNCLT\b.*\b(approval|order|insolvency)\b",
    )),
    ("DIVIDEND / RECORD DATE", 66, (
        r"\b(interim|final|special) dividend\b", r"\bdividend declared\b", r"\brecord date\b.*\b(dividend|bonus|split|buyback)\b",
    )),
    ("LARGE ORDER / CONTRACT", 58, (
        r"\border win\b", r"\bgets? (a )?(major|large|new) order\b", r"\bcontract worth\b",
        r"\border worth\b", r"\bawarded contract\b", r"\bwork order\b",
    )),
    ("BLOCK / BULK DEAL OR STAKE CHANGE", 52, (
        r"\bblock deal\b", r"\bbulk deal\b", r"\bpromoter pledge\b", r"\bpledge shares?\b",
        r"\bstake sale\b", r"\bstake acquisition\b",
    )),
    ("MAJOR MACRO / COMMODITY EVENT", 58, (
        r"\brbi monetary policy\b", r"\brepo rate (cut|hike|unchanged)\b", r"\bfed rate (cut|hike)\b",
        r"\binflation (rises|falls|eases|jumps)\b", r"\bconsumer price index\b", r"\bnew trade tariff\b",
        r"\bopec\b.*\b(cut|increase|production)\b", r"\bcrude oil\b.*\b(surge|crash|jumps|plunges|spike)\b",
    )),
)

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


def _queries() -> list[str]:
    queries = list(BASE_QUERIES)
    tracked: list[str] = []
    for symbol in settings.watchlist:
        alias = WATCHLIST_ALIASES.get(symbol)
        tracked.append(f'"{alias}"' if alias else f'"{symbol}"')
    if tracked:
        queries.append(f'({" OR ".join(tracked)}) (NSE OR BSE OR stock OR shares OR results OR buyback OR order)')
    return queries


def classify_event(title: str) -> dict[str, Any]:
    """Classify a headline and score it for push-worthy impact."""
    clean = re.sub(r"\s+", " ", title or "").strip()
    lowered = clean.casefold()
    matches = [
        (category, score)
        for category, score, patterns in EVENT_RULES
        if any(re.search(pattern, lowered, flags=re.IGNORECASE) for pattern in patterns)
    ]
    if not matches:
        return {"event_type": "GENERAL MARKET NEWS", "score": 0, "severity": "LOW", "watchlist_matches": []}

    category, score = max(matches, key=lambda pair: pair[1])
    watchlist_matches: list[str] = []
    for symbol in settings.watchlist:
        alias = WATCHLIST_ALIASES.get(symbol)
        if re.search(rf"\b{re.escape(symbol)}\b", clean, flags=re.IGNORECASE) or (
            alias and alias.casefold() in lowered
        ):
            watchlist_matches.append(symbol)
    if watchlist_matches:
        score += 18

    # A large disclosed order can matter even when the headline does not name a tracked stock.
    amount = re.search(r"(?:₹|rs\.?\s?)(\d[\d,]*(?:\.\d+)?)\s*(crore|cr|billion|million)?", lowered)
    if category == "LARGE ORDER / CONTRACT" and amount:
        try:
            value = float(amount.group(1).replace(",", ""))
            unit = (amount.group(2) or "").lower()
            if unit in {"crore", "cr"} and value >= 500:
                score += 25
            elif unit == "billion" and value >= 5:
                score += 25
        except ValueError:
            pass

    score = min(score, 100)
    return {
        "event_type": category,
        "score": score,
        "severity": "HIGH" if score >= 65 else "WATCH" if score >= 50 else "LOW",
        "watchlist_matches": watchlist_matches,
    }


async def _fetch_query(
    client: httpx.AsyncClient,
    query: str,
    cutoff: datetime,
) -> list[dict[str, Any]]:
    try:
        response = await client.get(
            GOOGLE_RSS,
            params={"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"},
        )
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except (httpx.HTTPError, ET.ParseError) as exc:
        log.warning("News feed fetch failed for query %r: %s", query, exc)
        return []

    results: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        published = _parse_date(item.findtext("pubDate"))
        source_el = item.find("source")
        source = (source_el.text or "Google News") if source_el is not None else "Google News"
        if not title or not link or not published or published < cutoff:
            continue
        # The normalized headline is a steadier event identity than Google's changing redirect URL.
        normalized_title = re.sub(r"\s+", " ", title.casefold()).strip()
        key = hashlib.sha256(normalized_title.encode("utf-8")).hexdigest()
        classification = classify_event(title)
        results.append({
            "title": title,
            "link": link,
            "source": source.strip(),
            "published_at": published,
            "is_event": classification["severity"] == "HIGH",
            "event_type": classification["event_type"],
            "score": classification["score"],
            "severity": classification["severity"],
            "watchlist_matches": classification["watchlist_matches"],
            "key": key,
        })
    return results


async def fetch_news(hours: int = 24, max_items: int = 15) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    headers = {"User-Agent": "MarketPulseBot/2.0 (personal market-news reader)"}
    timeout = httpx.Timeout(15.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
        batches = await asyncio.gather(*(_fetch_query(client, query, cutoff) for query in _queries()))
    collected: dict[str, dict[str, Any]] = {}
    for batch in batches:
        for item in batch:
            collected[item["key"]] = item
    items = sorted(
        collected.values(),
        key=lambda item: (item["score"], item["published_at"]),
        reverse=True,
    )
    return items[:max_items]


async def fetch_high_impact_events(hours: int = 6, max_items: int = 30) -> list[dict[str, Any]]:
    items = await fetch_news(hours=hours, max_items=max_items)
    return [item for item in items if item["severity"] == "HIGH"]


async def fetch_new_event_alerts(window_minutes: int = 30) -> list[dict[str, Any]]:
    """Legacy in-process dedupe for manual Render cron calls; scheduled radar uses Git state."""
    items = await fetch_high_impact_events(hours=2, max_items=40)
    now = time.time()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    alerts: list[dict[str, Any]] = []
    for item in items:
        if item["published_at"] < cutoff:
            continue
        key = item["key"]
        last_seen = _seen.get(key)
        if last_seen is not None and now - last_seen < 48 * 3600:
            continue
        _seen[key] = now
        alerts.append(item)
    for key, timestamp in list(_seen.items()):
        if now - timestamp > 48 * 3600:
            _seen.pop(key, None)
    return alerts[:6]
