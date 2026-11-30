import argparse
from datetime import datetime, timedelta, timezone
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from typing import Any
from urllib.parse import urlparse

from daemon import run_poll_cycle
from ingestion.live_feeds import UpcomingEvent, UpcomingEventsStore
from intelligence.market_levels import (
    InstrumentPlaybook,
    MarketLevelsStore,
    detect_active_eat_killzone,
    format_price,
    summarize_feed_health,
)
from intelligence.persistence import SnapshotStore


EAT = timezone(timedelta(hours=3), name="EAT")
STATE_LOCK = threading.Lock()


def load_or_initialize_desk_state(
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = False,
) -> tuple[dict[str, Any], list[UpcomingEvent], dict[str, InstrumentPlaybook]]:
    """
    Load the latest snapshot, upcoming EAT news events, and live price/liquidity
    entry playbooks under a thread lock, initializing or upgrading cached state if needed.
    """
    with STATE_LOCK:
        store = SnapshotStore(state_dir=state_dir)
        upcoming_store = UpcomingEventsStore(state_dir=state_dir)
        levels_store = MarketLevelsStore(state_dir=state_dir)

        payload = store.load_previous_snapshot_dict()
        playbooks = levels_store.load()
        needs_upgrade = not playbooks or any(pb.adr_5d <= 0 for pb in playbooks.values())

        if payload is None or needs_upgrade:
            run_poll_cycle(state_dir=state_dir, use_live_feeds=use_live_feeds)
            payload = store.load_previous_snapshot_dict() or {}
            playbooks = levels_store.load()

        upcoming = upcoming_store.load()
        return payload, upcoming, playbooks


def _bias_badge_class(bias: str) -> str:
    upper = bias.upper()
    if upper == "BULLISH":
        return "badge-bull"
    if upper == "BEARISH":
        return "badge-bear"
    return "badge-neut"


def _setup_badge_class(status: str) -> str:
    upper = status.upper()
    if upper == "SWEPT & ACTIVE":
        return "badge-bull"
    if upper == "READY / WAIT":
        return "badge-blue"
    if upper == "NEWS LOCKOUT":
        return "badge-amber"
    if upper in {"PLAYED OUT", "CONFLICTED"}:
        return "badge-bear"
    return "badge-neut"


def _render_liquidity_stack(pb: InstrumentPlaybook) -> str:
    pdh_s = format_price(pb.symbol, pb.pdh)
    pdl_s = format_price(pb.symbol, pb.pdl)
    pwh_s = format_price(pb.symbol, pb.pwh)
    pwl_s = format_price(pb.symbol, pb.pwl)
    pmh_s = format_price(pb.symbol, pb.pmh)
    pml_s = format_price(pb.symbol, pb.pml)

    lines = [
        f"<div><span class='lvl-tag'>DAILY</span> PDH {pdh_s} / PDL {pdl_s}</div>",
        f"<div><span class='lvl-tag'>WEEK</span> PWH {pwh_s} / PWL {pwl_s}</div>",
        f"<div><span class='lvl-tag'>MONTH</span> PMH {pmh_s} / PML {pml_s}</div>",
    ]
    if pb.asian_high is not None and pb.asian_low is not None:
        lines.append(
            f"<div><span class='lvl-tag'>ASIA</span> {format_price(pb.symbol, pb.asian_high)} / {format_price(pb.symbol, pb.asian_low)}</div>"
        )
    if pb.frankfurt_high is not None and pb.frankfurt_low is not None:
        lines.append(
            f"<div><span class='lvl-tag'>FF</span> {format_price(pb.symbol, pb.frankfurt_high)} / {format_price(pb.symbol, pb.frankfurt_low)}</div>"
        )
    if pb.london_high is not None and pb.london_low is not None:
        lines.append(
            f"<div><span class='lvl-tag'>LDN</span> {format_price(pb.symbol, pb.london_high)} / {format_price(pb.symbol, pb.london_low)}</div>"
        )
    if pb.ny_high is not None and pb.ny_low is not None:
        lines.append(
            f"<div><span class='lvl-tag'>NY</span> {format_price(pb.symbol, pb.ny_high)} / {format_price(pb.symbol, pb.ny_low)}</div>"
        )
    if pb.eqh is not None or pb.eql is not None:
        eqh_txt = format_price(pb.symbol, pb.eqh) if pb.eqh is not None else "-"
        eql_txt = format_price(pb.symbol, pb.eql) if pb.eql is not None else "-"
        lines.append(f"<div><span class='lvl-tag'>EQUAL</span> EQH {eqh_txt} / EQL {eql_txt}</div>")
    if pb.h1_bearish_fvg or pb.h1_bullish_fvg:
        fvg_txt = pb.h1_bearish_fvg or pb.h1_bullish_fvg or "-"
        lines.append(f"<div><span class='lvl-tag'>H1 FVG</span> {html.escape(fvg_txt)}</div>")

    return "".join(lines)


def _render_desk_guide_section() -> str:
    return """
        <div class="section-title" style="margin-top: 28px;">03 // DESK KEY, MACRO GLOSSARY &amp; HOW TO USE</div>
        <div class="guide-grid">
            <div class="guide-card">
                <div class="guide-header">HOW TO USE THIS DESK (4-STEP ROUTINE)</div>
                <ol class="guide-list">
                    <li>
                        <strong>Check Feed &amp; News Lockout:</strong> Verify the header says <span class="text-bull">DATA: MT5 LIVE</span> or <span class="text-bull">YAHOO LIVE</span>. If a row shows <span class="text-amber">NEWS LOCKOUT</span>, a High-Impact release is within 30 minutes—freeze new entries.
                    </li>
                    <li>
                        <strong>Pair Strongest vs. Weakest:</strong> Match the strongest green currency (<span class="text-bull">+7.50 to +15.00+</span>) against the weakest red currency (<span class="text-bear">-7.50 to -15.00+</span>) and focus only on <span class="text-blue">HIGH</span> conviction rows.
                    </li>
                    <li>
                        <strong>Verify Fuel (% ADR) &amp; Wick Sweeps:</strong> Only trade <span class="text-blue">READY / WAIT</span> or <span class="text-bull">SWEPT &amp; ACTIVE</span> rows under <strong>85% ADR</strong>. If marked <span class="text-bear">PLAYED OUT</span>, daily range is spent—do not chase.
                    </li>
                    <li>
                        <strong>Execute in Your EAT Windows:</strong> During <strong>Asia (02:00–08:30)</strong>, <strong>FF (09:50–10:50)</strong>, <strong>London (11:00–12:30)</strong>, or <strong>NY (17:00–18:00 EAT)</strong>, wait for a wick-rejection sweep into your <strong>H1 FVG / &gt;1H POI</strong> + <strong>M15 shift</strong>.
                    </li>
                </ol>
            </div>

            <div class="guide-card">
                <div class="guide-header">MACRO &amp; CENTRAL BANK GLOSSARY</div>
                <ul class="guide-list">
                    <li>
                        <strong class="text-bull">HAWKISH:</strong> Central bank favors raising or keeping interest rates high to cool inflation. <span class="guide-note">Bullish for that currency; bearish for XAUUSD.</span>
                    </li>
                    <li>
                        <strong class="text-bear">DOVISH:</strong> Central bank favors cutting rates or easing policy to support jobs and growth. <span class="guide-note">Bearish for that currency; bullish for XAUUSD.</span>
                    </li>
                    <li>
                        <strong class="text-blue">INFLATIONARY / REFLATIONARY:</strong> Rising prices alongside strong economic growth and a Hawkish central bank. <span class="guide-note">Sustained upward tailwind for the currency.</span>
                    </li>
                    <li>
                        <strong class="text-amber">STAGFLATIONARY:</strong> Hot inflation paired with weak/shrinking growth. <span class="guide-note">Creates choppy FX; favors Gold (XAUUSD) over equities.</span>
                    </li>
                    <li>
                        <strong class="text-bear">DISINFLATIONARY SLOWDOWN:</strong> Cooling inflation + weak growth + Dovish policy. <span class="guide-note">Heavy downward pressure on the currency.</span>
                    </li>
                    <li>
                        <strong class="text-bull">GOLDILOCKS:</strong> Cooling inflation + steady growth. <span class="guide-note">Risk-on environment favoring US_EQUITIES.</span>
                    </li>
                </ul>
            </div>

            <div class="guide-card">
                <div class="guide-header">SCORES, SWEEPS &amp; STATUS KEY</div>
                <ul class="guide-list">
                    <li>
                        <strong>Strength Score (0 to ±20+):</strong> Open-ended sum of weighted macro surprises. <span class="guide-note">0 to ±3 = Choppy; ±3 to ±7.5 = Moderate; ±7.5 to ±15+ = Strong institutional trend. A 12+ pt spread maxes conviction at 1.00.</span>
                    </li>
                    <li>
                        <strong>ADR (% Used):</strong> Average Daily Range (5-day fuel tank). <span class="guide-note">Under 65% = fresh room to run; ≥ 85% at extremes = exhausted.</span>
                    </li>
                    <li>
                        <strong class="text-blue">H1 FVG &amp; Wick Sweeps:</strong> Detects unmitigated 3-candle 1-hour Fair Value Gaps and verifies candle wicks closed back inside swept levels (filtering out displacement breakouts).
                    </li>
                    <li>
                        <strong class="text-bull">SWEPT &amp; ACTIVE:</strong> Price wicked past a key liquidity pool and closed back inside—look for your H1 FVG / &gt;1H POI tap + M15 entry trigger.
                    </li>
                    <li>
                        <strong class="text-amber">NEWS LOCKOUT:</strong> High-impact release within 30 minutes—protect prop account drawdown.
                    </li>
                    <li>
                        <strong class="text-bear">PLAYED OUT:</strong> ≥ 85% ADR already used near daily highs/lows—wait for the next session reset.
                    </li>
                </ul>
            </div>
        </div>
    """


def render_dashboard_html(
    snapshot_payload: dict[str, Any],
    upcoming_events: list[UpcomingEvent] | None = None,
    playbooks: dict[str, InstrumentPlaybook] | None = None,
    auto_refresh_seconds: int = 30,
) -> str:
    """
    Render the color-coded dark slate desk terminal in Kenyan Time (EAT / UTC+3)
    with live data health indicator, pre-news lockouts, unmitigated H1 FVGs,
    wick-rejection sweeps, and an on-screen desk key & macro glossary.
    """
    raw_ts = snapshot_payload.get("timestamp", datetime.now(timezone.utc).isoformat())
    try:
        parsed_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if parsed_ts.tzinfo is None:
            parsed_ts = parsed_ts.replace(tzinfo=timezone.utc)
        in_killzone, killzone_text = detect_active_eat_killzone(parsed_ts)
        eat_ts = parsed_ts.astimezone(EAT)
        formatted_ts = eat_ts.strftime("%Y-%m-%d %H:%M:%S EAT")
    except ValueError:
        in_killzone, killzone_text = False, "OFF-WINDOW"
        formatted_ts = html.escape(str(raw_ts))

    pb_map = playbooks or {}
    feed_label, feed_tone = summarize_feed_health(pb_map)
    feed_pill_cls = (
        "pill pill-active-kz"
        if feed_tone == "bull"
        else ("pill pill-warn" if feed_tone == "bear" else "pill")
    )

    session_pill_cls = "pill pill-active-kz" if in_killzone else "pill pill-session"
    strongest = html.escape(str(snapshot_payload.get("strongest_currency", "N/A")))
    weakest = html.escape(str(snapshot_payload.get("weakest_currency", "N/A")))

    upcoming_list = upcoming_events or []
    if upcoming_list:
        event_pills: list[str] = []
        for ev in upcoming_list[:3]:
            imp_cls = "badge-bear" if ev.impact == "HIGH" else "badge-amber"
            event_pills.append(
                f"""
                <div class="news-pill">
                    <span class="badge {imp_cls}">{html.escape(ev.currency)} {html.escape(ev.impact)}</span>
                    <span class="news-title">{html.escape(ev.title)}</span>
                    <span class="news-time">{html.escape(ev.eat_time_str)} ({html.escape(ev.countdown_str)})</span>
                </div>
                """
            )
        news_banner_html = f"""
        <div class="news-bar">
            <div class="news-label">UPCOMING CATALYSTS (EAT):</div>
            <div class="news-items">{''.join(event_pills)}</div>
        </div>
        """
    else:
        news_banner_html = """
        <div class="news-bar">
            <div class="news-label">UPCOMING CATALYSTS (EAT):</div>
            <div class="news-items"><span class="meta">No High/Medium scheduled events pending in current window.</span></div>
        </div>
        """

    currencies: dict[str, Any] = snapshot_payload.get("currencies", {})
    sorted_ccys = sorted(
        currencies.items(),
        key=lambda item: float(item[1].get("strength_score", 0.0)),
        reverse=True,
    )

    currency_cards: list[str] = []
    for code, info in sorted_ccys:
        direction = html.escape(str(info.get("direction", "NEUTRAL")))
        confidence = html.escape(str(info.get("confidence", "LOW")))
        regime = html.escape(str(info.get("regime", "MIXED")))
        score = float(info.get("strength_score", 0.0))

        badge_cls = _bias_badge_class(direction)
        score_cls = "text-bull" if score > 0 else ("text-bear" if score < 0 else "text-neut")
        card_accent = "card-bull" if direction == "BULLISH" else ("card-bear" if direction == "BEARISH" else "card-neut")

        currency_cards.append(
            f"""
            <div class="card {card_accent}">
                <div class="card-top">
                    <span class="ccy-code">{html.escape(code)}</span>
                    <span class="badge {badge_cls}">{direction}</span>
                </div>
                <div class="score {score_cls}">{score:+.2f}</div>
                <div class="meta">CONFIDENCE: <span class="meta-val">{confidence}</span></div>
                <div class="meta">REGIME: <span class="meta-val">{regime}</span></div>
            </div>
            """
        )

    instruments: dict[str, Any] = snapshot_payload.get("instruments", {})
    ordered_symbols = [
        "EURUSD",
        "GBPUSD",
        "USDJPY",
        "EURJPY",
        "GBPJPY",
        "EURGBP",
        "XAUUSD",
        "US_EQUITIES",
    ]
    for sym in instruments:
        if sym not in ordered_symbols:
            ordered_symbols.append(sym)

    table_rows: list[str] = []
    for sym in ordered_symbols:
        inst = instruments.get(sym)
        if not inst:
            continue
        final_bias = html.escape(str(inst.get("final_bias", "NEUTRAL")))
        tier = html.escape(str(inst.get("conviction_tier", "LOW")))
        conv = float(inst.get("conviction", 0.0))
        alignment = html.escape(str(inst.get("alignment", "NEUTRAL")))
        driver = html.escape(str(inst.get("primary_driver", "")))

        pb = pb_map.get(sym)
        if pb:
            adr_cls = "text-bear" if pb.adr_used_pct >= 85.0 else ("text-amber" if pb.adr_used_pct >= 65.0 else "text-bull")
            spot_html = (
                f"<div class='mono bold price-val'>{html.escape(pb.price_formatted)}</div>"
                f"<div class='zone-tag'>{html.escape(pb.price_zone)}</div>"
                f"<div class='adr-tag {adr_cls}'>ADR: {pb.adr_used_pct:.0f}% USED</div>"
            )
            levels_html = _render_liquidity_stack(pb)
            status_badge = f"<span class='badge {_setup_badge_class(pb.setup_status)}'>{html.escape(pb.setup_status)}</span>"
            sweep_tag = (
                f"<span class='sweep-pill'>{html.escape(pb.sweep_status)}</span>"
                if pb.sweep_status != "UNTOUCHED"
                else "<span class='meta'>LIQUIDITY UNTOUCHED</span>"
            )
            playbook_html = (
                f"<div class='status-line'>{status_badge} {sweep_tag}</div>"
                f"<div class='playbook-text'>{html.escape(pb.playbook)}</div>"
                f"<div class='driver-sub'>MACRO ({alignment}): {driver}</div>"
            )
            row_cls = (
                "row-played-out"
                if pb.setup_status in {"PLAYED OUT", "NEWS LOCKOUT"}
                else ("row-high" if tier == "HIGH" and final_bias != "NEUTRAL" else "")
            )
        else:
            spot_html = "<span class='meta'>-</span>"
            levels_html = "-"
            playbook_html = f"<div class='playbook-text'>{driver}</div>"
            row_cls = ""

        bias_cls = _bias_badge_class(final_bias)
        tier_cls = "text-blue bold" if tier == "HIGH" else ("text-amber" if tier == "MEDIUM" else "text-neut")

        table_rows.append(
            f"""
            <tr class="{row_cls}">
                <td class="mono bold symbol-cell">{html.escape(sym)}</td>
                <td>{spot_html}</td>
                <td><span class="badge {bias_cls}">{final_bias}</span></td>
                <td class="mono {tier_cls}">{tier} ({conv:.2f})</td>
                <td class="mono levels-cell">{levels_html}</td>
                <td class="playbook-cell">{playbook_html}</td>
            </tr>
            """
        )

    desk_guide_html = _render_desk_guide_section()

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta http-equiv="refresh" content="{auto_refresh_seconds}" />
    <title>NIFDA AI // FUNDAMENTAL DESK TERMINAL</title>
    <style>
        :root {{
            --bg: #0b0f17;
            --surface: #111827;
            --surface-elevated: #162033;
            --border: #1f2937;
            --text: #f3f4f6;
            --muted: #9ca3af;
            --bull: #10b981;
            --bull-bg: rgba(16, 185, 129, 0.14);
            --bull-border: rgba(16, 185, 129, 0.45);
            --bear: #ef4444;
            --bear-bg: rgba(239, 68, 68, 0.14);
            --bear-border: rgba(239, 68, 68, 0.45);
            --blue: #38bdf8;
            --blue-btn: #2563eb;
            --blue-btn-hover: #1d4ed8;
            --blue-bg: rgba(56, 189, 248, 0.14);
            --blue-border: rgba(56, 189, 248, 0.45);
            --amber: #f59e0b;
            --amber-bg: rgba(245, 158, 11, 0.14);
            --amber-border: rgba(245, 158, 11, 0.45);
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background: var(--bg);
            color: var(--text);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            padding: 22px;
            line-height: 1.5;
        }}
        .container {{ max-width: 1400px; margin: 0 auto; }}
        header {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--border);
            padding-bottom: 16px;
            margin-bottom: 16px;
            gap: 14px;
        }}
        .brand {{ display: flex; align-items: center; gap: 10px; }}
        .live-dot {{
            width: 10px;
            height: 10px;
            border-radius: 50%;
            background: var(--bull);
            box-shadow: 0 0 10px var(--bull);
        }}
        h1 {{ font-size: 1.35rem; letter-spacing: 0.08em; font-weight: 800; color: #ffffff; }}
        .subtitle {{ color: var(--muted); font-size: 0.82rem; letter-spacing: 0.04em; margin-top: 3px; }}
        .status-bar {{
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.8rem;
        }}
        .pill {{
            border: 1px solid var(--border);
            background: var(--surface);
            padding: 7px 12px;
            border-radius: 6px;
            color: var(--text);
        }}
        .pill-session {{
            border-color: var(--blue-border);
            background: var(--blue-bg);
            color: var(--blue);
            font-weight: 700;
        }}
        .pill-active-kz {{
            border-color: var(--bull-border);
            background: var(--bull-bg);
            color: var(--bull);
            font-weight: 700;
        }}
        .pill-warn {{
            border-color: var(--bear-border);
            background: var(--bear-bg);
            color: var(--bear);
            font-weight: 700;
        }}
        .news-bar {{
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 12px;
            background: var(--surface);
            border: 1px solid var(--border);
            border-left: 3px solid var(--blue);
            border-radius: 8px;
            padding: 10px 14px;
            margin-bottom: 22px;
        }}
        .news-label {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.74rem;
            font-weight: 700;
            color: var(--blue);
            letter-spacing: 0.08em;
        }}
        .news-items {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
        .news-pill {{
            display: flex;
            align-items: center;
            gap: 8px;
            background: #0f1623;
            border: 1px solid var(--border);
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 0.8rem;
        }}
        .news-title {{ color: #ffffff; font-weight: 600; }}
        .news-time {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            color: var(--amber);
            font-size: 0.75rem;
            font-weight: 700;
        }}
        .text-bull {{ color: var(--bull); }}
        .text-bear {{ color: var(--bear); }}
        .text-blue {{ color: var(--blue); }}
        .text-amber {{ color: var(--amber); }}
        .text-neut {{ color: var(--muted); }}
        .btn {{
            background: var(--blue-btn);
            color: #ffffff;
            border: 1px solid var(--blue-btn);
            padding: 8px 16px;
            border-radius: 6px;
            font-weight: 700;
            font-size: 0.78rem;
            letter-spacing: 0.05em;
            cursor: pointer;
            transition: background 0.15s ease;
        }}
        .btn:hover {{ background: var(--blue-btn-hover); }}
        .section-title {{
            font-size: 0.78rem;
            letter-spacing: 0.12em;
            color: var(--blue);
            margin-bottom: 12px;
            font-weight: 700;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 14px;
            margin-bottom: 26px;
        }}
        .card {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-top: 3px solid var(--border);
            border-radius: 8px;
            padding: 15px;
        }}
        .card-bull {{ border-top-color: var(--bull); }}
        .card-bear {{ border-top-color: var(--bear); }}
        .card-neut {{ border-top-color: #4b5563; }}
        .card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }}
        .ccy-code {{ font-size: 1.18rem; font-weight: 800; letter-spacing: 0.06em; color: #ffffff; }}
        .score {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 1.7rem;
            font-weight: 800;
            margin-bottom: 8px;
        }}
        .meta {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.74rem;
            color: var(--muted);
            margin-top: 2px;
        }}
        .meta-val {{ color: var(--text); }}
        .badge {{
            display: inline-block;
            padding: 3px 8px;
            border-radius: 5px;
            font-size: 0.71rem;
            font-weight: 700;
            letter-spacing: 0.05em;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        }}
        .badge-bull {{ background: var(--bull-bg); color: var(--bull); border: 1px solid var(--bull-border); }}
        .badge-bear {{ background: var(--bear-bg); color: var(--bear); border: 1px solid var(--bear-border); }}
        .badge-blue {{ background: var(--blue-bg); color: var(--blue); border: 1px solid var(--blue-border); }}
        .badge-amber {{ background: var(--amber-bg); color: var(--amber); border: 1px solid var(--amber-border); }}
        .badge-neut {{ background: #1f2937; color: var(--muted); border: 1px solid #374151; }}
        .table-wrap {{
            border: 1px solid var(--border);
            border-radius: 8px;
            background: var(--surface);
            overflow-x: auto;
        }}
        table {{ width: 100%; border-collapse: collapse; text-align: left; font-size: 0.86rem; }}
        th {{
            padding: 12px 13px;
            background: #0f1623;
            border-bottom: 1px solid var(--border);
            font-size: 0.72rem;
            letter-spacing: 0.08em;
            color: var(--muted);
            font-weight: 700;
            white-space: nowrap;
        }}
        td {{ padding: 13px 13px; border-bottom: 1px solid var(--border); vertical-align: top; }}
        tr:hover {{ background: rgba(255, 255, 255, 0.02); }}
        tr.row-high {{ background: rgba(56, 189, 248, 0.045); }}
        tr.row-played-out {{ opacity: 0.68; background: rgba(239, 68, 68, 0.03); }}
        .symbol-cell {{ color: #ffffff; font-size: 0.94rem; white-space: nowrap; }}
        .price-val {{ color: #ffffff; font-size: 0.92rem; }}
        .zone-tag {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.68rem;
            color: var(--blue);
            margin-top: 2px;
        }}
        .adr-tag {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.69rem;
            font-weight: 700;
            margin-top: 2px;
        }}
        .levels-cell {{ color: #e5e7eb; font-size: 0.75rem; white-space: nowrap; line-height: 1.55; }}
        .lvl-tag {{
            display: inline-block;
            width: 48px;
            color: var(--blue);
            font-weight: 700;
        }}
        .playbook-cell {{ max-width: 470px; }}
        .status-line {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 6px; }}
        .sweep-pill {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.71rem;
            color: var(--amber);
            font-weight: 700;
        }}
        .playbook-text {{ color: #f3f4f6; font-size: 0.83rem; font-weight: 500; }}
        .driver-sub {{ color: var(--muted); font-size: 0.74rem; margin-top: 4px; }}
        .guide-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
            gap: 16px;
            margin-bottom: 22px;
        }}
        .guide-card {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-left: 3px solid var(--blue);
            border-radius: 8px;
            padding: 16px 18px;
        }}
        .guide-header {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.76rem;
            font-weight: 800;
            letter-spacing: 0.08em;
            color: #ffffff;
            margin-bottom: 10px;
            padding-bottom: 8px;
            border-bottom: 1px solid var(--border);
        }}
        .guide-list {{
            padding-left: 18px;
            display: flex;
            flex-direction: column;
            gap: 8px;
            font-size: 0.82rem;
            color: #d1d5db;
        }}
        .guide-note {{
            color: var(--muted);
            font-size: 0.78rem;
        }}
        .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
        .bold {{ font-weight: 700; }}
        footer {{
            margin-top: 18px;
            padding-top: 12px;
            border-top: 1px solid var(--border);
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            gap: 10px;
            color: var(--muted);
            font-size: 0.78rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <div class="brand">
                    <span class="live-dot"></span>
                    <h1>NIFDA AI // DESK INTELLIGENCE</h1>
                </div>
                <div class="subtitle">MACRO BIAS, WICK SWEEPS, H1 FVGs, ADR EXHAUSTION &amp; PRE-NEWS LOCKOUTS</div>
            </div>
            <div class="status-bar">
                <span class="{feed_pill_cls}">{html.escape(feed_label)}</span>
                <span class="{session_pill_cls}">{html.escape(killzone_text)}</span>
                <span class="pill">
                    STRONGEST: <strong class="text-bull">{strongest}</strong> &nbsp;|&nbsp;
                    WEAKEST: <strong class="text-bear">{weakest}</strong>
                </span>
                <button id="refresh-btn" class="btn" onclick="triggerRefresh()">REFRESH CYCLE</button>
            </div>
        </header>

        {news_banner_html}

        <div class="section-title">01 // CURRENCY RELATIVE STRENGTH RANKING</div>
        <div class="grid">
            {''.join(currency_cards)}
        </div>

        <div class="section-title">02 // FX &amp; CROSS-ASSET LIQUIDITY PLAYBOOK MATRIX</div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>SYMBOL</th>
                        <th>SPOT &amp; ADR</th>
                        <th>BIAS</th>
                        <th>CONVICTION</th>
                        <th>LIQUIDITY POOLS (D / W / M / SESS / EQ / FVG)</th>
                        <th>WAIT &amp; ENTRY PLAYBOOK (&gt;1H POI + M15)</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(table_rows)}
                </tbody>
            </table>
        </div>

        {desk_guide_html}

        <footer>
            <span>UPDATED: <strong class="text-blue">{formatted_ts}</strong></span>
            <span>AUTO-REFRESH: {auto_refresh_seconds}S // KENYAN TIME (EAT, UTC+3)</span>
        </footer>
    </div>
    <script>
        async function triggerRefresh() {{
            const btn = document.getElementById("refresh-btn");
            btn.textContent = "POLLING...";
            btn.disabled = true;
            try {{
                await fetch("/api/refresh");
                window.location.reload();
            }} catch (err) {{
                btn.textContent = "RETRY REFRESH";
                btn.disabled = false;
            }}
        }}
    </script>
</body>
</html>
"""


def _start_background_poller(
    state_dir: str,
    use_live_feeds: bool,
    interval_seconds: int,
    enable_alerts: bool,
) -> threading.Thread:
    def _loop() -> None:
        while True:
            try:
                with STATE_LOCK:
                    run_poll_cycle(
                        state_dir=state_dir,
                        use_live_feeds=use_live_feeds,
                        send_alerts=enable_alerts,
                    )
            except Exception as exc:
                print(f"[NIFDA Poller] Cycle warning: {exc}")
            time.sleep(max(interval_seconds, 15))

    t = threading.Thread(target=_loop, name="NIFDABackgroundPoller", daemon=True)
    t.start()
    return t


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8050,
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = False,
    enable_background_poller: bool = False,
    poll_interval_seconds: int = 300,
    enable_alerts: bool = False,
) -> ThreadingHTTPServer:
    """
    Create a unified threaded HTTP server exposing:
      - GET /             -> Color-coded dark slate HTML desk dashboard (EAT)
      - GET /api/snapshot -> Current snapshot + playbooks + upcoming events JSON
      - GET /api/refresh  -> Thread-safe fresh poll cycle
    Optionally runs the background poller + Telegram alert daemon inside the same process.
    """
    if enable_background_poller:
        _start_background_poller(
            state_dir=state_dir,
            use_live_feeds=use_live_feeds,
            interval_seconds=poll_interval_seconds,
            enable_alerts=enable_alerts,
        )

    class NIFDADashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                payload, upcoming, playbooks = load_or_initialize_desk_state(
                    state_dir=state_dir,
                    use_live_feeds=use_live_feeds,
                )
                body = render_dashboard_html(
                    payload,
                    upcoming_events=upcoming,
                    playbooks=playbooks,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/snapshot":
                payload, upcoming, playbooks = load_or_initialize_desk_state(
                    state_dir=state_dir,
                    use_live_feeds=use_live_feeds,
                )
                combined = dict(payload)
                combined["upcoming_events_eat"] = [e.to_dict() for e in upcoming]
                combined["market_playbooks"] = {s: p.to_dict() for s, p in playbooks.items()}
                body = json.dumps(combined, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/refresh":
                with STATE_LOCK:
                    result = run_poll_cycle(
                        state_dir=state_dir,
                        use_live_feeds=use_live_feeds,
                        send_alerts=enable_alerts,
                    )
                response_data = {
                    "status": "OK",
                    "timestamp": result.timestamp.isoformat(),
                    "session": result.session,
                    "new_releases_count": result.new_releases_count,
                    "changes_detected": len(result.changes),
                    "feed_errors": result.feed_errors,
                }
                body = json.dumps(response_data, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            not_found = json.dumps({"error": "Not Found"}).encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(not_found)))
            self.end_headers()
            self.wfile.write(not_found)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), NIFDADashboardHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="NIFDA AI Unified Desk Terminal & Poller")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8050, help="Bind port (default: 8050)")
    parser.add_argument("--live", action="store_true", help="Enable live HTTP/MT5 feeds")
    parser.add_argument("--alert", action="store_true", help="Enable Telegram & Notion alerts")
    parser.add_argument("--interval", type=int, default=300, help="Background poll interval in seconds")
    parser.add_argument("--state-dir", type=str, default=".nifda_state", help="State directory")
    args = parser.parse_args()

    server = create_dashboard_server(
        host=args.host,
        port=args.port,
        state_dir=args.state_dir,
        use_live_feeds=args.live,
        enable_background_poller=True,
        poll_interval_seconds=args.interval,
        enable_alerts=args.alert,
    )
    print(f"NIFDA AI Unified Desk live at http://{args.host}:{args.port} (Poller={args.interval}s, Alerts={args.alert})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down NIFDA AI Unified Desk.")
        server.server_close()


if __name__ == "__main__":
    main()