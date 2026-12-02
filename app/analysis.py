from __future__ import annotations

from typing import Any


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return "n/a"


def analyse_option_chain(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    calls_oi = puts_oi = calls_prev = puts_prev = 0.0
    call_walls: list[tuple[float, float]] = []
    put_walls: list[tuple[float, float]] = []
    spot_values: list[float] = []
    for row in rows:
        strike = float(row.get("strike_price") or 0)
        spot = row.get("underlying_spot_price")
        if spot:
            spot_values.append(float(spot))
        call_md = (row.get("call_options") or {}).get("market_data") or {}
        put_md = (row.get("put_options") or {}).get("market_data") or {}
        co = float(call_md.get("oi") or 0)
        po = float(put_md.get("oi") or 0)
        cp = float(call_md.get("prev_oi") or 0)
        pp = float(put_md.get("prev_oi") or 0)
        calls_oi += co
        puts_oi += po
        calls_prev += cp
        puts_prev += pp
        if co > 0:
            call_walls.append((strike, co))
        if po > 0:
            put_walls.append((strike, po))

    pcr = puts_oi / calls_oi if calls_oi > 0 else None
    oi_change_calls = calls_oi - calls_prev
    oi_change_puts = puts_oi - puts_prev
    spot = sum(spot_values) / len(spot_values) if spot_values else None
    call_wall = max(call_walls, key=lambda item: item[1])[0] if call_walls else None
    put_wall = max(put_walls, key=lambda item: item[1])[0] if put_walls else None
    if pcr is None:
        bias = "Insufficient OI data"
    elif pcr >= 1.20 and oi_change_puts >= 0:
        bias = "Put-side OI dominance (potential support; confirm with price)"
    elif pcr <= 0.80 and oi_change_calls >= 0:
        bias = "Call-side OI dominance (potential resistance; confirm with price)"
    else:
        bias = "Mixed / non-directional OI structure"
    return {
        "spot": spot,
        "pcr_oi": pcr,
        "call_oi": calls_oi,
        "put_oi": puts_oi,
        "call_oi_change": oi_change_calls,
        "put_oi_change": oi_change_puts,
        "call_wall": call_wall,
        "put_wall": put_wall,
        "bias": bias,
        "expiry": rows[0].get("expiry"),
    }


def scan_fno_stocks(snapshot: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
    rows = snapshot.get("fno_stocks") or []
    # Exclude tiny moves; rank only observed price moves, never infer volume expansion.
    meaningful = [r for r in rows if abs(float(r.get("change_pct") or 0)) >= 0.75]
    return sorted(meaningful, key=lambda r: abs(float(r.get("change_pct") or 0)), reverse=True)[:limit]


def format_price(metrics: dict[str, Any] | None) -> str:
    if not metrics:
        return "Unavailable"
    change = metrics.get("change_pct")
    change_text = f"{change:+.2f}%" if change is not None else "change n/a"
    price = _fmt(metrics.get("last"))
    return f"₹{price} ({change_text})"


def option_cost_check(premium: float | None, lot_size: int | None, capital: float, risk_cap: float) -> str:
    if premium is None or not lot_size:
        return "No verified premium/lot size — skip contract sizing."
    one_lot_cost = premium * lot_size
    max_position = capital * 0.10
    if one_lot_cost > capital:
        return f"1 lot costs about ₹{one_lot_cost:,.0f}, above ₹{capital:,.0f} capital — not affordable."
    if one_lot_cost > max_position:
        return f"1 lot costs about ₹{one_lot_cost:,.0f}; exceeds the 10% capital allocation guide of ₹{max_position:,.0f}. Paper-trade only."
    if one_lot_cost > risk_cap:
        return f"1 lot premium risk can reach ₹{one_lot_cost:,.0f}; exceeds ₹{risk_cap:,.0f} risk cap. Paper-trade only."
    return f"Indicative 1-lot premium outlay ≈ ₹{one_lot_cost:,.0f}; verify live bid/ask and charges before any decision."
