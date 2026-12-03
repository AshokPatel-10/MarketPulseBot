from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

from .analysis import analyse_option_chain, format_price, option_cost_check, scan_fno_stocks
from .config import settings
from .intelligence import classify_option_position, directional_outlook, summarize_option_positioning
from .news import fetch_news, fetch_new_event_alerts
from .upstox import UpstoxClient, collect_market_snapshot, quote_metrics

IST = ZoneInfo("Asia/Kolkata")


def _money(value: Any) -> str:
    try:
        return f"₹{float(value):,.2f}"
    except (TypeError, ValueError):
        return "n/a"


def _metric_line(name: str, metrics: dict[str, Any] | None) -> str:
    return f"• {name}: {format_price(metrics)}"


async def _index_oi() -> dict[str, Any]:
    client=UpstoxClient()
    if not client.enabled: return {}
    output: dict[str,Any]={}
    for name,key,expiry in (("NIFTY","NSE_INDEX|Nifty 50","current_week"),("BANKNIFTY","NSE_INDEX|Nifty Bank","current_month")):
        try:
            chain=await client.option_chain(key,expiry)
            summary=analyse_option_chain(chain) or {}
            if chain and summary.get("spot") is not None:
                contracts=await client.option_contracts(key,expiry)
                sizes={str(x.get("instrument_key")):int(x.get("lot_size") or 0) for x in contracts if x.get("instrument_key")}
                atm=min(chain,key=lambda r:abs(float(r.get("strike_price") or 0)-float(summary["spot"])))
                nearby=sorted(chain,key=lambda r:abs(float(r.get("strike_price") or 0)-float(summary["spot"])))[:5]
                keys=[]
                for row in nearby:
                    for field in ("call_options","put_options"):
                        k=str((row.get(field) or {}).get("instrument_key") or "")
                        if k: keys.append(k)
                quotes=await client.market_quotes(keys) if keys else {}
                positions=[]
                by_contract={}
                for row in nearby:
                    strike=float(row.get("strike_price") or 0)
                    for side,field in (("CE","call_options"),("PE","put_options")):
                        option=row.get(field) or {}
                        market=option.get("market_data") or {}
                        k=str(option.get("instrument_key") or "")
                        q=client.quote_for(quotes,k) if k else None
                        qm=quote_metrics(q)
                        pos=classify_option_position(side,qm.get("change_pct") if qm else None,market.get("oi"),market.get("prev_oi"))
                        pos.update({"strike":strike,"instrument_key":k})
                        positions.append(pos)
                        by_contract[(side,k)]=pos
                summary["positioning"]=summarize_option_positioning(positions)
                summary["position_samples"]=positions
                summary["atm_strike"]=float(atm.get("strike_price") or 0)
                summary["atm_options"]=[]
                for side,field in (("CE","call_options"),("PE","put_options")):
                    option=atm.get(field) or {}
                    market=option.get("market_data") or {}
                    greeks=option.get("option_greeks") or {}
                    ltp=market.get("ltp")
                    bid,ask=market.get("bid_price"),market.get("ask_price")
                    try: ltp=float(ltp) if ltp is not None else None
                    except (TypeError,ValueError): ltp=None
                    try: premium=float(ask) if ask is not None and float(ask)>0 else ltp
                    except (TypeError,ValueError): premium=ltp
                    spread=None
                    try:
                        bv,av=float(bid),float(ask)
                        mid=(bv+av)/2
                        if bv>0 and av>=bv and mid>0: spread=(av-bv)/mid*100
                    except (TypeError,ValueError): pass
                    k=str(option.get("instrument_key") or "")
                    pos=by_contract.get((side,k),{})
                    summary["atm_options"].append({
                        "side":side,"premium":premium,"ltp":ltp,"bid":bid,"ask":ask,"spread_pct":spread,
                        "oi":market.get("oi"),"prev_oi":market.get("prev_oi"),"volume":market.get("volume"),
                        "delta":greeks.get("delta"),"iv":greeks.get("iv"),"lot_size":sizes.get(k),
                        "position_label":pos.get("label"),"premium_change_pct":pos.get("premium_change_pct"),
                        "oi_change_pct":pos.get("oi_change_pct"),
                    })
            output[name]=summary
        except Exception as exc:
            output[name]={"error":str(exc)[:180]}
    return output

async def _top_stock_oi(stocks: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    client = UpstoxClient()
    if not client.enabled:
        return []
    results: list[dict[str, Any]] = []
    for stock in stocks[:limit]:
        key = stock.get("instrument_key")
        if not key:
            continue
        try:
            chain = await client.option_chain(str(key), "current_month")
            summary = analyse_option_chain(chain)
            if summary:
                results.append({"symbol": stock.get("symbol"), **summary})
        except Exception as exc:
            results.append({"symbol": stock.get("symbol"), "error": str(exc)[:140]})
    return results


async def build_report(kind: str) -> str:
    now = datetime.now(IST)
    heading = {
        "preopen": "🌅 INDIA PRE-MARKET BRIEF",
        "midday": "📡 MID-SESSION MARKET RADAR",
        "close": "🌙 POST-CLOSE & NEXT-DAY PLAN",
        "forecast": "🧭 NEXT-SESSION FORECAST & LEVEL MAP",
        "market": "📊 MARKET SNAPSHOT",
        "scan": "🔎 F&O STOCK SCANNER",
    }.get(kind, "📊 INDIA MARKET UPDATE")
    lines = [heading, f"As of: {now:%d %b %Y, %I:%M %p IST}", ""]

    try:
        snapshot = await collect_market_snapshot()
    except Exception as exc:
        snapshot = {"available": False, "reason": str(exc)[:240]}

    if not snapshot.get("available"):
        lines += [
            "MARKET DATA: NOT CONNECTED",
            snapshot.get("reason", "Upstox market data unavailable."),
            "Add a valid UPSTOX_ANALYTICS_TOKEN in Render to enable live quotes and option-chain analysis.",
            "",
        ]
    else:
        indices = snapshot.get("indices") or {}
        lines += ["INDEX SNAPSHOT"]
        lines.append(f"Quote snapshot fetched: {snapshot.get('fetched_at', 'timestamp unavailable')}")
        lines.append(_metric_line("NIFTY 50", indices.get("NIFTY")))
        lines.append(_metric_line("BANK NIFTY", indices.get("BANKNIFTY")))
        lines.append(_metric_line("INDIA VIX", indices.get("INDIA_VIX")))
        for name in ("NIFTY","BANKNIFTY"):
            metric=indices.get(name) or {}
            vwap,gap=metric.get("vwap"),metric.get("vwap_gap_pct")
            if vwap is not None:
                suffix=f" ({gap:+.2f}% vs session average)" if gap is not None else ""
                lines.append(f"• {name} session average/VWAP reference: {_money(vwap)}{suffix}")
        breadth=snapshot.get("breadth") or {}
        if breadth.get("observed"):
            cov=f"; coverage {breadth['coverage_pct']:.1f}%" if breadth.get("coverage_pct") is not None else ""
            depth=f"; mean top-5 book imbalance {breadth['avg_top5_depth_imbalance_pct']:+.1f}%" if breadth.get("avg_top5_depth_imbalance_pct") is not None else ""
            lines.append(f"F&O BREADTH: {breadth['advancing']} advancing / {breadth['declining']} declining / {breadth['unchanged']} unchanged (observed {breadth['observed']}{cov}){depth}")
            lines.append("Displayed book imbalance is resting depth, not executed buyer/seller flow.")
        lines.append("")

        oi = await _index_oi()
        if oi:
            lines.append("OPTION-CHAIN STRUCTURE (Upstox snapshot)")
            for name in ("NIFTY", "BANKNIFTY"):
                result = oi.get(name)
                if not result:
                    continue
                if result.get("error"):
                    lines.append(f"{name}: option chain unavailable — {result['error']}")
                    continue
                pcr = result.get("pcr_oi")
                pcr_text = f"{pcr:.2f}" if pcr is not None else "n/a"
                lines.append(
                    f"{name}: spot {_money(result.get('spot'))} | PCR(OI) {pcr_text} | "
                    f"call OI wall {result.get('call_wall') or 'n/a'} | put OI wall {result.get('put_wall') or 'n/a'}"
                )
                lines.append(f"  {result.get('bias')}; ΔOI calls {result.get('call_oi_change', 0):,.0f}, puts {result.get('put_oi_change', 0):,.0f}")
                positioning=result.get("positioning") or {}
                if positioning.get("confirmed_contracts"):
                    lines.append(f"  Near-ATM CE/PE positioning ({positioning['confirmed_contracts']}/{positioning['sampled_contracts']} confirmed): {positioning['label']} | score {positioning.get('score'):+.1f}")
                else:
                    lines.append(f"  Near-ATM CE/PE positioning: {positioning.get('label','unavailable')}; premium and OI history are both required.")
                for option in result.get("atm_options", []):
                    cost_note = option_cost_check(
                        option.get("premium"), option.get("lot_size"),
                        settings.capital_inr, settings.max_risk_per_trade_inr,
                    )
                    bid = _money(option.get("bid"))
                    ask = _money(option.get("ask"))
                    premium = _money(option.get("premium"))
                    lot = option.get("lot_size") or "unverified"
                    spread = option.get("spread_pct")
                    spread_text = f"{spread:.1f}%" if spread is not None else "n/a"
                    delta = option.get("delta")
                    iv = option.get("iv")
                    try:
                        greeks_text = f"delta {float(delta):.2f}, IV {float(iv):.1f}%" if delta is not None and iv is not None else "Greeks n/a"
                    except (TypeError, ValueError):
                        greeks_text = "Greeks n/a"
                    try:
                        liquidity_text = f"OI {int(float(option.get('oi'))):,}, volume {int(float(option.get('volume'))):,}"
                    except (TypeError, ValueError):
                        liquidity_text = "OI/volume n/a"
                    premium_change=option.get("premium_change_pct")
                    premium_delta=f", premium Δ {premium_change:+.2f}%" if premium_change is not None else ""
                    lines.append(
                        f"  ATM {result.get('atm_strike')} {option['side']}: indicative buy premium {premium}, "
                        f"bid {bid}, ask {ask}, spread {spread_text}, lot {lot}. {greeks_text}; {liquidity_text}."
                    )
                    lines.append(f"    {option.get('position_label') or 'Position unconfirmed'}{premium_delta}")
                    lines.append(f"    Cost guardrail: {cost_note}")
            lines.append("")

        stocks = scan_fno_stocks(snapshot, limit=5)
        if stocks:
            lines.append("F&O STOCK MOMENTUM WATCH (largest absolute observed moves ≥0.75%)")
            for row in stocks:
                volume = row.get("volume")
                volume_text = f" | volume {volume:,.0f}" if volume is not None else ""
                lines.append(f"• {row['symbol']}: {_money(row.get('last'))} ({row['change_pct']:+.2f}%){volume_text}")
            lines.append("")
            stock_oi = await _top_stock_oi(stocks, limit=3)
            if stock_oi:
                lines.append("TOP F&O STOCKS — MONTHLY OPTION-CHAIN CONTEXT")
                for result in stock_oi:
                    if result.get("error"):
                        lines.append(f"• {result['symbol']}: option chain unavailable — {result['error']}")
                        continue
                    pcr = result.get("pcr_oi")
                    pcr_text = f"{pcr:.2f}" if pcr is not None else "n/a"
                    lines.append(
                        f"• {result['symbol']}: PCR(OI) {pcr_text}; call OI wall {result.get('call_wall') or 'n/a'}; "
                        f"put OI wall {result.get('put_wall') or 'n/a'}; {result.get('bias')}"
                    )
                lines.append("")
        else:
            lines += ["F&O STOCK MOMENTUM: no qualifying moves detected in available quotes.", ""]

        commodities = snapshot.get("commodities") or []
        if commodities:
            lines.append("MCX FUTURES SNAPSHOT")
            for row in commodities:
                if row.get("last") is not None:
                    pct = row.get("change_pct")
                    pct_text = f"({pct:+.2f}%)" if pct is not None else ""
                    lines.append(f"• {row['symbol']} {row.get('expiry') or ''}: {_money(row.get('last'))} {pct_text}")
            lines.append("")
        lines.append(f"Data provider: Upstox | current F&O universe detected: {snapshot.get('fno_count', 0)} symbols")
        lines.append("")

    if snapshot.get("available"):
        lines.append("DIRECTIONAL BALANCE & PRICE-LEVEL MAP")
        lines.append("Pivot levels are classic references; the score is a rule-based lean, not a probability forecast.")
        oi_context=oi if "oi" in locals() else {}
        breadth=snapshot.get("breadth") or {}
        for name in ("NIFTY","BANKNIFTY"):
            result=oi_context.get(name) or {}
            positioning=result.get("positioning") if not result.get("error") else None
            outlook=directional_outlook(indices.get(name),breadth,positioning)
            period="NEXT-SESSION" if kind in {"close","forecast"} else "INTRADAY"
            lines.append(f"{name} {period}: {outlook['label']} | score {outlook['score']:+d}/5 | inputs {outlook['signals_available']}/5")
            lv=outlook.get("levels")
            if lv:
                lines.append(f"  Pivot {_money(lv['pivot'])} | R1 {_money(lv['r1'])} | R2 {_money(lv['r2'])} | S1 {_money(lv['s1'])} | S2 {_money(lv['s2'])}")
            else:
                lines.append("  Price levels unavailable: session OHLC is incomplete.")
            lines.append(f"  Trigger: {outlook['trigger']}")
        lines.append("INSTITUTIONAL FLOWS: FII/FPI participant-wise derivatives and FII/DII cash-flow data are not present in this snapshot; no institutional positioning is inferred.")
        lines.append("")

    news = await fetch_news(hours=24, max_items=8)
    lines.append("PRIORITISED INDIA MARKET NEWS (last 24h)")
    if news:
        for item in news[:8]:
            stamp = item["published_at"].astimezone(IST).strftime("%I:%M %p")
            label = f"{item.get('severity', 'LOW')} · {item.get('event_type', 'NEWS')}"
            tracked = f" · tracked: {', '.join(item['watchlist_matches'])}" if item.get("watchlist_matches") else ""
            lines.append(f"• [{stamp}] [{label}{tracked}] {item['title']} — {item['source']}\n  {item['link']}")
    else:
        lines.append("No matching recent headlines were returned by the free RSS feeds.")
    lines.append("")

    if kind == "preopen":
        lines += [
            "TODAY'S PLAN",
            "• First 15–30 minutes: avoid guessing the opening direction; wait for price to establish an opening range.",
            "• Bullish trigger: price sustains above the opening-range high with index breadth/volume confirmation.",
            "• Bearish trigger: price sustains below the opening-range low with breadth confirmation.",
            "• No trade: price remains inside the range, data is stale, or option spreads are wide.",
        ]
    elif kind == "midday":
        lines += [
            "INTRADAY DECISION RULE",
            "• Prefer only a fresh break-and-hold or failed-break/retest with the index and sector aligned.",
            "• Do not chase a move already extended from VWAP/open; this scanner does not claim VWAP or relative-volume signals unless separately available.",
            "• If no clean confirmation appears, stand aside.",
        ]
    elif kind in {"close","forecast"}:
        lines += [
            "NEXT-SESSION EXECUTION CHECKLIST",
            "• Bullish case: price holds above the pivot and reclaims/holds R1 with breadth confirmation.",
            "• Bearish case: price holds below the pivot and loses S1 with breadth confirmation.",
            "• Range case: price stays between pivot supports/resistances; do not force a directional option buy.",
            "• Re-check overnight global cues, filings, expiry, opening gap, spread and one-lot premium outlay.",
        ]
    else:
        lines += ["Use /help for commands. This is a data-led research feed, not an order signal."]

    lines += [
        "",
        "₹5,000 CAPITAL GUARDRAIL",
        f"Configured research risk cap: ₹{settings.max_risk_per_trade_inr:,.0f} per idea (guideline only; no broker-side enforcement).",
        "For options, verify current premium × lot size. If one lot risks more than your limit, treat the setup as paper-trade only. Do not average down.",
        "",
        "DISCLAIMER: Research and educational information only; not a SEBI-registered investment adviser. No guaranteed outcomes. Verify live quotes, expiry, liquidity, lot size and charges with your broker.",
    ]
    return "\n".join(lines)


async def build_news_alerts() -> list[str]:
    alerts = await fetch_new_event_alerts(window_minutes=20)
    messages: list[str] = []
    for item in alerts:
        stamp = item["published_at"].astimezone(IST).strftime("%d %b %I:%M %p IST")
        tracked = f"\nWatchlist match: {', '.join(item['watchlist_matches'])}" if item.get("watchlist_matches") else ""
        messages.append(
            f"🚨 HIGH-IMPACT MARKET EVENT · {item['event_type']}\n{item['title']}\nSource: {item['source']} | Published: {stamp}{tracked}\n{item['link']}\n\nHeadline alert only. Verify the original NSE/BSE filing before reacting; not a buy/sell signal."
        )
    return messages
