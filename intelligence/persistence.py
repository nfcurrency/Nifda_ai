from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from intelligence.macro_context import MacroContext
from intelligence.release import ReleaseResult
from intelligence.synthesis import NIFDASynthesisSnapshot


@dataclass(frozen=True)
class BiasChangeEvent:
    """
    Represents a meaningful change in fundamental bias or conviction
    between two persisted NIFDA snapshots.
    """

    symbol: str
    change_type: str        # BIAS_FLIP | HIGH_CONVICTION_TRIGGER | CONVICTION_SURGE
    previous_bias: str
    current_bias: str
    previous_conviction: float
    current_conviction: float
    alignment: str
    summary: str


class SnapshotStore:
    """
    Persists MacroContext release history and NIFDASynthesisSnapshot state
    to local JSON files and detects bias flips across runs.
    """

    def __init__(self, state_dir: str = ".nifda_state"):
        self.state_dir = Path(state_dir)
        self.context_file = self.state_dir / "macro_context.json"
        self.snapshot_file = self.state_dir / "latest_snapshot.json"

    def save_context(self, context: MacroContext) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        serialized = [
            {
                "event_name": r.event_name,
                "indicator_id": r.indicator_id,
                "timestamp": r.timestamp.isoformat(),
                "actual": r.actual,
                "forecast": r.forecast,
                "previous": r.previous,
                "surprise": r.surprise,
                "economic_direction": r.economic_direction,
                "inflationary_pressure": r.inflationary_pressure,
                "growth_signal": r.growth_signal,
                "fed_policy_bias": r.fed_policy_bias,
                "importance": r.importance,
                "currency": r.currency,
                "interpretation": r.interpretation,
            }
            for r in context.releases
        ]
        self.context_file.write_text(json.dumps(serialized, indent=2), encoding="utf-8")

    def load_context(self) -> MacroContext:
        if not self.context_file.exists():
            return MacroContext()

        raw_list = json.loads(self.context_file.read_text(encoding="utf-8"))
        releases: list[ReleaseResult] = []
        for row in raw_list:
            releases.append(
                ReleaseResult(
                    event_name=row["event_name"],
                    indicator_id=row["indicator_id"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    actual=float(row["actual"]),
                    forecast=float(row["forecast"]) if row.get("forecast") is not None else None,
                    previous=float(row["previous"]) if row.get("previous") is not None else None,
                    surprise=float(row["surprise"]) if row.get("surprise") is not None else None,
                    economic_direction=row.get("economic_direction"),
                    inflationary_pressure=row.get("inflationary_pressure"),
                    growth_signal=row.get("growth_signal"),
                    fed_policy_bias=row.get("fed_policy_bias"),
                    importance=row.get("importance", "MEDIUM"),
                    currency=row.get("currency", "USD"),
                    interpretation=row.get("interpretation"),
                )
            )
        return MacroContext(releases=releases)

    def load_previous_snapshot_dict(self) -> dict[str, Any] | None:
        if not self.snapshot_file.exists():
            return None
        return json.loads(self.snapshot_file.read_text(encoding="utf-8"))

    def save_snapshot(self, snapshot: NIFDASynthesisSnapshot) -> list[BiasChangeEvent]:
        """
        Compare the new synthesis snapshot against the previously saved snapshot,
        persist the new snapshot to disk, and return detected bias changes.
        """
        previous = self.load_previous_snapshot_dict()
        changes = self.detect_changes(previous, snapshot)

        self.state_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": snapshot.timestamp.isoformat(),
            "strongest_currency": snapshot.matrix.strongest_currency,
            "weakest_currency": snapshot.matrix.weakest_currency,
            "currencies": {
                code: {
                    "direction": prof.direction,
                    "confidence": prof.confidence,
                    "strength_score": prof.strength_score,
                    "regime": prof.assessment.regime,
                }
                for code, prof in snapshot.matrix.currency_profiles.items()
            },
            "instruments": {
                sym: {
                    "asset_class": inst.asset_class,
                    "structural_bias": inst.structural_bias,
                    "intraday_shock_bias": inst.intraday_shock_bias,
                    "final_bias": inst.final_bias,
                    "conviction": inst.conviction,
                    "conviction_tier": inst.conviction_tier,
                    "alignment": inst.alignment,
                    "primary_driver": inst.primary_driver,
                }
                for sym, inst in snapshot.instruments.items()
            },
        }
        self.snapshot_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return changes

    @staticmethod
    def detect_changes(
        previous_payload: dict[str, Any] | None,
        current: NIFDASynthesisSnapshot,
    ) -> list[BiasChangeEvent]:
        prev_instruments = (
            previous_payload.get("instruments", {}) if previous_payload else {}
        )
        events: list[BiasChangeEvent] = []

        for symbol, inst in current.instruments.items():
            prev = prev_instruments.get(symbol)
            if prev is None:
                if inst.final_bias != "NEUTRAL" and inst.conviction >= 0.72:
                    events.append(
                        BiasChangeEvent(
                            symbol=symbol,
                            change_type="HIGH_CONVICTION_TRIGGER",
                            previous_bias="NONE",
                            current_bias=inst.final_bias,
                            previous_conviction=0.0,
                            current_conviction=inst.conviction,
                            alignment=inst.alignment,
                            summary=(
                                f"{symbol} initialized at {inst.final_bias} "
                                f"with HIGH conviction ({inst.conviction:.2f})."
                            ),
                        )
                    )
                continue

            prev_bias = prev.get("final_bias", "NEUTRAL")
            prev_conv = float(prev.get("conviction", 0.0))

            if prev_bias != inst.final_bias and inst.final_bias != "NEUTRAL":
                events.append(
                    BiasChangeEvent(
                        symbol=symbol,
                        change_type="BIAS_FLIP",
                        previous_bias=prev_bias,
                        current_bias=inst.final_bias,
                        previous_conviction=prev_conv,
                        current_conviction=inst.conviction,
                        alignment=inst.alignment,
                        summary=(
                            f"{symbol} flipped {prev_bias} -> {inst.final_bias} "
                            f"(conviction {prev_conv:.2f} -> {inst.conviction:.2f}, {inst.alignment})."
                        ),
                    )
                )
            elif (
                inst.final_bias != "NEUTRAL"
                and prev_conv < 0.72
                and inst.conviction >= 0.72
            ):
                events.append(
                    BiasChangeEvent(
                        symbol=symbol,
                        change_type="HIGH_CONVICTION_TRIGGER",
                        previous_bias=prev_bias,
                        current_bias=inst.final_bias,
                        previous_conviction=prev_conv,
                        current_conviction=inst.conviction,
                        alignment=inst.alignment,
                        summary=(
                            f"{symbol} ({inst.final_bias}) crossed into HIGH conviction "
                            f"({prev_conv:.2f} -> {inst.conviction:.2f})."
                        ),
                    )
                )

        return events