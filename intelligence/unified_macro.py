# intelligence/unified_macro.py

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List

from intelligence.macro_context import MacroContext
from intelligence.metrics import MetricResult
from intelligence.macro_aggregator import MacroAggregator, MacroSnapshot
from intelligence.macro_assessment import MacroAssessment, MacroAssessmentEngine
from intelligence.macro_narrative import MacroNarrative, MacroNarrativeEngine
from intelligence.market_bias import MarketBias
from intelligence.market_bias_engine import MarketBiasEngine


def _extract_metric(context: MacroContext, indicator_id: str, name: str) -> MetricResult:
    """Converts the latest release of an indicator from MacroContext into a MetricResult."""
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

    # Resolve the latest release for this indicator by timestamp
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
    Immutable snapshot representing NIFDA's complete macroeconomic intelligence 
    at a specific point in time.
    """
    timestamp: datetime
    snapshot: MacroSnapshot
    assessment: MacroAssessment
    narrative: MacroNarrative
    biases: List[MarketBias]

    @classmethod
    def build(cls, context: MacroContext) -> "UnifiedMacroIntelligence":
        """
        Deterministically compiles the macro picture from the given context.
        Re-running this with the same context will produce an identical snapshot.
        """
        # 1. Extract MetricResults from Context for all 7 factors
        inflation = _extract_metric(context, "CPIAUCSL", "US Inflation")
        unemployment = _extract_metric(context, "UNRATE", "US Unemployment")
        payrolls = _extract_metric(context, "PAYEMS", "US Payrolls")
        retail_sales = _extract_metric(context, "RSAFS", "US Retail Sales")
        industrial_production = _extract_metric(context, "INDPRO", "US Industrial Production")
        gdp = _extract_metric(context, "GDPC1", "US GDP")
        fed_policy = _extract_metric(context, "FEDFUNDS", "Federal Reserve Policy")

        # 2. Individual Factor States Snapshot
        aggregator = MacroAggregator()
        snapshot = aggregator.build_snapshot(
            inflation=inflation,
            unemployment=unemployment,
            payrolls=payrolls,
            retail_sales=retail_sales,
            industrial_production=industrial_production,
            gdp=gdp,
            fed_policy=fed_policy,
        )

        # 3. Structural Regime & Scoring Assessment
        assessment_engine = MacroAssessmentEngine()
        assessment = assessment_engine.evaluate(context)

        # 4. Market Bias Translation (USD & RISK)
        bias_engine = MarketBiasEngine()
        biases = bias_engine.evaluate(assessment)

        # 5. Human-Readable Narrative Endpoint
        narrative_engine = MacroNarrativeEngine()
        narrative = narrative_engine.generate(assessment)

        return cls(
            timestamp=datetime.now(timezone.utc),
            snapshot=snapshot,
            assessment=assessment,
            narrative=narrative,
            biases=biases,
        )