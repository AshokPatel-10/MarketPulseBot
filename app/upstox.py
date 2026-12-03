from __future__ import annotations

import gzip
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Iterable

import httpx

from .config import settings
from .intelligence import calculate_market_breadth

log = logging.getLogger(__name__)
API = "https://api.upstox.com/v2"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"


class UpstoxError(RuntimeError):
    pass


class UpstoxClient:
    """Read-only Upstox market-data client using an Analytics Token."""

    def __init__(self, token: str | None = None):
        self.token = token if token is not None else settings.upstox_analytics_token
        self._instruments: list[dict[str, Any]] | None = None
        self._instrument_loaded_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise UpstoxError("UPSTOX_ANALYTICS_TOKEN is not configured")
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.token}",
        }

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=10.0)) as client:
            response = await client.get(f"{API}{path}", params=params, headers=self._headers())
        if response.status_code >= 400:
            body = response.text[:500]
            raise UpstoxError(f"Upstox {response.status_code}: {body}")
        payload = response.json()
        if payload.get("status") not in (None, "success"):
            raise UpstoxError(f"Upstox returned status={payload.get('status')}")
        return payload

    async def instruments(self, force: bool = False) -> list[dict[str, Any]]:
        # The official Upstox BOD instrument master is cached in memory for 12 hours.
        now = time.time()
        if self._instruments is not None and not force and now - self._instrument_loaded_at < 12 * 3600:
            return self._instruments
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
            response = await client.get(INSTRUMENTS_URL)
        response.raise_for_status()
        raw = response.content
        try:
            decoded = gzip.decompress(raw)
        except OSError:
            decoded = raw
        data = json.loads(decoded)
        if not isinstance(data, list):
            raise UpstoxError("Unexpected Upstox instrument master format")
        self._instruments = data
        self._instrument_loaded_at = now
        return data

    async def market_quotes(self, instrument_keys: Iterable[str]) -> dict[str, dict[str, Any]]:
        keys = list(dict.fromkeys(k for k in instrument_keys if k))
        result: dict[str, dict[str, Any]] = {}
        # The full quotes endpoint accepts up to 500 instruments per request.
        for start in range(0, len(keys), 450):
            batch = keys[start : start + 450]
            payload = await self._get("/market-quote/quotes", {"instrument_key": ",".join(batch)})
            data = payload.get("data") or {}
            for response_key, quote in data.items():
                result[str(response_key)] = quote
            # Preserve lookup by canonical key as well as the response's exchange:symbol key.
            for requested in batch:
                canonical = requested.replace("|", ":")
                if canonical not in result:
                    suffix = requested.split("|", 1)[-1]
                    for response_key, quote in data.items():
                        if str(quote.get("instrument_token", "")).endswith(suffix):
                            result[canonical] = quote
                            break
        return result

    async def option_chain(self, instrument_key: str, expiry: str) -> list[dict[str, Any]]:
        payload = await self._get(
            "/option/chain",
            {"instrument_key": instrument_key, "expiry_date": expiry},
        )
        return payload.get("data") or []

    async def option_contracts(self, instrument_key: str, expiry: str) -> list[dict[str, Any]]:
        payload = await self._get(
            "/option/contract",
            {"instrument_key": instrument_key, "expiry_date": expiry},
        )
        return payload.get("data") or []

    @staticmethod
    def quote_for(
        quotes: dict[str, dict[str, Any]], instrument: dict[str, Any] | str
    ) -> dict[str, Any] | None:
        if isinstance(instrument, str):
            key = instrument
            symbol = ""
            token = ""
        else:
            key = str(instrument.get("instrument_key", ""))
            symbol = str(instrument.get("trading_symbol", ""))
            token = str(instrument.get("exchange_token", ""))
        candidates = [key.replace("|", ":"), key]
        if key and "|" in key:
            segment = key.split("|", 1)[0]
            if symbol:
                candidates.insert(0, f"{segment}:{symbol}")
        for candidate in candidates:
            if candidate in quotes:
                return quotes[candidate]
        for response_key, quote in quotes.items():
            if symbol and response_key.endswith(f":{symbol}"):
                return quote
            if token and str(quote.get("instrument_token", "")) == token:
                return quote
        return None


def quote_metrics(quote: dict[str, Any] | None) -> dict[str, Any] | None:
    if not quote:
        return None
    last = _number(quote.get("last_price"))
    ohlc = quote.get("ohlc") or {}
    previous_close = _number(ohlc.get("close"))
    net_change = _number(quote.get("net_change"))
    if previous_close is None and last is not None and net_change is not None:
        previous_close = last - net_change
    change_pct = ((last - previous_close) / previous_close * 100) if last is not None and previous_close else None
    average_price = _number(quote.get("average_price"))
    vwap_gap_pct = (last-average_price)/average_price*100 if last is not None and average_price is not None and average_price>0 else None
    depth = quote.get("depth") or quote.get("market_depth") or {}
    buys, sells = depth.get("buy") or [], depth.get("sell") or []
    buy_qty = sum(_number(x.get("quantity")) or 0 for x in buys)
    sell_qty = sum(_number(x.get("quantity")) or 0 for x in sells)
    total = buy_qty+sell_qty
    imbalance = (buy_qty-sell_qty)/total*100 if total>0 else None
    pressure = buy_qty/total*100 if total>0 else None
    return {
        "last":last,"open":_number(ohlc.get("open")),"high":_number(ohlc.get("high")),
        "low":_number(ohlc.get("low")),"previous_close":previous_close,"change":net_change,
        "change_pct":change_pct,"volume":_number(quote.get("volume")),"average_price":average_price,
        "vwap":average_price,"vwap_gap_pct":vwap_gap_pct,
        "depth_bid_qty":buy_qty if total>0 else None,"depth_ask_qty":sell_qty if total>0 else None,
        "depth_imbalance_pct":imbalance,"buyer_pressure_pct":pressure,"oi":_number(quote.get("oi")),
        "timestamp":quote.get("timestamp") or quote.get("last_trade_time"),
    }


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


async def collect_market_snapshot() -> dict[str, Any]:
    """Fetch NSE index, F&O-equity and selected MCX-futures snapshots."""
    client = UpstoxClient()
    if not client.enabled:
        return {"available": False, "reason": "Upstox Analytics Token is not configured"}

    instruments = await client.instruments()
    index_keys = {
        "NIFTY": "NSE_INDEX|Nifty 50",
        "BANKNIFTY": "NSE_INDEX|Nifty Bank",
        "INDIA_VIX": "NSE_INDEX|India VIX",
    }

    # Derive the current F&O equity universe from Upstox's official instrument master.
    fno_symbols: set[str] = set()
    equity_by_key: dict[str, dict[str, Any]] = {}
    for row in instruments:
        if row.get("segment") == "NSE_FO" and row.get("underlying_type") == "EQUITY":
            symbol = str(row.get("underlying_symbol") or "").upper()
            key = str(row.get("underlying_key") or "")
            if symbol and key:
                fno_symbols.add(symbol)
        if row.get("segment") == "NSE_EQ" and row.get("instrument_type") == "EQ":
            equity_by_key[str(row.get("instrument_key") or "")] = row

    fno_equities = [row for key, row in equity_by_key.items() if row.get("trading_symbol", "").upper() in fno_symbols]

    # Pick the nearest non-expired futures contract for common MCX commodities.
    commodity_names = {"GOLD", "GOLDM", "SILVER", "SILVERM", "CRUDEOIL"}
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    futures_by_symbol: dict[str, dict[str, Any]] = {}
    for row in instruments:
        symbol = str(row.get("underlying_symbol") or "").upper()
        if row.get("segment") != "MCX_FO" or row.get("instrument_type") != "FUT" or symbol not in commodity_names:
            continue
        expiry = row.get("expiry")
        try:
            expiry_ms = int(expiry) if expiry is not None else 0
        except (TypeError, ValueError):
            expiry_ms = 0
        if expiry_ms and expiry_ms < now_ms:
            continue
        existing = futures_by_symbol.get(symbol)
        if existing is None or expiry_ms < int(existing.get("expiry") or 0):
            futures_by_symbol[symbol] = row

    commodity_rows = list(futures_by_symbol.values())
    requested_keys = list(index_keys.values())
    requested_keys.extend(str(row["instrument_key"]) for row in fno_equities if row.get("instrument_key"))
    requested_keys.extend(str(row["instrument_key"]) for row in commodity_rows if row.get("instrument_key"))
    quotes = await client.market_quotes(requested_keys)

    indices: dict[str, Any] = {}
    for name, key in index_keys.items():
        indices[name] = quote_metrics(client.quote_for(quotes, key))

    stocks: list[dict[str, Any]] = []
    for row in fno_equities:
        metrics = quote_metrics(client.quote_for(quotes, row))
        if metrics and metrics.get("change_pct") is not None:
            stocks.append({"symbol": row.get("trading_symbol"), "instrument_key": row.get("instrument_key"), **metrics})
    stocks.sort(key=lambda x: abs(x.get("change_pct") or 0), reverse=True)

    commodities: list[dict[str, Any]] = []
    for row in commodity_rows:
        metrics = quote_metrics(client.quote_for(quotes, row))
        if metrics:
            commodities.append({
                "symbol": row.get("underlying_symbol"),
                "contract": row.get("trading_symbol"),
                "lot_size": row.get("lot_size"),
                "expiry": _expiry_string(row.get("expiry")),
                **metrics,
            })

    breadth = calculate_market_breadth(stocks, expected_count=len(fno_symbols))
    return {"available":True,"provider":"Upstox",
            "fetched_at":datetime.now().astimezone().isoformat(timespec="seconds"),
            "indices":indices,"fno_stocks":stocks,"breadth":breadth,
            "commodities":commodities,"fno_count":len(fno_symbols)}


def _expiry_string(value: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None
