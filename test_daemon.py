from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from alerts.notifier import BriefingAndAlertEngine
from daemon import detect_active_session, run_daemon, run_poll_cycle
from ingestion.live_feeds import CentralBankRSSAdapter, LivePublicCalendarAdapter


class FakeCalendarAdapter(LivePublicCalendarAdapter):
    def __init__(self, payloads: list[list[dict]]):
        super().__init__()
        self.payloads = list(payloads)
        self.call_idx = 0

    def fetch_raw_entries(self) -> list[dict]:
        idx = min(self.call_idx, len(self.payloads) - 1)
        self.call_idx += 1
        return self.payloads[idx]


class FaultyRSSAdapter(CentralBankRSSAdapter):
    def fetch_xml(self, url: str) -> str:
        raise ConnectionError("Simulated transient RSS network timeout")


class RecordingNotifier(BriefingAndAlertEngine):
    def __init__(self):
        super().__init__(bot_token="test_token", chat_id="test_chat")
        self.sent_messages: list[str] = []

    def send_telegram(self, message: str) -> bool:
        self.sent_messages.append(message)
        return True


def main():
    print("===== NIFDA BACKGROUND DAEMON & SESSION SCHEDULER TEST =====")
    print()

    # 1. Verify UTC session boundary classification
    assert detect_active_session(datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)) == "ASIAN"
    assert detect_active_session(datetime(2026, 11, 30, 7, 30, tzinfo=timezone.utc)) == "LONDON_PRE_OPEN"
    assert detect_active_session(datetime(2026, 11, 30, 8, 15, tzinfo=timezone.utc)) == "LONDON"
    assert detect_active_session(datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)) == "LONDON_NY_OVERLAP"
    assert detect_active_session(datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)) == "NEW_YORK"
    assert detect_active_session(datetime(2026, 11, 30, 22, 0, tzinfo=timezone.utc)) == "OFF_HOURS"

    test_dir = ".nifda_daemon_test"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    try:
        t0 = datetime(2026, 11, 30, 8, 5, tzinfo=timezone.utc)  # LONDON session open
        batch_1 = [
            {
                "title": "CPI y/y",
                "country": "USD",
                "date": (t0 - timedelta(minutes=10)).isoformat(),
                "forecast": "3.1%",
                "previous": "3.1%",
                "actual": "3.5%",
            },
            {
                "title": "CPI y/y",
                "country": "EUR",
                "date": (t0 - timedelta(minutes=10)).isoformat(),
                "forecast": "2.2%",
                "previous": "2.1%",
                "actual": "1.7%",
            },
        ]
        batch_2 = [
            {
                "title": "Non-Farm Employment Change",
                "country": "USD",
                "date": (t0 + timedelta(minutes=5)).isoformat(),
                "forecast": "180K",
                "previous": "175K",
                "actual": "60K",
            },
            {
                "title": "CPI y/y",
                "country": "USD",
                "date": (t0 + timedelta(minutes=5)).isoformat(),
                "forecast": "3.2%",
                "previous": "3.5%",
                "actual": "2.1%",
            },
            {
                "title": "GDP q/q",
                "country": "EUR",
                "date": (t0 + timedelta(minutes=5)).isoformat(),
                "forecast": "0.2%",
                "previous": "0.1%",
                "actual": "0.8%",
            },
        ]

        fake_cal = FakeCalendarAdapter([batch_1, batch_1, batch_2])
        faulty_rss = FaultyRSSAdapter()
        recorder = RecordingNotifier()

        # Cycle 1: Ingests batch_1, survives RSS errors, sends 1st LONDON briefing
        r1 = run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            send_alerts=True,
            calendar_adapter=fake_cal,
            rss_adapter=faulty_rss,
            notifier=recorder,
            reference_time=t0,
        )
        assert r1.session == "LONDON"
        assert r1.new_releases_count == 2
        assert len(r1.feed_errors) == 4  # 4 RSS feeds failed gracefully without crashing
        assert r1.session_briefing_sent is True
        assert r1.snapshot.get("EURUSD").final_bias == "BEARISH"

        # Cycle 2 (5 min later, same batch_1): 0 duplicates, no duplicate LONDON briefing
        r2 = run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            send_alerts=True,
            calendar_adapter=fake_cal,
            rss_adapter=faulty_rss,
            notifier=recorder,
            reference_time=t0 + timedelta(minutes=5),
        )
        assert r2.new_releases_count == 0
        assert r2.session_briefing_sent is False
        assert len(r2.changes) == 0

        # Cycle 3 (10 min later, batch_2 arrives): EURUSD flips BEARISH -> BULLISH + triggers alert
        r3 = run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            send_alerts=True,
            calendar_adapter=fake_cal,
            rss_adapter=faulty_rss,
            notifier=recorder,
            reference_time=t0 + timedelta(minutes=10),
        )
        assert r3.new_releases_count == 3
        assert r3.alert_sent is True
        flipped = [c for c in r3.changes if c.symbol == "EURUSD" and c.change_type == "BIAS_FLIP"]
        assert len(flipped) == 1
        assert flipped[0].current_bias == "BULLISH"

        # Bounded daemon runner smoke test (2 cycles, zero sleep)
        loop_results = run_daemon(
            interval_seconds=1,
            max_cycles=2,
            state_dir=test_dir,
            use_live_feeds=False,
            sleep_fn=lambda _: None,
        )
        assert len(loop_results) == 2

        print("UTC session boundary checks: PASS")
        print(f"Cycle 1 resilient error handling (caught {len(r1.feed_errors)} RSS timeouts): PASS")
        print(f"Cycle 2 duplicate suppression: PASS")
        print(f"Cycle 3 bias-flip alert trigger (EURUSD -> {flipped[0].current_bias}): PASS")
        print("\nAll background daemon and session scheduler checks passed.")

    finally:
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)


if __name__ == "__main__":
    main()