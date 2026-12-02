from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.news import fetch_high_impact_events  # noqa: E402

STATE_PATH = ROOT / "data" / "news_seen.json"
STATE_TTL_DAYS = 10
MAX_ALERTS_PER_RUN = 8
IST = ZoneInfo("Asia/Kolkata")


def _chat_ids() -> list[str]:
    raw = os.environ.get("ALLOWED_USER_IDS", os.environ.get("TELEGRAM_CHAT_IDS", ""))
    return list(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))


def _load_state() -> dict[str, Any]:
    try:
        payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("seen"), dict):
            return payload
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "seen": {}}


def _save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(STATE_PATH)


def _alert_text(item: dict[str, Any]) -> str:
    published = item["published_at"].astimezone(IST)
    age = datetime.now(timezone.utc) - item["published_at"]
    age_minutes = max(0, int(age.total_seconds() // 60))
    age_label = f"{age_minutes} min ago" if age_minutes < 60 else f"{age_minutes // 60}h {age_minutes % 60}m ago"
    tracked = item.get("watchlist_matches") or []
    lines = [
        f"🚨 HIGH-IMPACT MARKET ALERT · {item['event_type']}",
        "",
        item["title"],
        "",
        f"Source: {item['source']}",
        f"Published: {published:%d %b %Y, %I:%M %p IST} ({age_label})",
    ]
    if tracked:
        lines.append(f"Watchlist match: {', '.join(tracked)}")
    lines += [
        item["link"],
        "",
        "Action: verify the original NSE/BSE company filing and its details before reacting. Headline-only alert; not a buy/sell signal.",
    ]
    return "\n".join(lines)


async def _send(client: httpx.AsyncClient, token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    # Split safely below Telegram's 4096-character message limit.
    chunks: list[str] = []
    remaining = text
    while len(remaining) > 3900:
        split_at = remaining.rfind("\n", 0, 3900)
        if split_at < 500:
            split_at = 3900
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    for chunk in chunks:
        response = await client.post(url, json={
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        })
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram sendMessage failed: {payload}")


async def run() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_ids = _chat_ids()
    if not token or not chat_ids:
        print("Missing TELEGRAM_BOT_TOKEN or ALLOWED_USER_IDS (comma-separated Telegram user/chat IDs).", file=sys.stderr)
        return 2

    # Persistent dedupe is kept in the private Git repository and committed by the workflow.
    state = _load_state()
    seen: dict[str, str] = state["seen"]
    now = datetime.now(timezone.utc)
    retention_cutoff = now - timedelta(days=STATE_TTL_DAYS)
    seen = {
        key: timestamp for key, timestamp in seen.items()
        if isinstance(timestamp, str) and _valid_timestamp(timestamp, retention_cutoff)
    }

    # Six hours of lookback covers delayed GitHub schedules; state prevents repeat sends.
    events = await fetch_high_impact_events(hours=6, max_items=60)
    new_events = [item for item in events if item["key"] not in seen]
    new_events.sort(key=lambda item: (item["score"], item["published_at"]), reverse=True)
    selected = new_events[:MAX_ALERTS_PER_RUN]

    delivered = 0
    failed: list[str] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=8.0)) as client:
        for item in selected:
            message = _alert_text(item)
            successful_chats = 0
            for chat_id in chat_ids:
                try:
                    await _send(client, token, chat_id, message)
                    successful_chats += 1
                except Exception as exc:  # Do not mark the event seen if at least one destination failed.
                    failed.append(f"{item['key'][:10]} -> {chat_id}: {exc}")
            if successful_chats == len(chat_ids):
                seen[item["key"]] = now.isoformat()
                delivered += 1

    state["version"] = 1
    state["seen"] = seen
    _save_state(state)
    print(f"High-impact headlines fetched: {len(events)}")
    print(f"New headlines selected: {len(selected)}")
    print(f"Alerts delivered to all configured chats: {delivered}")
    print(f"Persistent dedupe entries: {len(seen)}")
    for error in failed:
        print(f"SEND ERROR: {error}", file=sys.stderr)
    return 1 if failed else 0


def _valid_timestamp(value: str, cutoff: datetime) -> bool:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed >= cutoff
    except (TypeError, ValueError):
        return False


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
