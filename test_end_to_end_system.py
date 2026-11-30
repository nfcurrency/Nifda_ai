from datetime import datetime, timedelta, timezone
import shutil
from pathlib import Path

from alerts.notifier import BriefingAndAlertEngine
from ingestion.adapters import MultiCurrencyCalendarAdapter
from intelligence.persistence import SnapshotStore
from intelligence.synthesis import SynthesisEngine
from main import run_pipeline


def main():
    print("===== NIFDA END-TO-END SYSTEM & ALERT TEST =====")
    print()

    test_state_dir = ".nifda_test_state"
    if Path(test_state_dir).exists():
        shutil.rmtree(test_state_dir)

    try:
        t0 = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)

        # 1. First session run (London Open): Strong USD, Weak EUR -> EURUSD BEARISH HIGH
        briefing_1 = run_pipeline(
            state_dir=test_state_dir,
            session_label="LONDON OPEN",
            reference_time=t0,
        )
        assert "NIFDA AI FUNDAMENTAL BRIEFING [LONDON OPEN]" in briefing_1
        assert "EURUSD     : BEARISH | HIGH" in briefing_1
        assert "HIGH_CONVICTION_TRIGGER" in briefing_1

        # 2. Second run (NY Open): Dovish Fed statement + Weak US NFP flips USD -> EURUSD flips BULLISH
        t1 = t0 + timedelta(hours=5)
        store = SnapshotStore(state_dir=test_state_dir)
        ctx = store.load_context()

        adapter = MultiCurrencyCalendarAdapter()
        ctx, _ = adapter.ingest_calendar_payload(
            [
                {
                    "indicator_id": "CPIAUCSL",
                    "actual": 2.3,
                    "forecast": 3.2,
                    "previous": 3.1,
                    "timestamp": (t1 - timedelta(minutes=10)).isoformat(),
                    "source": "BLS",
                },
                {
                    "indicator_id": "PAYEMS",
                    "actual": 75.0,
                    "forecast": 175.0,
                    "previous": 165.0,
                    "timestamp": (t1 - timedelta(minutes=10)).isoformat(),
                    "source": "BLS",
                },
                {
                    "indicator_id": "EUR_CPI",
                    "actual": 2.9,
                    "forecast": 2.2,
                    "previous": 2.1,
                    "timestamp": (t1 - timedelta(minutes=5)).isoformat(),
                    "source": "Eurostat",
                },
                {
                    "indicator_id": "EUR_GDP",
                    "actual": 0.7,
                    "forecast": 0.2,
                    "previous": 0.1,
                    "timestamp": (t1 - timedelta(minutes=5)).isoformat(),
                    "source": "Eurostat",
                },
            ],
            context=ctx,
        )
        store.save_context(ctx)

        snapshot_2 = SynthesisEngine().build(ctx, reference_time=t1)
        changes = store.save_snapshot(snapshot_2)

        flipped_symbols = {c.symbol: c for c in changes if c.change_type == "BIAS_FLIP"}
        assert "EURUSD" in flipped_symbols
        assert flipped_symbols["EURUSD"].previous_bias == "BEARISH"
        assert flipped_symbols["EURUSD"].current_bias == "BULLISH"

        notifier = BriefingAndAlertEngine()
        alert_msg = notifier.format_alert_message(snapshot_2, changes)
        assert alert_msg is not None
        assert "EURUSD flipped BEARISH -> BULLISH" in alert_msg

        print("Run 1 Briefing Verified: PASS")
        print(f"Bias Flips Detected on Run 2: {list(flipped_symbols.keys())}")
        print("\nSample Alert Output:")
        print("-" * 64)
        print(alert_msg)
        print("-" * 64)
        print("\nAll end-to-end system and alert checks passed.")

    finally:
        if Path(test_state_dir).exists():
            shutil.rmtree(test_state_dir)


if __name__ == "__main__":
    main()