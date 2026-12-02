from datetime import datetime, timedelta, timezone

from scripts import news_radar


def test_persistent_dedupe_state_round_trip(tmp_path, monkeypatch):
    state_file = tmp_path / "data" / "news_seen.json"
    monkeypatch.setattr(news_radar, "STATE_PATH", state_file)
    state = {"version": 1, "seen": {"abc123": datetime.now(timezone.utc).isoformat()}}
    news_radar._save_state(state)
    assert news_radar._load_state() == state


def test_state_timestamp_retention():
    cutoff = datetime.now(timezone.utc) - timedelta(days=10)
    recent = datetime.now(timezone.utc).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=11)).isoformat()
    assert news_radar._valid_timestamp(recent, cutoff)
    assert not news_radar._valid_timestamp(old, cutoff)
    assert not news_radar._valid_timestamp("not-a-timestamp", cutoff)


def test_alert_message_contains_source_and_verification_note():
    from app.news import classify_event

    event = {
        "published_at": datetime.now(timezone.utc),
        "title": "Reliance Industries announces a buyback",
        "source": "Example News",
        "link": "https://example.com/story",
        "event_type": "BUYBACK / OPEN OFFER",
        "watchlist_matches": ["RELIANCE"],
    }
    message = news_radar._alert_text(event)
    assert "HIGH-IMPACT MARKET ALERT" in message
    assert "Example News" in message
    assert "RELIANCE" in message
    assert "verify the original NSE/BSE" in message
