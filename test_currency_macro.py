from datetime import datetime, timezone

from intelligence.currency_macro import CurrencyMacroEngine
from intelligence.event import MarketEvent
from intelligence.macro_context import MacroContext
from intelligence.release_analyzer import ReleaseAnalyzer


def make_event(name: str, category: str, source: str, actual: float, forecast: float, unit: str = "%") -> MarketEvent:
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


def main():
    print("===== NIFDA CURRENCY MACRO INTELLIGENCE TEST =====")
    print()

    analyzer = ReleaseAnalyzer()
    context = MacroContext()

    # 1. Strong USD data (Hot CPI + Strong NFP -> HAWKISH + POSITIVE growth -> BULLISH | HIGH)
    context.add_release(
        analyzer.analyze(make_event("US CPI", "Inflation", "BLS", 3.5, 3.2), "CPIAUCSL")
    )
    context.add_release(
        analyzer.analyze(make_event("US NFP", "Employment", "BLS", 210.0, 160.0, "K"), "PAYEMS")
    )

    # 2. Weak EUR data (Soft CPI + Weak GDP -> DOVISH + NEGATIVE growth -> BEARISH | HIGH)
    context.add_release(
        analyzer.analyze(make_event("Eurozone CPI", "Inflation", "Eurostat", 1.8, 2.2), "EUR_CPI")
    )
    context.add_release(
        analyzer.analyze(make_event("Eurozone GDP", "Growth", "Eurostat", -0.2, 0.2), "EUR_GDP")
    )

    # 3. Hawkish JPY surprise (Hot Core CPI -> HAWKISH -> BULLISH | MEDIUM)
    context.add_release(
        analyzer.analyze(make_event("Japan Core CPI", "Inflation", "MIC", 2.9, 2.5), "JPY_CPI")
    )

    # GBP intentionally left empty -> NEUTRAL | LOW
    engine = CurrencyMacroEngine()
    profiles = engine.evaluate_all(context)

    for code, profile in profiles.items():
        print(
            f"{code}: {profile.direction:<7} | {profile.confidence:<6} | "
            f"Strength: {profile.strength_score:>6.2f} | Regime: {profile.assessment.regime}"
        )

    assert profiles["USD"].direction == "BULLISH"
    assert profiles["USD"].confidence == "HIGH"
    assert profiles["USD"].strength_score > 0

    assert profiles["EUR"].direction == "BEARISH"
    assert profiles["EUR"].confidence == "HIGH"
    assert profiles["EUR"].strength_score < 0

    assert profiles["JPY"].direction == "BULLISH"
    assert profiles["JPY"].confidence == "MEDIUM"
    assert profiles["JPY"].strength_score > 0

    assert profiles["GBP"].direction == "NEUTRAL"
    assert profiles["GBP"].confidence == "LOW"
    assert profiles["GBP"].strength_score == 0.0

    # Relative ranking check: USD > JPY > GBP > EUR
    assert profiles["USD"].strength_score > profiles["JPY"].strength_score > profiles["GBP"].strength_score > profiles["EUR"].strength_score

    print("\nAll currency macro intelligence checks passed.")


if __name__ == "__main__":
    main()