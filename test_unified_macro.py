from datetime import datetime, timezone

from intelligence.event import MarketEvent
from intelligence.macro_context import MacroContext
from intelligence.release_analyzer import ReleaseAnalyzer
from intelligence.unified_macro import UnifiedMacroIntelligence


def test_unified_macro_empty():
    """Validate building an immutable intelligence snapshot from empty context."""
    context = MacroContext()
    unified = UnifiedMacroIntelligence.build(context)

    assert unified is not None
    assert isinstance(unified.timestamp, datetime)
    assert unified.snapshot is not None
    assert unified.assessment.regime == "MIXED"
    assert unified.narrative.regime == "MIXED"
    assert unified.biases["USD"].bias == "NEUTRAL"
    assert unified.biases["RISK"].bias == "NEUTRAL"
    print("Empty context build: PASS")


def test_unified_macro_populated():
    """Validate building an intelligence snapshot with release evidence."""
    context = MacroContext()
    event = MarketEvent(
        event_name="US Nonfarm Payrolls",
        category="Employment",
        source="BLS",
        timestamp=datetime.now(timezone.utc),
        actual=180.0,
        forecast=150.0,
        previous=150.0,
        unit="K",
    )
    release = ReleaseAnalyzer().analyze(event, "PAYEMS")
    context.add_release(release)

    unified = UnifiedMacroIntelligence.build(context)

    assert unified.assessment.regime == "REFLATIONARY"
    assert unified.narrative.regime == "REFLATIONARY"
    assert unified.biases["USD"].bias == "BULLISH"
    assert unified.biases["USD"].confidence == "HIGH"
    assert unified.biases["RISK"].bias == "BULLISH"
    assert unified.biases["RISK"].confidence == "MEDIUM"
    assert unified.snapshot.payrolls.direction == "RISING"

    print("Populated context build: PASS")
    print(f"Regime: {unified.assessment.regime}")
    print(f"USD: {unified.biases['USD'].bias} | {unified.biases['USD'].confidence}")
    print(f"RISK: {unified.biases['RISK'].bias} | {unified.biases['RISK'].confidence}")


def main():
    print("===== NIFDA UNIFIED MACRO INTELLIGENCE TEST =====")
    print()
    test_unified_macro_empty()
    test_unified_macro_populated()
    print("\nAll unified macro intelligence checks passed.")


if __name__ == "__main__":
    main()