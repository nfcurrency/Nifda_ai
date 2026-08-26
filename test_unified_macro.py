# test_unified_macro.py

from datetime import datetime
from intelligence.macro_context import MacroContext
from intelligence.unified_macro import UnifiedMacroIntelligence
from intelligence.release_analyzer import ReleaseAnalyzer, MarketEvent


def test_unified_macro_empty():
    """Validates building intelligence snapshot from an empty context."""
    context = MacroContext()
    unified = UnifiedMacroIntelligence.build(context)

    assert unified is not None
    assert isinstance(unified.timestamp, datetime)
    assert unified.snapshot is not None
    assert unified.assessment is not None
    assert unified.narrative is not None
    assert isinstance(unified.biases, list)
    print("✓ UnifiedMacroIntelligence empty context build passed.")


def test_unified_macro_populated():
    """Validates building intelligence snapshot with synthetic release evidence."""
    context = MacroContext()
    analyzer = ReleaseAnalyzer()

    # Add synthetic release event: Strong Nonfarm Payrolls
    event = MarketEvent(
        indicator_id="PAYEMS",
        actual=180.0,
        forecast=150.0,
        previous=150.0,
    )
    result = analyzer.analyze(event)
    context.add_release(result)

    unified = UnifiedMacroIntelligence.build(context)

    assert unified.assessment.regime is not None
    assert len(unified.biases) == 2
    assert any(b.asset == "USD" for b in unified.biases)
    assert any(b.asset == "RISK" for b in unified.biases)

    print("✓ UnifiedMacroIntelligence populated context build passed.")
    print(f"  - Derived Regime: {unified.assessment.regime}")
    print(f"  - Generated Biases: {[(b.asset, b.bias, b.confidence) for b in unified.biases]}")


if __name__ == "__main__":
    print("===== NIFDA UNIFIED MACRO INTELLIGENCE TEST =====")
    print()
    test_unified_macro_empty()
    test_unified_macro_populated()
    print("\nAll UnifiedMacroIntelligence tests passed successfully!")