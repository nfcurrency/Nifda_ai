from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from dashboard import render_dashboard_html
from ingestion.live_feeds import CentralBankRSSAdapter, LivePublicCalendarAdapter
from intelligence.market_levels import MarketLevelsEngine
from intelligence.notion_sync import NotionJournalSync
from intelligence.persistence import BiasChangeEvent, SnapshotStore
from intelligence.synthesis import SynthesisEngine
from ingestion.adapters import MultiCurrencyCalendarAdapter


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
    print("===== NIFDA DESK UPGRADES (EAT NEWS, ECB RDF, NOTION, PLAYBOOKS) TEST =====")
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
        },
        {
            "title": "Already Released CPI",
            "country": "EUR",
            "date": (now - timedelta(hours=1)).isoformat(),
            "impact": "High",
            "forecast": "2.0%",
            "previous": "2.1%",
            "actual": "1.8%",
        },
    ]
    upcoming = cal.extract_upcoming_events(raw_calendar, reference_time=now)
    assert len(upcoming) == 1
    assert upcoming[0].currency == "USD"
    assert upcoming[0].eat_time_str == "Mon 17:30 EAT"
    assert upcoming[0].countdown_str == "in 30m"

    # 2. Test ECB RDF / HTML Entity RSS Fallback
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
    ctx, ecb_releases, _ = rss.ingest_xml("ECB", ecb_rdf_feed)
    assert len(ecb_releases) == 1
    assert ecb_releases[0].fed_policy_bias == "DOVISH"

    # 3. Test Live Price, PDH/PDL Liquidity Levels & Entry Playbook
    cal_sample = MultiCurrencyCalendarAdapter()
    ctx, _ = cal_sample.ingest_calendar_payload(cal_sample.sample_session_feed(reference_time=now))
    snapshot = SynthesisEngine().build(ctx, reference_time=now)

    levels_engine = MarketLevelsEngine(enable_live_quotes=False)
    playbooks = levels_engine.build_all(snapshot)
    eurusd_pb = playbooks["EURUSD"]
    assert "PDH" in eurusd_pb.watch_levels and "PDL" in eurusd_pb.watch_levels
    assert "WAIT FOR SHORT" in eurusd_pb.playbook

    # 4. Test Notion Trading Journal Sync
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
    synced = notion.sync_changes(
        snapshot=snapshot,
        changes=[sample_change],
        session="LONDON_NY_OVERLAP",
        playbooks=playbooks,
    )
    assert synced == 1
    assert "Pair Setup" in notion.posted_payloads[0]["properties"]

    # 5. Verify HTML Dashboard renders EAT time, Upcoming News, Spot Prices & Playbooks
    test_dir = ".nifda_upgrade_test"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)
    try:
        store = SnapshotStore(state_dir=test_dir)
        store.save_snapshot(snapshot)
        snap_dict = store.load_previous_snapshot_dict() or {}
        html_out = render_dashboard_html(
            snap_dict,
            upcoming_events=upcoming,
            playbooks=playbooks,
        )
        assert "EAT" in html_out
        assert "ISM Manufacturing PMI" in html_out
        assert "Mon 17:30 EAT" in html_out
        assert "WAIT &amp; ENTRY PLAYBOOK" in html_out
    finally:
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)

    print("Upcoming EAT news countdown: PASS")
    print("ECB RDF/HTML RSS fallback: PASS")
    print("Spot price, PDH/PDL watch levels & entry playbooks: PASS")
    print("Notion trading journal sync: PASS")
    print("Dashboard EAT & playbook rendering: PASS")
    print("\nAll v2.0 desk upgrade checks passed.")


if __name__ == "__main__":
    main()