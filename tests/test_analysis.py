from app.analysis import analyse_option_chain, option_cost_check, scan_fno_stocks


def test_option_chain_pcr_and_oi_walls():
    rows = [
        {
            "expiry": "2026-12-10",
            "strike_price": 25000,
            "underlying_spot_price": 25010,
            "call_options": {"market_data": {"oi": 100, "prev_oi": 80}},
            "put_options": {"market_data": {"oi": 200, "prev_oi": 150}},
        },
        {
            "expiry": "2026-12-10",
            "strike_price": 25100,
            "underlying_spot_price": 25010,
            "call_options": {"market_data": {"oi": 300, "prev_oi": 250}},
            "put_options": {"market_data": {"oi": 100, "prev_oi": 80}},
        },
    ]
    result = analyse_option_chain(rows)
    assert result["pcr_oi"] == 0.75
    assert result["call_wall"] == 25100
    assert result["put_wall"] == 25000


def test_option_cost_check_blocks_unaffordable_lot():
    text = option_cost_check(100, 65, capital=5000, risk_cap=50)
    assert "above ₹5,000 capital" in text


def test_scanner_only_returns_meaningful_moves():
    snapshot = {"fno_stocks": [
        {"symbol": "AAA", "change_pct": 0.4},
        {"symbol": "BBB", "change_pct": -1.7},
        {"symbol": "CCC", "change_pct": 1.1},
    ]}
    result = scan_fno_stocks(snapshot)
    assert [r["symbol"] for r in result] == ["BBB", "CCC"]
