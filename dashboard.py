import argparse
from datetime import datetime, timezone
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any
from urllib.parse import urlparse

from daemon import detect_active_session, run_poll_cycle
from intelligence.persistence import SnapshotStore


def load_or_initialize_snapshot(
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = False,
) -> dict[str, Any]:
    """
    Load the latest persisted snapshot dictionary, running an initial
    poll cycle automatically if no snapshot exists on disk yet.
    """
    store = SnapshotStore(state_dir=state_dir)
    payload = store.load_previous_snapshot_dict()
    if payload is None:
        run_poll_cycle(state_dir=state_dir, use_live_feeds=use_live_feeds)
        payload = store.load_previous_snapshot_dict() or {}
    return payload


def render_dashboard_html(
    snapshot_payload: dict[str, Any],
    auto_refresh_seconds: int = 30,
) -> str:
    """
    Render a high-contrast, minimalist black-and-white institutional
    desk dashboard from a persisted NIFDA snapshot dictionary.
    """
    raw_ts = snapshot_payload.get("timestamp", datetime.now(timezone.utc).isoformat())
    try:
        parsed_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        session_name = detect_active_session(parsed_ts)
        formatted_ts = parsed_ts.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        session_name = "ACTIVE"
        formatted_ts = html.escape(str(raw_ts))

    strongest = html.escape(str(snapshot_payload.get("strongest_currency", "N/A")))
    weakest = html.escape(str(snapshot_payload.get("weakest_currency", "N/A")))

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
        badge_cls = "badge-solid" if direction == "BULLISH" else ("badge-outline" if direction == "BEARISH" else "badge-muted")
        currency_cards.append(
            f"""
            <div class="card">
                <div class="card-top">
                    <span class="ccy-code">{html.escape(code)}</span>
                    <span class="badge {badge_cls}">{direction}</span>
                </div>
                <div class="score">{score:+.2f}</div>
                <div class="meta">CONFIDENCE: {confidence}</div>
                <div class="meta">REGIME: {regime}</div>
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
        struct_bias = html.escape(str(inst.get("structural_bias", "NEUTRAL")))
        shock_bias = html.escape(str(inst.get("intraday_shock_bias", "NEUTRAL")))
        alignment = html.escape(str(inst.get("alignment", "NEUTRAL")))
        driver = html.escape(str(inst.get("primary_driver", "")))
        row_cls = "row-high" if tier == "HIGH" and final_bias != "NEUTRAL" else ""
        bias_cls = "badge-solid" if final_bias == "BULLISH" else ("badge-outline" if final_bias == "BEARISH" else "badge-muted")

        table_rows.append(
            f"""
            <tr class="{row_cls}">
                <td class="mono bold">{html.escape(sym)}</td>
                <td><span class="badge {bias_cls}">{final_bias}</span></td>
                <td class="mono">{tier} ({conv:.2f})</td>
                <td class="mono">{struct_bias}</td>
                <td class="mono">{shock_bias}</td>
                <td class="mono">{alignment}</td>
                <td class="driver">{driver}</td>
            </tr>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta http-equiv="refresh" content="{auto_refresh_seconds}" />
    <title>NIFDA AI // FUNDAMENTAL DESK TERMINAL</title>
    <style>
        :root {{
            --bg: #080808;
            --surface: #111111;
            --border: #2a2a2a;
            --border-strong: #ffffff;
            --text: #f4f4f4;
            --muted: #9a9a9a;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background: var(--bg);
            color: var(--text);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            padding: 24px;
            line-height: 1.45;
        }}
        .container {{ max-width: 1200px; margin: 0 auto; }}
        header {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: flex-end;
            border-bottom: 2px solid var(--border-strong);
            padding-bottom: 16px;
            margin-bottom: 24px;
            gap: 12px;
        }}
        h1 {{ font-size: 1.45rem; letter-spacing: 0.12em; font-weight: 800; }}
        .subtitle {{ color: var(--muted); font-size: 0.82rem; letter-spacing: 0.06em; margin-top: 4px; }}
        .status-bar {{
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            align-items: center;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.8rem;
        }}
        .pill {{
            border: 1px solid var(--border);
            background: var(--surface);
            padding: 6px 10px;
        }}
        .btn {{
            background: #ffffff;
            color: #080808;
            border: 1px solid #ffffff;
            padding: 6px 12px;
            font-weight: 700;
            font-size: 0.78rem;
            letter-spacing: 0.06em;
            cursor: pointer;
            text-decoration: none;
        }}
        .btn:hover {{ background: #dcdcdc; }}
        .section-title {{
            font-size: 0.78rem;
            letter-spacing: 0.14em;
            color: var(--muted);
            margin-bottom: 12px;
            font-weight: 700;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 14px;
            margin-bottom: 28px;
        }}
        .card {{
            background: var(--surface);
            border: 1px solid var(--border);
            padding: 16px;
        }}
        .card-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }}
        .ccy-code {{ font-size: 1.15rem; font-weight: 800; letter-spacing: 0.08em; }}
        .score {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 1.65rem;
            font-weight: 700;
            margin-bottom: 8px;
        }}
        .meta {{
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 0.75rem;
            color: var(--muted);
        }}
        .badge {{
            display: inline-block;
            padding: 2px 8px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        }}
        .badge-solid {{ background: #ffffff; color: #080808; border: 1px solid #ffffff; }}
        .badge-outline {{ background: transparent; color: #ffffff; border: 1px solid #ffffff; }}
        .badge-muted {{ background: #1c1c1c; color: #9a9a9a; border: 1px solid #333333; }}
        .table-wrap {{
            border: 1px solid var(--border);
            background: var(--surface);
            overflow-x: auto;
        }}
        table {{ width: 100%; border-collapse: collapse; text-align: left; font-size: 0.86rem; }}
        th {{
            padding: 12px 14px;
            border-bottom: 1px solid var(--border-strong);
            font-size: 0.74rem;
            letter-spacing: 0.1em;
            color: var(--muted);
            font-weight: 700;
        }}
        td {{ padding: 12px 14px; border-bottom: 1px solid var(--border); }}
        tr.row-high {{ background: #171717; }}
        .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
        .bold {{ font-weight: 700; }}
        .driver {{ color: #d0d0d0; font-size: 0.82rem; }}
        footer {{
            margin-top: 20px;
            display: flex;
            justify-content: space-between;
            color: var(--muted);
            font-size: 0.76rem;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <h1>NIFDA AI // DESK INTELLIGENCE</h1>
                <div class="subtitle">DETERMINISTIC MACRO &amp; CROSS-ASSET FUNDAMENTAL ENGINE</div>
            </div>
            <div class="status-bar">
                <span class="pill">SESSION: {html.escape(session_name)}</span>
                <span class="pill">STRONGEST: {strongest} | WEAKEST: {weakest}</span>
                <a class="btn" href="/api/refresh">REFRESH CYCLE</a>
                <a class="btn" href="/api/snapshot">JSON API</a>
            </div>
        </header>

        <div class="section-title">01 // CURRENCY RELATIVE STRENGTH RANKING</div>
        <div class="grid">
            {''.join(currency_cards)}
        </div>

        <div class="section-title">02 // FX &amp; CROSS-ASSET CONVICTION MATRIX</div>
        <div class="table-wrap">
            <table>
                <thead>
                    <tr>
                        <th>SYMBOL</th>
                        <th>FINAL BIAS</th>
                        <th>CONVICTION</th>
                        <th>STRUCTURAL</th>
                        <th>SHOCK</th>
                        <th>ALIGNMENT</th>
                        <th>PRIMARY FUNDAMENTAL DRIVER</th>
                    </tr>
                </thead>
                <tbody>
                    {''.join(table_rows)}
                </tbody>
            </table>
        </div>

        <footer>
            <span>UPDATED: {formatted_ts}</span>
            <span>AUTO-REFRESH: {auto_refresh_seconds}S // NO EXECUTION SIGNALS</span>
        </footer>
    </div>
</body>
</html>
"""


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8050,
    state_dir: str = ".nifda_state",
    use_live_feeds: bool = False,
) -> ThreadingHTTPServer:
    """
    Create a threaded HTTP server exposing:
      - GET /            -> High-contrast black-and-white HTML dashboard
      - GET /api/snapshot -> Current persisted NIFDA snapshot JSON
      - GET /api/refresh  -> Run a fresh poll cycle and return JSON summary
    """

    class NIFDADashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                payload = load_or_initialize_snapshot(
                    state_dir=state_dir,
                    use_live_feeds=use_live_feeds,
                )
                body = render_dashboard_html(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/snapshot":
                payload = load_or_initialize_snapshot(
                    state_dir=state_dir,
                    use_live_feeds=use_live_feeds,
                )
                body = json.dumps(payload, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/refresh":
                result = run_poll_cycle(
                    state_dir=state_dir,
                    use_live_feeds=use_live_feeds,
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
            # Suppress noisy standard HTTP access logs during automated tests
            return

    return ThreadingHTTPServer((host, port), NIFDADashboardHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="NIFDA AI Local Desk Dashboard Server")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8050, help="Bind port (default: 8050)")
    parser.add_argument("--live", action="store_true", help="Enable live HTTP feeds on refresh")
    parser.add_argument("--state-dir", type=str, default=".nifda_state", help="State directory")
    args = parser.parse_args()

    server = create_dashboard_server(
        host=args.host,
        port=args.port,
        state_dir=args.state_dir,
        use_live_feeds=args.live,
    )
    print(f"NIFDA AI Desk Dashboard live at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down NIFDA AI Desk Dashboard.")
        server.server_close()


if __name__ == "__main__":
    main()
    