import json
from pathlib import Path
import shutil
import threading
from urllib.error import HTTPError
from urllib.request import urlopen

from dashboard import create_dashboard_server


def main():
    print("===== NIFDA DESK DASHBOARD & JSON API TEST =====")
    print()

    test_dir = ".nifda_dashboard_test"
    if Path(test_dir).exists():
        shutil.rmtree(test_dir)

    server = create_dashboard_server(
        host="127.0.0.1",
        port=0,  # OS assigns a free ephemeral port
        state_dir=test_dir,
        use_live_feeds=False,
    )
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Verify HTML desk dashboard route (/)
        with urlopen(f"{base_url}/", timeout=5) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "NIFDA AI // DESK INTELLIGENCE" in html_body
            assert "EURUSD" in html_body
            assert "XAUUSD" in html_body
            assert "CURRENCY RELATIVE STRENGTH RANKING" in html_body

        # 2. Verify JSON snapshot API (/api/snapshot)
        with urlopen(f"{base_url}/api/snapshot", timeout=5) as resp:
            assert resp.status == 200
            snap_data = json.loads(resp.read().decode("utf-8"))
            assert "currencies" in snap_data
            assert "instruments" in snap_data
            assert "EURUSD" in snap_data["instruments"]
            assert snap_data["strongest_currency"] == "USD"

        # 3. Verify manual refresh cycle endpoint (/api/refresh)
        with urlopen(f"{base_url}/api/refresh", timeout=5) as resp:
            assert resp.status == 200
            refresh_data = json.loads(resp.read().decode("utf-8"))
            assert refresh_data["status"] == "OK"
            assert "session" in refresh_data

        # 4. Verify 404 on unknown route
        try:
            urlopen(f"{base_url}/nonexistent", timeout=5)
            assert False, "Expected 404 HTTPError"
        except HTTPError as err:
            assert err.code == 404

        print("HTML dashboard render (/): PASS")
        print("JSON snapshot endpoint (/api/snapshot): PASS")
        print("Live refresh trigger (/api/refresh): PASS")
        print("404 error handling: PASS")
        print("\nAll desk dashboard and JSON API checks passed.")

    finally:
        server.shutdown()
        server.server_close()
        if Path(test_dir).exists():
            shutil.rmtree(test_dir)


if __name__ == "__main__":
    main()
    