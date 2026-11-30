from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from dashboard import render_dashboard_html
from ingestion.adapters import MultiCurrencyCalendarAdapter
from ingestion.live_feeds import CentralBankRSSAdapter, LivePublicCalendarAdapter
from intelligence.market_levels import MarketLevelsEngine, detect_equal_levels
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
    print("===== NIFDA DESK UPGRADES (ADR, SWEEPS, MONTHLY/SESSION/EQ, PLAYED OUT) TEST =====")
    print()

    now = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)  # 17:00 EAT

    # 1. Test Upcoming High-Impact News Countdown in EAT
    cal = LivePublicCalendarAdapter()
    raw_calendar = [
        {
            "title": "ISM Manufacturing PMI",
            "country": "USD",
            "date": (now + timedelta(minutes=30)).isoformat(),
            "impact": "High",
            "forecast": "48.5",
            "previous": "47.2",
            "actual": "",
        }
    ]
    upcoming = cal.extract_upcoming_events(raw_calendar, reference_time=now)
    assert len(upcoming) == 1
    assert upcoming[0].eat_time_str == "Mon 17:30 EAT"

    # 2. Test ECB RDF RSS Fallback
    ecb_rdf_feed = """<?xml version="1.0" encoding="utf-8"?>
    <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/">
      <item rdf:about="https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.pr261130.en.html">
        <title>ECB Governing Council signals further rate cut amid disinflation &amp; weak growth</title>
        <link>https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.pr261130.en.html</link>
        <description>Policymakers emphasized downside growth risks and easing price pressures.</description>
      </item>
    </rdf:RDF>
    """
    rss = CentralBankRSSAdapter()
    _, ecb_releases, _ = rss.ingest_xml("ECB", ecb_rdf_feed)
    assert len(ecb_releases) == 1
    assert ecb_releases[0].fed_policy_bias == "DOVISH"

    # 3. Test Unswept Equal Highs / Equal Lows detection
    eqh, eql = detect_equal_levels(
        highs=[1.0500, 1.0580, 1.0540, 1.0530, 1.0578, 1.0520],
        lows=[1.0490, 1.0450, 1.0480, 1.0470, 1.0452, 1.0485],
        tolerance=0.0004,
        current_price=1.0520,
    )
    assert eqh == 1.0580
    assert eql == 1.0450

    # 4. Build Macro Snapshot & Test Playbook States (WAIT, SWEPT & ACTIVE, PLAYED OUT)
    cal_sample = MultiCurrencyCalendarAdapter()
    ctx, _ = cal_sample.ingest_calendar_payload(cal_sample.sample_session_feed(reference_time=now))
    snapshot = SynthesisEngine().build(ctx, reference_time=now)
    eurusd_inst = snapshot.get("EURUSD")
    assert eurusd_inst is not None

    levels_engine = MarketLevelsEngine(enable_live_quotes=False)

    # Case A: Fresh mid-session setup (35% ADR used, untouched liquidity) -> READY / WAIT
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
        "adr_5d": 0.00800,
        "today_high": 1.09401,
        "today_low": 1.09120,
        "source": "TEST",
    }
    pb_wait = levels_engine.build_instrument_playbook(
        eurusd_inst,
        market_data=fresh_session_data,
        reference_time=now,
    )
    assert pb_wait.setup_status == "READY / WAIT"
    assert ">1H bearish POI" in pb_wait.playbook

    # Case B: Today's high wicked above PDH (1.09866) and rejected back below -> SWEPT & ACTIVE
    swept_data = dict(fresh_session_data)
    swept_data["today_high"] = 1.09910
    swept_data["current"] = 1.09720
    pb_swept = levels_engine.build_instrument_playbook(
        eurusd_inst,
        market_data=swept_data,
        reference_time=now,
    )
    assert pb_swept.setup_status == "SWEPT & ACTIVE"
    assert "SWEPT PDH" in pb_swept.sweep_status

    # Case C: Default end-of-day EURUSD data (91.2% ADR exhausted near lows) -> PLAYED OUT
    pb_played_out = levels_engine.build_instrument_playbook(eurusd_inst, reference_time=now)
    assert pb_played_out.setup_status == "PLAYED OUT"
    assert "PLAYED OUT" in pb_played_out.playbook

    # 5. Test Notion Sync & HTML Dashboard Output (without JSON API button)
    playbooks = levels_engine.build_all(snapshot, reference_time=now)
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
        assert "EAT" in html_out
        assert "JSON API" not in html_out
        assert "ADR:" in html_out
        assert "DAILY" in html_out and "WEEK" in html_out and "MONTH" in html_out
    finally:
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)

    print("Upcoming EAT news countdown: PASS")
    print("Unswept Equal Highs / Equal Lows detector: PASS")
    print("Live sweep detection (SWEPT & ACTIVE): PASS")
    print("ADR exhaustion gate (PLAYED OUT): PASS")
    print("Clean header (JSON API button removed): PASS")
    print("\nAll v2.0 desk upgrade checks passed.")


if __name__ == "__main__":
    main()
