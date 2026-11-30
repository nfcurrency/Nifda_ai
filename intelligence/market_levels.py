from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from intelligence.synthesis import NIFDASynthesisSnapshot, SynthesizedInstrumentBias


EAT = timezone(timedelta(hours=3), name="EAT")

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
        "current": 1.05420,
        "pdh": 1.05850,
        "pdl": 1.04950,
        "pmh": 1.06400,
        "pml": 1.04450,
        "asian_high": 1.05580,
        "asian_low": 1.05280,
        "london_high": 1.05640,
        "london_low": 1.05210,
        "eqh": 1.05840,
        "eql": 1.04960,
        "adr_5d": 0.00820,
        "today_high": 1.05640,
        "today_low": 1.05210,
    },
    "GBPUSD": {
        "current": 1.26850,
        "pdh": 1.27300,
        "pdl": 1.26300,
        "pmh": 1.28100,
        "pml": 1.25600,
        "asian_high": 1.27020,
        "asian_low": 1.26680,
        "london_high": 1.27100,
        "london_low": 1.26600,
        "eqh": 1.27280,
        "eql": None,
        "adr_5d": 0.00950,
        "today_high": 1.27100,
        "today_low": 1.26600,
    },
    "USDJPY": {
        "current": 150.250,
        "pdh": 150.850,
        "pdl": 149.400,
        "pmh": 151.900,
        "pml": 148.200,
        "asian_high": 150.450,
        "asian_low": 149.950,
        "london_high": 150.550,
        "london_low": 149.850,
        "eqh": None,
        "eql": 149.420,
        "adr_5d": 1.350,
        "today_high": 150.550,
        "today_low": 149.850,
    },
    "EURJPY": {
        "current": 158.390,
        "pdh": 159.100,
        "pdl": 157.600,
        "pmh": 160.200,
        "pml": 156.500,
        "asian_high": 158.650,
        "asian_low": 158.100,
        "london_high": 158.750,
        "london_low": 158.000,
        "eqh": 159.080,
        "eql": None,
        "adr_5d": 1.420,
        "today_high": 158.750,
        "today_low": 158.000,
    },
    "GBPJPY": {
        "current": 190.580,
        "pdh": 191.400,
        "pdl": 189.750,
        "pmh": 192.600,
        "pml": 188.400,
        "asian_high": 190.900,
        "asian_low": 190.250,
        "london_high": 191.050,
        "london_low": 190.150,
        "eqh": None,
        "eql": 189.780,
        "adr_5d": 1.650,
        "today_high": 191.050,
        "today_low": 190.150,
    },
    "EURGBP": {
        "current": 0.83100,
        "pdh": 0.83420,
        "pdl": 0.82850,
        "pmh": 0.83900,
        "pml": 0.82500,
        "asian_high": 0.83220,
        "asian_low": 0.83000,
        "london_high": 0.83260,
        "london_low": 0.82980,
        "eqh": 0.83400,
        "eql": None,
        "adr_5d": 0.00520,
        "today_high": 0.83260,
        "today_low": 0.82980,
    },
    "XAUUSD": {
        "current": 2648.50,
        "pdh": 2665.00,
        "pdl": 2632.00,
        "pmh": 2692.00,
        "pml": 2595.00,
        "asian_high": 2654.00,
        "asian_low": 2641.00,
        "london_high": 2657.50,
        "london_low": 2639.00,
        "eqh": 2664.20,
        "eql": 2632.80,
        "adr_5d": 32.50,
        "today_high": 2657.50,
        "today_low": 2639.00,
    },
    "US_EQUITIES": {
        "current": 20940.00,
        "pdh": 21080.00,
        "pdl": 20790.00,
        "pmh": 21290.00,
        "pml": 20450.00,
        "asian_high": 20980.00,
        "asian_low": 20890.00,
        "london_high": 21010.00,
        "london_low": 20870.00,
        "eqh": 21075.00,
        "eql": None,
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


def detect_equal_levels(
    highs: list[float],
    lows: list[float],
    tolerance: float,
) -> tuple[float | None, float | None]:
    """
    Scan swing highs and swing lows for Equal Highs (EQH) and Equal Lows (EQL)
    resting within `tolerance` of each other.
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
            if pos_b - pos_a >= 3 and abs(val_b - val_a) <= tolerance:
                eqh = max(val_a, val_b)
                break
        if eqh is not None:
            break

    eql: float | None = None
    for idx_b in range(len(pivot_lows) - 1, 0, -1):
        pos_b, val_b = pivot_lows[idx_b]
        for idx_a in range(idx_b - 1, -1, -1):
            pos_a, val_a = pivot_lows[idx_a]
            if pos_b - pos_a >= 3 and abs(val_b - val_a) <= tolerance:
                eql = min(val_a, val_b)
                break
        if eql is not None:
            break

    return eqh, eql


@dataclass(frozen=True)
class InstrumentPlaybook:
    """
    Live spot price, ADR exhaustion metric, multi-timeframe liquidity pools
    (PMH/PML, PDH/PDL, Asian/London Session H/L, EQH/EQL), live sweep status,
    and >1H POI + M15 entry playbook.
    """

    symbol: str
    current_price: float
    pdh: float
    pdl: float
    pmh: float
    pml: float
    asian_high: float | None
    asian_low: float | None
    london_high: float | None
    london_low: float | None
    eqh: float | None
    eql: float | None
    adr_5d: float
    today_range: float
    adr_used_pct: float
    sweep_status: str
    setup_status: str           # READY / WAIT | SWEPT & ACTIVE | PLAYED OUT | CONFLICTED | NO EDGE
    price_formatted: str
    watch_levels: str
    price_zone: str
    playbook: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InstrumentPlaybook":
        return cls(
            symbol=str(data.get("symbol", "")),
            current_price=float(data.get("current_price", 0.0)),
            pdh=float(data.get("pdh", 0.0)),
            pdl=float(data.get("pdl", 0.0)),
            pmh=float(data.get("pmh", data.get("range_high", 0.0))),
            pml=float(data.get("pml", data.get("range_low", 0.0))),
            asian_high=float(data["asian_high"]) if data.get("asian_high") is not None else None,
            asian_low=float(data["asian_low"]) if data.get("asian_low") is not None else None,
            london_high=float(data["london_high"]) if data.get("london_high") is not None else None,
            london_low=float(data["london_low"]) if data.get("london_low") is not None else None,
            eqh=float(data["eqh"]) if data.get("eqh") is not None else None,
            eql=float(data["eql"]) if data.get("eql") is not None else None,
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


class MarketLevelsEngine:
    """
    Fetches daily, monthly, and hourly OHLC data to compute ADR exhaustion,
    liquidity pools (PMH/PML, PDH/PDL, Asian/London sessions, EQH/EQL),
    live sweeps, and >1H POI + M15 entry playbooks.
    """

    def __init__(self, timeout_seconds: float = 5.0, enable_live_quotes: bool = True):
        self.timeout_seconds = timeout_seconds
        self.enable_live_quotes = enable_live_quotes

    def _fetch_yahoo_chart(self, ticker: str, interval: str, range_str: str) -> dict[str, Any]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval={interval}&range={range_str}"
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (NIFDA-AI/2.0)"})
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["chart"]["result"][0]

    def fetch_market_structure(
        self,
        symbol: str,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        sym = symbol.upper()
        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        ticker = YAHOO_TICKER_MAP.get(sym)
        if self.enable_live_quotes and ticker:
            try:
                daily_res = self._fetch_yahoo_chart(ticker, interval="1d", range_str="3mo")
                hourly_res = self._fetch_yahoo_chart(ticker, interval="1h", range_str="5d")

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

                if len(completed_days) >= 5:
                    pdh = completed_days[-1][1]
                    pdl = completed_days[-1][2]
                    last_5 = completed_days[-5:]
                    adr_5d = sum(hi - lo for _, hi, lo in last_5) / len(last_5)

                    # Previous Month High / Low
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

                    h_ts = hourly_res.get("timestamp", [])
                    h_meta = hourly_res.get("meta", {})
                    h_quote = hourly_res["indicators"]["quote"][0]
                    h_highs_raw = h_quote.get("high", [])
                    h_lows_raw = h_quote.get("low", [])
                    h_closes_raw = h_quote.get("close", [])

                    hourly_bars: list[tuple[datetime, float, float, float]] = []
                    for ts_int, hi, lo, cl in zip(h_ts, h_highs_raw, h_lows_raw, h_closes_raw):
                        if hi is None or lo is None or cl is None:
                            continue
                        dt = datetime.fromtimestamp(int(ts_int), tz=timezone.utc)
                        hourly_bars.append((dt, float(hi), float(lo), float(cl)))

                    if hourly_bars:
                        current = float(h_meta.get("regularMarketPrice") or hourly_bars[-1][3])
                        today_bars = [b for b in hourly_bars if b[0].date() == now.date()]
                        if not today_bars:
                            today_bars = hourly_bars[-8:]

                        today_high = max(max(b[1] for b in today_bars), current)
                        today_low = min(min(b[2] for b in today_bars), current)

                        # Asian Session: 00:00 - 07:00 UTC (03:00 - 10:00 EAT)
                        asian_bars = [b for b in today_bars if 0 <= b[0].hour < 7]
                        asian_high = max(b[1] for b in asian_bars) if asian_bars else None
                        asian_low = min(b[2] for b in asian_bars) if asian_bars else None

                        # London Session: 07:00 - 12:00 UTC (10:00 - 15:00 EAT)
                        london_bars = [b for b in today_bars if 7 <= b[0].hour < 12]
                        london_high = max(b[1] for b in london_bars) if london_bars else None
                        london_low = min(b[2] for b in london_bars) if london_bars else None

                        recent_h = [b[1] for b in hourly_bars[-48:]]
                        recent_l = [b[2] for b in hourly_bars[-48:]]
                        tol = EQ_TOLERANCE_MAP.get(sym, 0.0005)
                        eqh, eql = detect_equal_levels(recent_h, recent_l, tol)

                        return {
                            "current": current,
                            "pdh": pdh,
                            "pdl": pdl,
                            "pmh": pmh,
                            "pml": pml,
                            "asian_high": asian_high,
                            "asian_low": asian_low,
                            "london_high": london_high,
                            "london_low": london_low,
                            "eqh": eqh,
                            "eql": eql,
                            "adr_5d": adr_5d,
                            "today_high": today_high,
                            "today_low": today_low,
                            "source": "LIVE_MARKET",
                        }
            except Exception:
                pass

        fb = dict(FALLBACK_MARKET_DATA.get(sym, FALLBACK_MARKET_DATA["EURUSD"]))
        fb["source"] = "REFERENCE_LEVELS"
        return fb

    def build_instrument_playbook(
        self,
        inst: SynthesizedInstrumentBias,
        market_data: dict[str, Any] | None = None,
        reference_time: datetime | None = None,
    ) -> InstrumentPlaybook:
        now = reference_time or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        data = market_data if market_data is not None else self.fetch_market_structure(inst.symbol, reference_time=now)

        current = float(data["current"])
        pdh = float(data["pdh"])
        pdl = float(data["pdl"])
        pmh = float(data["pmh"])
        pml = float(data["pml"])
        asian_high = float(data["asian_high"]) if data.get("asian_high") is not None else None
        asian_low = float(data["asian_low"]) if data.get("asian_low") is not None else None
        london_high = float(data["london_high"]) if data.get("london_high") is not None else None
        london_low = float(data["london_low"]) if data.get("london_low") is not None else None
        eqh = float(data["eqh"]) if data.get("eqh") is not None else None
        eql = float(data["eql"]) if data.get("eql") is not None else None
        adr_5d = float(data["adr_5d"])
        today_high = float(data["today_high"])
        today_low = float(data["today_low"])
        source = str(data.get("source", "REFERENCE_LEVELS"))

        today_range = max(today_high - today_low, 0.0)
        adr_used_pct = round((today_range / adr_5d) * 100.0, 1) if adr_5d > 0 else 0.0

        p_str = format_price(inst.symbol, current)
        pdh_str = format_price(inst.symbol, pdh)
        pdl_str = format_price(inst.symbol, pdl)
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

        # Detect live sweeps of Monthly, Daily, Session, and EQH/EQL pools
        sweep_status = "UNTOUCHED"
        swept_bearish_pool: str | None = None
        swept_bullish_pool: str | None = None

        bearish_pools: list[tuple[str, float | None]] = [
            ("PMH", pmh),
            ("PDH", pdh),
            ("LDN HIGH", london_high),
            ("ASIA HIGH", asian_high),
            ("EQH", eqh),
        ]
        for label, lvl in bearish_pools:
            if lvl is not None and today_high > lvl and current < lvl:
                swept_bearish_pool = f"{label} ({format_price(inst.symbol, lvl)})"
                break

        bullish_pools: list[tuple[str, float | None]] = [
            ("PML", pml),
            ("PDL", pdl),
            ("LDN LOW", london_low),
            ("ASIA LOW", asian_low),
            ("EQL", eql),
        ]
        for label, lvl in bullish_pools:
            if lvl is not None and today_low < lvl and current > lvl:
                swept_bullish_pool = f"{label} ({format_price(inst.symbol, lvl)})"
                break

        if swept_bearish_pool:
            sweep_status = f"SWEPT {swept_bearish_pool}"
        elif swept_bullish_pool:
            sweep_status = f"SWEPT {swept_bullish_pool}"

        # Format multi-tier watch levels string
        level_parts = [
            f"PDH {pdh_str} / PDL {pdl_str}",
            f"PMH {pmh_str} / PML {pml_str}",
        ]
        if asian_high is not None and asian_low is not None:
            level_parts.append(
                f"ASIA {format_price(inst.symbol, asian_high)} / {format_price(inst.symbol, asian_low)}"
            )
        if london_high is not None and london_low is not None:
            level_parts.append(
                f"LDN {format_price(inst.symbol, london_high)} / {format_price(inst.symbol, london_low)}"
            )
        if eqh is not None or eql is not None:
            eqh_txt = format_price(inst.symbol, eqh) if eqh is not None else "-"
            eql_txt = format_price(inst.symbol, eql) if eql is not None else "-"
            level_parts.append(f"EQH {eqh_txt} / EQL {eql_txt}")

        watch_levels = " | ".join(level_parts)

        # Check ADR exhaustion (played-out setup prevention)
        near_today_low = today_range > 0 and ((current - today_low) / today_range) <= 0.30
        near_today_high = today_range > 0 and ((today_high - current) / today_range) <= 0.30
        eat_hour = now.astimezone(EAT).hour

        if inst.alignment == "CONFLICTED":
            setup_status = "CONFLICTED"
            playbook = (
                f"CONFLICTED: Structural macro & intraday shock clash. Stay flat between "
                f"PDL {pdl_str} and PDH {pdh_str} until alignment confirms."
            )
        elif inst.final_bias == "BEARISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            if adr_used_pct >= 85.0 and near_today_low and not swept_bearish_pool:
                setup_status = "PLAYED OUT"
                playbook = (
                    f"PLAYED OUT ({adr_used_pct:.0f}% ADR USED): Daily expansion already exhausted near lows. "
                    f"Do NOT chase shorts—wait for next session reset or deep pullback into >1H bearish POI."
                )
            elif swept_bearish_pool:
                setup_status = "SWEPT & ACTIVE"
                target_str = format_price(inst.symbol, eql) if eql is not None else pdl_str
                playbook = (
                    f"ACTIVE SHORT SETUP: {swept_bearish_pool} already swept! Wait for tap into "
                    f">1H bearish POI (OB/FVG) + M15 MSS down; target PDL {pdl_str} / EQL {target_str}."
                )
            else:
                setup_status = "READY / WAIT"
                liq_pool = (
                    f"EQH {format_price(inst.symbol, eqh)}"
                    if eqh is not None
                    else (
                        f"LDN HIGH {format_price(inst.symbol, london_high)}"
                        if london_high is not None
                        else f"PDH {pdh_str}"
                    )
                )
                session_note = " (Low-liq hours: wait for 10:00/15:00 EAT)" if (eat_hour >= 21 or eat_hour < 9) else ""
                playbook = (
                    f"WAIT FOR SHORT ({adr_used_pct:.0f}% ADR): Let price sweep {liq_pool} / PDH {pdh_str} "
                    f"into a >1H bearish POI, then enter on M15 shift down toward PDL {pdl_str}.{session_note}"
                )
        elif inst.final_bias == "BULLISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            if adr_used_pct >= 85.0 and near_today_high and not swept_bullish_pool:
                setup_status = "PLAYED OUT"
                playbook = (
                    f"PLAYED OUT ({adr_used_pct:.0f}% ADR USED): Daily expansion already exhausted near highs. "
                    f"Do NOT chase longs—wait for next session reset or deep pullback into >1H bullish POI."
                )
            elif swept_bullish_pool:
                setup_status = "SWEPT & ACTIVE"
                target_str = format_price(inst.symbol, eqh) if eqh is not None else pdh_str
                playbook = (
                    f"ACTIVE LONG SETUP: {swept_bullish_pool} already swept! Wait for tap into "
                    f">1H bullish POI (OB/FVG) + M15 MSS up; target PDH {pdh_str} / EQH {target_str}."
                )
            else:
                setup_status = "READY / WAIT"
                liq_pool = (
                    f"EQL {format_price(inst.symbol, eql)}"
                    if eql is not None
                    else (
                        f"LDN LOW {format_price(inst.symbol, london_low)}"
                        if london_low is not None
                        else f"PDL {pdl_str}"
                    )
                )
                session_note = " (Low-liq hours: wait for 10:00/15:00 EAT)" if (eat_hour >= 21 or eat_hour < 9) else ""
                playbook = (
                    f"WAIT FOR LONG ({adr_used_pct:.0f}% ADR): Let price sweep {liq_pool} / PDL {pdl_str} "
                    f"into a >1H bullish POI, then enter on M15 shift up toward PDH {pdh_str}.{session_note}"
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
            pmh=pmh,
            pml=pml,
            asian_high=asian_high,
            asian_low=asian_low,
            london_high=london_high,
            london_low=london_low,
            eqh=eqh,
            eql=eql,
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
        snapshot: NIFDASynthesisSnapshot,
        reference_time: datetime | None = None,
    ) -> dict[str, InstrumentPlaybook]:
        return {
            symbol: self.build_instrument_playbook(inst, reference_time=reference_time)
            for symbol, inst in snapshot.instruments.items()
        }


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