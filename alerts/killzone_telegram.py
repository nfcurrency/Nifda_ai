from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

from alerts.notifier import BriefingAndAlertEngine
from intelligence.market_levels import EAT, InstrumentPlaybook


# Pre-session Telegram alert windows in Kenyan Time (EAT)
PRE_KILLZONE_SCHEDULES: list[tuple[str, int, int, str]] = [
    ("FRANKFURT_PRE", 9 * 60 + 40, 9 * 60 + 50, "FRANKFURT WINDOW (09:50-10:50 EAT)"),
    ("LONDON_PRE", 10 * 60 + 50, 11 * 60 + 0, "LONDON WINDOW (11:00-12:30 EAT)"),
    ("NEW_YORK_PRE", 16 * 60 + 50, 17 * 60 + 0, "NEW YORK WINDOW (17:00-18:00 EAT)"),
]


def detect_pre_killzone_window(utc_time: datetime) -> tuple[str, str] | None:
    ts = utc_time if utc_time.tzinfo else utc_time.replace(tzinfo=timezone.utc)
    eat_dt = ts.astimezone(EAT)
    mins = eat_dt.hour * 60 + eat_dt.minute
    for code, start_m, end_m, label in PRE_KILLZONE_SCHEDULES:
        if start_m <= mins < end_m:
            return code, label
    return None


def format_killzone_telegram_message(
    snapshot: Any,
    playbooks: dict[str, InstrumentPlaybook],
    window_label: str,
    reference_time: datetime,
) -> str:
    ts = reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=timezone.utc)
    eat_str = ts.astimezone(EAT).strftime("%Y-%m-%d %H:%M EAT")

    lines = [
        f"NIFDA AI // {window_label}",
        f"Time: {eat_str}",
        f"Strongest: {getattr(snapshot, 'strongest_currency', None) or getattr(snapshot, 'strongest', 'N/A')} | Weakest: {getattr(snapshot, 'weakest_currency', None) or getattr(snapshot, 'weakest', 'N/A')}",
        "",
    ]

    actionable_lines: list[str] = []
    muted_notes: list[str] = []

    for sym, inst in snapshot.instruments.items():
        if inst.final_bias == "NEUTRAL" or inst.conviction_tier == "LOW":
            continue
        pb = playbooks.get(sym)
        if pb is None:
            actionable_lines.append(
                f"- {sym}: {inst.final_bias} ({inst.conviction_tier}, {inst.alignment})"
            )
            continue

        if pb.setup_status in {"PLAYED OUT", "NEWS LOCKOUT", "CONFLICTED"}:
            muted_notes.append(f"{sym} [{pb.setup_status} - {pb.adr_used_pct:.0f}% ADR]")
            continue

        fvg_note = ""
        if inst.final_bias == "BEARISH" and pb.h1_bearish_fvg:
            fvg_note = f" | H1 FVG {pb.h1_bearish_fvg}"
        elif inst.final_bias == "BULLISH" and pb.h1_bullish_fvg:
            fvg_note = f" | H1 FVG {pb.h1_bullish_fvg}"

        actionable_lines.append(
            f"- {sym} ({pb.price_formatted}): {inst.final_bias} [{pb.setup_status}] | "
            f"ADR {pb.adr_used_pct:.0f}% | {pb.sweep_status}{fvg_note}"
        )

    if actionable_lines:
        lines.append("EXECUTABLE SETUPS:")
        lines.extend(actionable_lines)
    else:
        lines.append("EXECUTABLE SETUPS: None (all active pairs muted or low edge).")

    if muted_notes:
        lines.append("")
        lines.append("MUTED / DO NOT CHASE: " + ", ".join(muted_notes))

    return "\n".join(lines)


def maybe_send_killzone_telegram_briefing(
    snapshot: Any,
    playbooks: dict[str, InstrumentPlaybook],
    reference_time: datetime,
    state_dir: str = ".nifda_state",
) -> bool:
    """
    Send a pre-session Telegram briefing 5 minutes before Frankfurt (09:50 EAT),
    London (11:00 EAT), and New York (17:00 EAT), deduplicated per EAT day.
    """
    window = detect_pre_killzone_window(reference_time)
    if window is None:
        return False

    code, label = window
    ts = reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=timezone.utc)
    eat_date_str = ts.astimezone(EAT).strftime("%Y-%m-%d")
    dedup_key = f"{eat_date_str}:{code}"

    state_path = Path(state_dir) / "telegram_killzones.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    sent_keys: list[str] = []
    if state_path.exists():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                sent_keys = [str(x) for x in loaded]
        except Exception:
            sent_keys = []

    if dedup_key in sent_keys:
        return False

    msg = format_killzone_telegram_message(snapshot, playbooks, label, ts)
    notifier = BriefingAndAlertEngine()
    sent = notifier.send_telegram(msg)
    if sent:
        sent_keys.append(dedup_key)
        state_path.write_text(json.dumps(sent_keys[-30:], indent=2), encoding="utf-8")
    return sent
