from datetime import datetime, timedelta, timezone

from intelligence.event import MarketEvent
from intelligence.fx_matrix import FXMatrixEngine
from intelligence.macro_context import MacroContext
from intelligence.macro_scorer import MacroScorer
from intelligence.release_analyzer import ReleaseAnalyzer


def main():
    print("===== NIFDA OBSERVATION REVISION DEDUPLICATION TEST =====")
    print()

    analyzer = ReleaseAnalyzer()
    context = MacroContext()
    base_time = datetime.now(timezone.utc) - timedelta(hours=2)

    # 1. Initial weak NFP release (Actual 100K vs Forecast 180K -> Negative/Dovish)
    initial_nfp = MarketEvent(
        event_name="US Nonfarm Payrolls (Initial)",
        category="Employment",
        source="BLS",
        timestamp=base_time,
        actual=100.0,
        forecast=180.0,
        previous=175.0,
        unit="K",
    )
    context.add_release(analyzer.analyze(initial_nfp, "PAYEMS"))

    scorer = MacroScorer()
    initial_scores = scorer.score(context)
    assert initial_scores["growth_bias"] == "NEGATIVE"
    assert initial_scores["fed_bias"] == "DOVISH"

    # 2. Revised / updated strong NFP release (Actual 240K vs Forecast 180K -> Positive/Hawkish)
    revised_nfp = MarketEvent(
        event_name="US Nonfarm Payrolls (Revised)",
        category="Employment",
        source="BLS",
        timestamp=base_time + timedelta(hours=1),
        actual=240.0,
        forecast=180.0,
        previous=175.0,
        unit="K",
    )
    context.add_release(analyzer.analyze(revised_nfp, "PAYEMS"))

    # Append-only history must retain both records
    assert context.release_count() == 2
    assert len(context.releases_by_indicator("PAYEMS")) == 2

    # Active resolution must return only the latest observation
    active = context.active_releases()
    assert len(active) == 1
    assert active[0].actual == 240.0

    # Scorer must reflect only the revised release (no cancellation/double-counting)
    revised_scores = scorer.score(context)
    assert revised_scores["growth_bias"] == "POSITIVE"
    assert revised_scores["fed_bias"] == "HAWKISH"
    assert revised_scores["growth_score"] > 0
    assert revised_scores["fed_score"] > 0

    # 3. Same-timestamp tie-breaker: later appended revision wins
    same_ts_override = MarketEvent(
        event_name="US Nonfarm Payrolls (Final Revision)",
        category="Employment",
        source="BLS",
        timestamp=base_time + timedelta(hours=1),
        actual=260.0,
        forecast=180.0,
        previous=175.0,
        unit="K",
    )
    context.add_release(analyzer.analyze(same_ts_override, "PAYEMS"))
    assert context.release_count() == 3
    assert context.active_releases()[0].actual == 260.0

    # FX Matrix automatically inherits deduplicated context
    matrix = FXMatrixEngine().build(context)
    assert matrix.currency_profiles["USD"].direction == "BULLISH"

    print(f"Total historical releases (append-only): {context.release_count()}")
    print(f"Active resolved releases: {len(context.active_releases())}")
    print(f"Resolved PAYEMS actual: {context.active_releases()[0].actual}")
    print(f"USD bias post-revision: {matrix.currency_profiles['USD'].direction}")
    print("\nAll observation revision deduplication checks passed.")


if __name__ == "__main__":
    main()