from datetime import datetime, timedelta, timezone

from intelligence.event import MarketEvent
from intelligence.event_shock import EventShockEngine
from intelligence.macro_context import MacroContext
from intelligence.release_analyzer import ReleaseAnalyzer


def make_event(
    name: str,
    category: str,
    source: str,
    ts: datetime,
    actual: float,
    forecast: float,
    unit: str = "%",
) -> MarketEvent:
    return MarketEvent(
        event_name=name,
        category=category,
        source=source,
        timestamp=ts,
        actual=actual,
        forecast=forecast,
        previous=forecast,
        unit=unit,
    )


def main():
    print("===== NIFDA FAST EVENT-SHOCK ENGINE TEST =====")
    print()

    analyzer = ReleaseAnalyzer()
    engine = EventShockEngine()
    now = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)

    # 1. Acute fresh USD CPI beat 15 minutes ago -> EXTREME BULLISH shock
    context = MacroContext()
    hot_cpi = analyzer.analyze(
        make_event("US CPI YoY", "Inflation", "BLS", now - timedelta(minutes=15), 3.6, 3.2),
        "CPIAUCSL",
    )
    context.add_release(hot_cpi)

    usd_fresh = engine.evaluate_currency(context, "USD", reference_time=now)
    assert usd_fresh.net_direction == "BULLISH"
    assert usd_fresh.severity == "EXTREME"
    assert usd_fresh.net_intensity == 1.0
    assert usd_fresh.reconciliation == "ALIGNED"
    assert usd_fresh.dominant_event == "US CPI YoY"

    # 2. Time decay check: 3 hours later, intensity decays monotonically
    usd_later = engine.evaluate_currency(
        context,
        "USD",
        reference_time=now + timedelta(hours=3),
    )
    assert usd_later.net_direction == "BULLISH"
    assert 0.0 < usd_later.net_intensity < usd_fresh.net_intensity

    # 3. Window expiration check: 7 hours later (> 6h window), shock clears
    usd_expired = engine.evaluate_currency(
        context,
        "USD",
        reference_time=now + timedelta(hours=7),
    )
    assert usd_expired.net_direction == "NEUTRAL"
    assert usd_expired.net_intensity == 0.0
    assert usd_expired.severity == "NONE"
    assert usd_expired.reconciliation == "NO_ACTIVE_SHOCK"

    # 4. Counter-trend shock detection:
    # Structural EUR is BULLISH (strong GDP + ECB hike 12h ago), fresh EUR CPI misses 10m ago
    eur_context = MacroContext()
    eur_context.add_release(
        analyzer.analyze(
            make_event("Eurozone GDP", "Growth", "Eurostat", now - timedelta(hours=12), 0.8, 0.2),
            "EUR_GDP",
        )
    )
    eur_context.add_release(
        analyzer.analyze(
            make_event("ECB Main Refinancing Rate", "Monetary Policy", "ECB", now - timedelta(hours=12), 4.25, 4.00),
            "ECB_RATE",
        )
    )
    eur_context.add_release(
        analyzer.analyze(
            make_event("Eurozone CPI", "Inflation", "Eurostat", now - timedelta(minutes=10), 1.6, 2.2),
            "EUR_CPI",
        )
    )

    eur_shock = engine.evaluate_currency(eur_context, "EUR", reference_time=now)
    assert eur_shock.structural_direction == "BULLISH"
    assert eur_shock.net_direction == "BEARISH"
    assert eur_shock.severity == "EXTREME"
    assert eur_shock.reconciliation == "COUNTER_TREND_SHOCK"

    print(f"Fresh USD CPI Shock: {usd_fresh.net_direction} | {usd_fresh.severity} ({usd_fresh.net_intensity})")
    print(f"Decayed USD Shock (+3h): {usd_later.net_direction} | {usd_later.severity} ({usd_later.net_intensity})")
    print(f"Expired USD Shock (+7h): {usd_expired.net_direction} | {usd_expired.severity}")
    print(f"EUR Counter-Trend Shock: Structural={eur_shock.structural_direction}, Shock={eur_shock.net_direction} -> {eur_shock.reconciliation}")
    print("\nAll fast event-shock engine checks passed.")


if __name__ == "__main__":
    main()