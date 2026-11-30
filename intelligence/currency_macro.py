from dataclasses import dataclass

from intelligence.macro_assessment import MacroAssessment, MacroAssessmentEngine
from intelligence.macro_context import MacroContext


SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP", "JPY")


@dataclass(frozen=True)
class CurrencyMacroProfile:
    """
    Standardized macroeconomic profile and directional strength
    assessment for a single currency.
    """

    currency: str
    release_count: int
    assessment: MacroAssessment
    direction: str          # BULLISH | BEARISH | NEUTRAL
    confidence: str         # HIGH | MEDIUM | LOW
    strength_score: float   # Signed composite score for relative FX comparison
    primary_driver: str
    interpretation: str


class CurrencyMacroEngine:
    """
    Evaluates currency-specific macroeconomic intelligence from a shared
    or scoped MacroContext.
    """

    def __init__(self, assessment_engine: MacroAssessmentEngine | None = None):
        self.assessment_engine = assessment_engine or MacroAssessmentEngine()

    def evaluate_currency(
        self,
        context: MacroContext,
        currency: str,
    ) -> CurrencyMacroProfile:
        code = currency.upper()
        scoped_context = context.context_for_currency(code)
        assessment = self.assessment_engine.assess(scoped_context)

        direction, confidence, primary_driver = self._derive_bias(code, assessment)
        strength_score = self._compute_strength_score(assessment)

        interpretation = (
            f"{code} fundamental bias is {direction} ({confidence} confidence) "
            f"under a {assessment.regime} regime. {primary_driver}."
        )

        return CurrencyMacroProfile(
            currency=code,
            release_count=scoped_context.release_count(),
            assessment=assessment,
            direction=direction,
            confidence=confidence,
            strength_score=strength_score,
            primary_driver=primary_driver,
            interpretation=interpretation,
        )

    def evaluate_all(
        self,
        context: MacroContext,
        currencies: tuple[str, ...] = SUPPORTED_CURRENCIES,
    ) -> dict[str, CurrencyMacroProfile]:
        return {
            code.upper(): self.evaluate_currency(context, code)
            for code in currencies
        }

    @staticmethod
    def _derive_bias(
        currency: str,
        assessment: MacroAssessment,
    ) -> tuple[str, str, str]:
        if assessment.fed_bias == "HAWKISH":
            if assessment.growth_bias == "POSITIVE":
                return (
                    "BULLISH",
                    "HIGH",
                    f"Hawkish {currency} central bank policy backed by positive growth",
                )
            return (
                "BULLISH",
                "MEDIUM",
                f"Hawkish {currency} central bank policy despite mixed or weak growth",
            )

        if assessment.fed_bias == "DOVISH":
            if assessment.growth_bias == "NEGATIVE":
                return (
                    "BEARISH",
                    "HIGH",
                    f"Dovish {currency} central bank policy compounded by weak growth",
                )
            return (
                "BEARISH",
                "MEDIUM",
                f"Dovish {currency} central bank policy with mixed or resilient growth",
            )

        return (
            "NEUTRAL",
            "LOW",
            f"No clear {currency} central bank policy direction",
        )

    @staticmethod
    def _compute_strength_score(assessment: MacroAssessment) -> float:
        """
        Compute a signed composite currency strength score:
        - Policy bias carries 1.0x weight (primary FX driver)
        - Growth carries 0.5x weight (secondary FX driver)
        - Inflation carries 0.25x weight (marginal policy pressure)
        """
        raw = (
            assessment.fed_score
            + (0.5 * assessment.growth_score)
            + (0.25 * assessment.inflation_score)
        )
        return round(raw, 2)