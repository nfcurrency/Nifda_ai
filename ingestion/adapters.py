from datetime import datetime, timedelta, timezone
import json
import os
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ingestion.normalizer import FeedNormalizer, RawFeedItem
from intelligence.macro_context import MacroContext
from intelligence.release import ReleaseResult


FRED_SERIES_IDS: tuple[str, ...] = (
    "UNRATE",
    "CPIAUCSL",
    "PAYEMS",
    "GDPC1",
    "RSAFS",
    "INDPRO",
    "FEDFUNDS",
)

FRED_BASE_URL = "https://api.stlouisfed.org/fred/series/observations"


class FREDAdapter:
    """
    Fetches latest macroeconomic observations from the St. Louis FRED API
    using Python's standard library (zero external dependencies).
    Uses the prior observation as a deterministic baseline forecast when
    consensus survey data is not supplied separately.
    """

    def __init__(
        self,
        api_key: str | None = None,
        normalizer: FeedNormalizer | None = None,
        timeout_seconds: float = 10.0,
    ):
        self.api_key = api_key or os.getenv("FRED_API_KEY", "").strip()
        self.normalizer = normalizer or FeedNormalizer()
        self.timeout_seconds = timeout_seconds

    def fetch_series(self, series_id: str) -> RawFeedItem | None:
        if not self.api_key:
            return None

        params = urlencode(
            {
                "series_id": series_id,
                "api_key": self.api_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": 2,
            }
        )
        url = f"{FRED_BASE_URL}?{params}"
        req = Request(url, headers={"User-Agent": "NIFDA-AI/1.0"})

        with urlopen(req, timeout=self.timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        observations = [
            obs
            for obs in payload.get("observations", [])
            if obs.get("value") not in (None, ".", "")
        ]
        if not observations:
            return None

        latest = observations[0]
        actual_val = float(latest["value"])
        prev_val = float(observations[1]["value"]) if len(observations) > 1 else actual_val

        obs_date = datetime.strptime(latest["date"], "%Y-%m-%d").replace(
            tzinfo=timezone.utc
        )

        return RawFeedItem(
            indicator_id=series_id,
            actual=actual_val,
            forecast=prev_val,
            previous=prev_val,
            timestamp=obs_date,
            source="FRED",
        )

    def ingest_all(
        self,
        context: MacroContext | None = None,
        series_ids: tuple[str, ...] = FRED_SERIES_IDS,
    ) -> tuple[MacroContext, list[ReleaseResult]]:
        target = context or MacroContext()
        items: list[RawFeedItem] = []

        for series_id in series_ids:
            item = self.fetch_series(series_id)
            if item is not None:
                items.append(item)

        return self.normalizer.ingest_items(items, context=target)


class MultiCurrencyCalendarAdapter:
    """
    Ingests scheduled and released multi-currency calendar payloads
    (USD, EUR, GBP, JPY) from JSON files, HTTP endpoints, or built-in
    session snapshots when offline.
    """

    EVENT_ALIAS_MAP: dict[str, str] = {
        "us unemployment rate": "UNRATE",
        "us cpi": "CPIAUCSL",
        "us consumer price index": "CPIAUCSL",
        "us nonfarm payrolls": "PAYEMS",
        "non-farm employment change": "PAYEMS",
        "us real gdp": "GDPC1",
        "us retail sales": "RSAFS",
        "us industrial production": "INDPRO",
        "fed funds rate": "FEDFUNDS",
        "fomc rate decision": "FEDFUNDS",
        "eurozone cpi": "EUR_CPI",
        "eurozone gdp": "EUR_GDP",
        "eurozone unemployment": "EUR_UNRATE",
        "ecb rate decision": "ECB_RATE",
        "uk cpi": "GBP_CPI",
        "uk gdp": "GBP_GDP",
        "uk unemployment": "GBP_UNRATE",
        "boe rate decision": "BOE_RATE",
        "japan core cpi": "JPY_CPI",
        "japan gdp": "JPY_GDP",
        "japan unemployment": "JPY_UNRATE",
        "boj rate decision": "BOJ_RATE",
    }

    def __init__(self, normalizer: FeedNormalizer | None = None):
        self.normalizer = normalizer or FeedNormalizer()

    def resolve_indicator_id(self, raw_id_or_name: str) -> str | None:
        cleaned = raw_id_or_name.strip()
        upper = cleaned.upper()
        if upper in self.EVENT_ALIAS_MAP.values():
            return upper
        return self.EVENT_ALIAS_MAP.get(cleaned.lower())

    def ingest_calendar_payload(
        self,
        entries: list[dict[str, Any]],
        context: MacroContext | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult]]:
        normalized_rows: list[dict[str, Any]] = []
        for entry in entries:
            if entry.get("actual") is None:
                continue
            raw_key = str(entry.get("indicator_id") or entry.get("event_name") or "")
            mapped_id = self.resolve_indicator_id(raw_key)
            if mapped_id is None:
                continue

            normalized_rows.append(
                {
                    "indicator_id": mapped_id,
                    "actual": entry["actual"],
                    "forecast": entry.get("forecast"),
                    "previous": entry.get("previous"),
                    "timestamp": entry.get("timestamp"),
                    "event_name": entry.get("event_name"),
                    "source": entry.get("source", "CALENDAR_FEED"),
                }
            )

        return self.normalizer.ingest_dicts(normalized_rows, context=context)

    def load_json_file(
        self,
        file_path: str,
        context: MacroContext | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult]]:
        with open(file_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        records = payload if isinstance(payload, list) else payload.get("events", [])
        return self.ingest_calendar_payload(records, context=context)

    @staticmethod
    def sample_session_feed(reference_time: datetime | None = None) -> list[dict[str, Any]]:
        """
        Deterministic multi-currency macro feed for offline runs and verification.
        """
        now = reference_time or datetime.now(timezone.utc)
        return [
            {
                "indicator_id": "CPIAUCSL",
                "event_name": "US Consumer Price Index YoY",
                "actual": 3.4,
                "forecast": 3.1,
                "previous": 3.1,
                "timestamp": (now - timedelta(minutes=25)).isoformat(),
                "source": "BLS",
            },
            {
                "indicator_id": "PAYEMS",
                "event_name": "US Nonfarm Payrolls",
                "actual": 215.0,
                "forecast": 170.0,
                "previous": 165.0,
                "timestamp": (now - timedelta(hours=3)).isoformat(),
                "source": "BLS",
            },
            {
                "indicator_id": "EUR_CPI",
                "event_name": "Eurozone CPI YoY",
                "actual": 1.8,
                "forecast": 2.2,
                "previous": 2.1,
                "timestamp": (now - timedelta(minutes=40)).isoformat(),
                "source": "Eurostat",
            },
            {
                "indicator_id": "EUR_GDP",
                "event_name": "Eurozone GDP QoQ",
                "actual": -0.1,
                "forecast": 0.2,
                "previous": 0.1,
                "timestamp": (now - timedelta(hours=4)).isoformat(),
                "source": "Eurostat",
            },
            {
                "indicator_id": "GBP_CPI",
                "event_name": "UK CPI YoY",
                "actual": 2.6,
                "forecast": 2.3,
                "previous": 2.2,
                "timestamp": (now - timedelta(hours=2)).isoformat(),
                "source": "ONS",
            },
            {
                "indicator_id": "JPY_CPI",
                "event_name": "Japan National Core CPI YoY",
                "actual": 2.8,
                "forecast": 2.4,
                "previous": 2.4,
                "timestamp": (now - timedelta(hours=1)).isoformat(),
                "source": "MIC",
            },
        ]