from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from intelligence.synthesis import NIFDASynthesisSnapshot, SynthesizedInstrument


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

FALLBACK_QUOTES: dict[str, tuple[float, float, float, float, float]] = {
    # symbol: (current_price, pdh, pdl, range_high, range_low)
    "EURUSD": (1.05420, 1.05850, 1.04950, 1.06300, 1.04600),
    "GBPUSD": (1.26850, 1.27300, 1.26300, 1.27800, 1.25900),
    "USDJPY": (150.250, 150.850, 149.400, 151.500, 148.900),
    "EURJPY": (158.390, 159.100, 157.600, 159.800, 156.900),
    "GBPJPY": (190.580, 191.400, 189.750, 192.200, 188.900),
    "EURGBP": (0.83100, 0.83420, 0.82850, 0.83750, 0.82600),
    "XAUUSD": (2648.50, 2665.00, 2632.00, 2685.00, 2615.00),
    "US_EQUITIES": (20940.00, 21080.00, 20790.00, 21220.00, 20650.00),
}


def format_price(symbol: str, value: float) -> str:
    sym = symbol.upper()
    if sym.endswith("JPY"):
        return f"{value:.3f}"
    if sym in {"XAUUSD", "US_EQUITIES"}:
        return f"{value:.2f}"
    return f"{value:.5f}"


@dataclass(frozen=True)
class InstrumentPlaybook:
    """
    Live spot price, Previous Day High/Low (PDH/PDL) liquidity levels,
    and conditional entry playbook aligned with NIFDA fundamental bias.
    """

    symbol: str
    current_price: float
    pdh: float
    pdl: float
    range_high: float
    range_low: float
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
            range_high=float(data.get("range_high", 0.0)),
            range_low=float(data.get("range_low", 0.0)),
            price_formatted=str(data.get("price_formatted", "")),
            watch_levels=str(data.get("watch_levels", "")),
            price_zone=str(data.get("price_zone", "")),
            playbook=str(data.get("playbook", "")),
            source=str(data.get("source", "FALLBACK_REF")),
        )


class MarketLevelsEngine:
    """
    Fetches live spot prices and daily liquidity levels (PDH/PDL) and synthesizes
    conditional technical-fundamental entry playbooks.
    """

    def __init__(self, timeout_seconds: float = 4.0, enable_live_quotes: bool = True):
        self.timeout_seconds = timeout_seconds
        self.enable_live_quotes = enable_live_quotes

    def fetch_quote_and_levels(self, symbol: str) -> tuple[float, float, float, float, float, str]:
        sym = symbol.upper()
        ticker = YAHOO_TICKER_MAP.get(sym)

        if self.enable_live_quotes and ticker:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=5d"
            try:
                req = Request(url, headers={"User-Agent": "Mozilla/5.0 (NIFDA-AI/2.0)"})
                with urlopen(req, timeout=self.timeout_seconds) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))

                result = payload["chart"]["result"][0]
                meta = result.get("meta", {})
                quote = result["indicators"]["quote"][0]

                highs = [float(h) for h in quote.get("high", []) if h is not None]
                lows = [float(l) for l in quote.get("low", []) if l is not None]
                closes = [float(c) for c in quote.get("close", []) if c is not None]

                current = float(meta.get("regularMarketPrice") or (closes[-1] if closes else 0.0))
                if current > 0 and len(highs) >= 2 and len(lows) >= 2:
                    pdh = highs[-2]
                    pdl = lows[-2]
                    range_high = max(highs)
                    range_low = min(lows)
                    return current, pdh, pdl, range_high, range_low, "LIVE_MARKET"
            except Exception:
                pass

        cur, pdh, pdl, r_hi, r_lo = FALLBACK_QUOTES.get(sym, (1.0, 1.01, 0.99, 1.02, 0.98))
        return cur, pdh, pdl, r_hi, r_lo, "REFERENCE_LEVELS"

    def build_instrument_playbook(
        self,
        inst: SynthesizedInstrument,
        quote_override: tuple[float, float, float, float, float, str] | None = None,
    ) -> InstrumentPlaybook:
        current, pdh, pdl, range_high, range_low, source = (
            quote_override if quote_override is not None else self.fetch_quote_and_levels(inst.symbol)
        )

        p_str = format_price(inst.symbol, current)
        pdh_str = format_price(inst.symbol, pdh)
        pdl_str = format_price(inst.symbol, pdl)
        r_hi_str = format_price(inst.symbol, range_high)
        r_lo_str = format_price(inst.symbol, range_low)

        mid = (pdh + pdl) / 2.0
        if current > pdh:
            zone = "ABOVE PDH"
        elif current < pdl:
            zone = "BELOW PDL"
        elif current >= mid:
            zone = "PREMIUM"
        else:
            zone = "DISCOUNT"

        watch_levels = f"PDH {pdh_str} | PDL {pdl_str}"

        if inst.alignment == "CONFLICTED":
            playbook = (
                f"CONFLICTED: Wait on sidelines between PDL {pdl_str} and PDH {pdh_str}; "
                f"need liquidity sweep + macro alignment before entry."
            )
        elif inst.final_bias == "BEARISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            if current >= pdl:
                playbook = (
                    f"WAIT FOR SHORT: Look for buy-side sweep into PDH {pdh_str} + M15 bearish shift, "
                    f"or clean break & retest below PDL {pdl_str} targeting {r_lo_str}."
                )
            else:
                playbook = (
                    f"SHORT CONTINUATION: Price broke PDL {pdl_str}; wait for pullback retest "
                    f"of {pdl_str} as resistance before short entry toward {r_lo_str}."
                )
        elif inst.final_bias == "BULLISH" and inst.conviction_tier in {"HIGH", "MEDIUM"}:
            if current <= pdh:
                playbook = (
                    f"WAIT FOR LONG: Look for sell-side sweep into PDL {pdl_str} + M15 bullish shift, "
                    f"or break & retest above PDH {pdh_str} targeting {r_hi_str}."
                )
            else:
                playbook = (
                    f"LONG CONTINUATION: Price cleared PDH {pdh_str}; wait for pullback retest "
                    f"of {pdh_str} as support before long entry toward {r_hi_str}."
                )
        else:
            playbook = (
                f"NO EDGE ({inst.conviction_tier}): Monitor range PDL {pdl_str} – PDH {pdh_str}; "
                f"wait for high-impact catalyst."
            )

        return InstrumentPlaybook(
            symbol=inst.symbol,
            current_price=current,
            pdh=pdh,
            pdl=pdl,
            range_high=range_high,
            range_low=range_low,
            price_formatted=p_str,
            watch_levels=watch_levels,
            price_zone=zone,
            playbook=playbook,
            source=source,
        )

    def build_all(self, snapshot: NIFDASynthesisSnapshot) -> dict[str, InstrumentPlaybook]:
        return {
            symbol: self.build_instrument_playbook(inst)
            for symbol, inst in snapshot.instruments.items()
        }


class MarketLevelsStore:
    """
    Persists current prices, liquidity levels, and entry playbooks to disk.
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