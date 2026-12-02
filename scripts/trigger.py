from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request


def request(url: str, method: str = "GET", secret: str | None = None) -> tuple[int, bytes]:
    headers = {"Accept": "application/json", "User-Agent": "MarketPulseScheduler/1.0"}
    if secret:
        headers["X-Cron-Secret"] = secret
    req = urllib.request.Request(url, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def main() -> int:
    job = os.environ.get("MARKETPULSE_JOB", "").strip()
    base = os.environ.get("RENDER_BASE_URL", "").rstrip("/")
    secret = os.environ.get("CRON_SECRET", "")
    if not job or not base or not secret:
        print("Missing MARKETPULSE_JOB, RENDER_BASE_URL, or CRON_SECRET", file=sys.stderr)
        return 2

    health_url = f"{base}/health"
    deadline = time.time() + 240
    last_status = None
    while time.time() < deadline:
        try:
            status, body = request(health_url)
            last_status = status
            payload = json.loads(body.decode("utf-8")) if body else {}
            if status == 200 and payload.get("ok") is True:
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            print(f"Waiting for Render service: {exc}")
        time.sleep(10)
    else:
        print(f"Render service did not become healthy within 4 minutes (last HTTP status: {last_status})", file=sys.stderr)
        return 1

    status, body = request(f"{base}/internal/cron/{job}", method="POST", secret=secret)
    print(f"HTTP {status}: {body.decode('utf-8', errors='replace')}")
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
