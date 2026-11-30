from dataclasses import dataclass
from datetime import datetime, timezone

from intelligence.currency_macro import SUPPORTED_CURRENCIES, CurrencyMacroEngine
from intelligence.macro_context import MacroContext
from intelligence.release import ReleaseResult


IMPORTANCE_WEIGHTS: dict[str, float] = {
    "HIGH": 1.0,
    "MEDIUM": 0.6,
    "LOW": 0.3,
}

DEFAULT_SHOCK_WINDOW_HOURS = 6.0
DEFAULT_HALF_LIFE_HOURS = 1.5
MIN_SURPRISE_PCT = 0.5


@dataclass(frozen=True)
class EventShock:
    """
    Represents a single intraday macroeconomic surprise impulse.
    Contains no trade entries, stop losses, or execution logic.
    """

    indicator_id: str
    event_name: str
    currency: str
    timestamp: datetime
    age_hours: float
    direction: str          # BULLISH | BEARISH | NEUTRAL
    intensity: float        # Normalized [0.0, 1.0] decayed shock strength
    signed_impulse: float   # Signed intensity in [-1.0, +1.0]
    severity: str           # EXTREME | HIGH | MODERATE | LOW | NONE
    surprise_pct: float
    driver: str


@dataclass(frozen=True)
class CurrencyShockProfile:
    """
    Aggregated intraday event-shock state for a single currency,
    reconciled against its slower structural macro bias.
    """

    currency: str
    active_shocks: list[EventShock]
    net_direction: str          # BULLISH | BEARISH | NEUTRAL
    net_intensity: float        # Normalized [0.0, 1.0]
    signed_impulse: float       # Signed net impulse in [-1.0, +1.0]
    severity: str               # EXTREME | HIGH | MODERATE | LOW | NONE
    structural_direction: str   # BULLISH | BEARISH | NEUTRAL
    reconciliation: str         # ALIGNED | COUNTER_TREND_SHOCK | STRUCTURAL_NEUTRAL | NO_ACTIVE_SHOCK
    dominant_event: str | None
    interpretation: str


class EventShockEngine:
    """
    Evaluates rapid intraday economic release surprises separately
    from the slower structural macroeconomic regime.
    """

    def __init__(
        self,
        window_hours: float = DEFAULT_SHOCK_WINDOW_HOURS,
        half_life_hours: float = DEFAULT_HALF_LIFE_HOURS,
        currency_engine: CurrencyMacroEngine | None = None,
    ):
        self.window_hours = window_hours
        self.half_life_hours = half_life_hours
        self.currency_engine = currency_engine or CurrencyMacroEngine()

    def evaluate_release(
        self,
        release: ReleaseResult,
        reference_time: datetime | None = None,
    ) -> EventShock | None:
        """
        Convert a single ReleaseResult into an intraday EventShock if it falls
        within the active shock window and carries a non-trivial surprise.
        """
        ref = reference_time or datetime.now(timezone.utc)
        age_hours = (ref - release.timestamp).total_seconds() / 3600.0

        if age_hours < 0 or age_hours > self.window_hours:
            return None

        if release.forecast is None or release.actual is None:
            return None

        surprise_pct = self._relative_surprise_pct(release.actual, release.forecast)
        if surprise_pct < MIN_SURPRISE_PCT:
            return None

        direction = self._resolve_currency_direction(release)
        if direction == "NEUTRAL":
            return None

        importance_weight = IMPORTANCE_WEIGHTS.get(release.importance.upper(), 0.5)
        surprise_factor = min(surprise_pct / 10.0, 1.5)
        decay_multiplier = 0.5 ** (age_hours / self.half_life_hours)

        raw_intensity = importance_weight * surprise_factor * decay_multiplier
        intensity = round(min(max(raw_intensity, 0.0), 1.0), 2)

        if intensity <= 0.0:
            return None

        signed_impulse = intensity if direction == "BULLISH" else -intensity
        severity = self._classify_severity(intensity)

        driver = (
            f"{release.event_name} ({release.actual} vs {release.forecast}, "
            f"{surprise_pct:.1f}% surprise, {age_hours:.2f}h ago)"
        )

        return EventShock(
            indicator_id=release.indicator_id,
            event_name=release.event_name,
            currency=release.currency.upper(),
            timestamp=release.timestamp,
            age_hours=round(age_hours, 2),
            direction=direction,
            intensity=intensity,
            signed_impulse=round(signed_impulse, 2),
            severity=severity,
            surprise_pct=round(surprise_pct, 2),
            driver=driver,
        )

    def evaluate_currency(
        self,
        context: MacroContext,
        currency: str,
        reference_time: datetime | None = None,
    ) -> CurrencyShockProfile:
        """
        Aggregate active intraday shocks for one currency and reconcile them
        against its structural macro bias.
        """
        code = currency.upper()
        ref = reference_time or datetime.now(timezone.utc)

        scoped = context.context_for_currency(code)
        structural = self.currency_engine.evaluate_currency(context, code)

        shocks: list[EventShock] = []
        for release in scoped.active_releases():
            shock = self.evaluate_release(release, reference_time=ref)
            if shock is not None:
                shocks.append(shock)

        shocks.sort(key=lambda s: s.intensity, reverse=True)

        if not shocks:
            return CurrencyShockProfile(
                currency=code,
                active_shocks=[],
                net_direction="NEUTRAL",
                net_intensity=0.0,
                signed_impulse=0.0,
                severity="NONE",
                structural_direction=structural.direction,
                reconciliation="NO_ACTIVE_SHOCK",
                dominant_event=None,
                interpretation=(
                    f"No active intraday event shocks for {code} within the "
                    f"{self.window_hours:.0f}h window."
                ),
            )

        raw_net = sum(s.signed_impulse for s in shocks)
        clamped_net = round(max(min(raw_net, 1.0), -1.0), 2)
        net_intensity = round(abs(clamped_net), 2)

        if clamped_net >= 0.05:
            net_direction = "BULLISH"
        elif clamped_net <= -0.05:
            net_direction = "BEARISH"
        else:
            net_direction = "NEUTRAL"

        severity = self._classify_severity(net_intensity)
        reconciliation = self._reconcile(structural.direction, net_direction)
        dominant_event = shocks[0].event_name

        interpretation = (
            f"{code} intraday shock is {net_direction} ({severity}, intensity {net_intensity:.2f}) "
            f"driven by {dominant_event}; {reconciliation.lower().replace('_', ' ')} "
            f"relative to {structural.direction} structural bias."
        )

        return CurrencyShockProfile(
            currency=code,
            active_shocks=shocks,
            net_direction=net_direction,
            net_intensity=net_intensity,
            signed_impulse=clamped_net,
            severity=severity,
            structural_direction=structural.direction,
            reconciliation=reconciliation,
            dominant_event=dominant_event,
            interpretation=interpretation,
        )

    def evaluate_all(
        self,
        context: MacroContext,
        currencies: tuple[str, ...] = SUPPORTED_CURRENCIES,
        reference_time: datetime | None = None,
    ) -> dict[str, CurrencyShockProfile]:
        ref = reference_time or datetime.now(timezone.utc)
        return {
            code.upper(): self.evaluate_currency(context, code, reference_time=ref)
            for code in currencies
        }

    @staticmethod
    def _relative_surprise_pct(actual: float, forecast: float) -> float:
        if forecast != 0.0:
            return abs((actual - forecast) / forecast) * 100.0
        if actual != 0.0:
            return abs(actual) * 10.0
        return 0.0

    @staticmethod
    def _resolve_currency_direction(release: ReleaseResult) -> str:
        if release.fed_policy_bias == "HAWKISH":
            return "BULLISH"
        if release.fed_policy_bias == "DOVISH":
            return "BEARISH"
        if release.economic_direction == "POSITIVE":
            return "BULLISH"
        if release.economic_direction == "NEGATIVE":
            return "BEARISH"
        return "NEUTRAL"

    @staticmethod
    def _classify_severity(intensity: float) -> str:
        if intensity >= 0.75:
            return "EXTREME"
        if intensity >= 0.45:
            return "HIGH"
        if intensity >= 0.20:
            return "MODERATE"
        if intensity > 0.0:
            return "LOW"
        return "NONE"

    @staticmethod
    def _reconcile(structural_dir: str, shock_dir: str) -> str:
        if shock_dir == "NEUTRAL":
            return "NO_ACTIVE_SHOCK"
        if structural_dir == "NEUTRAL":
            return "STRUCTURAL_NEUTRAL"
        if structural_dir == shock_dir:
            return "ALIGNED"
        return "COUNTER_TREND_SHOCK"