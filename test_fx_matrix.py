from datetime import datetime, timezone

from intelligence.event import MarketEvent
from intelligence.fx_matrix import FXMatrixEngine
from intelligence.macro_context import MacroContext
from intelligence.release_analyzer import ReleaseAnalyzer


def make_event(
    name: str,
    category: str,
    source: str,
    actual: float,
    forecast: float,
    unit: str = "%",
) -> MarketEvent:
    return MarketEvent(
        event_name=name,
        category=category,
        source=source,
        timestamp=datetime.now(timezone.utc),
        actual=actual,
        forecast=forecast,
        previous=forecast,
        unit=unit,
    )


def test_divergent_fx_and_cross_assets():
    analyzer = ReleaseAnalyzer()
    context = MacroContext()

    # Strong USD (Reflationary + Hawkish Fed)
    context.add_release(
        analyzer.analyze(make_event("US CPI", "Inflation", "BLS", 3.5, 3.2), "CPIAUCSL")
    )
    context.add_release(
        analyzer.analyze(make_event("US NFP", "Employment", "BLS", 210.0, 160.0, "K"), "PAYEMS")
    )

    # Weak EUR (Disinflationary slowdown + Dovish ECB)
    context.add_release(
        analyzer.analyze(make_event("Eurozone CPI", "Inflation", "Eurostat", 1.8, 2.2), "EUR_CPI")
    )
    context.add_release(
        analyzer.analyze(make_event("Eurozone GDP", "Growth", "Eurostat", -0.2, 0.2), "EUR_GDP")
    )

    # Moderately hawkish JPY
    context.add_release(
        analyzer.analyze(make_event("Japan Core CPI", "Inflation", "MIC", 2.9, 2.5), "JPY_CPI")
    )

    # GBP left with no releases -> NEUTRAL

    matrix = FXMatrixEngine().build(context)

    print("CURRENCY RANKING")
    print("-" * 60)
    for profile in matrix.ranked_currencies():
        print(
            f"{profile.currency}: {profile.direction:<7} | {profile.confidence:<6} | "
            f"Score: {profile.strength_score:>+6.2f}"
        )

    print("\nFX PAIRS & CROSS-ASSETS")
    print("-" * 60)
    for symbol in ("EURUSD", "GBPUSD", "USDJPY", "EURJPY", "GBPJPY", "EURGBP", "XAUUSD", "US_EQUITIES"):
        item = matrix.get_bias(symbol)
        assert item is not None
        print(
            f"{item.symbol:<11} | {item.bias:<7} | {item.confidence:<6} | "
            f"Spread: {item.strength_spread:>+6.2f} | {item.primary_driver}"
        )

    assert matrix.strongest_currency == "USD"
    assert matrix.weakest_currency == "EUR"

    # True divergence: weak EUR vs strong USD -> BEARISH | HIGH
    eurusd = matrix.get_bias("EURUSD")
    assert eurusd.bias == "BEARISH"
    assert eurusd.confidence == "HIGH"

    # One-sided driver: neutral GBP vs strong USD -> BEARISH | MEDIUM
    gbpusd = matrix.get_bias("GBPUSD")
    assert gbpusd.bias == "BEARISH"
    assert gbpusd.confidence == "MEDIUM"

    # Aligned bullish currencies (USD > JPY) -> BULLISH | LOW
    usdjpy = matrix.get_bias("USDJPY")
    assert usdjpy.bias == "BULLISH"
    assert usdjpy.confidence == "LOW"

    # True divergence: weak EUR vs hawkish JPY -> BEARISH | HIGH
    eurjpy = matrix.get_bias("EURJPY")
    assert eurjpy.bias == "BEARISH"
    assert eurjpy.confidence == "HIGH"

    # Gold under hawkish Fed + strong growth -> BEARISH | HIGH
    gold = matrix.get_bias("XAUUSD")
    assert gold.bias == "BEARISH"
    assert gold.confidence == "HIGH"

    # US Equities under reflationary growth -> BULLISH | MEDIUM
    equities = matrix.get_bias("US_EQUITIES")
    assert equities.bias == "BULLISH"
    assert equities.confidence == "MEDIUM"

    high_conv = {item.symbol for item in matrix.high_conviction_signals()}
    assert {"EURUSD", "EURJPY", "XAUUSD"}.issubset(high_conv)


def test_gold_stagflation_and_dovish_regimes():
    analyzer = ReleaseAnalyzer()

    # 1. Stagflation (Hot US CPI + Weak US NFP) -> Gold NEUTRAL | LOW
    stag_context = MacroContext()
    stag_context.add_release(
        analyzer.analyze(make_event("US CPI", "Inflation", "BLS", 3.8, 3.2), "CPIAUCSL")
    )
    stag_context.add_release(
        analyzer.analyze(make_event("US NFP", "Employment", "BLS", 90.0, 175.0, "K"), "PAYEMS")
    )
    stag_matrix = FXMatrixEngine().build(stag_context)
    gold_stag = stag_matrix.get_bias("XAUUSD")
    assert gold_stag.bias == "NEUTRAL"
    assert gold_stag.confidence == "LOW"

    # 2. Dovish Fed + Weak Growth -> Gold BULLISH | HIGH
    dovish_context = MacroContext()
    dovish_context.add_release(
        analyzer.analyze(make_event("US CPI", "Inflation", "BLS", 2.1, 2.5), "CPIAUCSL")
    )
    dovish_context.add_release(
        analyzer.analyze(make_event("US NFP", "Employment", "BLS", 100.0, 170.0, "K"), "PAYEMS")
    )
    dovish_matrix = FXMatrixEngine().build(dovish_context)
    gold_dovish = dovish_matrix.get_bias("XAUUSD")
    assert gold_dovish.bias == "BULLISH"
    assert gold_dovish.confidence == "HIGH"

    print("\nGold stagflation and dovish regime checks: PASS")


def main():
    print("===== NIFDA FX & CROSS-ASSET MATRIX TEST =====")
    print()
    test_divergent_fx_and_cross_assets()
    test_gold_stagflation_and_dovish_regimes()
    print("\nAll FX & cross-asset matrix checks passed.")


if __name__ == "__main__":
    main()