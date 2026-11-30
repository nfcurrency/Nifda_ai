from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from intelligence.event import MarketEvent
from intelligence.indicators import INDICATORS
from intelligence.macro_context import MacroContext
from intelligence.release import ReleaseResult
from intelligence.release_analyzer import ReleaseAnalyzer


@dataclass(frozen=True)
class RawFeedItem:
    """
    Canonical external economic release payload prior to normalization.
    """

    indicator_id: str
    actual: float
    forecast: float | None = None
    previous: float | None = None
    timestamp: datetime | None = None
    event_name: str | None = None
    source: str = "EXTERNAL_FEED"


class FeedNormalizer:
    """
    Normalizes raw external records or dictionaries into MarketEvent and
    ReleaseResult objects and loads them into MacroContext.
    """

    def __init__(self, analyzer: ReleaseAnalyzer | None = None):
        self.analyzer = analyzer or ReleaseAnalyzer()

    def to_market_event(self, item: RawFeedItem) -> MarketEvent:
        code = item.indicator_id.upper().strip()
        if code not in INDICATORS:
            raise ValueError(f"Unsupported indicator_id in feed: {code}")

        meta = INDICATORS[code]
        ts = item.timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        return MarketEvent(
            event_name=item.event_name or meta.name,
            category=meta.category,
            source=item.source,
            timestamp=ts,
            actual=float(item.actual),
            forecast=float(item.forecast) if item.forecast is not None else None,
            previous=float(item.previous) if item.previous is not None else None,
            unit=meta.unit,
        )

    def ingest_items(
        self,
        items: list[RawFeedItem],
        context: MacroContext | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult]]:
        target_context = context or MacroContext()
        results: list[ReleaseResult] = []

        for item in items:
            code = item.indicator_id.upper().strip()
            event = self.to_market_event(item)
            release = self.analyzer.analyze(event, code)
            target_context.add_release(release)
            results.append(release)

        return target_context, results

    def ingest_dicts(
        self,
        records: list[dict[str, Any]],
        context: MacroContext | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult]]:
        items: list[RawFeedItem] = []
        for row in records:
            if row.get("actual") is None:
                continue
            raw_ts = row.get("timestamp")
            parsed_ts: datetime | None = None
            if isinstance(raw_ts, datetime):
                parsed_ts = raw_ts
            elif isinstance(raw_ts, str):
                parsed_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))

            items.append(
                RawFeedItem(
                    indicator_id=str(row["indicator_id"]),
                    actual=float(row["actual"]),
                    forecast=float(row["forecast"]) if row.get("forecast") is not None else None,
                    previous=float(row["previous"]) if row.get("previous") is not None else None,
                    timestamp=parsed_ts,
                    event_name=row.get("event_name"),
                    source=str(row.get("source", "EXTERNAL_FEED")),
                )
            )
        return self.ingest_items(items, context=context)