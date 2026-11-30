from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from ingestion.normalizer import FeedNormalizer, RawFeedItem
from intelligence.central_bank import CentralBankStanceEngine
from intelligence.macro_context import MacroContext
from intelligence.release import ReleaseResult


PUBLIC_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

CENTRAL_BANK_RSS_FEEDS: dict[str, str] = {
    "FED": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    "ECB": "https://www.ecb.europa.eu/rss/press.html",
    "BOE": "https://www.bankofengland.co.uk/rss/news",
    "BOJ": "https://www.boj.or.jp/en/rss/whatsnew.xml",
}

CURRENCY_EVENT_MAP: dict[tuple[str, str], str] = {
    ("USD", "unemployment rate"): "UNRATE",
    ("USD", "cpi"): "CPIAUCSL",
    ("USD", "consumer price index"): "CPIAUCSL",
    ("USD", "core cpi"): "CPIAUCSL",
    ("USD", "non-farm employment change"): "PAYEMS",
    ("USD", "nonfarm payrolls"): "PAYEMS",
    ("USD", "gdp"): "GDPC1",
    ("USD", "advance gdp"): "GDPC1",
    ("USD", "final gdp"): "GDPC1",
    ("USD", "retail sales"): "RSAFS",
    ("USD", "core retail sales"): "RSAFS",
    ("USD", "industrial production"): "INDPRO",
    ("USD", "federal funds rate"): "FEDFUNDS",
    ("USD", "fomc statement"): "FEDFUNDS",
    ("EUR", "cpi"): "EUR_CPI",
    ("EUR", "core cpi"): "EUR_CPI",
    ("EUR", "gdp"): "EUR_GDP",
    ("EUR", "unemployment rate"): "EUR_UNRATE",
    ("EUR", "main refinancing rate"): "ECB_RATE",
    ("EUR", "monetary policy statement"): "ECB_RATE",
    ("GBP", "cpi"): "GBP_CPI",
    ("GBP", "gdp"): "GBP_GDP",
    ("GBP", "unemployment rate"): "GBP_UNRATE",
    ("GBP", "official bank rate"): "BOE_RATE",
    ("JPY", "national core cpi"): "JPY_CPI",
    ("JPY", "tokyo core cpi"): "JPY_CPI",
    ("JPY", "gdp"): "JPY_GDP",
    ("JPY", "unemployment rate"): "JPY_UNRATE",
    ("JPY", "boj policy rate"): "BOJ_RATE",
}


def parse_numeric_value(raw: Any) -> float | None:
    """
    Parse macroeconomic string values such as '3.4%', '215K', '-0.2%', or '1.5B'
    into clean floats. Returns None when empty or non-numeric.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)

    text = str(raw).strip()
    if not text or text.lower() in {"na", "n/a", "null", "none", "-", "."}:
        return None

    cleaned = text.replace(",", "").replace("%", "").strip()
    match = re.match(r"^([+-]?\d+(?:\.\d+)?)\s*([kKmMbBtT]?)$", cleaned)
    if not match:
        return None

    return float(match.group(1))


class SeenEventTracker:
    """
    Tracks processed external feed event UIDs so repeated polling never
    re-ingests the same economic release or central bank statement.
    """

    def __init__(self, state_dir: str = ".nifda_state"):
        self.state_dir = Path(state_dir)
        self.seen_file = self.state_dir / "seen_events.json"

    def load(self) -> set[str]:
        if not self.seen_file.exists():
            return set()
        data = json.loads(self.seen_file.read_text(encoding="utf-8"))
        return set(data if isinstance(data, list) else [])

    def save(self, seen_ids: set[str]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.seen_file.write_text(
            json.dumps(sorted(seen_ids), indent=2),
            encoding="utf-8",
        )


class LivePublicCalendarAdapter:
    """
    Fetches and normalizes live weekly economic calendar releases across
    USD, EUR, GBP, and JPY without requiring paid API keys.
    """

    def __init__(
        self,
        feed_url: str = PUBLIC_CALENDAR_URL,
        normalizer: FeedNormalizer | None = None,
        timeout_seconds: float = 10.0,
    ):
        self.feed_url = feed_url
        self.normalizer = normalizer or FeedNormalizer()
        self.timeout_seconds = timeout_seconds

    def fetch_raw_entries(self) -> list[dict[str, Any]]:
        req = Request(self.feed_url, headers={"User-Agent": "NIFDA-AI/2.0"})
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload if isinstance(payload, list) else payload.get("events", [])

    def map_indicator(self, currency: str, title: str) -> str | None:
        ccy = currency.upper().strip()
        lower_title = title.lower().strip()
        if (ccy, lower_title) in CURRENCY_EVENT_MAP:
            return CURRENCY_EVENT_MAP[(ccy, lower_title)]
        for (mapped_ccy, keyword), indicator_id in CURRENCY_EVENT_MAP.items():
            if mapped_ccy == ccy and keyword in lower_title:
                return indicator_id
        return None

    def ingest_entries(
        self,
        entries: list[dict[str, Any]],
        context: MacroContext | None = None,
        seen_ids: set[str] | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult], set[str]]:
        target = context or MacroContext()
        tracked = set(seen_ids) if seen_ids is not None else set()
        items: list[RawFeedItem] = []

        for entry in entries:
            actual = parse_numeric_value(entry.get("actual"))
            if actual is None:
                continue

            currency = str(entry.get("country") or entry.get("currency") or "").upper().strip()
            title = str(entry.get("title") or entry.get("event_name") or "").strip()
            indicator_id = (
                str(entry["indicator_id"]).upper().strip()
                if entry.get("indicator_id")
                else self.map_indicator(currency, title)
            )
            if not indicator_id:
                continue

            raw_date = str(entry.get("date") or entry.get("timestamp") or "")
            uid = f"CAL::{indicator_id}::{raw_date}::{actual}"
            if uid in tracked:
                continue

            ts = self._parse_timestamp(raw_date)
            forecast = parse_numeric_value(entry.get("forecast"))
            previous = parse_numeric_value(entry.get("previous"))

            items.append(
                RawFeedItem(
                    indicator_id=indicator_id,
                    actual=actual,
                    forecast=forecast,
                    previous=previous,
                    timestamp=ts,
                    event_name=title or None,
                    source=str(entry.get("source", "PUBLIC_CALENDAR")),
                )
            )
            tracked.add(uid)

        target, results = self.normalizer.ingest_items(items, context=target)
        return target, results, tracked

    def poll_live(
        self,
        context: MacroContext | None = None,
        seen_ids: set[str] | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult], set[str]]:
        entries = self.fetch_raw_entries()
        return self.ingest_entries(entries, context=context, seen_ids=seen_ids)

    @staticmethod
    def _parse_timestamp(raw_date: str) -> datetime:
        if not raw_date:
            return datetime.now(timezone.utc)
        try:
            dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return datetime.now(timezone.utc)


class CentralBankRSSAdapter:
    """
    Parses official central bank RSS/XML feeds (FED, ECB, BOE, BOJ) and converts
    new monetary policy headlines/summaries into ReleaseResult signals.
    """

    def __init__(
        self,
        stance_engine: CentralBankStanceEngine | None = None,
        timeout_seconds: float = 10.0,
    ):
        self.stance_engine = stance_engine or CentralBankStanceEngine()
        self.timeout_seconds = timeout_seconds

    def fetch_xml(self, url: str) -> str:
        req = Request(url, headers={"User-Agent": "NIFDA-AI/2.0"})
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def ingest_xml(
        self,
        bank: str,
        xml_content: str,
        context: MacroContext | None = None,
        seen_ids: set[str] | None = None,
    ) -> tuple[MacroContext, list[ReleaseResult], set[str]]:
        target = context or MacroContext()
        tracked = set(seen_ids) if seen_ids is not None else set()
        results: list[ReleaseResult] = []
        bank_code = bank.upper().strip()

        root = ET.fromstring(xml_content)
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            description = (item.findtext("description") or "").strip()
            guid = (item.findtext("guid") or item.findtext("link") or title).strip()
            if not guid:
                continue

            uid = f"RSS::{bank_code}::{guid}"
            if uid in tracked:
                continue

            combined_text = f"{title}. {description}"
            assessment = self.stance_engine.classify(bank_code, combined_text)
            if assessment.stance == "NEUTRAL":
                tracked.add(uid)
                continue

            release = self.stance_engine.to_release(
                bank_code,
                combined_text,
                timestamp=datetime.now(timezone.utc),
            )
            target.add_release(release)
            results.append(release)
            tracked.add(uid)

        return target, results, tracked