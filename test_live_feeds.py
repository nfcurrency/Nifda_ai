from datetime import datetime, timezone
import shutil
from pathlib import Path

from ingestion.live_feeds import (
    CentralBankRSSAdapter,
    LivePublicCalendarAdapter,
    SeenEventTracker,
    parse_numeric_value,
)
from intelligence.macro_context import MacroContext


def main():
    print("===== NIFDA LIVE PUBLIC CALENDAR & RSS FEED TEST =====")
    print()

    # 1. Numeric string parser checks
    assert parse_numeric_value("3.4%") == 3.4
    assert parse_numeric_value("215K") == 215.0
    assert parse_numeric_value("-0.2%") == -0.2
    assert parse_numeric_value("") is None
    assert parse_numeric_value(None) is None

    # 2. Public calendar JSON feed normalization & deduplication
    cal_adapter = LivePublicCalendarAdapter()
    sample_ff_payload = [
        {
            "title": "Core CPI m/m",
            "country": "USD",
            "date": datetime.now(timezone.utc).isoformat(),
            "impact": "High",
            "forecast": "0.3%",
            "previous": "0.3%",
            "actual": "0.5%",
        },
        {
            "title": "Non-Farm Employment Change",
            "country": "USD",
            "date": datetime.now(timezone.utc).isoformat(),
            "impact": "High",
            "forecast": "170K",
            "previous": "165K",
            "actual": "230K",
        },
        {
            "title": "CPI y/y",
            "country": "EUR",
            "date": datetime.now(timezone.utc).isoformat(),
            "impact": "High",
            "forecast": "2.2%",
            "previous": "2.1%",
            "actual": "1.7%",
        },
        {
            "title": "Scheduled Future Event (No Actual Yet)",
            "country": "GBP",
            "date": datetime.now(timezone.utc).isoformat(),
            "impact": "High",
            "forecast": "2.5%",
            "previous": "2.4%",
            "actual": "",
        },
    ]

    ctx = MacroContext()
    ctx, new_releases, seen = cal_adapter.ingest_entries(sample_ff_payload, context=ctx)
    assert len(new_releases) == 3
    assert ctx.release_count() == 3

    # Re-polling the exact same feed must ingest 0 duplicates
    ctx, dup_releases, seen = cal_adapter.ingest_entries(
        sample_ff_payload,
        context=ctx,
        seen_ids=seen,
    )
    assert len(dup_releases) == 0
    assert ctx.release_count() == 3

    # 3. Central Bank RSS XML parsing
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Federal Reserve Press Releases</title>
        <item>
          <title>FOMC signals higher for longer amid persistent inflation</title>
          <description>Committee noted upside inflation risks and a restrictive stance.</description>
          <guid>fed-2026-11-30-001</guid>
        </item>
      </channel>
    </rss>
    """
    rss_adapter = CentralBankRSSAdapter()
    ctx, rss_releases, seen = rss_adapter.ingest_xml("FED", rss_xml, context=ctx, seen_ids=seen)
    assert len(rss_releases) == 1
    assert rss_releases[0].fed_policy_bias == "HAWKISH"
    assert ctx.release_count() == 4

    # 4. SeenEventTracker disk persistence check
    temp_dir = ".nifda_seen_test"
    if Path(temp_dir).exists():
        shutil.rmtree(temp_dir)
    try:
        tracker = SeenEventTracker(state_dir=temp_dir)
        tracker.save(seen)
        reloaded = tracker.load()
        assert reloaded == seen
    finally:
        if Path(temp_dir).exists():
            shutil.rmtree(temp_dir)

    print("Numeric string parser: PASS")
    print(f"Calendar releases ingested (deduplicated): {len(new_releases)}")
    print(f"Central bank RSS releases ingested: {len(rss_releases)}")
    print(f"Total tracked unique event IDs: {len(seen)}")
    print("\nAll live public calendar and RSS feed checks passed.")


if __name__ == "__main__":
    main()