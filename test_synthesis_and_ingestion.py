from datetime import datetime, timedelta, timezone

from ingestion.normalizer import FeedNormalizer
from intelligence.central_bank import CentralBankStanceEngine
from intelligence.synthesis import SynthesisEngine


def main():
    print("===== NIFDA SYNTHESIS, CENTRAL BANK & INGESTION TEST =====")
    print()

    now = datetime(2026, 11, 30, 14, 30, tzinfo=timezone.utc)
    normalizer = FeedNormalizer()

    # 1. Batch ingest structured calendar records (USD strong + fresh beat, EUR weak + fresh miss)
    records = [
        {
            "indicator_id": "CPIAUCSL",
            "actual": 3.5,
            "forecast": 3.2,
            "previous": 3.1,
            "timestamp": (now - timedelta(minutes=20)).isoformat(),
            "source": "BLS",
        },
        {
            "indicator_id": "PAYEMS",
            "actual": 220.0,
            "forecast": 165.0,
            "previous": 160.0,
            "timestamp": (now - timedelta(hours=2)).isoformat(),
            "source": "BLS",
        },
        {
            "indicator_id": "EUR_CPI",
            "actual": 1.7,
            "forecast": 2.2,
            "previous": 2.1,
            "timestamp": (now - timedelta(minutes=15)).isoformat(),
            "source": "Eurostat",
        },
        {
            "indicator_id": "EUR_GDP",
            "actual": -0.2,
            "forecast": 0.2,
            "previous": 0.1,
            "timestamp": (now - timedelta(hours=3)).isoformat(),
            "source": "Eurostat",
        },
    ]

    context, releases = normalizer.ingest_dicts(records)
    assert len(releases) == 4
    assert context.release_count() == 4

    # 2. Central Bank Stance Engine test (Hawkish BoJ statement added to context)
    cb_engine = CentralBankStanceEngine()
    boj_statement = (
        "Governor noted persistent inflation and upside inflation risks, "
        "signaling further tightening as policy remains too accommodative."
    )
    boj_assessment = cb_engine.classify("BOJ", boj_statement)
    assert boj_assessment.stance == "HAWKISH"
    assert boj_assessment.conviction >= 0.75

    context.add_release(cb_engine.to_release("BOJ", boj_statement, timestamp=now - timedelta(minutes=30)))

    # 3. Run Synthesis Engine reconciling structural FX matrix + intraday shocks
    synthesis = SynthesisEngine().build(context, reference_time=now)

    eurusd = synthesis.get("EURUSD")
    assert eurusd is not None
    assert eurusd.final_bias == "BEARISH"
    assert eurusd.alignment == "CONFIRMED"
    assert eurusd.conviction >= 0.90
    assert eurusd.conviction_tier == "HIGH"

    gold = synthesis.get("XAUUSD")
    assert gold is not None
    assert gold.final_bias == "BEARISH"
    assert gold.alignment == "CONFIRMED"
    assert gold.conviction >= 0.85

    top = synthesis.top_convictions(min_conviction=0.75)
    assert any(item.symbol == "EURUSD" for item in top)

    print(f"Ingested Releases: {context.release_count()}")
    print(f"BoJ Statement Stance: {boj_assessment.stance} (conviction {boj_assessment.conviction:.2f})")
    print(f"EURUSD Synthesized: {eurusd.final_bias} | {eurusd.conviction_tier} ({eurusd.conviction:.2f}) | {eurusd.alignment}")
    print(f"XAUUSD Synthesized: {gold.final_bias} | {gold.conviction_tier} ({gold.conviction:.2f}) | {gold.alignment}")
    print("\nAll synthesis, central bank, and ingestion checks passed.")


if __name__ == "__main__":
    main()