#!/usr/bin/env python
"""
Test the full outreach flow with a real email and phone.

Prerequisites:
  - Server running: python scripts/dev_server.py
  - .env configured: Gmail, Google Sheet, optional Vapi for AI call

Usage: python scripts/test_full_flow.py [--base URL] [--no-email] [--no-call] [--no-add-lead]
  --base       Base URL (default http://127.0.0.1:8000)
  --no-email   Skip sending test email
  --no-call    Skip AI qualification call
  --no-add-lead  Skip adding test lead (use if this phone/email already in sheet)

Override contact via env: TEST_FLOW_EMAIL, TEST_FLOW_PHONE, TEST_FLOW_NAME, TEST_FLOW_COMPANY
"""
from __future__ import annotations

import argparse
import json
import os
import sys

try:
    import urllib.request
    import urllib.error
except ImportError:
    urllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Test contact for full flow (override via TEST_FLOW_EMAIL env)
TEST_EMAIL = os.getenv("TEST_FLOW_EMAIL", "michael.real.investments@gmail.com")
TEST_PHONE = os.getenv("TEST_FLOW_PHONE", "513-628-4128")
TEST_NAME = os.getenv("TEST_FLOW_NAME", "Michael")
TEST_COMPANY = os.getenv("TEST_FLOW_COMPANY", "Test - Michael Real Investments")


def req(method: str, url: str, data: dict | None = None, timeout: int = 25) -> tuple[int, dict | str, bool]:
    """Send request; return (status_code, json_or_body, timed_out). timed_out=True means client gave up waiting."""
    headers = {"Content-Type": "application/json"} if data else {}
    body = json.dumps(data).encode("utf-8") if data else None
    req_obj = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req_obj, timeout=timeout) as r:
            raw = r.read().decode()
            try:
                return r.status, json.loads(raw), False
            except json.JSONDecodeError:
                return r.status, raw, False
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw), False
        except json.JSONDecodeError:
            return e.code, raw, False
    except OSError as e:
        timed_out = "timed out" in str(e).lower()
        return 0, str(e), timed_out


def main() -> int:
    ap = argparse.ArgumentParser(description="Test full outreach flow")
    ap.add_argument("--base", default=os.getenv("TEST_BASE_URL", "http://127.0.0.1:8000"), help="API base URL")
    ap.add_argument("--no-email", action="store_true", help="Skip test email")
    ap.add_argument("--no-call", action="store_true", help="Skip AI call")
    ap.add_argument("--no-add-lead", action="store_true", help="Skip adding test lead")
    args = ap.parse_args()
    base = args.base.rstrip("/")

    print("Full outreach flow test")
    print("  Base URL:", base)
    print("  Email:  ", TEST_EMAIL)
    print("  Phone:  ", TEST_PHONE)
    print()

    ok = True

    # Timeouts: config/funnel are quick; email/sheet/call can be slow (Gmail, Google API, Vapi)
    fast_timeout = 15
    slow_timeout = 90

    # 1. Config
    print("1. Config...")
    status, body, timed_out = req("GET", f"{base}/api/config", timeout=fast_timeout)
    if timed_out:
        print("   TIMEOUT – server took too long. Is it running?")
        ok = False
    elif status != 200:
        print("   FAIL config:", status, body)
        ok = False
    else:
        missing = (body if isinstance(body, dict) else {}).get("missing", [])
        if missing:
            print("   FAIL missing:", missing)
            ok = False
        else:
            print("   OK")

    # 2. Diagnostics funnel (optional but useful)
    print("2. Funnel (diagnostics)...")
    status, body, timed_out = req("GET", f"{base}/api/debug/funnel", timeout=fast_timeout)
    if timed_out:
        print("   WARN funnel: timeout")
    elif status != 200:
        print("   WARN funnel:", status)
    else:
        b = body if isinstance(body, dict) else {}
        for step in ("config", "service_account", "sheet_open", "worksheet", "leads_sample"):
            s = b.get(step, {})
            step_ok = s.get("ok", False)
            err = s.get("error") or s.get("missing")
            if not step_ok and err:
                print(f"   FAIL {step}: {err}")
                ok = False
        if ok and not timed_out:
            print("   OK")

    # 3. Test email (Gmail can be slow)
    if not args.no_email:
        print("3. Sending test email to", TEST_EMAIL, "...")
        payload = {
            "to_email": TEST_EMAIL,
            "subject": "Test – Nexgentics outreach",
            "body": f"Hi {TEST_NAME},\n\nThis is a test from the Nexgentics outreach system. If you got this, the email flow is working.\n\nBest,\nNexgentics",
        }
        status, body, timed_out = req("POST", f"{base}/api/test-email", payload, timeout=slow_timeout)
        if timed_out:
            print("   TIMEOUT – request took >90s. If the email arrived, the server did send it; check your inbox.")
            ok = False
        elif status in (200,) and isinstance(body, dict) and body.get("success"):
            print("   OK – check your inbox.")
        else:
            print("   FAIL:", status, body)
            ok = False
    else:
        print("3. Test email skipped (--no-email)")

    # 4. Add test lead (Google Sheets can be slow)
    if not args.no_add_lead:
        print("4. Adding test lead to sheet...")
        places = [
            {
                "name": TEST_NAME,
                "company": TEST_COMPANY,
                "email": TEST_EMAIL,
                "phone": TEST_PHONE,
                "address": "Flow test",
                "website": "",
                "discovery_key": "test-flow",
            }
        ]
        status, body, timed_out = req("POST", f"{base}/api/discover/add-to-sheet", {"places": places}, timeout=slow_timeout)
        if timed_out:
            print("   TIMEOUT – add-to-sheet took >90s. Check server logs; lead may have been added.")
            ok = False
        elif status != 200:
            print("   FAIL add-to-sheet:", status, body)
            ok = False
        else:
            added = (body or {}).get("added", 0) if isinstance(body, dict) else 0
            skipped = (body or {}).get("skipped_duplicates", 0) if isinstance(body, dict) else 0
            print("   OK – added:", added, "skipped (duplicate):", skipped)
    else:
        print("4. Add lead skipped (--no-add-lead)")

    # 5. AI qualification call (Vapi can be slow)
    if not args.no_call:
        print("5. Triggering AI qualification call to", TEST_PHONE, "...")
        status, body, timed_out = req("POST", f"{base}/api/ai-call/qualify", {"phone_or_email": TEST_PHONE}, timeout=slow_timeout)
        if timed_out:
            print("   TIMEOUT – request took >90s. Call may have been started; check your phone.")
            ok = False
        elif status == 200 and isinstance(body, dict) and body.get("ok"):
            print("   OK – call started. Answer the phone.")
        elif status == 404:
            print("   SKIP – no lead with this phone in sheet. Add the lead first (step 4) or add manually.")
        elif status == 400:
            detail = (body.get("detail") if isinstance(body, dict) else body) or str(body)
            if "VAPI" in detail or "not configured" in detail.lower():
                print("   SKIP – Vapi not configured (VAPI_API_KEY, VAPI_PHONE_NUMBER_ID, VAPI_WEBHOOK_URL).")
            else:
                print("   FAIL:", detail)
                ok = False
        else:
            print("   FAIL:", status, body)
            ok = False
    else:
        print("5. AI call skipped (--no-call)")

    print()
    if ok:
        print("All requested steps completed. Check your email (and phone if you ran the call).")
        return 0
    print("Some steps failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
