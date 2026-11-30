from dataclasses import dataclass
from datetime import datetime, timezone

from intelligence.release import ReleaseResult


BANK_CURRENCY_MAP: dict[str, str] = {
    "FED": "USD",
    "FOMC": "USD",
    "ECB": "EUR",
    "BOE": "GBP",
    "BOJ": "JPY",
}

BANK_INDICATOR_MAP: dict[str, str] = {
    "USD": "FEDFUNDS",
    "EUR": "ECB_RATE",
    "GBP": "BOE_RATE",
    "JPY": "BOJ_RATE",
}

HAWKISH_PHRASES: dict[str, float] = {
    "rate hike": 2.0,
    "tighten policy": 2.0,
    "tightening": 1.5,
    "higher for longer": 2.0,
    "persistent inflation": 1.5,
    "upside inflation risks": 1.5,
    "restrictive stance": 1.5,
    "overheating": 1.0,
    "further tightening": 2.0,
    "hawkish": 1.5,
}

DOVISH_PHRASES: dict[str, float] = {
    "rate cut": 2.0,
    "ease policy": 2.0,
    "easing": 1.5,
    "accommodative": 1.5,
    "disinflation": 1.0,
    "downside growth risks": 1.5,
    "slowing labor market": 1.5,
    "pivot": 1.0,
    "policy normalization": 1.0,
    "dovish": 1.5,
}


@dataclass(frozen=True)
class PolicyStatementAssessment:
    """
    Deterministic policy-stance classification from a central bank statement.
    """

    bank: str
    currency: str
    stance: str             # HAWKISH | DOVISH | NEUTRAL
    conviction: float       # Normalized [0.0, 1.0]
    hawkish_score: float
    dovish_score: float
    matched_signals: list[str]
    interpretation: str


class CentralBankStanceEngine:
    """
    Classifies central bank statements and speeches into deterministic
    monetary policy stances and ReleaseResult objects.
    """

    def classify(
        self,
        bank: str,
        statement: str,
    ) -> PolicyStatementAssessment:
        bank_key = bank.upper().strip()
        currency = BANK_CURRENCY_MAP.get(bank_key, bank_key)
        text = statement.lower()

        hawkish_score = 0.0
        dovish_score = 0.0
        matched: list[str] = []

        for phrase, weight in HAWKISH_PHRASES.items():
            if phrase in text:
                hawkish_score += weight
                matched.append(f"+{phrase}")

        for phrase, weight in DOVISH_PHRASES.items():
            if phrase in text:
                dovish_score += weight
                matched.append(f"-{phrase}")

        net = round(hawkish_score - dovish_score, 2)
        total = hawkish_score + dovish_score

        if net >= 1.0:
            stance = "HAWKISH"
        elif net <= -1.0:
            stance = "DOVISH"
        else:
            stance = "NEUTRAL"

        conviction = round(min(abs(net) / 4.0, 1.0), 2) if total > 0 else 0.0

        interpretation = (
            f"{bank_key} communication classified as {stance} "
            f"(conviction {conviction:.2f}, hawkish={hawkish_score:.1f}, dovish={dovish_score:.1f})."
        )

        return PolicyStatementAssessment(
            bank=bank_key,
            currency=currency,
            stance=stance,
            conviction=conviction,
            hawkish_score=round(hawkish_score, 2),
            dovish_score=round(dovish_score, 2),
            matched_signals=matched,
            interpretation=interpretation,
        )

    def to_release(
        self,
        bank: str,
        statement: str,
        timestamp: datetime | None = None,
    ) -> ReleaseResult:
        """
        Convert a central bank statement into a ReleaseResult so it integrates
        directly into MacroContext and CurrencyMacroEngine.
        """
        assessment = self.classify(bank, statement)
        ts = timestamp or datetime.now(timezone.utc)
        indicator_id = BANK_INDICATOR_MAP.get(assessment.currency, "FEDFUNDS")

        if assessment.stance == "HAWKISH":
            direction = "POSITIVE"
            inflation = "INFLATIONARY"
            surprise = round(0.25 * max(assessment.conviction, 0.25), 4)
        elif assessment.stance == "DOVISH":
            direction = "NEGATIVE"
            inflation = "DEFLATIONARY"
            surprise = round(-0.25 * max(assessment.conviction, 0.25), 4)
        else:
            direction = "NEUTRAL"
            inflation = "NEUTRAL"
            surprise = 0.0

        return ReleaseResult(
            event_name=f"{assessment.bank} Policy Statement",
            indicator_id=indicator_id,
            timestamp=ts,
            actual=surprise,
            forecast=0.0,
            previous=0.0,
            surprise=surprise,
            economic_direction=direction,
            inflationary_pressure=inflation,
            growth_signal="NEUTRAL",
            fed_policy_bias=assessment.stance,
            importance="HIGH",
            currency=assessment.currency,
            interpretation=assessment.interpretation,
        )