from dataclasses import dataclass
from datetime import datetime, timezone

from intelligence.currency_macro import SUPPORTED_CURRENCIES
from intelligence.event_shock import CurrencyShockProfile, EventShockEngine
from intelligence.fx_matrix import FXMatrixEngine, FXMatrixSnapshot, PairBias
from intelligence.macro_context import MacroContext


CONFIDENCE_BASE_SCORE: dict[str, float] = {
    "HIGH": 0.78,
    "MEDIUM": 0.52,
    "LOW": 0.25,
}


@dataclass(frozen=True)
class SynthesizedInstrumentBias:
    """
    Reconciled structural + intraday shock intelligence for a single instrument.
    """

    symbol: str
    asset_class: str
    structural_bias: str        # BULLISH | BEARISH | NEUTRAL
    intraday_shock_bias: str    # BULLISH | BEARISH | NEUTRAL
    final_bias: str             # BULLISH | BEARISH | NEUTRAL
    conviction: float           # Normalized [0.0, 1.0] quantitative conviction
    conviction_tier: str        # HIGH | MEDIUM | LOW
    alignment: str              # CONFIRMED | SHOCK_DRIVEN | CONFLICTED | NEUTRAL
    structural_spread: float
    net_shock_impulse: float
    primary_driver: str
    interpretation: str


@dataclass(frozen=True)
class NIFDASynthesisSnapshot:
    """
    Top-level reconciled fundamental snapshot across currencies, FX pairs,
    commodities, and equities.
    """

    timestamp: datetime
    matrix: FXMatrixSnapshot
    shock_profiles: dict[str, CurrencyShockProfile]
    instruments: dict[str, SynthesizedInstrumentBias]

    def get(self, symbol: str) -> SynthesizedInstrumentBias | None:
        return self.instruments.get(symbol.upper())

    def top_convictions(self, min_conviction: float = 0.65) -> list[SynthesizedInstrumentBias]:
        filtered = [
            item
            for item in self.instruments.values()
            if item.final_bias != "NEUTRAL" and item.conviction >= min_conviction
        ]
        return sorted(filtered, key=lambda item: item.conviction, reverse=True)


class SynthesisEngine:
    """
    Reconciles structural macro/FX positioning with intraday event shocks
    into quantitative conviction scores (0.0 - 1.0).
    """

    def __init__(
        self,
        matrix_engine: FXMatrixEngine | None = None,
        shock_engine: EventShockEngine | None = None,
    ):
        self.matrix_engine = matrix_engine or FXMatrixEngine()
        self.shock_engine = shock_engine or EventShockEngine()

    def build(
        self,
        context: MacroContext,
        currencies: tuple[str, ...] = SUPPORTED_CURRENCIES,
        reference_time: datetime | None = None,
    ) -> NIFDASynthesisSnapshot:
        ref = reference_time or datetime.now(timezone.utc)
        matrix = self.matrix_engine.build(context, currencies=currencies)
        shocks = self.shock_engine.evaluate_all(
            context,
            currencies=currencies,
            reference_time=ref,
        )

        instruments: dict[str, SynthesizedInstrumentBias] = {}

        for symbol, pair in matrix.pairs.items():
            base_shock = shocks.get(pair.base)
            quote_shock = shocks.get(pair.quote)
            net_pair_shock = round(
                (base_shock.signed_impulse if base_shock else 0.0)
                - (quote_shock.signed_impulse if quote_shock else 0.0),
                2,
            )
            instruments[symbol] = self._synthesize_item(pair, net_pair_shock)

        for symbol, asset in matrix.cross_assets.items():
            usd_shock = shocks.get("USD")
            usd_impulse = usd_shock.signed_impulse if usd_shock else 0.0
            # Gold moves inversely to USD shocks; equities take dampened inverse rate-shock sensitivity
            asset_shock = round(-usd_impulse if symbol == "XAUUSD" else -0.5 * usd_impulse, 2)
            instruments[symbol] = self._synthesize_item(asset, asset_shock)

        return NIFDASynthesisSnapshot(
            timestamp=ref,
            matrix=matrix,
            shock_profiles=shocks,
            instruments=instruments,
        )

    @staticmethod
    def _synthesize_item(
        item: PairBias,
        net_shock_impulse: float,
    ) -> SynthesizedInstrumentBias:
        if net_shock_impulse >= 0.15:
            shock_bias = "BULLISH"
        elif net_shock_impulse <= -0.15:
            shock_bias = "BEARISH"
        else:
            shock_bias = "NEUTRAL"

        base_conv = CONFIDENCE_BASE_SCORE.get(item.confidence, 0.25)
        spread_bonus = min(abs(item.strength_spread) / 40.0, 0.15)
        structural_conv = min(base_conv + spread_bonus, 0.90)
        shock_mag = min(abs(net_shock_impulse), 1.0)

        if item.bias == "NEUTRAL" and shock_bias == "NEUTRAL":
            final_bias = "NEUTRAL"
            conviction = 0.15
            alignment = "NEUTRAL"
        elif item.bias == "NEUTRAL" and shock_bias != "NEUTRAL":
            final_bias = shock_bias
            conviction = round(min(0.45 + 0.40 * shock_mag, 0.85), 2)
            alignment = "SHOCK_DRIVEN"
        elif shock_bias == "NEUTRAL":
            final_bias = item.bias
            conviction = round(structural_conv, 2)
            alignment = "CONFIRMED"
        elif item.bias == shock_bias:
            final_bias = item.bias
            conviction = round(min(structural_conv + 0.20 * shock_mag, 1.0), 2)
            alignment = "CONFIRMED"
        else:
            # Structural and intraday shock oppose each other
            if shock_mag >= 0.85 and structural_conv < 0.65:
                final_bias = shock_bias
                conviction = round(min(0.50 + 0.25 * shock_mag, 0.75), 2)
            else:
                final_bias = item.bias
                conviction = round(max(structural_conv - 0.30 * shock_mag, 0.20), 2)
            alignment = "CONFLICTED"

        if conviction >= 0.72:
            tier = "HIGH"
        elif conviction >= 0.45:
            tier = "MEDIUM"
        else:
            tier = "LOW"

        interpretation = (
            f"{item.symbol}: {final_bias} ({tier}, conviction {conviction:.2f}) | "
            f"Structural={item.bias}, IntradayShock={shock_bias} ({alignment})."
        )

        return SynthesizedInstrumentBias(
            symbol=item.symbol,
            asset_class=item.asset_class,
            structural_bias=item.bias,
            intraday_shock_bias=shock_bias,
            final_bias=final_bias,
            conviction=conviction,
            conviction_tier=tier,
            alignment=alignment,
            structural_spread=item.strength_spread,
            net_shock_impulse=net_shock_impulse,
            primary_driver=item.primary_driver,
            interpretation=interpretation,
        )