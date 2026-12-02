from app.news import classify_event


def test_buyback_on_watchlist_is_high_impact():
    result = classify_event("Reliance Industries announces a ₹5,000 crore buyback")
    assert result["event_type"] == "BUYBACK / OPEN OFFER"
    assert result["severity"] == "HIGH"
    assert "RELIANCE" in result["watchlist_matches"]


def test_quarterly_results_are_high_impact():
    result = classify_event("TCS Q2 results declared; profit rises")
    assert result["event_type"] == "QUARTERLY / ANNUAL RESULTS"
    assert result["severity"] == "HIGH"
    assert "TCS" in result["watchlist_matches"]


def test_routine_market_commentary_is_not_a_push_alert():
    result = classify_event("Nifty rises 0.4% as investors await global cues")
    assert result["severity"] == "LOW"
    assert result["score"] == 0


def test_large_order_headline_is_promoted():
    result = classify_event("Infosys wins a contract worth ₹1,200 crore")
    assert result["event_type"] == "LARGE ORDER / CONTRACT"
    assert result["severity"] == "HIGH"
    assert "INFY" in result["watchlist_matches"]
