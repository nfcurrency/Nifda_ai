import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Callable

from alerts.notifier import BriefingAndAlertEngine
from ingestion.adapters import FREDAdapter, MultiCurrencyCalendarAdapter
from ingestion.live_feeds import (
    CENTRAL_BANK_RSS_FEEDS,
    CentralBankRSSAdapter,
    LivePublicCalendarAdapter,
    SeenEventTracker,
    UpcomingEventsStore,
)
from intelligence.audit_journal import AuditJournal
from alerts.killzone_telegram import maybe_send_killzone_telegram_briefing
from intelligence.market_levels import MarketLevelsEngine, MarketLevelsStore
from intelligence.notion_sync import NotionJournalSync
from intelligence.persistence import BiasChangeEvent, SnapshotStore
from intelligence.synthesis import NIFDASynthesisSnapshot, SynthesisEngine


KEY_BRIEFING_SESSIONS = frozenset({"LONDON", "LONDON_NY_OVERLAP"})


@dataclass(frozen=True)
class PollCycleResult:
    """
    Summary of a single daemon polling and intelligence evaluation cycle.
    """

    timestamp: datetime
    session: str
    new_releases_count: int
    feed_errors: list[str]
    changes: list[BiasChangeEvent]
    session_briefing_sent: bool
    alert_sent: bool
    notion_synced_count: int
    snapshot: NIFDASynthesisSnapshot
    briefing_text: str


def detect_active_session(utc_time: datetime) -> str:
    """
    Classify the active institutional FX session from a UTC timestamp.
    """
    ts = utc_time if utc_time.tzinfo else utc_time.replace(tzinfo=timezone.utc)
    hour = ts.astimezone(timezone.utc).hour

    if 0 <= hour < 7:
        return "ASIAN"
    if hour == 7:
        return "LONDON_PRE_OPEN"
    if 8 <= hour < 13:
        return "LONDON"
    if 13 <= hour < 17:
        return "LONDON_NY_OVERLAP"
    if 17 <= hour < 21:
        return "NEW_YORK"
    return "OFF_HOURS"


def run_poll_cycle(
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = False,
    use_live_fred: bool = False,
    send_alerts: bool = False,
    calendar_adapter: LivePublicCalendarAdapter | None = None,
    rss_adapter: CentralBankRSSAdapter | None = None,
    fred_adapter: FREDAdapter | None = None,
    notifier: BriefingAndAlertEngine | None = None,
    levels_engine: MarketLevelsEngine | None = None,
    notion_sync: NotionJournalSync | None = None,
    reference_time: datetime | None = None,
) -> PollCycleResult:
    """
    Execute one deterministic polling, ingestion, synthesis, liquidity-playbook,
    persistence, audit journaling, Notion sync, and alert evaluation cycle.
    """
    now = reference_time or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    session = detect_active_session(now)
    store = SnapshotStore(state_dir=state_dir)
    tracker = SeenEventTracker(state_dir=state_dir)
    upcoming_store = UpcomingEventsStore(state_dir=state_dir)
    levels_store = MarketLevelsStore(state_dir=state_dir)
    journal = AuditJournal(state_dir=state_dir)

    context = store.load_context()
    seen_ids = tracker.load()
    before_count = context.release_count()
    feed_errors: list[str] = []

    cal = calendar_adapter or LivePublicCalendarAdapter()
    rss = rss_adapter or CentralBankRSSAdapter()
    fred = fred_adapter or FREDAdapter()
    alert_engine = notifier or BriefingAndAlertEngine()
    mkt_levels = levels_engine or MarketLevelsEngine(enable_live_quotes=use_live_feeds)
    notion = notion_sync or NotionJournalSync()

    if use_live_feeds:
        try:
            context, _, seen_ids = cal.poll_live(context=context, seen_ids=seen_ids)
            if cal.last_raw_entries:
                upcoming_events = cal.extract_upcoming_events(
                    cal.last_raw_entries,
                    reference_time=now,
                    limit=4,
                )
                upcoming_store.save(upcoming_events)
        except Exception as exc:
            feed_errors.append(f"CALENDAR_ERROR: {exc}")

        for bank, url in CENTRAL_BANK_RSS_FEEDS.items():
            try:
                xml_data = rss.fetch_xml(url)
                context, _, seen_ids = rss.ingest_xml(
                    bank=bank,
                    xml_content=xml_data,
                    context=context,
                    seen_ids=seen_ids,
                )
            except Exception as exc:
                feed_errors.append(f"RSS_{bank}_ERROR: {exc}")

    if use_live_fred:
        try:
            context, _ = fred.ingest_all(context=context)
        except Exception as exc:
            feed_errors.append(f"FRED_ERROR: {exc}")

    # Offline / initial fallback when no historical releases exist yet
    if context.release_count() == 0:
        fallback = MultiCurrencyCalendarAdapter()
        context, _ = fallback.ingest_calendar_payload(
            fallback.sample_session_feed(reference_time=now),
            context=context,
        )

    new_releases_count = context.release_count() - before_count

    snapshot = SynthesisEngine().build(context, reference_time=now)
    playbooks = mkt_levels.build_all(snapshot)
    levels_store.save(playbooks)

    store.save_context(context)
    changes = store.save_snapshot(snapshot)

    journal.record_cycle(snapshot=snapshot, changes=changes, session=session)
    journal.export_snapshot_csv(snapshot=snapshot, session=session)
    notion_synced_count = notion.sync_changes(
        snapshot=snapshot,
        changes=changes,
        session=session,
        playbooks=playbooks,
    )

    briefing_text = alert_engine.format_briefing(
        snapshot,
        changes=changes,
        session_label=session,
    )

    session_marker = f"SESSION_BRIEFING::{now.strftime('%Y-%m-%d')}::{session}"
    session_briefing_sent = False
    alert_sent = False

    if session in KEY_BRIEFING_SESSIONS and session_marker not in seen_ids:
        seen_ids.add(session_marker)
        session_briefing_sent = True
        if send_alerts:
            maybe_send_killzone_telegram_briefing(snapshot, playbooks, now, state_dir=state_dir)
            alert_engine.send_telegram(briefing_text)

    if changes and send_alerts:
        alert_msg = alert_engine.format_alert_message(snapshot, changes)
        if alert_msg:
            alert_sent = alert_engine.send_telegram(alert_msg)

    tracker.save(seen_ids)

    return PollCycleResult(
        timestamp=now,
        session=session,
        new_releases_count=new_releases_count,
        feed_errors=feed_errors,
        changes=changes,
        session_briefing_sent=session_briefing_sent,
        alert_sent=alert_sent,
        notion_synced_count=notion_synced_count,
        snapshot=snapshot,
        briefing_text=briefing_text,
    )


def run_daemon(
    interval_seconds: int = 300,
    max_cycles: int | None = None,
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = True,
    use_live_fred: bool = False,
    send_alerts: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[PollCycleResult]:
    """
    Run continuous polling cycles at interval_seconds until interrupted
    or max_cycles is reached.
    """
    results: list[PollCycleResult] = []
    cycle = 0

    while max_cycles is None or cycle < max_cycles:
        cycle += 1
        result = run_poll_cycle(
            state_dir=state_dir,
            use_live_feeds=use_live_feeds,
            use_live_fred=use_live_fred,
            send_alerts=send_alerts,
        )
        results.append(result)

        print(
            f"[{result.timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}] "
            f"Cycle #{cycle} | Session={result.session} | "
            f"NewReleases={result.new_releases_count} | "
            f"Changes={len(result.changes)} | "
            f"NotionSynced={result.notion_synced_count} | "
            f"Errors={len(result.feed_errors)}"
        )
        if result.session_briefing_sent or result.changes:
            print(result.briefing_text)
            print("=" * 64)

        if max_cycles is not None and cycle >= max_cycles:
            break
        sleep_fn(interval_seconds)

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="NIFDA AI Autonomous Background Polling Daemon")
    parser.add_argument("--interval", type=int, default=300, help="Polling interval in seconds (default: 300)")
    parser.add_argument("--once", action="store_true", help="Run a single poll cycle and exit")
    parser.add_argument("--max-cycles", type=int, default=None, help="Stop after N cycles")
    parser.add_argument("--offline", action="store_true", help="Disable live HTTP requests and use local/sample state")
    parser.add_argument("--live-fred", action="store_true", help="Also poll FRED API if FRED_API_KEY is set")
    parser.add_argument("--alert", action="store_true", help="Dispatch Telegram alerts on session opens and bias flips")
    parser.add_argument("--state-dir", type=str, default=".nifda_state", help="Directory for persisted JSON state")
    args = parser.parse_args()

    cycles = 1 if args.once else args.max_cycles
    run_daemon(
        interval_seconds=args.interval,
        max_cycles=cycles,
        state_dir=args.state_dir,
        use_live_feeds=not args.offline,
        use_live_fred=args.live_fred,
        send_alerts=args.alert,
    )


if __name__ == "__main__":
    main()