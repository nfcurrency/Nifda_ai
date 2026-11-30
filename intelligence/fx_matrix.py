from dataclasses import dataclass

from intelligence.currency_macro import (
    SUPPORTED_CURRENCIES,
    CurrencyMacroEngine,
    CurrencyMacroProfile,
)
from intelligence.macro_context import MacroContext
from intelligence.unified_macro import UnifiedMacroIntelligence


MAJOR_FX_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("EURUSD", "EUR", "USD"),
    ("GBPUSD", "GBP", "USD"),
    ("USDJPY", "USD", "JPY"),
    ("EURJPY", "EUR", "JPY"),
    ("GBPJPY", "GBP", "JPY"),
    ("EURGBP", "EUR", "GBP"),
)

MIN_DIRECTIONAL_SPREAD = 1.5
HIGH_CONVICTION_SPREAD = 8.0


@dataclass(frozen=True)
class PairBias:
    """
    Fundamental directional bias for an FX pair or cross-asset instrument.
    Contains no trade entries, stop losses, or execution instructions.
    """

    symbol: str
    asset_class: str        # FX | COMMODITY | INDEX
    base: str
    quote: str
    bias: str               # BULLISH | BEARISH | NEUTRAL
    confidence: str         # HIGH | MEDIUM | LOW
    strength_spread: float
    primary_driver: str
    secondary_driver: str
    interpretation: str


@dataclass(frozen=True)
class FXMatrixSnapshot:
    """
    Immutable point-in-time cross-currency and cross-asset fundamental matrix.
    """

    currency_profiles: dict[str, CurrencyMacroProfile]
    pairs: dict[str, PairBias]
    cross_assets: dict[str, PairBias]
    strongest_currency: str
    weakest_currency: str

    def get_bias(self, symbol: str) -> PairBias | None:
        """Look up a PairBias by symbol across FX pairs and cross-assets."""
        key = symbol.upper()
        if key in self.pairs:
            return self.pairs[key]
        return self.cross_assets.get(key)

    def ranked_currencies(self) -> list[CurrencyMacroProfile]:
        """Return currency profiles ordered from strongest to weakest."""
        return sorted(
            self.currency_profiles.values(),
            key=lambda p: p.strength_score,
            reverse=True,
        )

    def high_conviction_signals(self) -> list[PairBias]:
        """Return all directional FX pairs and cross-assets with HIGH confidence."""
        combined = list(self.pairs.values()) + list(self.cross_assets.values())
        return [
            item
            for item in combined
            if item.confidence == "HIGH" and item.bias != "NEUTRAL"
        ]


class FXMatrixEngine:
    """
    Reconciles currency-specific macro profiles and broad US macro intelligence
    into relative-strength FX pair biases and cross-asset fundamental readouts.
    """

    def __init__(self, currency_engine: CurrencyMacroEngine | None = None):
        self.currency_engine = currency_engine or CurrencyMacroEngine()

    def build(
        self,
        context: MacroContext,
        currencies: tuple[str, ...] = SUPPORTED_CURRENCIES,
    ) -> FXMatrixSnapshot:
        profiles = self.currency_engine.evaluate_all(context, currencies)
        unified = UnifiedMacroIntelligence.build(context)

        pairs: dict[str, PairBias] = {}
        for symbol, base_code, quote_code in MAJOR_FX_PAIRS:
            if base_code in profiles and quote_code in profiles:
                pairs[symbol] = self._evaluate_fx_pair(
                    symbol=symbol,
                    base=profiles[base_code],
                    quote=profiles[quote_code],
                )

        cross_assets: dict[str, PairBias] = {}
        if "USD" in profiles:
            cross_assets["XAUUSD"] = self._evaluate_gold(
                usd_profile=profiles["USD"],
                unified=unified,
            )
            cross_assets["US_EQUITIES"] = self._evaluate_equities(unified)

        ranked = sorted(
            profiles.values(),
            key=lambda p: p.strength_score,
            reverse=True,
        )
        strongest = ranked[0].currency if ranked else "USD"
        weakest = ranked[-1].currency if ranked else "USD"

        return FXMatrixSnapshot(
            currency_profiles=profiles,
            pairs=pairs,
            cross_assets=cross_assets,
            strongest_currency=strongest,
            weakest_currency=weakest,
        )

    @staticmethod
    def _evaluate_fx_pair(
        symbol: str,
        base: CurrencyMacroProfile,
        quote: CurrencyMacroProfile,
    ) -> PairBias:
        spread = round(base.strength_score - quote.strength_score, 2)

        if spread >= MIN_DIRECTIONAL_SPREAD:
            bias = "BULLISH"
        elif spread <= -MIN_DIRECTIONAL_SPREAD:
            bias = "BEARISH"
        else:
            bias = "NEUTRAL"

        confidence = FXMatrixEngine._derive_pair_confidence(
            bias=bias,
            spread=spread,
            base_dir=base.direction,
            quote_dir=quote.direction,
        )

        primary_driver = (
            f"{base.currency} ({base.direction}, {base.strength_score:+.2f}) vs "
            f"{quote.currency} ({quote.direction}, {quote.strength_score:+.2f})"
        )
        secondary_driver = f"Net relative strength spread: {spread:+.2f}"

        if bias == "NEUTRAL":
            interpretation = (
                f"{symbol} bias is NEUTRAL because {base.currency} and {quote.currency} "
                f"show no significant fundamental divergence (spread {spread:+.2f})."
            )
        else:
            stronger = base.currency if bias == "BULLISH" else quote.currency
            weaker = quote.currency if bias == "BULLISH" else base.currency
            interpretation = (
                f"{symbol} bias is {bias} ({confidence} confidence), driven by "
                f"{stronger} fundamental strength over {weaker} (spread {spread:+.2f})."
            )

        return PairBias(
            symbol=symbol,
            asset_class="FX",
            base=base.currency,
            quote=quote.currency,
            bias=bias,
            confidence=confidence,
            strength_spread=spread,
            primary_driver=primary_driver,
            secondary_driver=secondary_driver,
            interpretation=interpretation,
        )

    @staticmethod
    def _derive_pair_confidence(
        bias: str,
        spread: float,
        base_dir: str,
        quote_dir: str,
    ) -> str:
        if bias == "NEUTRAL":
            return "LOW"

        magnitude = abs(spread)
        opposing = (
            (bias == "BULLISH" and base_dir == "BULLISH" and quote_dir == "BEARISH")
            or (bias == "BEARISH" and base_dir == "BEARISH" and quote_dir == "BULLISH")
        )

        if opposing and magnitude >= HIGH_CONVICTION_SPREAD:
            return "HIGH"

        if opposing:
            return "MEDIUM"

        one_sided = (
            (bias == "BULLISH" and (base_dir == "BULLISH" or quote_dir == "BEARISH"))
            or (bias == "BEARISH" and (base_dir == "BEARISH" or quote_dir == "BULLISH"))
        )
        if one_sided and magnitude >= HIGH_CONVICTION_SPREAD:
            return "MEDIUM"

        return "LOW"

    @staticmethod
    def _evaluate_gold(
        usd_profile: CurrencyMacroProfile,
        unified: UnifiedMacroIntelligence,
    ) -> PairBias:
        assessment = unified.assessment
        inverse_usd_spread = round(-usd_profile.strength_score, 2)

        if assessment.fed_bias == "DOVISH":
            if (
                assessment.inflation_bias == "POSITIVE"
                or assessment.growth_bias == "NEGATIVE"
            ):
                bias = "BULLISH"
                confidence = "HIGH"
                primary = "Dovish Federal Reserve policy with supportive real-yield/safe-haven backdrop"
            else:
                bias = "BULLISH"
                confidence = "MEDIUM"
                primary = "Dovish Federal Reserve policy and softer USD backdrop"
            secondary = f"US macro regime: {assessment.regime}"
            spread = inverse_usd_spread

        elif assessment.fed_bias == "HAWKISH":
            if (
                assessment.growth_bias == "NEGATIVE"
                and assessment.inflation_bias == "POSITIVE"
            ):
                bias = "NEUTRAL"
                confidence = "LOW"
                primary = "Stagflationary cross-currents: hawkish Fed offsets inflation demand"
                secondary = "Conflicting yield and safe-haven drivers"
                spread = 0.0
            elif assessment.growth_bias == "POSITIVE":
                bias = "BEARISH"
                confidence = "HIGH"
                primary = "Hawkish Federal Reserve policy backed by resilient US growth"
                secondary = f"Strong USD pressure (USD score {usd_profile.strength_score:+.2f})"
                spread = inverse_usd_spread
            else:
                bias = "BEARISH"
                confidence = "MEDIUM"
                primary = "Hawkish Federal Reserve policy creates yield headwinds for Gold"
                secondary = f"US macro regime: {assessment.regime}"
                spread = inverse_usd_spread

        else:
            bias = "NEUTRAL"
            confidence = "LOW"
            primary = "No clear Federal Reserve policy direction for Gold"
            secondary = f"US macro regime: {assessment.regime}"
            spread = 0.0

        interpretation = (
            f"XAUUSD fundamental bias is {bias} ({confidence} confidence). {primary}."
        )

        return PairBias(
            symbol="XAUUSD",
            asset_class="COMMODITY",
            base="XAU",
            quote="USD",
            bias=bias,
            confidence=confidence,
            strength_spread=spread,
            primary_driver=primary,
            secondary_driver=secondary,
            interpretation=interpretation,
        )

    @staticmethod
    def _evaluate_equities(unified: UnifiedMacroIntelligence) -> PairBias:
        risk_bias = unified.biases["RISK"]
        return PairBias(
            symbol="US_EQUITIES",
            asset_class="INDEX",
            base="RISK",
            quote="USD",
            bias=risk_bias.bias,
            confidence=risk_bias.confidence,
            strength_spread=round(unified.assessment.growth_score, 2),
            primary_driver=risk_bias.primary_driver,
            secondary_driver=risk_bias.secondary_driver,
            interpretation=risk_bias.interpretation,
        )