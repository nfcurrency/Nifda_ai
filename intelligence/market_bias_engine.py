from intelligence.macro_assessment import MacroAssessment
from intelligence.market_bias import MarketBias


class MarketBiasEngine:
    """
    Converts macroeconomic conditions into broad market biases.

    This engine does not generate trade entries, stop losses,
    take profits, or execution signals.

    It only answers:

        "Given the macro environment, what is the directional
        fundamental bias of the market?"
    """

    def generate(
        self,
        assessment: MacroAssessment,
    ) -> dict[str, MarketBias]:

        usd = self._usd_bias(assessment)
        risk = self._risk_bias(assessment)

        return {
            "USD": usd,
            "RISK": risk,
        }

    @staticmethod
    def _usd_bias(
        assessment: MacroAssessment,
    ) -> MarketBias:

        if assessment.fed_bias == "HAWKISH":

            if assessment.growth_bias == "POSITIVE":
                confidence = "HIGH"
                secondary_driver = "Strong growth"

            else:
                confidence = "MEDIUM"
                secondary_driver = "Growth conditions are weak or mixed"

            return MarketBias(
                asset="USD",
                bias="BULLISH",
                confidence=confidence,
                primary_driver="Hawkish Federal Reserve policy",
                secondary_driver=secondary_driver,
                interpretation=(
                    "The macro environment favors USD strength "
                    "because monetary policy is restrictive."
                ),
            )

        if assessment.fed_bias == "DOVISH":

            if assessment.growth_bias == "NEGATIVE":
                confidence = "HIGH"
                secondary_driver = "Weak growth"

            else:
                confidence = "MEDIUM"
                secondary_driver = "Growth conditions are strong or mixed"

            return MarketBias(
                asset="USD",
                bias="BEARISH",
                confidence=confidence,
                primary_driver="Dovish Federal Reserve policy",
                secondary_driver=secondary_driver,
                interpretation=(
                    "The macro environment favors USD weakness "
                    "because monetary policy is accommodative."
                ),
            )

        return MarketBias(
            asset="USD",
            bias="NEUTRAL",
            confidence="LOW",
            primary_driver="No clear Federal Reserve policy direction",
            secondary_driver="Mixed macro conditions",
            interpretation=(
                "The macro environment does not provide "
                "a strong directional USD signal."
            ),
        )

    @staticmethod
    def _risk_bias(
        assessment: MacroAssessment,
    ) -> MarketBias:

        if (
            assessment.growth_bias == "POSITIVE"
            and assessment.inflation_bias == "NEGATIVE"
        ):
            return MarketBias(
                asset="RISK",
                bias="POSITIVE",
                confidence="HIGH",
                primary_driver="Strong growth with easing inflation",
                secondary_driver="Favorable macro conditions",
                interpretation=(
                    "The macro environment is relatively "
                    "supportive of risk-sensitive assets."
                ),
            )

        if (
            assessment.growth_bias == "NEGATIVE"
            and assessment.inflation_bias == "POSITIVE"
        ):
            return MarketBias(
                asset="RISK",
                bias="NEGATIVE",
                confidence="HIGH",
                primary_driver="Weak growth with elevated inflation",
                secondary_driver="Stagflationary conditions",
                interpretation=(
                    "The macro environment is unfavorable "
                    "for risk-sensitive assets."
                ),
            )

        if assessment.growth_bias == "POSITIVE":
            return MarketBias(
                asset="RISK",
                bias="POSITIVE",
                confidence="MEDIUM",
                primary_driver="Positive growth conditions",
                secondary_driver="Inflation conditions are mixed",
                interpretation=(
                    "Growth conditions provide moderate support "
                    "for risk-sensitive assets."
                ),
            )

        if assessment.growth_bias == "NEGATIVE":
            return MarketBias(
                asset="RISK",
                bias="NEGATIVE",
                confidence="MEDIUM",
                primary_driver="Negative growth conditions",
                secondary_driver="Inflation conditions are mixed",
                interpretation=(
                    "Weak growth conditions create pressure "
                    "on risk-sensitive assets."
                ),
            )

        return MarketBias(
            asset="RISK",
            bias="NEUTRAL",
            confidence="LOW",
            primary_driver="Mixed growth conditions",
            secondary_driver="No dominant macro signal",
            interpretation=(
                "The macro environment does not provide "
                "a strong directional risk signal."
            ),
        )
