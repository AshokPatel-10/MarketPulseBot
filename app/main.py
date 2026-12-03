from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .config import settings
from .analysis import option_cost_check
from .news import fetch_news
from .reports import build_news_alerts, build_report

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("marketpulse")
IST = ZoneInfo("Asia/Kolkata")


async def telegram_api(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(url, json=payload)
    response.raise_for_status()
    body = response.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram API error: {body}")
    return body


async def send_message(chat_id: int | str, text: str) -> None:
    # Telegram message limit is 4096 characters. Leave margin for UTF-8 and markup-free text.
    chunks: list[str] = []
    remaining = text.strip()
    while len(remaining) > 3900:
        split_at = remaining.rfind("\n", 0, 3900)
        if split_at < 1000:
            split_at = 3900
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    for chunk in chunks:
        await telegram_api("sendMessage", {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        })


async def send_to_authorized_users(text: str) -> int:
    sent = 0
    for user_id in settings.allowed_user_ids:
        try:
            await send_message(user_id, text)
            sent += 1
        except Exception:
            log.exception("Failed sending Telegram message to an authorized chat")
    return sent


async def register_webhook() -> None:
    if not settings.telegram_bot_token or not settings.telegram_webhook_secret or not settings.base_url:
        log.info("Skipping webhook registration: token, webhook secret, or public base URL missing")
        return
    try:
        await telegram_api("setWebhook", {
            "url": f"{settings.base_url}/telegram/webhook",
            "secret_token": settings.telegram_webhook_secret,
            "allowed_updates": ["message"],
            "drop_pending_updates": False,
        })
        log.info("Telegram webhook registered")
    except Exception:
        log.exception("Telegram webhook registration failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await register_webhook()
    yield


app = FastAPI(title="MarketPulse Telegram Bot", version="3.0.0", lifespan=lifespan)


@app.get("/")
async def root() -> dict[str, Any]:
    return {"name": "MarketPulseBot", "version": "3.0.0", "status": "running", "health": "/health"}


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "telegram_configured": bool(settings.telegram_bot_token),
        "upstox_configured": bool(settings.upstox_analytics_token),
        "authorized_chats": len(settings.allowed_user_ids),
    }


def _is_authorized(user_id: int) -> bool:
    return user_id in settings.allowed_user_ids


async def _handle_command(message: dict[str, Any]) -> None:
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = chat.get("id")
    user_id = sender.get("id")
    chat_type = chat.get("type")
    text = str(message.get("text") or "").strip()
    if not chat_id or not user_id or not text:
        return
    if chat_type != "private":
        await send_message(chat_id, "For privacy and account security, use this bot in a private chat.")
        return
    command = text.split()[0].split("@", 1)[0].lower()

    if command in ("/id", "/start"):
        if _is_authorized(int(user_id)):
            await send_message(chat_id, "✅ MarketPulse is connected.\n\nUse /help to see commands.")
        else:
            await send_message(
                chat_id,
                f"Your Telegram user ID is: {user_id}\n\nAdd this number to Render → Environment → ALLOWED_USER_IDS, then redeploy.\nUntil then, only /id and /start are available.",
            )
        return

    if not _is_authorized(int(user_id)):
        await send_message(chat_id, "⛔ This bot is private. Ask its owner to add your Telegram user ID.")
        return

    if command in ("/help", "/commands"):
        await send_message(chat_id, """📌 MARKETPULSE COMMANDS
/market — Full market snapshot
/nifty — NIFTY/Bank NIFTY option-chain structure
/forecast — Conditional next-session levels and CE/PE positioning
/scan — F&O stock momentum scan
/news — Recent market headlines
/events — High-impact corporate / regulatory events
/watchlist — Your tracked F&O stocks
/lotcost PREMIUM LOT_SIZE — Check one-lot option cost
/status — Data and bot configuration
/help — This command list

Scheduled reports: 08:00 pre-market, 12:30 mid-session, 19:00 post-close (weekdays, IST). The independent news radar checks every 15 minutes during the Indian cash-market window, every 30 minutes pre-market/after-hours on weekdays and hourly on weekends. GitHub schedule timing is best-effort.""")
    elif command in ("/market", "/nifty"):
        await send_message(chat_id, await build_report("market"))
    elif command == "/forecast":
        await send_message(chat_id, await build_report("forecast"))
    elif command == "/scan":
        await send_message(chat_id, await build_report("scan"))
    elif command == "/news":
        items = await fetch_news(hours=24, max_items=10)
        if not items:
            await send_message(chat_id, "No recent matching news items were returned by the RSS feeds.")
        else:
            body = ["📰 RECENT INDIA MARKET NEWS"]
            for item in items:
                stamp = item["published_at"].astimezone(IST).strftime("%d %b %I:%M %p IST")
                label = f"[{item.get('severity', 'LOW')} · {item.get('event_type', 'NEWS')}]"
                body.append(f"• {label} {item['title']}\n  {item['source']} · {stamp}\n  {item['link']}")
            await send_message(chat_id, "\n\n".join(body))
    elif command == "/events":
        items = await fetch_news(hours=48, max_items=60)
        events = [item for item in items if item.get("severity") == "HIGH"][:10]
        if not events:
            await send_message(chat_id, "No high-impact corporate or regulatory headlines found in the last 48 hours.")
        else:
            body = ["🚨 HIGH-IMPACT EVENTS · LAST 48 HOURS"]
            for item in events:
                stamp = item["published_at"].astimezone(IST).strftime("%d %b %I:%M %p IST")
                tracked = f" · Watchlist: {', '.join(item['watchlist_matches'])}" if item.get("watchlist_matches") else ""
                body.append(f"• {item['event_type']}{tracked}\n{item['title']}\n{item['source']} · {stamp}\n{item['link']}")
            await send_message(chat_id, "\n\n".join(body))
    elif command == "/watchlist":
        await send_message(chat_id, "📌 TRACKED STOCKS\n" + ", ".join(settings.watchlist) + "\n\nEdit WATCHLIST in Render → Environment to change this list, then redeploy.")
    elif command == "/lotcost":
        parts = text.split()
        if len(parts) != 3:
            await send_message(chat_id, "Usage: /lotcost PREMIUM LOT_SIZE\nExample: /lotcost 12.50 75\nPremium and lot size must be verified with your broker.")
        else:
            try:
                premium = Decimal(parts[1].replace(",", ""))
                lot_size = int(parts[2].replace(",", ""))
                if premium <= 0 or lot_size <= 0 or not premium.is_finite():
                    raise ValueError("Values must be positive")
                outlay = premium * lot_size
                note = option_cost_check(float(premium), lot_size, settings.capital_inr, settings.max_risk_per_trade_inr)
                await send_message(chat_id, f"🧮 ONE-LOT OPTION COST CHECK\nPremium: ₹{premium:,.2f}\nLot size: {lot_size:,}\nEstimated premium outlay / maximum premium loss: ₹{outlay:,.2f}\nCapital: ₹{settings.capital_inr:,.0f}\n\n{note}\n\nThis is arithmetic only. It does not validate the contract or execute an order.")
            except (InvalidOperation, ValueError):
                await send_message(chat_id, "Invalid input. Example: /lotcost 12.50 75")
    elif command == "/status":
        await send_message(chat_id, """⚙️ MARKETPULSE STATUS
Telegram: configured
Upstox market data: {upstox}
Authorized user IDs: {users}
Capital configured: ₹{capital:,.0f}
Risk guideline per idea: ₹{risk:,.0f}
Tracked stocks: {watchlist}
Scheduled reports: 08:00 / 12:30 / 19:00 IST on weekdays
News radar: GitHub Actions direct-to-Telegram; 15 min during cash-market hours, 30 min pre-market/after-hours on weekdays, hourly on weekends
News deduplication: persistent in private Git repository

Use /market for a live data check.""".format(
            upstox="connected (token present)" if settings.upstox_analytics_token else "not configured",
            users=len(settings.allowed_user_ids), capital=settings.capital_inr,
            risk=settings.max_risk_per_trade_inr, watchlist=", ".join(settings.watchlist),
        ))
    else:
        await send_message(chat_id, "Unknown command. Use /help.")


@app.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    if not settings.telegram_webhook_secret or not hmac.compare_digest(
        x_telegram_bot_api_secret_token or "", settings.telegram_webhook_secret
    ):
        raise HTTPException(status_code=401, detail="Invalid Telegram webhook secret")
    try:
        update = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON") from exc
    message = update.get("message") or {}
    try:
        await _handle_command(message)
    except Exception:
        log.exception("Telegram update handler failed")
    return {"ok": True}


@app.post("/internal/cron/{job}")
async def scheduled_job(
    job: str,
    x_cron_secret: str | None = Header(default=None),
) -> JSONResponse:
    if not settings.cron_secret or not hmac.compare_digest(x_cron_secret or "", settings.cron_secret):
        raise HTTPException(status_code=401, detail="Invalid cron secret")
    if job == "news":
        alerts = await build_news_alerts()
        if alerts:
            sent = 0
            for alert in alerts:
                sent += await send_to_authorized_users(alert)
            return JSONResponse({"ok": True, "alerts": len(alerts), "deliveries": sent})
        return JSONResponse({"ok": True, "alerts": 0, "message": "No new high-impact RSS items in the last 20 minutes"})
    if job not in {"preopen", "midday", "close"}:
        raise HTTPException(status_code=404, detail="Unknown scheduled job")
    report = await build_report(job)
    sent = await send_to_authorized_users(report)
    return JSONResponse({"ok": True, "job": job, "deliveries": sent})
