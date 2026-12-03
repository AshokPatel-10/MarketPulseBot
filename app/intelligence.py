from __future__ import annotations
from typing import Any


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def classify_option_position(side: str, premium_change_pct: float | None, oi: float | None, prev_oi: float | None,
                             *, min_premium_change_pct: float = 0.20,
                             min_oi_change_pct: float = 0.50) -> dict[str, Any]:
    """Only classify when both option-premium movement and OI movement are observable."""
    side = str(side or "").upper()
    if side not in {"CE", "PE"}:
        raise ValueError("side must be CE or PE")
    premium, current, previous = _number(premium_change_pct), _number(oi), _number(prev_oi)
    out = {"side": side, "premium_change_pct": premium, "oi": current, "prev_oi": previous,
           "oi_change": None, "oi_change_pct": None, "confirmed": False,
           "label": "UNCONFIRMED — premium/OI change unavailable", "direction_score": 0.0}
    if premium is None or current is None or previous is None or previous <= 0:
        return out
    oi_change = current - previous
    oi_pct = oi_change / previous * 100.0
    out.update({"oi_change": oi_change, "oi_change_pct": oi_pct})
    if abs(premium) < min_premium_change_pct or abs(oi_pct) < min_oi_change_pct:
        out.update({"label": "NO CLEAR BUILD-UP — changes below threshold", "confirmed": True})
        return out
    premium_up, oi_up = premium > 0, oi_change > 0
    if premium_up and oi_up:
        label, score = ("LONG CALL BUILD-UP", 1.0) if side == "CE" else ("LONG PUT BUILD-UP", -1.0)
    elif not premium_up and oi_up:
        label, score = ("CALL WRITING / SHORT CALL BUILD-UP", -1.0) if side == "CE" else ("PUT WRITING / SHORT PUT BUILD-UP", 1.0)
    elif premium_up and not oi_up:
        label, score = ("CALL SHORT-COVERING", 0.75) if side == "CE" else ("PUT SHORT-COVERING", -0.75)
    else:
        label, score = ("CALL LONG UNWINDING", -0.5) if side == "CE" else ("PUT LONG UNWINDING", 0.5)
    out.update({"confirmed": True, "label": label, "direction_score": score})
    return out


def summarize_option_positioning(positions: list[dict[str, Any]]) -> dict[str, Any]:
    confirmed = [p for p in positions if p.get("confirmed") and p.get("direction_score")
                 and p.get("oi_change_pct") is not None]
    sides: dict[str, dict[str, int]] = {"CE": {}, "PE": {}}
    for p in confirmed:
        side, label = p.get("side", ""), str(p.get("label", ""))
        if side in sides:
            sides[side][label] = sides[side].get(label, 0) + 1
    if not confirmed:
        return {"label": "NO CONFIRMED POSITIONING", "score": None, "confirmed_contracts": 0,
                "sampled_contracts": len(positions), "calls": sides["CE"], "puts": sides["PE"]}
    weighted = []
    for p in confirmed:
        weight = 1.0 + min(abs(float(p.get("oi_change_pct") or 0.0)), 10.0) / 10.0
        weighted.append((float(p["direction_score"]), weight))
    score = sum(x*w for x,w in weighted) / sum(w for _,w in weighted) * 100
    label = "BULLISH POSITIONING" if score >= 20 else "BEARISH POSITIONING" if score <= -20 else "MIXED POSITIONING"
    return {"label": label, "score": round(score,1), "confirmed_contracts": len(confirmed),
            "sampled_contracts": len(positions), "calls": sides["CE"], "puts": sides["PE"]}


def calculate_market_breadth(stocks: list[dict[str, Any]], expected_count: int | None = None) -> dict[str, Any]:
    observed = [r for r in stocks if _number(r.get("change_pct")) is not None]
    advances = sum(1 for r in observed if float(r["change_pct"]) > 0)
    declines = sum(1 for r in observed if float(r["change_pct"]) < 0)
    unchanged = len(observed)-advances-declines
    denominator = advances+declines
    up_pct = advances/denominator*100 if denominator else None
    book = [float(r["depth_imbalance_pct"]) for r in observed if _number(r.get("depth_imbalance_pct")) is not None]
    coverage = len(observed)/expected_count*100 if expected_count and expected_count>0 else None
    return {"advancing":advances,"declining":declines,"unchanged":unchanged,"observed":len(observed),
            "expected":expected_count,"coverage_pct":round(coverage,1) if coverage is not None else None,
            "advancers_pct":round(up_pct,1) if up_pct is not None else None,
            "advance_decline_ratio":round(advances/declines,2) if declines else None,
            "avg_top5_depth_imbalance_pct":round(sum(book)/len(book),1) if book else None,"depth_symbols":len(book)}


def classic_pivot_levels(metrics: dict[str, Any] | None) -> dict[str, float] | None:
    """Classic pivot references from current session high, low and latest price."""
    if not metrics: return None
    high,low,close=(_number(metrics.get(k)) for k in ("high","low","last"))
    if high is None or low is None or close is None or high<low: return None
    p=(high+low+close)/3.0
    span=high-low
    return {"pivot":p,"r1":2*p-low,"s1":2*p-high,"r2":p+span,"s2":p-span}


def directional_outlook(metrics: dict[str, Any] | None, breadth: dict[str, Any] | None = None,
                        positioning: dict[str, Any] | None = None) -> dict[str, Any]:
    """Rule-based signal balance, not a statistical probability or guaranteed prediction."""
    score,evidence=0,0
    if metrics:
        change=_number(metrics.get("change_pct"))
        if change is not None: score += 1 if change>=0.35 else -1 if change<=-0.35 else 0; evidence+=1
        gap=_number(metrics.get("vwap_gap_pct"))
        if gap is not None: score += 1 if gap>=0.15 else -1 if gap<=-0.15 else 0; evidence+=1
    if breadth:
        adv=_number(breadth.get("advancers_pct"))
        if adv is not None: score += 1 if adv>=55 else -1 if adv<=45 else 0; evidence+=1
        depth=_number(breadth.get("avg_top5_depth_imbalance_pct"))
        if depth is not None: score += 1 if depth>=10 else -1 if depth<=-10 else 0; evidence+=1
    if positioning and _number(positioning.get("score")) is not None:
        oi_score=float(positioning["score"])
        score += 1 if oi_score>=20 else -1 if oi_score<=-20 else 0
        evidence+=1
    label="BULLISH LEAN" if score>=2 else "BEARISH LEAN" if score<=-2 else "NEUTRAL / MIXED"
    trigger=("Bullish only while price holds above the pivot; R1 then R2 are reference resistance levels." if score>=2
             else "Bearish only while price holds below the pivot; S1 then S2 are reference support levels." if score<=-2
             else "No clean directional edge; wait for a break-and-hold beyond the pivot with breadth confirmation.")
    return {"label":label,"score":score,"signals_available":evidence,"signals_total":5,
            "trigger":trigger,"levels":classic_pivot_levels(metrics)}
