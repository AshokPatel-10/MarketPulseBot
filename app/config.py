from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _csv_ints(value: str) -> set[int]:
    result: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if part:
            try:
                result.add(int(part))
            except ValueError:
                continue
    return result


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_webhook_secret: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    allowed_user_ids: set[int] = field(default_factory=lambda: _csv_ints(os.getenv("ALLOWED_USER_IDS", "")))
    upstox_analytics_token: str = os.getenv("UPSTOX_ANALYTICS_TOKEN", "").strip()
    cron_secret: str = os.getenv("CRON_SECRET", "").strip()
    base_url: str = os.getenv("RENDER_EXTERNAL_URL", os.getenv("BASE_URL", "")).rstrip("/")
    capital_inr: float = float(os.getenv("MARKET_CAPITAL_INR", "5000"))
    max_risk_per_trade_inr: float = float(os.getenv("MAX_RISK_PER_TRADE_INR", "50"))
    watchlist: tuple[str, ...] = tuple(
        s.strip().upper()
        for s in os.getenv("WATCHLIST", "RELIANCE,HDFCBANK,ICICIBANK,SBIN,INFY,TCS,AXISBANK,BHARTIARTL").split(",")
        if s.strip()
    )


settings = Settings()
