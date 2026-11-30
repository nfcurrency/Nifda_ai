from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from alerts.killzone_telegram import detect_pre_killzone_window, format_killzone_telegram_message
from dashboard import render_dashboard_html
from ingestion.adapters import MultiCurrencyCalendarAdapter
from ingestion.live_feeds import CentralBankRSSAdapter, LivePublicCalendarAdapter
from intelligence.market_levels import (
    MarketLevelsEngine,
    detect_equal_levels,
    detect_unmitigated_h1_fvgs,
    is_wick_rejection_sweep,
)
from intelligence.notion_sync import NotionJournalSync
from intelligence.persistence import BiasChangeEvent, SnapshotStore
from intelligence.synthesis import SynthesisEngine


class MockNotionSync(NotionJournalSync):
    def __init__(self):
        super().__init__(api_key="secret_test_key", database_id="db_test_123")
        self.posted_payloads: list[dict] = []

    def resolve_title_property_name(self) -> str:
        return "Pair Setup"

    def post_page(self, payload: dict) -> bool:
        self.posted_payloads.append(payload)
        return True


def main():
    print("===== NIFDA DESK UPGRADES (FVG, WICK SWEEPS, NEWS LOCKOUT, KILLZONE TG) TEST =====")
    print()

    now = datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)  # 17:00 EAT

    # 1. Test Upcoming High-Impact News Countdown in EAT
    cal = LivePublicCalendarAdapter()
    raw_calendar = [
        {
            "title": "ISM Manufacturing PMI",
            "country": "USD",
            "date": (now + timedelta(minutes=20)).isoformat(),
            "impact": "High",
            "forecast": "48.5",
            "previous": "47.2",
            "actual": "",
        }
    ]
    upcoming = cal.extract_upcoming_events(raw_calendar, reference_time=now)
    assert len(upcoming) == 1
    assert upcoming[0].eat_time_str == "Tue 17:20 EAT"

    # 2. Test ECB RDF RSS Fallback
    ecb_rdf_feed = """<?xml version="1.0" encoding="utf-8"?>
    <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/">
      <item rdf:about="https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.pr261201.en.html">
        <title>ECB Governing Council signals further rate cut amid disinflation &amp; weak growth</title>
        <link>https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.pr261201.en.html</link>
        <description>Policymakers emphasized downside growth risks and easing price pressures.</description>
      </item>
    </rdf:RDF>
    """
    rss = CentralBankRSSAdapter()
    _, ecb_releases, _ = rss.ingest_xml("ECB", ecb_rdf_feed)
    assert len(ecb_releases) == 1
    assert ecb_releases[0].fed_policy_bias == "DOVISH"

    # 3. Test Unswept Equal Highs / Equal Lows & Unmitigated H1 FVG Detection
    eqh, eql = detect_equal_levels(
        highs=[1.0500, 1.0580, 1.0540, 1.0530, 1.0578, 1.0520],
        lows=[1.0490, 1.0450, 1.0480, 1.0470, 1.0452, 1.0485],
        tolerance=0.0004,
        current_price=1.0520,
    )
    assert eqh == 1.0580
    assert eql == 1.0450

    h1_bars = [
        (now - timedelta(hours=4), 1.09600, 1.09450, 1.09480),
        (now - timedelta(hours=3), 1.09490, 1.09200, 1.09220),
        (now - timedelta(hours=2), 1.09320, 1.09100, 1.09150),  # Bearish FVG: 1.09320 - 1.09450
        (now - timedelta(hours=1), 1.09200, 1.09080, 1.09110),
    ]
    bear_fvg, _ = detect_unmitigated_h1_fvgs("EURUSD", h1_bars, current_price=1.09110)
    assert bear_fvg == "1.09320-1.09450"

    # 4. Test Wick-Rejection Sweep vs. Breakout Close
    wick_bars = [
        (now - timedelta(minutes=30), 1.09910, 1.09750, 1.09820),  # Wicked above 1.09866, closed below
        (now - timedelta(minutes=15), 1.09830, 1.09700, 1.09720),
    ]
    breakout_bars = [
        (now - timedelta(minutes=30), 1.09910, 1.09750, 1.09890),  # Closed ABOVE 1.09866 (breakout)
        (now - timedelta(minutes=15), 1.09900, 1.09700, 1.09720),
    ]
    assert is_wick_rejection_sweep(wick_bars, 1.09866, "BEARISH", 1.09720) is True
    assert is_wick_rejection_sweep(breakout_bars, 1.09866, "BEARISH", 1.09720) is False

    # 5. Test Playbook States: READY / WAIT, SWEPT & ACTIVE, PLAYED OUT, and NEWS LOCKOUT
    cal_sample = MultiCurrencyCalendarAdapter()
    ctx, _ = cal_sample.ingest_calendar_payload(cal_sample.sample_session_feed(reference_time=now))
    snapshot = SynthesisEngine().build(ctx, reference_time=now)
    eurusd_inst = snapshot.get("EURUSD")
    assert eurusd_inst is not None

    levels_engine = MarketLevelsEngine(enable_live_quotes=False, enable_mt5=False)

    fresh_session_data = {
        "current": 1.09310,
        "pdh": 1.09866,
        "pdl": 1.09353,
        "pwh": 1.10020,
        "pwl": 1.08820,
        "pmh": 1.12853,
        "pml": 1.11095,
        "asian_high": 1.09401,
        "asian_low": 1.09120,
        "frankfurt_high": 1.09410,
        "frankfurt_low": 1.09180,
        "london_high": 1.09420,
        "london_low": 1.09150,
        "ny_high": None,
        "ny_low": None,
        "eqh": 1.09420,
        "eql": 1.08820,
        "h1_bearish_fvg": "1.09340-1.09410",
        "h1_bullish_fvg": None,
        "adr_5d": 0.00800,
        "today_high": 1.09401,
        "today_low": 1.09120,
        "source": "TEST",
    }
    pb_wait = levels_engine.build_instrument_playbook(eurusd_inst, market_data=fresh_session_data, reference_time=now)
    assert pb_wait.setup_status == "READY / WAIT"
    assert "H1 Bearish FVG (1.09340-1.09410)" in pb_wait.playbook

    # Pre-news lockout when USD ISM PMI is 20 minutes away
    pb_lockout = levels_engine.build_instrument_playbook(
        eurusd_inst,
        market_data=fresh_session_data,
        reference_time=now,
        upcoming_events=upcoming,
    )
    assert pb_lockout.setup_status == "NEWS LOCKOUT"

    # Wick sweep above PDH
    swept_data = dict(fresh_session_data)
    swept_data["today_high"] = 1.09910
    swept_data["current"] = 1.09720
    swept_data["intraday_bars"] = wick_bars
    pb_swept = levels_engine.build_instrument_playbook(eurusd_inst, market_data=swept_data, reference_time=now)
    assert pb_swept.setup_status == "SWEPT & ACTIVE"

    # End-of-day exhausted ADR
    pb_played_out = levels_engine.build_instrument_playbook(eurusd_inst, reference_time=now)
    assert pb_played_out.setup_status == "PLAYED OUT"

    # 6. Test Pre-Killzone Telegram Scheduling & Message Filtering
    kz = detect_pre_killzone_window(datetime(2026, 12, 1, 7, 55, tzinfo=timezone.utc))  # 10:55 EAT
    assert kz is not None and kz[0] == "LONDON_PRE"
    playbooks = levels_engine.build_all(snapshot, reference_time=now)
    tg_msg = format_killzone_telegram_message(snapshot, playbooks, kz[1], now)
    assert "LONDON WINDOW (11:00-12:30 EAT)" in tg_msg
    assert "MUTED / DO NOT CHASE: EURUSD [PLAYED OUT" in tg_msg

    # 7. Test Notion Sync & HTML Dashboard Output
    notion = MockNotionSync()
    sample_change = BiasChangeEvent(
        symbol="EURUSD",
        change_type="BIAS_FLIP",
        previous_bias="BULLISH",
        current_bias="BEARISH",
        previous_conviction=0.60,
        current_conviction=1.00,
        alignment="CONFIRMED",
        summary="EURUSD flipped BULLISH -> BEARISH",
    )
    assert notion.sync_changes(snapshot, [sample_change], "LONDON_NY_OVERLAP", playbooks=playbooks) == 1

    test_dir = ".nifda_upgrade_test"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    try:
        store = SnapshotStore(state_dir=test_dir)
        store.save_snapshot(snapshot)
        snap_dict = store.load_previous_snapshot_dict() or {}
        html_out = render_dashboard_html(snap_dict, upcoming_events=upcoming, playbooks=playbooks)
        assert "DATA: FALLBACK WARNING" in html_out
        assert "H1 FVG" in html_out
        assert "JSON API" not in html_out
    finally:
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)

    print("H1 Fair Value Gap (FVG) detector: PASS")
    print("Wick-rejection sweep vs. breakout filter: PASS")
    print("30-minute pre-news lockout (NEWS LOCKOUT): PASS")
    print("Killzone-synced Telegram alerts & ADR muting: PASS")
    print("Data health badge & unified desk HTML: PASS")
    print("\nAll v2.1 desk upgrade checks passed.")


if __name__ == "__main__":
    main()