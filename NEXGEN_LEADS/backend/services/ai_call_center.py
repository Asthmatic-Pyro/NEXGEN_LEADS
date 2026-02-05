"""
AI call center service: qualify leads via outbound AI calls (Vapi).
Outcomes are written to the leads sheet; you call qualified leads manually later.
"""

import logging
import re
import os

from backend import config as cfg

VAPI_API_BASE = "https://api.vapi.ai"
LOG = logging.getLogger(__name__)


def _normalize_phone(phone: str) -> str:
    """Normalize to E.164-ish: digits only, ensure +1 for US 10-digit."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10 and not digits.startswith("1"):
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return "+" + digits if digits else ""


def start_qualification_call(lead: dict) -> dict:
    """
    Start an outbound AI qualification call to the lead's phone.
    Requires: VAPI_API_KEY, VAPI_PHONE_NUMBER_ID, VAPI_WEBHOOK_URL (for tool-calls).
    Returns: {"ok": True, "call_id": "...", "message": "..."} or {"ok": False, "error": "..."}.
    """
    api_key = getattr(cfg, "VAPI_API_KEY", None) or os.getenv("VAPI_API_KEY", "").strip()
    phone_number_id = getattr(cfg, "VAPI_PHONE_NUMBER_ID", None) or os.getenv("VAPI_PHONE_NUMBER_ID", "").strip()
    webhook_url = getattr(cfg, "VAPI_WEBHOOK_URL", None) or os.getenv("VAPI_WEBHOOK_URL", "").strip()

    if not api_key:
        return {"ok": False, "error": "VAPI_API_KEY is not configured"}
    if not phone_number_id:
        return {"ok": False, "error": "VAPI_PHONE_NUMBER_ID is not configured"}
    if not webhook_url:
        return {"ok": False, "error": "VAPI_WEBHOOK_URL is not configured (required for AI to record qualification)"}

    phone = (lead.get("Phone") or "").strip()
    if not phone:
        return {"ok": False, "error": "Lead has no phone number"}

    customer_number = _normalize_phone(phone)
    if len(customer_number) < 10:
        return {"ok": False, "error": f"Invalid phone number: {phone}"}

    name = (lead.get("Name") or "").strip() or "there"
    company = (lead.get("Company") or "").strip() or "your organization"

    # Transient assistant: qualify lead and call record_qualification tool when done
    assistant = {
        "firstMessage": f"Hi, is this {name}? This is a quick call from Nexgentics about IT support for {company}. Do you have a minute?",
        "model": {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "messages": [
                {
                    "role": "system",
                    "content": """You are a friendly lead qualifier for Nexgentics (IT support and security for small businesses).
Your goal is to have a short, natural call and then classify the outcome.
- Be brief and respectful. Ask if they're open to learning about IT support options.
- At the end of the conversation, you MUST call the record_qualification tool with exactly one outcome: "interested", "callback", "not interested", or "no answer".
- "interested" = they want to hear more or schedule a follow-up.
- "callback" = they asked to be called back later.
- "not interested" = they said no or not now.
- "no answer" = use only if the call never connected or they didn't engage (e.g. hung up immediately).
Keep the call under 2 minutes. After they respond, thank them and call record_qualification with the appropriate outcome.""",
                }
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "record_qualification",
                        "description": "Call this when you have determined the lead's qualification outcome. Call exactly once at the end of the conversation.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "outcome": {
                                    "type": "string",
                                    "enum": ["interested", "callback", "not interested", "no answer"],
                                    "description": "The qualification outcome",
                                },
                                "notes": {"type": "string", "description": "Optional brief note"},
                            },
                            "required": ["outcome"],
                        },
                    },
                }
            ],
        },
        "voice": {"provider": "playht", "voiceId": "jennifer"},
        "serverUrl": webhook_url,
    }

    payload = {
        "assistant": assistant,
        "phoneNumberId": phone_number_id,
        "customer": {"number": customer_number},
    }

    try:
        import urllib.request
        import json

        req = urllib.request.Request(
            f"{VAPI_API_BASE}/call/phone",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            call_id = data.get("id") or data.get("call", {}).get("id") or ""
            return {"ok": True, "call_id": call_id, "message": "AI qualification call started"}
    except Exception as e:
        LOG.exception("Vapi start call failed: %s", e)
        err_msg = str(e)
        if hasattr(e, "read"):
            try:
                err_msg = e.read().decode("utf-8")
            except Exception:
                pass
        return {"ok": False, "error": err_msg}
