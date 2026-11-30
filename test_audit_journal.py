import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from daemon import run_poll_cycle
from ingestion.live_feeds import CentralBankRSSAdapter, LivePublicCalendarAdapter
from intelligence.audit_journal import AuditJournal


class StaticCalendar(LivePublicCalendarAdapter):
    def __init__(self, payloads: list[list[dict]]):
        super().__init__()
        self.payloads = list(payloads)
        self.idx = 0

    def fetch_raw_entries(self) -> list[dict]:
        current = self.payloads[min(self.idx, len(self.payloads) - 1)]
        self.idx += 1
        return current


class QuietRSS(CentralBankRSSAdapter):
    def fetch_xml(self, url: str) -> str:
        return "<rss><channel></channel></rss>"


def main():
    print("===== NIFDA SIGNAL AUDIT CSV JOURNAL TEST =====")
    print()

    test_dir = ".nifda_audit_test"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    try:
        t0 = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)
        batch_1 = [
            {
                "title": "CPI y/y",
                "country": "USD",
                "date": (t0 - timedelta(minutes=10)).isoformat(),
                "forecast": "3.1%",
                "previous": "3.1%",
                "actual": "3.6%",
            },
            {
                "title": "CPI y/y",
                "country": "EUR",
                "date": (t0 - timedelta(minutes=10)).isoformat(),
                "forecast": "2.2%",
                "previous": "2.1%",
                "actual": "1.6%",
            },
        ]
        batch_2 = [
            {
                "title": "Non-Farm Employment Change",
                "country": "USD",
                "date": (t0 + timedelta(minutes=10)).isoformat(),
                "forecast": "180K",
                "previous": "175K",
                "actual": "55K",
            },
            {
                "title": "CPI y/y",
                "country": "USD",
                "date": (t0 + timedelta(minutes=10)).isoformat(),
                "forecast": "3.2%",
                "previous": "3.6%",
                "actual": "2.0%",
            },
            {
                "title": "GDP q/q",
                "country": "EUR",
                "date": (t0 + timedelta(minutes=10)).isoformat(),
                "forecast": "0.2%",
                "previous": "0.1%",
                "actual": "0.9%",
            },
        ]

        cal = StaticCalendar([batch_1, batch_1, batch_2])
        rss = QuietRSS()

        # Cycle 1: Initial high-conviction triggers written to CSV
        run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            calendar_adapter=cal,
            rss_adapter=rss,
            reference_time=t0,
        )

        journal = AuditJournal(state_dir=test_dir)
        entries_after_1 = journal.read_entries()
        assert len(entries_after_1) >= 1
        assert any(row["symbol"] == "EURUSD" and row["bias"] == "BEARISH" for row in entries_after_1)

        # Cycle 2: No new data -> no duplicate CSV rows appended
        run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            calendar_adapter=cal,
            rss_adapter=rss,
            reference_time=t0 + timedelta(minutes=5),
        )
        entries_after_2 = journal.read_entries()
        assert len(entries_after_2) == len(entries_after_1)

        # Cycle 3: Bias flip -> BIAS_FLIP row appended to CSV
        run_poll_cycle(
            state_dir=test_dir,
            use_live_feeds=True,
            calendar_adapter=cal,
            rss_adapter=rss,
            reference_time=t0 + timedelta(minutes=10),
        )
        entries_after_3 = journal.read_entries()
        assert len(entries_after_3) > len(entries_after_2)
        flips = [
            row
            for row in entries_after_3
            if row["symbol"] == "EURUSD" and row["event_category"] == "BIAS_FLIP"
        ]
        assert len(flips) == 1
        assert flips[0]["previous_bias"] == "BEARISH"
        assert flips[0]["bias"] == "BULLISH"

        # Verify full desk snapshot CSV export
        matrix_csv = Path(test_dir) / "latest_desk_matrix.csv"
        assert matrix_csv.exists()
        with matrix_csv.open("r", encoding="utf-8") as handle:
            matrix_rows = list(csv.DictReader(handle))
        assert len(matrix_rows) == 8  # 6 FX pairs + XAUUSD + US_EQUITIES

        print(f"Audit journal rows logged: {len(entries_after_3)}")
        print(f"Duplicate cycle suppression: PASS")
        print(f"EURUSD BIAS_FLIP logged ({flips[0]['previous_bias']} -> {flips[0]['bias']}): PASS")
        print(f"Full desk snapshot CSV rows: {len(matrix_rows)}")
        print("\nAll signal audit CSV journal checks passed.")

    finally:
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)


if __name__ == "__main__":
    main()