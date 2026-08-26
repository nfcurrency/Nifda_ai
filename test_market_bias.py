from intelligence.macro_assessment import MacroAssessment
from intelligence.market_bias_engine import MarketBiasEngine


def assessment(
    inflation_bias,
    growth_bias,
    fed_bias,
    regime="MIXED",
):
    return MacroAssessment(
        inflation_score=0.0,
        growth_score=0.0,
        fed_score=0.0,
        inflation_bias=inflation_bias,
        growth_bias=growth_bias,
        fed_bias=fed_bias,
        regime=regime,
        interpretation="Test assessment.",
    )


def main():
    print("===== NIFDA MARKET BIAS TEST =====")
    print()

    engine = MarketBiasEngine()

    cases = [
        (
            "HAWKISH + STRONG GROWTH",
            assessment(
                "POSITIVE",
                "POSITIVE",
                "HAWKISH",
                "REFLATIONARY",
            ),
            "BULLISH",
            "POSITIVE",
        ),
        (
            "HAWKISH + WEAK GROWTH",
            assessment(
                "POSITIVE",
                "NEGATIVE",
                "HAWKISH",
                "STAGFLATIONARY",
            ),
            "BULLISH",
            "NEGATIVE",
        ),
        (
            "DOVISH + WEAK GROWTH",
            assessment(
                "NEGATIVE",
                "NEGATIVE",
                "DOVISH",
                "DISINFLATIONARY_SLOWDOWN",
            ),
            "BEARISH",
            "NEGATIVE",
        ),
        (
            "DOVISH + STRONG GROWTH",
            assessment(
                "NEGATIVE",
                "POSITIVE",
                "DOVISH",
                "GOLDILOCKS",
            ),
            "BEARISH",
            "POSITIVE",
        ),
        (
            "NEUTRAL POLICY",
            assessment(
                "NEUTRAL",
                "NEUTRAL",
                "NEUTRAL",
                "MIXED",
            ),
            "NEUTRAL",
            "NEUTRAL",
        ),
    ]

    for name, macro, expected_usd, expected_risk in cases:

        result = engine.generate(macro)

        usd = result["USD"]
        risk = result["RISK"]

        print(name)
        print("-" * 60)

        print(
            f"USD:  "
            f"{usd.bias} | "
            f"{usd.confidence}"
        )

        print(
            f"RISK: "
            f"{risk.bias} | "
            f"{risk.confidence}"
        )

        print(
            f"USD driver: "
            f"{usd.primary_driver}"
        )

        print(
            f"Risk driver: "
            f"{risk.primary_driver}"
        )

        print()

        assert usd.bias == expected_usd
        assert risk.bias == expected_risk

    print("All market bias checks passed.")


if __name__ == "__main__":
    main()
