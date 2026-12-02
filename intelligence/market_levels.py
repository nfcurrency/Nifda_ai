from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

try:
    import MetaTrader5 as mt5  # Optional: active automatically when installed & MT5 is open
except ImportError:
    mt5 = None  # type: ignore[assignment]


EAT = timezone(timedelta(hours=3), name="EAT")

# Exact Kenyan Time (EAT) session windows in minutes from midnight (00:00 EAT)
SESSION_WINDOWS_EAT: dict[str, tuple[int, int, str]] = {
    "ASIA": (2 * 60, 8 * 60 + 30, "02:00-08:30 EAT"),
    "FRANKFURT": (9 * 60 + 50, 10 * 60 + 50, "09:50-10:50 EAT"),
    "LONDON": (11 * 60, 12 * 60 + 30, "11:00-12:30 EAT"),
    "NEW_YORK": (17 * 60, 18 * 60, "17:00-18:00 EAT"),
}

YAHOO_TICKER_MAP: dict[str, str] = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "EURJPY": "EURJPY=X",
    "GBPJPY": "GBPJPY=X",
    "EURGBP": "EURGBP=X",
    "XAUUSD": "GC=F",
    "US_EQUITIES": "NQ=F",
}

MT5_SYMBOL_CANDIDATES: dict[str, list[str]] = {
    "EURUSD": ["EURUSD"],
    "GBPUSD": ["GBPUSD"],
    "USDJPY": ["USDJPY"],
    "EURJPY": ["EURJPY"],
    "GBPJPY": ["GBPJPY"],
    "EURGBP": ["EURGBP"],
    "XAUUSD": ["XAUUSD", "GOLD"],
    "US_EQUITIES": ["US100", "NAS100", "USTEC", "NDX"],
}

INSTRUMENT_CURRENCIES: dict[str, set[str]] = {
    "EURUSD": {"EUR", "USD"},
    "GBPUSD": {"GBP", "USD"},
    "USDJPY": {"USD", "JPY"},
    "EURJPY": {"EUR", "JPY"},
    "GBPJPY": {"GBP", "JPY"},
    "EURGBP": {"EUR", "GBP"},
    "XAUUSD": {"USD"},
    "US_EQUITIES": {"USD"},
}

EQ_TOLERANCE_MAP: dict[str, float] = {
    "EURUSD": 0.00045,
    "GBPUSD": 0.00055,
    "USDJPY": 0.045,
    "EURJPY": 0.055,
    "GBPJPY": 0.065,
    "EURGBP": 0.00040,
    "XAUUSD": 2.50,
    "US_EQUITIES": 28.0,
}

FALLBACK_MARKET_DATA: dict[str, dict[str, Any]] = {
    "EURUSD": {
        "current": 1.08886,
        "pdh": 1.09866,
        "pdl": 1.09353,
        "pwh": 1.10020,
        "pwl": 1.08820,
        "pmh": 1.12853,
        "pml": 1.11095,
        "asian_high": 1.09401,
        "asian_low": 1.09075,
        "frankfurt_high": 1.09240,
        "frankfurt_low": 1.09050,
        "london_high": 1.09252,
        "london_low": 1.08980,
        "ny_high": 1.08960,
        "ny_low": 1.08690,
        "eqh": 1.09401,
        "eql": 1.08690,
        "h1_bearish_fvg": "1.09340-1.09410",
        "h1_bullish_fvg": None,
        "adr_5d": 0.00780,
        "today_high": 1.09401,
        "today_low": 1.08690,
    },
    "GBPUSD": {
        "current": 1.26850,
        "pdh": 1.27300,
        "pdl": 1.26300,
        "pwh": 1.27650,
        "pwl": 1.26100,
        "pmh": 1.28100,
        "pml": 1.25600,
        "asian_high": 1.27020,
        "asian_low": 1.26680,
        "frankfurt_high": 1.27060,
        "frankfurt_low": 1.26720,
        "london_high": 1.27100,
        "london_low": 1.26600,
        "ny_high": 1.26980,
        "ny_low": 1.26650,
        "eqh": 1.27280,
        "eql": 1.26300,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 0.00950,
        "today_high": 1.27100,
        "today_low": 1.26600,
    },
    "USDJPY": {
        "current": 150.250,
        "pdh": 150.850,
        "pdl": 149.400,
        "pwh": 151.200,
        "pwl": 149.100,
        "pmh": 151.900,
        "pml": 148.200,
        "asian_high": 150.450,
        "asian_low": 149.950,
        "frankfurt_high": 150.500,
        "frankfurt_low": 150.050,
        "london_high": 150.550,
        "london_low": 149.850,
        "ny_high": 150.480,
        "ny_low": 149.900,
        "eqh": 150.850,
        "eql": 149.420,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 1.350,
        "today_high": 150.550,
        "today_low": 149.850,
    },
    "EURJPY": {
        "current": 158.390,
        "pdh": 159.100,
        "pdl": 157.600,
        "pwh": 159.550,
        "pwl": 157.200,
        "pmh": 160.200,
        "pml": 156.500,
        "asian_high": 158.650,
        "asian_low": 158.100,
        "frankfurt_high": 158.700,
        "frankfurt_low": 158.150,
        "london_high": 158.750,
        "london_low": 158.000,
        "ny_high": 158.600,
        "ny_low": 158.050,
        "eqh": 159.080,
        "eql": 157.600,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 1.420,
        "today_high": 158.750,
        "today_low": 158.000,
    },
    "GBPJPY": {
        "current": 190.580,
        "pdh": 191.400,
        "pdl": 189.750,
        "pwh": 191.900,
        "pwl": 189.300,
        "pmh": 192.600,
        "pml": 188.400,
        "asian_high": 190.900,
        "asian_low": 190.250,
        "frankfurt_high": 190.980,
        "frankfurt_low": 190.300,
        "london_high": 191.050,
        "london_low": 190.150,
        "ny_high": 190.850,
        "ny_low": 190.200,
        "eqh": 191.400,
        "eql": 189.780,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 1.650,
        "today_high": 191.050,
        "today_low": 190.150,
    },
    "EURGBP": {
        "current": 0.83100,
        "pdh": 0.83420,
        "pdl": 0.82850,
        "pwh": 0.83600,
        "pwl": 0.82700,
        "pmh": 0.83900,
        "pml": 0.82500,
        "asian_high": 0.83220,
        "asian_low": 0.83000,
        "frankfurt_high": 0.83240,
        "frankfurt_low": 0.83010,
        "london_high": 0.83260,
        "london_low": 0.82980,
        "ny_high": 0.83200,
        "ny_low": 0.83020,
        "eqh": 0.83400,
        "eql": 0.82850,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 0.00520,
        "today_high": 0.83260,
        "today_low": 0.82980,
    },
    "XAUUSD": {
        "current": 2648.50,
        "pdh": 2665.00,
        "pdl": 2632.00,
        "pwh": 2678.00,
        "pwl": 2618.00,
        "pmh": 2692.00,
        "pml": 2595.00,
        "asian_high": 2654.00,
        "asian_low": 2641.00,
        "frankfurt_high": 2656.00,
        "frankfurt_low": 2643.00,
        "london_high": 2657.50,
        "london_low": 2639.00,
        "ny_high": 2655.00,
        "ny_low": 2640.00,
        "eqh": 2664.20,
        "eql": 2632.80,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 32.50,
        "today_high": 2657.50,
        "today_low": 2639.00,
    },
    "US_EQUITIES": {
        "current": 20940.00,
        "pdh": 21080.00,
        "pdl": 20790.00,
        "pwh": 21160.00,
        "pwl": 20690.00,
        "pmh": 21290.00,
        "pml": 20450.00,
        "asian_high": 20980.00,
        "asian_low": 20890.00,
        "frankfurt_high": 20995.00,
        "frankfurt_low": 20900.00,
        "london_high": 21010.00,
        "london_low": 20870.00,
        "ny_high": 21000.00,
        "ny_low": 20885.00,
        "eqh": 21075.00,
        "eql": 20790.00,
        "h1_bearish_fvg": None,
        "h1_bullish_fvg": None,
        "adr_5d": 285.00,
        "today_high": 21010.00,
        "today_low": 20870.00,
    },
}


def format_price(symbol: str, value: float) -> str:
    sym = symbol.upper()
    if sym.endswith("JPY"):
        return f"{value:.3f}"
    if sym in {"XAUUSD", "US_EQUITIES"}:
        return f"{value:.2f}"
    return f"{value:.5f}"


def detect_active_eat_killzone(utc_time: datetime) -> tuple[bool, str]:
    """
    Check whether `utc_time` falls inside one of your exact Kenyan Time (EAT)
    trading sessions:
      - ASIA:      02:00 - 08:30 EAT
      - FRANKFURT: 09:50 - 10:50 EAT
      - LONDON:    11:00 - 12:30 EAT
      - NEW YORK:  17:00 - 18:00 EAT
    """
    ts = utc_time if utc_time.tzinfo else utc_time.replace(tzinfo=timezone.utc)
    eat_dt = ts.astimezone(EAT)
    mins = eat_dt.hour * 60 + eat_dt.minute

    ordered_keys = ["ASIA", "FRANKFURT", "LONDON", "NEW_YORK"]
    for key in ordered_keys:
        start_m, end_m, label = SESSION_WINDOWS_EAT[key]
        if start_m <= mins < end_m:
            return True, f"ACTIVE: {key} ({label})"

    for key in ordered_keys:
        start_m, _, label = SESSION_WINDOWS_EAT[key]
        if mins < start_m:
            return False, f"OFF-WINDOW (NEXT: {key} {label})"

    return False, "OFF-WINDOW (NEXT: ASIA 02:00-08:30 EAT)"


def extract_eat_session_extremes(
    bars: list[tuple[datetime, float, float, float]],
    target_eat_date: Any,
    current_eat_mins: int | None = None,
) -> dict[str, float | None]:
    """
    Compute exact session Highs and Lows on `target_eat_date` using exact
    Kenyan Time (EAT) windows:
      - ASIA:      02:00 - 08:30 EAT
      - FRANKFURT: 09:50 - 10:50 EAT
      - LONDON:    11:00 - 12:30 EAT
      - NEW_YORK:  17:00 - 18:00 EAT
    """
    day_bars = [
        (dt.astimezone(EAT), hi, lo, cl)
        for dt, hi, lo, cl in bars
        if dt.astimezone(EAT).date() == target_eat_date
    ]

    result: dict[str, float | None] = {
        "asian_high": None,
        "asian_low": None,
        "frankfurt_high": None,
        "frankfurt_low": None,
        "london_high": None,
        "london_low": None,
        "ny_high": None,
        "ny_low": None,
    }

    field_map = {
        "ASIA": ("asian_high", "asian_low"),
        "FRANKFURT": ("frankfurt_high", "frankfurt_low"),
        "LONDON": ("london_high", "london_low"),
        "NEW_YORK": ("ny_high", "ny_low"),
    }

    for key, (hi_field, lo_field) in field_map.items():
        start_m, end_m, _ = SESSION_WINDOWS_EAT[key]
        if current_eat_mins is not None and current_eat_mins < end_m:
            continue
        sess_bars = [
            b
            for b in day_bars
            if start_m <= (b[0].hour * 60 + b[0].minute) < end_m
        ]
        if sess_bars:
            result[hi_field] = max(b[1] for b in sess_bars)
            result[lo_field] = min(b[2] for b in sess_bars)

    return result


def detect_equal_levels(
    highs: list[float],
    lows: list[float],
    tolerance: float,
    current_price: float | None = None,
) -> tuple[float | None, float | None]:
    """
    Scan swing highs and swing lows for UNSWEPT Equal Highs (EQH > current_price)
    and UNSWEPT Equal Lows (EQL < current_price) resting within `tolerance`.
    """
    pivot_highs: list[tuple[int, float]] = []
    pivot_lows: list[tuple[int, float]] = []

    for i in range(1, len(highs) - 1):
        if highs[i] >= highs[i - 1] and highs[i] >= highs[i + 1]:
            pivot_highs.append((i, highs[i]))
        if lows[i] <= lows[i - 1] and lows[i] <= lows[i + 1]:
            pivot_lows.append((i, lows[i]))

    eqh: float | None = None
    for idx_b in range(len(pivot_highs) - 1, 0, -1):
        pos_b, val_b = pivot_highs[idx_b]
        for idx_a in range(idx_b - 1, -1, -1):
            pos_a, val_a = pivot_highs[idx_a]
            if pos_b - pos_a < 2 or abs(val_b - val_a) > tolerance:
                continue
            pool_hi = max(val_a, val_b)
            if any(h > pool_hi for h in highs[pos_b + 1 :]):
                continue
            if current_price is not None and pool_hi <= current_price:
                continue
            eqh = pool_hi
            break
        if eqh is not None:
            break

    eql: float | None = None
    for idx_b in range(len(pivot_lows) - 1, 0, -1):
        pos_b, val_b = pivot_lows[idx_b]
        for idx_a in range(idx_b - 1, -1, -1):
            pos_a, val_a = pivot_lows[idx_a]
            if pos_b - pos_a < 2 or abs(val_b - val_a) > tolerance:
                continue
            pool_lo = min(val_a, val_b)
            if any(lo < pool_lo for lo in lows[pos_b + 1 :]):
                continue
            if current_price is not None and pool_lo >= current_price:
                continue
            eql = pool_lo
            break
        if eql is not None:
            break

    return eqh, eql


def detect_unmitigated_h1_fvgs(
    symbol: str,
    hourly_bars: list[tuple[datetime, float, float, float]],
    current_price: float,
) -> tuple[str | None, str | None]:
    """
    Detect the closest unmitigated 3-candle 1-Hour Fair Value Gaps (H1 FVG):
      - Bearish H1 FVG above current_price: bar[i-2].low > bar[i].high
      - Bullish H1 FVG below current_price: bar[i-2].high < bar[i].low
    Returns (bearish_fvg_str, bullish_fvg_str).
    """
    if len(hourly_bars) < 4:
        return None, None

    bars = hourly_bars[-36:]
    best_bear: tuple[float, str] | None = None
    best_bull: tuple[float, str] | None = None

    for i in range(2, len(bars)):
        hi_prev2, lo_prev2 = bars[i - 2][1], bars[i - 2][2]
        hi_curr, lo_curr = bars[i][1], bars[i][2]

        # Bearish FVG: gap between candle i high (bottom) and candle i-2 low (top)
        if lo_prev2 > hi_curr:
            fvg_bot, fvg_top = hi_curr, lo_prev2
            # Unmitigated if no subsequent bar closed cleanly above fvg_top and price is below fvg_top
            if current_price < fvg_top and not any(b[3] > fvg_top for b in bars[i + 1 :]):
                dist = abs(fvg_bot - current_price)
                label = f"{format_price(symbol, fvg_bot)}-{format_price(symbol, fvg_top)}"
                if best_bear is None or dist < best_bear[0]:
                    best_bear = (dist, label)

        # Bullish FVG: gap between candle i-2 high (bottom) and candle i low (top)
        if hi_prev2 < lo_curr:
            fvg_bot, fvg_top = hi_prev2, lo_curr
            # Unmitigated if no subsequent bar closed cleanly below fvg_bot and price is above fvg_bot
            if current_price > fvg_bot and not any(b[3] < fvg_bot for b in bars[i + 1 :]):
                dist = abs(current_price - fvg_top)
                label = f"{format_price(symbol, fvg_bot)}-{format_price(symbol, fvg_top)}"
                if best_bull is None or dist < best_bull[0]:
                    best_bull = (dist, label)

    return (best_bear[1] if best_bear else None), (best_bull[1] if best_bull else None)


def is_wick_rejection_sweep(
    bars: list[tuple[datetime, float, float, float]],
    level: float,
    direction: str,
    current_price: float,
) -> bool:
    if not bars:
        return False

    if direction == 'BEARISH':
        if current_price >= level:
            return False
        if any(b[3] > level for b in bars):
            return False
        return any(b[1] > level and b[3] <= level for b in bars)

    if direction == 'BULLISH':
        if current_price <= level:
            return False
        if any(b[3] < level for b in bars):
            return False
        return any(b[2] < level and b[3] >= level for b in bars)

    return False


def check_pre_news_lockout(
    symbol: str,
    upcoming_events: list[Any] | None,
    reference_time: datetime,
    lockout_minutes: int = 30,
) -> str | None:
    """
    Return a warning string if a HIGH-impact economic release for any currency
    in `symbol` is scheduled within `lockout_minutes` (or within 5 mins post-release).
    """
    if not upcoming_events:
        return None
    relevant_ccys = INSTRUMENT_CURRENCIES.get(symbol.upper(), set())
    if not relevant_ccys:
        return None

    now = reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=timezone.utc)
    for ev in upcoming_events:
        impact = str(getattr(ev, "impact", "")).upper()
        ccy = str(getattr(ev, "currency", "")).upper()
        if impact != "HIGH" or ccy not in relevant_ccys:
            continue
        raw_time = getattr(ev, "scheduled_utc", None) or getattr(ev, "timestamp_utc", None)
        if not raw_time:
            continue
        try:
            ev_dt = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            mins_until = (ev_dt - now).total_seconds() / 60.0
            if -5.0 <= mins_until <= float(lockout_minutes):
                title = str(getattr(ev, "title", "High-Impact Event"))
                if mins_until >= 0:
                    return f"{ccy} {title} in {int(round(mins_until))}m"
                return f"{ccy} {title} just released"
        except ValueError:
            continue
    return None


@dataclass(frozen=True)
class InstrumentPlaybook:
    """
    Live spot price, ADR exhaustion metric, multi-timeframe liquidity pools
    (PDH/PDL, PWH/PWL, PMH/PML, exact EAT Asia/Frankfurt/London/NY sessions,
    unswept EQH/EQL, unmitigated H1 FVGs), wick-rejection sweep status,
    pre-news lockout state, and >1H POI + M15 entry playbook.
    """

    symbol: str
    current_price: float
    pdh: float
    pdl: float
    pwh: float
    pwl: float
    pmh: float
    pml: float
    asian_high: float | None
    asian_low: float | None
    frankfurt_high: float | None
    frankfurt_low: float | None
    london_high: float | None
    london_low: float | None
    ny_high: float | None
    ny_low: float | None
    eqh: float | None
    eql: float | None
    h1_bearish_fvg: str | None
    h1_bullish_fvg: str | None
    adr_5d: float
    today_range: float
    adr_used_pct: float
    sweep_status: str
    setup_status: str
    price_formatted: str
    watch_levels: str
    price_zone: str
    playbook: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InstrumentPlaybook":
        pdh = float(data.get("pdh", 0.0))
        pdl = float(data.get("pdl", 0.0))
        return cls(
            symbol=str(data.get("symbol", "")),
            current_price=float(data.get("current_price", 0.0)),
            pdh=pdh,
            pdl=pdl,
            pwh=float(data.get("pwh", pdh)),
            pwl=float(data.get("pwl", pdl)),
            pmh=float(data.get("pmh", data.get("range_high", 0.0))),
            pml=float(data.get("pml", data.get("range_low", 0.0))),
            asian_high=float(data["asian_high"]) if data.get("asian_high") is not None else None,
            asian_low=float(data["asian_low"]) if data.get("asian_low") is not None else None,
            frankfurt_high=float(data["frankfurt_high"]) if data.get("frankfurt_high") is not None else None,
            frankfurt_low=float(data["frankfurt_low"]) if data.get("frankfurt_low") is not None else None,
            london_high=float(data["london_high"]) if data.get("london_high") is not None else None,
            london_low=float(data["london_low"]) if data.get("london_low") is not None else None,
            ny_high=float(data["ny_high"]) if data.get("ny_high") is not None else None,
            ny_low=float(data["ny_low"]) if data.get("ny_low") is not None else None,
            eqh=float(data["eqh"]) if data.get("eqh") is not None else None,
            eql=float(data["eql"]) if data.get("eql") is not None else None,
            h1_bearish_fvg=str(data["h1_bearish_fvg"]) if data.get("h1_bearish_fvg") else None,
            h1_bullish_fvg=str(data["h1_bullish_fvg"]) if data.get("h1_bullish_fvg") else None,
            adr_5d=float(data.get("adr_5d", 0.0)),
            today_range=float(data.get("today_range", 0.0)),
            adr_used_pct=float(data.get("adr_used_pct", 0.0)),
            sweep_status=str(data.get("sweep_status", "UNTOUCHED")),
            setup_status=str(data.get("setup_status", "READY / WAIT")),
            price_formatted=str(data.get("price_formatted", "")),
            watch_levels=str(data.get("watch_levels", "")),
            price_zone=str(data.get("price_zone", "")),
            playbook=str(data.get("playbook", "")),
            source=str(data.get("source", "REFERENCE_LEVELS")),
        )


def summarize_feed_health(playbooks: dict[str, InstrumentPlaybook]) -> tuple[str, str]:
    """
    Return (label, tone) summarizing live market quote connectivity.
    """
    if not playbooks:
        return "DATA: INITIALIZING", "neut"
    sources = {pb.source for pb in playbooks.values()}
    if "MT5_LIVE" in sources:
        return "DATA: MT5 LIVE", "bull"
    if "LIVE_MARKET" in sources:
        return "DATA: YAHOO LIVE", "bull"
    return "DATA: FALLBACK WARNING", "bear"


class MarketLevelsEngine:
    """
    Fetches daily, 1-hour, and 5-minute OHLC data (from local MetaTrader 5 when
    active, or Yahoo Finance in parallel) to compute ADR exhaustion, liquidity
    pools, unmitigated H1 FVGs, wick-rejection sweeps, and pre-news lockouts.
    """

    def __init__(
        self,
        timeout_seconds: float = 5.0,
        enable_live_quotes: bool = True,
        enable_mt5: bool = True,
    ):
        self.timeout_seconds = timeout_seconds
        self.enable_live_quotes = enable_live_quotes
        self.enable_mt5 = enable_mt5

    def _fetch_yahoo_chart(self, ticker: str, interval: str, range_str: str) -> dict[str, Any]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval={interval}&range={range_str}"
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (NIFDA-AI/2.1)"})
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["chart"]["result"][0]

    @staticmethod
    def _parse_chart_bars(chart_result: dict[str, Any]) -> list[tuple[datetime, float, float, float]]:
        ts_list = chart_result.get("timestamp", [])
        quote = chart_result["indicators"]["quote"][0]
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        bars: list[tuple[datetime, float, float, float]] = []
        for ts_int, hi, lo, cl in zip(ts_list, highs, lows, closes):
            if hi is None or lo is None or cl is None:
                continue
            dt = datetime.fromtimestamp(int(ts_int), tz=timezone.utc)
            bars.append((dt, float(hi), float(lo), float(cl)))
        return bars

    def _fetch_mt5_structure(
        self,
        symbol: str,
        now: datetime,
    ) -> dict[str, Any] | None:
        if not self.enable_mt5 or mt5 is None:
            return None
        try:
            if not mt5.initialize():
                return None

            candidates = MT5_SYMBOL_CANDIDATES.get(symbol, [symbol])
            all_symbols = mt5.symbols_get() or []
            matched_name: str | None = None
            for cand in candidates:
                for s_info in all_symbols:
                    if s_info.name.upper().startswith(cand.upper()):
                        matched_name = s_info.name
                        break
                if matched_name:
                    break

            if not matched_name:
                return None

            mt5.symbol_select(matched_name, True)
            tick = mt5.symbol_info_tick(matched_name)
            d1_rates = mt5.copy_rates_from_pos(matched_name, mt5.TIMEFRAME_D1, 0, 35)
            h1_rates = mt5.copy_rates_from_pos(matched_name, mt5.TIMEFRAME_H1, 0, 72)
            m5_rates = mt5.copy_rates_from_pos(matched_name, mt5.TIMEFRAME_M5, 0, 600)

            if tick is None or d1_rates is None or len(d1_rates) < 6 or m5_rates is None or len(m5_rates) < 12:
                return None

            current = float(tick.bid or tick.last)
            now_eat = now.astimezone(EAT)

            completed_days: list[tuple[datetime, float, float]] = []
            for r in d1_rates:
                dt = datetime.fromtimestamp(int(r["time"]), tz=timezone.utc)
                if dt.date() < now.date():
                    completed_days.append((dt, float(r["high"]), float(r["low"])))

            if len(completed_days) < 5:
                return None

            pdh = completed_days[-1][1]
            pdl = completed_days[-1][2]
            adr_5d = sum(hi - lo for _, hi, lo in completed_days[-5:]) / 5.0

            prev_week_dt = now - timedelta(days=7)
            prev_iso = prev_week_dt.isocalendar()[:2]
            prev_week_bars = [(hi, lo) for dt, hi, lo in completed_days if dt.isocalendar()[:2] == prev_iso]
            pwh = max(hi for hi, _ in prev_week_bars) if prev_week_bars else max(hi for _, hi, _ in completed_days[-5:])
            pwl = min(lo for _, lo in prev_week_bars) if prev_week_bars else min(lo for _, _, lo in completed_days[-5:])

            prev_year = now.year - 1 if now.month == 1 else now.year
            prev_month = 12 if now.month == 1 else now.month - 1
            prev_month_bars = [
                (hi, lo) for dt, hi, lo in completed_days if dt.year == prev_year and dt.month == prev_month
            ]
            pmh = max(hi for hi, _ in prev_month_bars) if prev_month_bars else max(hi for _, hi, _ in completed_days[-22:])
            pml = min(lo for _, lo in prev_month_bars) if prev_month_bars else min(lo for _, _, lo in completed_days[-22:])

            m5_bars = [
                (
                    datetime.fromtimestamp(int(r["time"]), tz=timezone.utc),
                    float(r["high"]),
                    float(r["low"]),
                    float(r["close"]),
                )
                for r in m5_rates
            ]
            h1_bars = (
                [
                    (
                        datetime.fromtimestamp(int(r["time"]), tz=timezone.utc),
                        float(r["high"]),
                        float(r["low"]),
                        float(r["close"]),
                    )
                    for r in h1_rates
                ]
                if h1_rates is not None
                else m5_bars
            )

            eat_today_bars = [b for b in m5_bars if b[0].astimezone(EAT).date() == now_eat.date()]
            if not eat_today_bars:
                eat_today_bars = m5_bars[-24:]

            today_high = max(max(b[1] for b in eat_today_bars), current)
            today_low = min(min(b[2] for b in eat_today_bars), current)
            sess_extremes = extract_eat_session_extremes(m5_bars, now_eat.date(), now_eat.hour * 60 + now_eat.minute)

            tol = EQ_TOLERANCE_MAP.get(symbol, 0.0005)
            eqh, eql = detect_equal_levels(
                [b[1] for b in h1_bars[-48:]],
                [b[2] for b in h1_bars[-48:]],
                tol,
                current_price=current,
            )
            h1_bear_fvg, h1_bull_fvg = detect_unmitigated_h1_fvgs(symbol, h1_bars, current)

            return {
                "current": current,
                "pdh": pdh,
                "pdl": pdl,
                "pwh": pwh,
                "pwl": pwl,
                "pmh": pmh,
                "pml": pml,
                "asian_high": sess_extremes["asian_high"],
                "asian_low": sess_extremes["asian_low"],
                "frankfurt_high": sess_extremes["frankfurt_high"],
                "frankfurt_low": sess_extremes["frankfurt_low"],
                "london_high": sess_extremes["london_high"],
                "london_low": sess_extremes["london_low"],
                "ny_high": sess_extremes["ny_high"],
                "ny_low": sess_extremes["ny_low"],
                "eqh": eqh,
                "eql": eql,
                "h1_bearish_fvg": h1_bear_fvg,
                "h1_bullish_fvg": h1_bull_fvg,
                "adr_5d": adr_5d,
                "today_high": today_high,
                "today_low": today_low,
                "intraday_bars": eat_today_bars,
                "source": "MT5_LIVE",
            }
        except Exception:
            return None

    def fetch_market_structure(
        self,
        symbol: str,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        sym = symbol.upper()
        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now_eat = now.astimezone(EAT)

        if self.enable_live_quotes:
            mt5_data = self._fetch_mt5_structure(sym, now)
            if mt5_data is not None:
                return mt5_data

        ticker = YAHOO_TICKER_MAP.get(sym)
        if self.enable_live_quotes and ticker:
            try:
                daily_res = self._fetch_yahoo_chart(ticker, interval="1d", range_str="3mo")
                hourly_res = self._fetch_yahoo_chart(ticker, interval="1h", range_str="5d")
                try:
                    m5_res = self._fetch_yahoo_chart(ticker, interval="5m", range_str="5d")
                    intraday_bars = self._parse_chart_bars(m5_res)
                    intraday_meta = m5_res.get("meta", {})
                except Exception:
                    intraday_bars = []
                    intraday_meta = {}

                hourly_bars = self._parse_chart_bars(hourly_res)
                if not intraday_bars:
                    intraday_bars = hourly_bars
                    intraday_meta = hourly_res.get("meta", {})

                d_ts = daily_res.get("timestamp", [])
                d_quote = daily_res["indicators"]["quote"][0]
                d_highs = d_quote.get("high", [])
                d_lows = d_quote.get("low", [])

                completed_days: list[tuple[datetime, float, float]] = []
                for ts_int, hi, lo in zip(d_ts, d_highs, d_lows):
                    if hi is None or lo is None:
                        continue
                    dt = datetime.fromtimestamp(int(ts_int), tz=timezone.utc)
                    if dt.date() < now.date():
                        completed_days.append((dt, float(hi), float(lo)))

                if len(completed_days) >= 5 and intraday_bars:
                    pdh = completed_days[-1][1]
                    pdl = completed_days[-1][2]
                    last_5 = completed_days[-5:]
                    adr_5d = sum(hi - lo for _, hi, lo in last_5) / len(last_5)

                    prev_week_dt = now - timedelta(days=7)
                    prev_iso_year, prev_iso_week, _ = prev_week_dt.isocalendar()
                    prev_week_bars = [
                        (hi, lo)
                        for dt, hi, lo in completed_days
                        if dt.isocalendar()[:2] == (prev_iso_year, prev_iso_week)
                    ]
                    if prev_week_bars:
                        pwh = max(hi for hi, _ in prev_week_bars)
                        pwl = min(lo for _, lo in prev_week_bars)
                    else:
                        pwh = max(hi for _, hi, _ in completed_days[-5:])
                        pwl = min(lo for _, _, lo in completed_days[-5:])

                    prev_year = now.year - 1 if now.month == 1 else now.year
                    prev_month = 12 if now.month == 1 else now.month - 1
                    prev_month_bars = [
                        (hi, lo)
                        for dt, hi, lo in completed_days
                        if dt.year == prev_year and dt.month == prev_month
                    ]
                    if prev_month_bars:
                        pmh = max(hi for hi, _ in prev_month_bars)
                        pml = min(lo for _, lo in prev_month_bars)
                    else:
                        pmh = max(hi for _, hi, _ in completed_days[-22:])
                        pml = min(lo for _, _, lo in completed_days[-22:])

                    current = float(intraday_meta.get("regularMarketPrice") or intraday_bars[-1][3])

                    eat_today_bars = [
                        b for b in intraday_bars if b[0].astimezone(EAT).date() == now_eat.date()
                    ]
                    if not eat_today_bars:
                        eat_today_bars = intraday_bars[-24:]

                    today_high = max(max(b[1] for b in eat_today_bars), current)
                    today_low = min(min(b[2] for b in eat_today_bars), current)

                    sess_extremes = extract_eat_session_extremes(intraday_bars, now_eat.date(), now_eat.hour * 60 + now_eat.minute)

                    h1_source = hourly_bars if hourly_bars else intraday_bars
                    recent_h = [b[1] for b in h1_source[-48:]]
                    recent_l = [b[2] for b in h1_source[-48:]]
                    tol = EQ_TOLERANCE_MAP.get(sym, 0.0005)
                    eqh, eql = detect_equal_levels(
                        recent_h,
                        recent_l,
                        tol,
                        current_price=current,
                    )
                    h1_bear_fvg, h1_bull_fvg = detect_unmitigated_h1_fvgs(sym, h1_source, current)

                    return {
                        "current": current,
                        "pdh": pdh,
                        "pdl": pdl,
                        "pwh": pwh,
                        "pwl": pwl,
                        "pmh": pmh,
                        "pml": pml,
                        "asian_high": sess_extremes["asian_high"],
                        "asian_low": sess_extremes["asian_low"],
                        "frankfurt_high": sess_extremes["frankfurt_high"],
                        "frankfurt_low": sess_extremes["frankfurt_low"],
                        "london_high": sess_extremes["london_high"],
                        "london_low": sess_extremes["london_low"],
                        "ny_high": sess_extremes["ny_high"],
                        "ny_low": sess_extremes["ny_low"],
                        "eqh": eqh,
                        "eql": eql,
                        "h1_bearish_fvg": h1_bear_fvg,
                        "h1_bullish_fvg": h1_bull_fvg,
                        "adr_5d": adr_5d,
                        "today_high": today_high,
                        "today_low": today_low,
                        "intraday_bars": eat_today_bars,
                        "source": "LIVE_MARKET",
                    }
            except Exception:
                pass

        fb = dict(FALLBACK_MARKET_DATA.get(sym, FALLBACK_MARKET_DATA["EURUSD"]))
        fb["source"] = "REFERENCE_LEVELS"
        return fb

    def build_instrument_playbook(
        self,
        inst: Any,
        market_data: dict[str, Any] | None = None,
        reference_time: datetime | None = None,
        upcoming_events: list[Any] | None = None,
    ) -> InstrumentPlaybook:
        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        data = market_data if market_data is not None else self.fetch_market_structure(inst.symbol, reference_time=now)

        current = float(data["current"])
        pdh = float(data["pdh"])
        pdl = float(data["pdl"])
        pwh = float(data.get("pwh", pdh))
        pwl = float(data.get("pwl", pdl))
        pmh = float(data["pmh"])
        pml = float(data["pml"])
        asian_high = float(data["asian_high"]) if data.get("asian_high") is not None else None
        asian_low = float(data["asian_low"]) if data.get("asian_low") is not None else None
        frankfurt_high = float(data["frankfurt_high"]) if data.get("frankfurt_high") is not None else None
        frankfurt_low = float(data["frankfurt_low"]) if data.get("frankfurt_low") is not None else None
        london_high = float(data["london_high"]) if data.get("london_high") is not None else None
        london_low = float(data["london_low"]) if data.get("london_low") is not None else None
        ny_high = float(data["ny_high"]) if data.get("ny_high") is not None else None
        ny_low = float(data["ny_low"]) if data.get("ny_low") is not None else None
        eqh = float(data["eqh"]) if data.get("eqh") is not None else None
        eql = float(data["eql"]) if data.get("eql") is not None else None
        h1_bearish_fvg = str(data["h1_bearish_fvg"]) if data.get("h1_bearish_fvg") else None
        h1_bullish_fvg = str(data["h1_bullish_fvg"]) if data.get("h1_bullish_fvg") else None
        adr_5d = float(data["adr_5d"])
        today_high = float(data["today_high"])
        today_low = float(data["today_low"])
        intraday_bars: list[tuple[datetime, float, float, float]] = data.get("intraday_bars") or []
        source = str(data.get("source", "REFERENCE_LEVELS"))

        today_range = max(today_high - today_low, 0.0)
        adr_used_pct = round((today_range / adr_5d) * 100.0, 1) if adr_5d > 0 else 0.0

        p_str = format_price(inst.symbol, current)
        pdh_str = format_price(inst.symbol, pdh)
        pdl_str = format_price(inst.symbol, pdl)
        pwh_str = format_price(inst.symbol, pwh)
        pwl_str = format_price(inst.symbol, pwl)
        pmh_str = format_price(inst.symbol, pmh)
        pml_str = format_price(inst.symbol, pml)

        mid = (pdh + pdl) / 2.0
        if current > pdh:
            zone = "ABOVE PDH"
        elif current < pdl:
            zone = "BELOW PDL"
        elif current >= mid:
            zone = "PREMIUM"
        else:
            zone = "DISCOUNT"

        # Detect true wick-rejection sweeps (rejects candle-close breakouts)
        sweep_status = "UNTOUCHED"
        swept_bearish_pool: str | None = None
        swept_bullish_pool: str | None = None

        bearish_pools: list[tuple[str, float | None]] = [
            ("PMH", pmh),
            ("PWH", pwh),
            ("PDH", pdh),
            ("NY HIGH", ny_high),
            ("LDN HIGH", london_high),
            ("FF HIGH", frankfurt_high),
            ("ASIA HIGH", asian_high),
            ("EQH", eqh),
        ]
        session_end_map = {
            "ASIA HIGH": SESSION_WINDOWS_EAT["ASIA"][1],
            "ASIA LOW": SESSION_WINDOWS_EAT["ASIA"][1],
            "FF HIGH": SESSION_WINDOWS_EAT["FRANKFURT"][1],
            "FF LOW": SESSION_WINDOWS_EAT["FRANKFURT"][1],
            "LDN HIGH": SESSION_WINDOWS_EAT["LONDON"][1],
            "LDN LOW": SESSION_WINDOWS_EAT["LONDON"][1],
            "NY HIGH": SESSION_WINDOWS_EAT["NEW_YORK"][1],
            "NY LOW": SESSION_WINDOWS_EAT["NEW_YORK"][1],
        }

        for label, lvl in bearish_pools:
            if lvl is None:
                continue
            if intraday_bars:
                min_m = session_end_map.get(label)
                check_bars = (
                    [b for b in intraday_bars if (b[0].astimezone(EAT).hour * 60 + b[0].astimezone(EAT).minute) >= min_m]
                    if min_m is not None
                    else intraday_bars
                )
                swept = is_wick_rejection_sweep(check_bars, lvl, "BEARISH", current)
            else:
                swept = today_high > lvl and current < lvl
            if swept:
                swept_bearish_pool = f"{label} ({format_price(inst.symbol, lvl)})"
                break

        bullish_pools: list[tuple[str, float | None]] = [
            ("PML", pml),
            ("PWL", pwl),
            ("PDL", pdl),
            ("NY LOW", ny_low),
            ("LDN LOW", london_low),
            ("FF LOW", frankfurt_low),
            ("ASIA LOW", asian_low),
            ("EQL", eql),
        ]
        for label, lvl in bullish_pools:
            if lvl is None:
                continue
            if intraday_bars:
                min_m = session_end_map.get(label)
                check_bars = (
                    [b for b in intraday_bars if (b[0].astimezone(EAT).hour * 60 + b[0].astimezone(EAT).minute) >= min_m]
                    if min_m is not None
                    else intraday_bars
                )
                swept = is_wick_rejection_sweep(check_bars, lvl, "BULLISH", current)
            else:
                swept = today_low < lvl and current > lvl
            if swept:
                swept_bullish_pool = f"{label} ({format_price(inst.symbol, lvl)})"
                break

        if swept_bearish_pool:
            sweep_status = f"SWEPT {swept_bearish_pool}"
        elif swept_bullish_pool:
            sweep_status = f"SWEPT {swept_bullish_pool}"

        level_parts = [
            f"PDH {pdh_str} / PDL {pdl_str}",
            f"PWH {pwh_str} / PWL {pwl_str}",
            f"PMH {pmh_str} / PML {pml_str}",
        ]
        if asian_high is not None and asian_low is not None:
            level_parts.append(
                f"ASIA {format_price(inst.symbol, asian_high)} / {format_price(inst.symbol, asian_low)}"
            )
        if frankfurt_high is not None and frankfurt_low is not None:
            level_parts.append(
                f"FF {format_price(inst.symbol, frankfurt_high)} / {format_price(inst.symbol, frankfurt_low)}"
            )
        if london_high is not None and london_low is not None:
            level_parts.append(
                f"LDN {format_price(inst.symbol, london_high)} / {format_price(inst.symbol, london_low)}"
            )
        if ny_high is not None and ny_low is not None:
            level_parts.append(
                f"NY {format_price(inst.symbol, ny_high)} / {format_price(inst.symbol, ny_low)}"
            )
        if eqh is not None or eql is not None:
            eqh_txt = format_price(inst.symbol, eqh) if eqh is not None else "-"
            eql_txt = format_price(inst.symbol, eql) if eql is not None else "-"
            level_parts.append(f"EQH {eqh_txt} / EQL {eql_txt}")
        if h1_bearish_fvg or h1_bullish_fvg:
            fvg_txt = h1_bearish_fvg or h1_bullish_fvg
            level_parts.append(f"H1 FVG {fvg_txt}")

        watch_levels = " | ".join(level_parts)

        near_today_low = today_range > 0 and ((current - today_low) / today_range) <= 0.30
        near_today_high = today_range > 0 and ((today_high - current) / today_range) <= 0.30
        in_killzone, killzone_label = detect_active_eat_killzone(now)
        news_lockout = check_pre_news_lockout(inst.symbol, upcoming_events, now)

        if news_lockout:
            setup_status = "NEWS LOCKOUT"
            playbook = (
                f"NEWS LOCKOUT ({news_lockout}): High-impact release imminent. Freeze new entries "
                f"and protect drawdown until post-news spread & M15 structure settle."
            )
        elif inst.alignment == "CONFLICTED":
            setup_status = "CONFLICTED"
            playbook = (
                f"CONFLICTED: Structural macro & intraday shock clash. Stay flat between "
                f"PDL {pdl_str} and PDH {pdh_str} until alignment confirms."
            )
        elif inst.final_bias == "BEARISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            poi_label = f"H1 Bearish FVG ({h1_bearish_fvg})" if h1_bearish_fvg else ">1H bearish POI (OB/FVG)"
            if adr_used_pct >= 85.0 and near_today_low:
                setup_status = "PLAYED OUT"
                playbook = (
                    f"PLAYED OUT ({adr_used_pct:.0f}% ADR USED): Daily expansion already exhausted near lows. "
                    f"Do NOT chase shortsâ€”wait for next session reset or deep pullback into {poi_label}."
                )
            elif swept_bearish_pool:
                setup_status = "SWEPT & ACTIVE"
                target_str = format_price(inst.symbol, eql) if eql is not None else pdl_str
                playbook = (
                    f"ACTIVE SHORT SETUP: {swept_bearish_pool} wick-swept! Wait for tap into "
                    f"{poi_label} + M15 MSS down; target PDL {pdl_str} / EQL {target_str}."
                )
            else:
                setup_status = "READY / WAIT"
                liq_pool = (
                    f"EQH {format_price(inst.symbol, eqh)}"
                    if eqh is not None
                    else (
                        f"LDN HIGH {format_price(inst.symbol, london_high)}"
                        if london_high is not None
                        else (
                            f"ASIA HIGH {format_price(inst.symbol, asian_high)}"
                            if asian_high is not None
                            else f"PDH {pdh_str}"
                        )
                    )
                )
                window_note = "" if in_killzone else f" [{killzone_label}]"
                playbook = (
                    f"WAIT FOR SHORT ({adr_used_pct:.0f}% ADR): Let price sweep {liq_pool} / PDH {pdh_str} "
                    f"into {poi_label}, then enter on M15 shift down toward PDL {pdl_str}.{window_note}"
                )
        elif inst.final_bias == "BULLISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            poi_label = f"H1 Bullish FVG ({h1_bullish_fvg})" if h1_bullish_fvg else ">1H bullish POI (OB/FVG)"
            if adr_used_pct >= 85.0 and near_today_high:
                setup_status = "PLAYED OUT"
                playbook = (
                    f"PLAYED OUT ({adr_used_pct:.0f}% ADR USED): Daily expansion already exhausted near highs. "
                    f"Do NOT chase longsâ€”wait for next session reset or deep pullback into {poi_label}."
                )
            elif swept_bullish_pool:
                setup_status = "SWEPT & ACTIVE"
                target_str = format_price(inst.symbol, eqh) if eqh is not None else pdh_str
                playbook = (
                    f"ACTIVE LONG SETUP: {swept_bullish_pool} wick-swept! Wait for tap into "
                    f"{poi_label} + M15 MSS up; target PDH {pdh_str} / EQH {target_str}."
                )
            else:
                setup_status = "READY / WAIT"
                liq_pool = (
                    f"EQL {format_price(inst.symbol, eql)}"
                    if eql is not None
                    else (
                        f"LDN LOW {format_price(inst.symbol, london_low)}"
                        if london_low is not None
                        else (
                            f"ASIA LOW {format_price(inst.symbol, asian_low)}"
                            if asian_low is not None
                            else f"PDL {pdl_str}"
                        )
                    )
                )
                window_note = "" if in_killzone else f" [{killzone_label}]"
                playbook = (
                    f"WAIT FOR LONG ({adr_used_pct:.0f}% ADR): Let price sweep {liq_pool} / PDL {pdl_str} "
                    f"into {poi_label}, then enter on M15 shift up toward PDH {pdh_str}.{window_note}"
                )
        else:
            setup_status = "NO EDGE"
            playbook = (
                f"NO EDGE ({inst.conviction_tier}): Low macro conviction. Monitor liquidity between "
                f"PDL {pdl_str} and PDH {pdh_str} until a high-impact catalyst hits."
            )

        return InstrumentPlaybook(
            symbol=inst.symbol,
            current_price=current,
            pdh=pdh,
            pdl=pdl,
            pwh=pwh,
            pwl=pwl,
            pmh=pmh,
            pml=pml,
            asian_high=asian_high,
            asian_low=asian_low,
            frankfurt_high=frankfurt_high,
            frankfurt_low=frankfurt_low,
            london_high=london_high,
            london_low=london_low,
            ny_high=ny_high,
            ny_low=ny_low,
            eqh=eqh,
            eql=eql,
            h1_bearish_fvg=h1_bearish_fvg,
            h1_bullish_fvg=h1_bullish_fvg,
            adr_5d=round(adr_5d, 5),
            today_range=round(today_range, 5),
            adr_used_pct=adr_used_pct,
            sweep_status=sweep_status,
            setup_status=setup_status,
            price_formatted=p_str,
            watch_levels=watch_levels,
            price_zone=zone,
            playbook=playbook,
            source=source,
        )

    def build_all(
        self,
        snapshot: Any,
        reference_time: datetime | None = None,
        upcoming_events: list[Any] | None = None,
    ) -> dict[str, InstrumentPlaybook]:
        items = list(snapshot.instruments.items())
        if not items:
            return {}

        if not self.enable_live_quotes:
            return {
                symbol: self.build_instrument_playbook(
                    inst,
                    reference_time=reference_time,
                    upcoming_events=upcoming_events,
                )
                for symbol, inst in items
            }

        def _worker(item: tuple[str, Any]) -> tuple[str, InstrumentPlaybook]:
            symbol, inst = item
            pb = self.build_instrument_playbook(
                inst,
                reference_time=reference_time,
                upcoming_events=upcoming_events,
            )
            return symbol, pb

        max_workers = min(8, len(items))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(executor.map(_worker, items))
        return dict(results)


class MarketLevelsStore:
    """
    Persists current prices, ADR stats, liquidity levels, and entry playbooks to disk.
    """

    def __init__(self, state_dir: str = ".nifda_state"):
        self.state_dir = Path(state_dir)
        self.levels_file = self.state_dir / "market_levels.json"

    def save(self, playbooks: dict[str, InstrumentPlaybook]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        serialized = {sym: pb.to_dict() for sym, pb in playbooks.items()}
        self.levels_file.write_text(json.dumps(serialized, indent=2), encoding="utf-8")

    def load(self) -> dict[str, InstrumentPlaybook]:
        if not self.levels_file.exists():
            return {}
        raw = json.loads(self.levels_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {sym: InstrumentPlaybook.from_dict(val) for sym, val in raw.items()}

