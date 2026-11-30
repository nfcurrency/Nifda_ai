from dataclasses import dataclass
from datetime import datetime, timezone

from intelligence.macro_aggregator import MacroAggregator, MacroSnapshot
from intelligence.macro_assessment import MacroAssessment, MacroAssessmentEngine
from intelligence.macro_context import MacroContext
from intelligence.macro_narrative import MacroNarrative, MacroNarrativeEngine
from intelligence.market_bias import MarketBias
from intelligence.market_bias_engine import MarketBiasEngine
from intelligence.metrics import MetricResult


def _extract_metric(
    context: MacroContext,
    indicator_id: str,
    name: str,
) -> MetricResult:
    """Convert the latest release for an indicator in MacroContext into a MetricResult."""
    releases = context.releases_by_indicator(indicator_id)
    if not releases:
        return MetricResult(
            metric=name,
            current_value=0.0,
            previous_value=0.0,
            change=0.0,
            change_percent=0.0,
            direction="UNCHANGED",
            interpretation=f"{name} has no release data.",
            momentum="STABLE",
        )

    release = max(releases, key=lambda r: r.timestamp)

    current = release.actual if release.actual is not None else 0.0
    previous = release.previous if release.previous is not None else current
    change = current - previous
    change_pct = ((change / previous) * 100.0) if previous != 0 else 0.0

    if current > previous:
        direction = "RISING"
    elif current < previous:
        direction = "FALLING"
    else:
        direction = "UNCHANGED"

    return MetricResult(
        metric=name,
        current_value=current,
        previous_value=previous,
        change=change,
        change_percent=change_pct,
        direction=direction,
        interpretation=release.interpretation or f"{name} release analyzed.",
        momentum="STABLE",
    )


@dataclass(frozen=True)
class UnifiedMacroIntelligence:
    """
    Immutable point-in-time snapshot combining NIFDA's macro state,
    assessment, narrative, and broad market biases.
    """

    timestamp: datetime
    snapshot: MacroSnapshot
    assessment: MacroAssessment
    narrative: MacroNarrative
    biases: dict[str, MarketBias]

    @classmethod
    def build(cls, context: MacroContext) -> "UnifiedMacroIntelligence":
        """Deterministically compile unified intelligence from MacroContext."""
        snapshot = MacroAggregator().build_snapshot(
            inflation=_extract_metric(context, "CPIAUCSL", "US Inflation"),
            unemployment=_extract_metric(context, "UNRATE", "US Unemployment"),
            payrolls=_extract_metric(context, "PAYEMS", "US Payrolls"),
            retail_sales=_extract_metric(context, "RSAFS", "US Retail Sales"),
            industrial_production=_extract_metric(
                context, "INDPRO", "US Industrial Production"
            ),
            gdp=_extract_metric(context, "GDPC1", "US GDP"),
            fed_policy=_extract_metric(context, "FEDFUNDS", "Federal Reserve Policy"),
        )

        assessment = MacroAssessmentEngine().assess(context)
        narrative = MacroNarrativeEngine().generate(assessment)
        biases = MarketBiasEngine().generate(assessment)

        return cls(
            timestamp=datetime.now(timezone.utc),
            snapshot=snapshot,
            assessment=assessment,
            narrative=narrative,
            biases=biases,
        )