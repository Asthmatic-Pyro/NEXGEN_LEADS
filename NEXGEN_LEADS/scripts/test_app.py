#!/usr/bin/env python
"""Quick sanity check: hit API endpoints (no credentials required)."""
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BASE = os.getenv("TEST_BASE_URL", "http://127.0.0.1:8000")

def get(path: str) -> tuple[int, str]:
    req = urllib.request.Request(BASE + path, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except OSError as e:
        return 0, str(e)

def main():
    print("Testing Nexgentics Cold Outreach API at", BASE)
    ok = True

    status, body = get("/")
    if status == 200 and "Nexgentics" in body:
        print("  GET /          OK (frontend)")
    else:
        print("  GET /          FAIL", status, body[:80])
        ok = False

    status, body = get("/api/config")
    if status == 200:
        print("  GET /api/config OK", body[:60] + "...")
    else:
        print("  GET /api/config FAIL", status, body[:80])
        ok = False

    status, body = get("/api/setup")
    if status == 200:
        print("  GET /api/setup OK (setup form config)")
    else:
        print("  GET /api/setup FAIL", status, body[:80])
        ok = False

    status, body = get("/static/styles.css")
    if status == 200:
        print("  GET /static/*   OK (static files)")
    else:
        print("  GET /static/*   FAIL", status)
        ok = False

    if ok:
        print("All checks passed.")
        return 0
    print("Some checks failed.")
    return 1

if __name__ == "__main__":
    sys.exit(main())
