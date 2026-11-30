import json
import os
from urllib.request import Request, urlopen

from intelligence.persistence import BiasChangeEvent
from intelligence.synthesis import NIFDASynthesisSnapshot


class BriefingAndAlertEngine:
    """
    Formats deterministic session briefings and delivers high-conviction
    alerts to stdout or Telegram without trade execution instructions.
    """

    def __init__(
        self,
        bot_token: str | None = None,
        chat_id: str | None = None,
        timeout_seconds: float = 10.0,
    ):
        self.bot_token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID", "").strip()
        self.timeout_seconds = timeout_seconds

    def format_briefing(
        self,
        snapshot: NIFDASynthesisSnapshot,
        changes: list[BiasChangeEvent] | None = None,
        session_label: str = "LONDON / NEW YORK",
    ) -> str:
        lines: list[str] = [
            f"NIFDA AI FUNDAMENTAL BRIEFING [{session_label}]",
            f"Timestamp (UTC): {snapshot.timestamp.strftime('%Y-%m-%d %H:%M')}",
            (
                f"Currency Ranking: Strongest={snapshot.matrix.strongest_currency} | "
                f"Weakest={snapshot.matrix.weakest_currency}"
            ),
            "-" * 64,
            "CURRENCY STRENGTH & REGIMES:",
        ]

        for prof in snapshot.matrix.ranked_currencies():
            shock = snapshot.shock_profiles.get(prof.currency)
            shock_tag = (
                f"{shock.net_direction} ({shock.severity})"
                if shock and shock.net_direction != "NEUTRAL"
                else "NONE"
            )
            lines.append(
                f"  {prof.currency}: {prof.direction:<7} ({prof.confidence:<6}) | "
                f"Score: {prof.strength_score:>+6.2f} | Regime: {prof.assessment.regime} | "
                f"Shock: {shock_tag}"
            )

        lines.extend(["-" * 64, "FX & CROSS-ASSET MATRIX:"])
        for symbol in (
            "EURUSD",
            "GBPUSD",
            "USDJPY",
            "EURJPY",
            "GBPJPY",
            "EURGBP",
            "XAUUSD",
            "US_EQUITIES",
        ):
            inst = snapshot.get(symbol)
            if inst is None:
                continue
            lines.append(
                f"  {inst.symbol:<11}: {inst.final_bias:<7} | {inst.conviction_tier:<6} "
                f"({inst.conviction:.2f}) | {inst.alignment:<12} | {inst.primary_driver}"
            )

        if changes:
            lines.extend(["-" * 64, "ALERT TRIGGERS (CHANGES DETECTED):"])
            for change in changes:
                lines.append(f"  [{change.change_type}] {change.summary}")

        return "\n".join(lines)

    def format_alert_message(
        self,
        snapshot: NIFDASynthesisSnapshot,
        changes: list[BiasChangeEvent],
    ) -> str | None:
        if not changes:
            return None

        lines = [
            f"NIFDA AI ALERT ({snapshot.timestamp.strftime('%H:%M UTC')})",
            f"Strongest: {snapshot.matrix.strongest_currency} | Weakest: {snapshot.matrix.weakest_currency}",
        ]
        for change in changes:
            lines.append(f"- {change.summary}")
        return "\n".join(lines)

    def send_telegram(self, message: str) -> bool:
        """
        Send a formatted alert to Telegram if credentials are configured.
        Returns True when delivered, False when credentials are unset.
        """
        if not self.bot_token or not self.chat_id:
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        body = json.dumps({"chat_id": self.chat_id, "text": message}).encode("utf-8")
        req = Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        return bool(result.get("ok"))
    