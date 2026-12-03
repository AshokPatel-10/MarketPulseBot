from app.upstox import quote_metrics


def test_quote_metrics_session_average_and_depth():
    result=quote_metrics({
        "last_price":102,"average_price":100,
        "ohlc":{"open":99,"high":103,"low":98,"close":100},
        "depth":{"buy":[{"quantity":300},{"quantity":200}],"sell":[{"quantity":100},{"quantity":100}]},
    })
    assert result["change_pct"]==2.0 and result["vwap_gap_pct"]==2.0
    assert result["depth_bid_qty"]==500 and result["depth_ask_qty"]==200
    assert round(result["depth_imbalance_pct"],2)==42.86
    assert round(result["buyer_pressure_pct"],2)==71.43
