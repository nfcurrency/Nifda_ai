import argparse
from datetime import datetime, timezone

from alerts.notifier import BriefingAndAlertEngine
from ingestion.adapters import FREDAdapter, MultiCurrencyCalendarAdapter
from intelligence.central_bank import CentralBankStanceEngine
from intelligence.persistence import SnapshotStore
from intelligence.synthesis import SynthesisEngine


def run_pipeline(
    use_live_fred: bool = False,
    calendar_file: str | None = None,
    cb_bank: str | None = None,
    cb_statement: str | None = None,
    state_dir: str = ".nifda_state",
    session_label: str = "LONDON / NEW YORK",
    send_alerts: bool = False,
    reference_time: datetime | None = None,
) -> str:
    now = reference_time or datetime.now(timezone.utc)
    store = SnapshotStore(state_dir=state_dir)
    context = store.load_context()

    # 1. Ingest live FRED data if requested and FRED_API_KEY is set
    if use_live_fred:
        fred = FREDAdapter()
        context, _ = fred.ingest_all(context=context)

    # 2. Ingest multi-currency calendar file or deterministic session feed
    calendar = MultiCurrencyCalendarAdapter()
    if calendar_file:
        context, _ = calendar.load_json_file(calendar_file, context=context)
    elif context.release_count() == 0:
        context, _ = calendar.ingest_calendar_payload(
            calendar.sample_session_feed(reference_time=now),
            context=context,
        )

    # 3. Optional central bank policy statement ingestion
    if cb_bank and cb_statement:
        cb_release = CentralBankStanceEngine().to_release(
            cb_bank,
            cb_statement,
            timestamp=now,
        )
        context.add_release(cb_release)

    # 4. Synthesize structural macro + FX matrix + intraday shocks
    snapshot = SynthesisEngine().build(context, reference_time=now)

    # 5. Persist state & detect bias flips / high-conviction triggers
    store.save_context(context)
    changes = store.save_snapshot(snapshot)

    # 6. Format briefing & optionally dispatch Telegram alert
    notifier = BriefingAndAlertEngine()
    briefing = notifier.format_briefing(
        snapshot,
        changes=changes,
        session_label=session_label,
    )

    if send_alerts and changes:
        alert_text = notifier.format_alert_message(snapshot, changes)
        if alert_text:
            notifier.send_telegram(alert_text)

    return briefing


def main() -> None:
    parser = argparse.ArgumentParser(description="NIFDA AI Fundamental Intelligence Engine")
    parser.add_argument("--live-fred", action="store_true", help="Fetch live US series from FRED_API_KEY")
    parser.add_argument("--calendar-file", type=str, default=None, help="Path to JSON economic calendar file")
    parser.add_argument("--cb-bank", type=str, default=None, help="Central bank code (FED, ECB, BOE, BOJ)")
    parser.add_argument("--cb-statement", type=str, default=None, help="Central bank policy text to classify")
    parser.add_argument("--session", type=str, default="LONDON / NEW YORK", help="Trading session label")
    parser.add_argument("--alert", action="store_true", help="Send Telegram alert on bias flips")
    args = parser.parse_args()

    output = run_pipeline(
        use_live_fred=args.live_fred,
        calendar_file=args.calendar_file,
        cb_bank=args.cb_bank,
        cb_statement=args.cb_statement,
        session_label=args.session,
        send_alerts=args.alert,
    )
    print(output)


if __name__ == "__main__":
    main()