from dataclasses import dataclass


@dataclass(frozen=True)
class EconomicImpact:
    """
    Defines the macroeconomic impact of a POSITIVE
    economic surprise for an indicator.

    POSITIVE means the result was economically better
    than expected, taking the indicator's directionality
    into account.
    """

    inflationary_pressure: str
    growth_signal: str
    fed_policy_bias: str


IMPACTS = {
    # --- USD ---
    "UNRATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "CPIAUCSL": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEUTRAL",
        fed_policy_bias="HAWKISH",
    ),
    "PAYEMS": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "GDPC1": EconomicImpact(
        inflationary_pressure="NEUTRAL",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "RSAFS": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "INDPRO": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "FEDFUNDS": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEGATIVE",
        fed_policy_bias="HAWKISH",
    ),

    # --- EUR ---
    "EUR_CPI": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEUTRAL",
        fed_policy_bias="HAWKISH",
    ),
    "EUR_GDP": EconomicImpact(
        inflationary_pressure="NEUTRAL",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "EUR_UNRATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "ECB_RATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEGATIVE",
        fed_policy_bias="HAWKISH",
    ),

    # --- GBP ---
    "GBP_CPI": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEUTRAL",
        fed_policy_bias="HAWKISH",
    ),
    "GBP_GDP": EconomicImpact(
        inflationary_pressure="NEUTRAL",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "GBP_UNRATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "BOE_RATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEGATIVE",
        fed_policy_bias="HAWKISH",
    ),

    # --- JPY ---
    "JPY_CPI": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEUTRAL",
        fed_policy_bias="HAWKISH",
    ),
    "JPY_GDP": EconomicImpact(
        inflationary_pressure="NEUTRAL",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "JPY_UNRATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="POSITIVE",
        fed_policy_bias="HAWKISH",
    ),
    "BOJ_RATE": EconomicImpact(
        inflationary_pressure="INFLATIONARY",
        growth_signal="NEGATIVE",
        fed_policy_bias="HAWKISH",
    ),
}