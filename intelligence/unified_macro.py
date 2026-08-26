# intelligence/unified_macro.py

from dataclasses import dataclass
from datetime import datetime
from typing import List

from intelligence.macro_context import MacroContext
from intelligence.macro_state import MacroSnapshot
from intelligence.macro_assessment import MacroAssessment, MacroAssessmentEngine
from intelligence.macro_narrative import MacroNarrative, MacroNarrativeEngine
from intelligence.market_bias import MarketBias
from intelligence.market_bias_engine import MarketBiasEngine
from intelligence.macro_aggregator import MacroAggregator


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
        # 1. Individual Factor States Snapshot
        aggregator = MacroAggregator()
        snapshot = aggregator.create_snapshot(context)

        # 2. Structural Regime & Scoring Assessment
        assessment_engine = MacroAssessmentEngine()
        assessment = assessment_engine.evaluate(context)

        # 3. Market Bias Translation (USD & RISK)
        bias_engine = MarketBiasEngine()
        biases = bias_engine.evaluate(assessment)

        # 4. Human-Readable Narrative Endpoint
        narrative_engine = MacroNarrativeEngine()
        narrative = narrative_engine.generate(assessment)

        return cls(
            timestamp=datetime.utcnow(),
            snapshot=snapshot,
            assessment=assessment,
            narrative=narrative,
            biases=biases
        )