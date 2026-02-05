"""FastAPI backend for Nexgentics Cold Outreach."""

import logging
import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import config as cfg
from backend.config import get_config_dir, get_service_account_path, validate_config
from backend.graph import create_outreach_graph

app = FastAPI(
    title="Nexgentics Cold Outreach",
    description="Python + LangGraph cold outreach automation",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

class RunResult(BaseModel):
    sent_count: int
    errors: list[str]
    batch_size: int


class ConfigStatus(BaseModel):
    ok: bool
    missing: list[str]


class SetupValues(BaseModel):
    config_dir: str
    google_sheet_id: str
    google_sheet_name: str
    google_sheet_name_discovered: str  # optional second sheet for discovered log
    gmail_user: str
    gmail_app_password: str  # masked as "••••" when set
    sender_name: str
    sender_address: str
    batch_size: int
    delay_minutes: int
    subject_variant: str
    service_account_configured: bool
    google_places_api_key: str  # for Discover (Places API); optional for send-only


class DiscoverRequest(BaseModel):
    query: str
    target: str  # "churches" | "schools" | "both"
    max_results: int = 20
    add_to_sheet: bool = True  # auto-add results to leads sheet (default on)


class DiscoverPlace(BaseModel):
    name: str = ""
    company: str = ""
    email: str = ""
    website: str = ""
    phone: str = ""
    address: str = ""
    discovery_key: str = ""  # e.g. "Ohio|churches" for sheet tagging and pagination


class AddToSheetRequest(BaseModel):
    places: list[DiscoverPlace]


class LeadsFilterRequest(BaseModel):
    has_phone: bool | None = None
    has_email: bool | None = None
    min_score: int | None = None
    call_outcome: str | None = None
    reply_status: str | None = None
    email_sent: bool | None = None
    discovery_query: str | None = None
    campaign: str | None = None


class TemplateCreate(BaseModel):
    template_id: str
    name: str
    subject: str
    body: str


class TemplateUpdate(BaseModel):
    name: str | None = None
    subject: str | None = None
    body: str | None = None


class SequenceStepCreate(BaseModel):
    StepOrder: int
    Type: str = "email"  # "email" or "call"
    TemplateId: str = ""
    DelayDays: int = 0
    Condition: str = ""


class SequenceCreate(BaseModel):
    sequence_id: str
    name: str
    steps: list[SequenceStepCreate]
    entry_rule: str = ""


class SequenceEnrollRequest(BaseModel):
    lead_keys: list[str]  # List of "Company|Address" keys
    sequence_id: str


class RunCampaignRequest(BaseModel):
    template_id: str | None = None
    campaign_name: str | None = None
    filters: LeadsFilterRequest | None = None
    max_batch: int = 20
    custom_subject: str | None = None
    custom_body: str | None = None


class FunnelStepConfig(BaseModel):
    ok: bool
    missing: list[str]


class FunnelStepServiceAccount(BaseModel):
    ok: bool
    path: str
    error: str | None


class FunnelStepSheetOpen(BaseModel):
    ok: bool
    error: str | None


class FunnelStepWorksheet(BaseModel):
    ok: bool
    name: str
    row_count: int | None = None
    error: str | None


class FunnelStepLeadsSample(BaseModel):
    ok: bool
    count: int = 0
    error: str | None


class FunnelResponse(BaseModel):
    config: FunnelStepConfig
    service_account: FunnelStepServiceAccount
    sheet_open: FunnelStepSheetOpen
    worksheet: FunnelStepWorksheet
    leads_sample: FunnelStepLeadsSample


@app.get("/")
async def index():
    """Serve the frontend."""
    if (FRONTEND / "index.html").exists():
        return FileResponse(FRONTEND / "index.html")
    return {"message": "Nexgentics Cold Outreach API", "docs": "/docs"}


@app.get("/api/config", response_model=ConfigStatus)
async def config_status():
    """Check if required env vars are set."""
    missing = validate_config()
    return ConfigStatus(ok=len(missing) == 0, missing=missing)


@app.get("/api/setup", response_model=SetupValues)
async def get_setup():
    """Return current config for setup form (passwords masked)."""
    return SetupValues(
        config_dir=str(get_config_dir()),
        google_sheet_id=cfg.GOOGLE_SHEET_ID or "",
        google_sheet_name=cfg.GOOGLE_SHEET_NAME or "Sheet1",
        google_sheet_name_discovered=cfg.GOOGLE_SHEET_NAME_DISCOVERED or "",
        gmail_user=cfg.GMAIL_USER or "",
        gmail_app_password="••••••••" if cfg.GMAIL_APP_PASSWORD else "",
        sender_name=cfg.SENDER_NAME or "Nexgentics",
        sender_address=cfg.SENDER_ADDRESS or "PO Box 14523, Cincinnati, OH 45250",
        batch_size=cfg.BATCH_SIZE,
        delay_minutes=cfg.DELAY_MINUTES,
        subject_variant=cfg.SUBJECT_VARIANT or "quick_tip",
        service_account_configured=bool(cfg.GOOGLE_SERVICE_ACCOUNT_JSON and Path(cfg.GOOGLE_SERVICE_ACCOUNT_JSON).exists()),
        google_places_api_key=cfg.GOOGLE_PLACES_API_KEY or "",
    )


@app.post("/api/setup")
async def save_setup(
    google_sheet_id: str = Form(""),
    google_sheet_name: str = Form("Sheet1"),
    google_sheet_name_discovered: str = Form(""),
    gmail_user: str = Form(""),
    gmail_app_password: str = Form(""),
    sender_name: str = Form("Nexgentics"),
    sender_address: str = Form("PO Box 14523, Cincinnati, OH 45250"),
    batch_size: int = Form(20),
    delay_minutes: int = Form(2),
    subject_variant: str = Form("quick_tip"),
    google_places_api_key: str = Form(""),
    service_account_file: UploadFile | None = File(None),
):
    """Save config from setup form. Reloads config on success."""
    config_dir = get_config_dir()
    config_dir.mkdir(parents=True, exist_ok=True)
    env_path = config_dir / ".env"

    # Use existing password if user didn't change it (sent as ••••••••)
    pwd = gmail_app_password if gmail_app_password and gmail_app_password != "••••••••" else cfg.GMAIL_APP_PASSWORD

    # Handle service account JSON upload
    sa_path = get_service_account_path()
    if service_account_file and service_account_file.filename:
        content = await service_account_file.read()
        if content:
            sa_path.parent.mkdir(parents=True, exist_ok=True)
            sa_path.write_bytes(content)
            sa_value = str(sa_path)
        else:
            sa_value = str(sa_path) if sa_path.exists() else ""
    else:
        sa_value = str(sa_path) if sa_path.exists() else cfg.GOOGLE_SERVICE_ACCOUNT_JSON or ""

    lines = [
        f"GOOGLE_SHEET_ID={google_sheet_id.strip()}",
        f"GOOGLE_SHEET_NAME={google_sheet_name.strip() or 'Sheet1'}",
        f"GOOGLE_SHEET_NAME_DISCOVERED={(google_sheet_name_discovered or '').strip()}",
        f"GOOGLE_SERVICE_ACCOUNT_JSON={sa_value}",
        f"GMAIL_USER={gmail_user.strip()}",
        f"GMAIL_APP_PASSWORD={pwd}",
        f"SENDER_NAME={sender_name.strip() or 'Nexgentics'}",
        f"SENDER_ADDRESS={sender_address.strip() or 'PO Box 14523, Cincinnati, OH 45250'}",
        f"BATCH_SIZE={batch_size}",
        f"DELAY_MINUTES={delay_minutes}",
        f"SUBJECT_VARIANT={subject_variant.strip() or 'quick_tip'}",
        f"GOOGLE_PLACES_API_KEY={(google_places_api_key or cfg.GOOGLE_PLACES_API_KEY or '').strip()}",
    ]
    env_path.write_text("\n".join(lines), encoding="utf-8")

    cfg._reload_values()

    return {"ok": True, "message": "Configuration saved. Refresh the page to apply."}


class TestEmailRequest(BaseModel):
    to_email: str
    subject: str
    body: str


@app.post("/api/test-email")
async def send_test_email(req: TestEmailRequest):
    """Send a test email to verify the template."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    
    from backend.services.email import EmailService
    email_svc = EmailService()
    
    msg_id = email_svc.send(to_email=req.to_email, subject=req.subject, body=req.body)
    if msg_id:
        return {"success": True, "message_id": msg_id}
    else:
        raise HTTPException(status_code=500, detail="Failed to send test email. Check Gmail credentials.")


@app.post("/api/run", response_model=RunResult)
async def run_outreach(body: RunCampaignRequest | None = None):
    """Trigger a manual outreach run with optional template and campaign."""
    missing = validate_config()
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing config: {', '.join(missing)}. Set in .env",
        )

    # If body provided, use new template-based approach
    if body and (body.template_id or body.campaign_name or body.filters):
        from datetime import datetime
        from backend.services import SheetsService
        from backend.services.email import EmailService

        svc = SheetsService()
        email_svc = EmailService()

        # Get filtered leads
        filters = body.filters.model_dump(exclude_none=True) if body.filters else {}
        filters["email_sent"] = False  # Only unsent
        filters["has_email"] = True  # Must have email
        leads = svc.get_leads_filtered(filters) if filters else svc.get_leads()
        
        # Filter to unsent if not already filtered
        if not body.filters or body.filters.email_sent is None:
            leads = [l for l in leads if str(l.get("EmailSent", "")).strip().lower() != "yes"]
        
        # Limit batch
        batch = leads[:body.max_batch]
        if not batch:
            return RunResult(sent_count=0, errors=["No leads match filters or all already sent"], batch_size=0)

        sent_count = 0
        errors = []
        
        for i, lead in enumerate(batch):
            email = str(lead.get("Email", "")).strip()
            if not email:
                errors.append(f"Lead {i}: no email")
                continue

            # Render template or use custom/default
            if body.template_id:
                rendered = svc.render_template(body.template_id, lead)
                if not rendered:
                    errors.append(f"Template {body.template_id} not found")
                    continue
                subject = rendered["subject"]
                email_body = rendered["body"]
            elif body.custom_subject or body.custom_body:
                # Use custom template from UI
                name = lead.get("Name", "") or ""
                company = lead.get("Company", "") or ""
                pain = lead.get("PainPoint") or "rising cyber threats and Windows downtime costs"
                address = lead.get("Address", "") or ""
                phone = lead.get("Phone", "") or ""
                lead_email = lead.get("Email", "") or ""
                
                def render_custom(template: str) -> str:
                    return (template
                        .replace("{name}", name)
                        .replace("{company}", company)
                        .replace("{pain_point}", pain)
                        .replace("{address}", address)
                        .replace("{phone}", phone)
                        .replace("{email}", lead_email)
                        .replace("{sender_name}", cfg.SENDER_NAME or "Nexgentics")
                        .replace("{sender_address}", cfg.SENDER_ADDRESS or ""))
                
                subject = render_custom(body.custom_subject or f"{name}, quick tip for {company}")
                email_body = render_custom(body.custom_body or f"Hi {name},\n\nI'd love to connect about {company}.\n\nBest,\n{cfg.SENDER_NAME}")
            else:
                # Use default from graph.py
                name = lead.get("Name", "")
                company = lead.get("Company", "")
                pain = lead.get("PainPoint") or "rising cyber threats and Windows downtime costs"
                if cfg.SUBJECT_VARIANT == "it_chaos":
                    subject = f"{name}, is IT chaos costing you?"
                elif cfg.SUBJECT_VARIANT == "downtime":
                    subject = f"{company} downtime fix?"
                else:
                    subject = f"{name}, quick tip for {company}"
                email_body = f"""Hi {name},

I noticed lots of Ohio SMBs like {company} are dealing with {pain} in 2026.

At Nexgentics (Cincinnati, OH), we help fix that fast—proactive monitoring, security basics, no big contracts.

Quick win: Here's a 1-page checklist to spot your biggest risks (no strings). Open to a 10-min chat if it fits?

Best,
Nexgentics
{cfg.SENDER_ADDRESS}"""

            # Use test override if set
            send_to = (cfg.TEST_EMAIL_OVERRIDE or "").strip() or email
            msg_id = email_svc.send(to_email=send_to, subject=subject, body=email_body)

            if msg_id:
                sent_on = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                campaign = body.campaign_name or ""
                svc.update_lead_sent(email, sent_on, msg_id, campaign=campaign)
                sent_count += 1
            else:
                errors.append(f"Failed to send to {email}")

            # Delay between sends
            if i < len(batch) - 1 and cfg.DELAY_MINUTES > 0:
                import time
                time.sleep(cfg.DELAY_MINUTES * 60)

        return RunResult(sent_count=sent_count, errors=errors, batch_size=len(batch))
    
    # Default: use LangGraph workflow
    graph = create_outreach_graph()
    result = graph.invoke({})

    return RunResult(
        sent_count=result.get("sent_count", 0),
        errors=result.get("errors", []),
        batch_size=len(result.get("batch", [])),
    )


def _places_to_rows(places: list) -> list[dict]:
    return [
        {
            "name": p.get("name", ""),
            "company": p.get("company", ""),
            "email": p.get("email", ""),
            "website": p.get("website", ""),
            "phone": p.get("phone", ""),
            "address": p.get("address", ""),
            "discovery_key": p.get("discovery_key", ""),
        }
        for p in places
    ]


@app.get("/api/states")
async def list_states():
    """List US states (+ DC) for Discover location dropdown. Returns [{ abbr, name }, ...]."""
    try:
        from backend.services.location import list_us_states_for_dropdown
        return list_us_states_for_dropdown()
    except Exception as e:
        logging.getLogger(__name__).exception("list_states failed: %s", e)
        return []


@app.get("/api/validate-location")
async def validate_location_endpoint(q: str = ""):
    """Validate a Discover location query (US state/city). Returns { valid, normalized, error }."""
    try:
        from backend.services.location import validate_location as do_validate
        valid, normalized, error = do_validate(q)
        return {"valid": valid, "normalized": normalized or q, "error": error}
    except Exception as e:
        return {"valid": False, "normalized": q, "error": str(e)}


@app.post("/api/discover")
async def discover_places(body: DiscoverRequest):
    """Discover churches and/or schools via Google Places API. Keeps fetching pages until requested number of new leads added."""
    if not (cfg.GOOGLE_PLACES_API_KEY or "").strip():
        raise HTTPException(
            status_code=400,
            detail="GOOGLE_PLACES_API_KEY not set. Add it in Configure (Places API key from Google Cloud).",
        )
    try:
        from backend.services.location import validate_location as do_validate
        valid, normalized, error = do_validate(body.query)
        if not valid:
            raise HTTPException(status_code=400, detail=error or "Invalid location.")
        query = normalized
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Location validation failed: {e!s}")
    target = (body.target or "both").strip().lower()
    if target not in ("churches", "schools", "both"):
        target = "both"
    target_new = min(50, max(1, body.max_results))
    try:
        from backend.services.places import search_places, PAGE_SIZE
        from backend.services import SheetsService

        all_places: list = []
        added_total = 0
        skipped_total = 0
        existing_counts: dict[str, int] = {}
        if body.add_to_sheet and not validate_config():
            svc = SheetsService()
            query_norm = query or "any"
            if target in ("churches", "both"):
                existing_counts["church"] = svc.count_by_discovery_key(f"{query_norm}|churches")
            if target in ("schools", "both"):
                existing_counts["school"] = svc.count_by_discovery_key(f"{query_norm}|schools")

        page_tokens: dict[str, str] | None = None
        debug_steps_accum: list = []
        summary_parts: list[str] = []

        if not body.add_to_sheet:
            out = search_places(
                query=query,
                target=target,
                max_results=target_new,
                fetch_details=True,
                existing_counts=existing_counts,
            )
            return {
                "places": out.get("places", []),
                "debug": out.get("debug", {}),
            }

        while True:
            out = search_places(
                query=query,
                target=target,
                max_results=PAGE_SIZE,
                fetch_details=True,
                existing_counts=existing_counts if page_tokens is None else None,
                page_tokens=page_tokens,
            )
            places = out.get("places", [])
            next_tokens = out.get("next_page_tokens") or {}
            debug_steps_accum.extend(out.get("debug", {}).get("steps", []))

            all_places.extend(places)

            if body.add_to_sheet and places:
                missing = validate_config()
                if missing:
                    result = {
                        "places": all_places,
                        "debug": {"steps": debug_steps_accum, "summary": "; ".join(summary_parts) or "Stopped (missing config)."},
                        "add_to_sheet_error": f"Missing config: {', '.join(missing)}",
                        "added": 0,
                        "skipped_duplicates": 0,
                    }
                    return result
                try:
                    rows = _places_to_rows(places)
                    dedupe = SheetsService().append_leads_dedupe(rows)
                    added_total += dedupe["added"]
                    skipped_total += dedupe["skipped_duplicates"]
                except Exception as e:
                    log.exception("discover: add_to_sheet failed: %s", e)
                    err = f"{e!s}"
                    if "403" in err or "permission" in err.lower():
                        sa_email = get_service_account_email()
                        err = err.rstrip(".") + ". Share your Google Sheet with the service account as Editor: " + (sa_email or "see service account client_email") + "."
                        result = {
                            "places": all_places,
                            "debug": {"steps": debug_steps_accum, "summary": "; ".join(summary_parts)},
                            "add_to_sheet_error": err,
                            "service_account_email": sa_email or "",
                            "added": added_total,
                            "skipped_duplicates": skipped_total,
                        }
                    else:
                        result = {
                            "places": all_places,
                            "debug": {"steps": debug_steps_accum, "summary": "; ".join(summary_parts)},
                            "add_to_sheet_error": err,
                            "added": added_total,
                            "skipped_duplicates": skipped_total,
                        }
                    return result

            if added_total >= target_new:
                summary_parts.append(f"Added {added_total} new (target {target_new}); stopping.")
                break
            # Safety cap: don't fetch unboundedly (e.g. when most results are duplicates)
            if len(all_places) >= max(250, 5 * target_new):
                summary_parts.append(f"Reached fetch limit ({len(all_places)} places); stopping.")
                break
            has_more = any(next_tokens.get(t) for t in next_tokens)
            if not has_more:
                summary_parts.append("No more pages; stopping.")
                break
            if not places:
                summary_parts.append("No more results; stopping.")
                break
            page_tokens = {k: v for k, v in next_tokens.items() if v}
            existing_counts = None  # only skip on first page

        result = {
            "places": all_places,
            "debug": {"steps": debug_steps_accum, "summary": "; ".join(summary_parts) or "Done."},
            "added": added_total,
            "skipped_duplicates": skipped_total,
        }
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Places search failed: {e!s}")


@app.post("/api/discover/add-to-sheet")
async def add_discover_to_sheet(body: AddToSheetRequest):
    """Append discovered places to the leads sheet (deduped). Optionally log to Discovered sheet."""
    missing = validate_config()
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing config: {', '.join(missing)}. Set in Configure.",
        )
    if not body.places:
        return {"ok": True, "added": 0, "skipped_duplicates": 0}
    try:
        from backend.services import SheetsService
        rows = [p.model_dump() for p in body.places]
        result = SheetsService().append_leads_dedupe(rows)
        return {"ok": True, "added": result["added"], "skipped_duplicates": result["skipped_duplicates"]}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not append to sheet: {e!s}")


@app.get("/api/debug/funnel", response_model=FunnelResponse)
async def debug_funnel():
    """Run setup funnel steps and return pass/fail + error per step (no 500)."""
    missing = validate_config()
    config = FunnelStepConfig(ok=len(missing) == 0, missing=missing or [])

    path = cfg.GOOGLE_SERVICE_ACCOUNT_JSON or ""
    sa_ok = True
    sa_error: str | None = None
    if not path:
        sa_ok = False
        sa_error = "GOOGLE_SERVICE_ACCOUNT_JSON not set"
    elif not Path(path).exists():
        sa_ok = False
        sa_error = f"File not found: {path}"
    else:
        try:
            import json
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "client_email" not in data:
                sa_ok = False
                sa_error = "Invalid service account JSON (missing client_email)"
        except json.JSONDecodeError as e:
            sa_ok = False
            sa_error = f"Invalid JSON: {e!s}"
        except Exception as e:
            sa_ok = False
            sa_error = f"{e!s}"
    service_account = FunnelStepServiceAccount(ok=sa_ok, path=path or "(not set)", error=sa_error)

    sheet_open_ok = True
    sheet_open_error: str | None = None
    if not config.ok or not service_account.ok:
        sheet_open_ok = False
        sheet_open_error = "Fix config and service account first"
    else:
        try:
            from backend.services import SheetsService
            svc = SheetsService()
            _ = svc._get_client()
            _ = svc._client.open_by_key(cfg.GOOGLE_SHEET_ID)
        except Exception as e:
            sheet_open_ok = False
            sheet_open_error = f"{e!s}"
    sheet_open = FunnelStepSheetOpen(ok=sheet_open_ok, error=sheet_open_error)

    worksheet_ok = True
    worksheet_name = cfg.GOOGLE_SHEET_NAME or "Sheet1"
    worksheet_row_count: int | None = None
    worksheet_error: str | None = None
    if not sheet_open.ok:
        worksheet_ok = False
        worksheet_error = "Fix sheet access first"
    else:
        try:
            from backend.services import SheetsService
            svc = SheetsService()
            wks = svc._get_client().open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(worksheet_name)
            worksheet_row_count = wks.row_count
        except Exception as e:
            worksheet_ok = False
            worksheet_error = f"{e!s}"
    worksheet = FunnelStepWorksheet(
        ok=worksheet_ok, name=worksheet_name, row_count=worksheet_row_count, error=worksheet_error
    )

    leads_ok = True
    leads_count = 0
    leads_error: str | None = None
    if not worksheet.ok:
        leads_ok = False
        leads_error = "Fix worksheet first"
    else:
        try:
            from backend.services import SheetsService
            svc = SheetsService()
            rows = svc.get_leads()
            leads_count = len(rows)
        except Exception as e:
            leads_ok = False
            leads_error = f"{e!s}"
    leads_sample = FunnelStepLeadsSample(ok=leads_ok, count=leads_count, error=leads_error)

    return FunnelResponse(
        config=config,
        service_account=service_account,
        sheet_open=sheet_open,
        worksheet=worksheet,
        leads_sample=leads_sample,
    )


@app.get("/api/leads")
async def get_leads():
    """Fetch leads from sheet (read-only)."""
    missing = validate_config()
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing config: {', '.join(missing)}",
        )
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        return svc.get_leads()
    except Exception as e:
        logging.getLogger(__name__).exception("get_leads failed: %s", e)
        raise HTTPException(
            status_code=502,
            detail=f"Could not load leads: {e!s}",
        )


@app.post("/api/leads/filtered")
async def get_leads_filtered(body: LeadsFilterRequest):
    """Fetch leads with filters applied."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        filters = body.model_dump(exclude_none=True)
        leads = svc.get_leads_filtered(filters)
        return {"leads": leads, "count": len(leads)}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load leads: {e!s}")


@app.post("/api/leads/recompute-scores")
async def recompute_lead_scores():
    """Recompute scores for all leads."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        count = svc.recompute_all_scores()
        return {"ok": True, "updated": count}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not recompute scores: {e!s}")


# 1x1 transparent GIF for open-tracking pixel
TRACKING_PIXEL_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00"
    b"\x01\x00\x00\x02\x02D\x01\x00;"
)


@app.get("/api/track/open")
async def track_open(mid: str = ""):
    """Tracking pixel: record email open for the lead with this MessageId. Returns 1x1 GIF."""
    if not mid or not mid.strip():
        return Response(content=TRACKING_PIXEL_GIF, media_type="image/gif")
    try:
        from backend.services import SheetsService
        SheetsService().update_lead_opened(mid.strip())
    except Exception as e:
        logging.getLogger(__name__).warning("track_open failed: %s", e)
    return Response(content=TRACKING_PIXEL_GIF, media_type="image/gif")


@app.get("/api/track/click")
async def track_click(mid: str = "", url: str = ""):
    """Redirect to the target URL and record a click for the lead with this MessageId."""
    if not url or not url.strip():
        return RedirectResponse(url="https://nexgentics.com", status_code=302)
    import base64
    import urllib.parse
    try:
        raw = urllib.parse.unquote(url.strip())
        decoded = base64.urlsafe_b64decode(raw + "==" * (4 - len(raw) % 4)).decode("utf-8", errors="replace")
        target = decoded.strip()
    except Exception:
        target = url.strip()
    if not target.startswith("http://") and not target.startswith("https://"):
        target = "https://" + target
    if mid and mid.strip():
        try:
            from backend.services import SheetsService
            SheetsService().update_lead_clicked(mid.strip())
        except Exception as e:
            logging.getLogger(__name__).warning("track_click failed: %s", e)
    return RedirectResponse(url=target, status_code=302)


class CallOutcomeRequest(BaseModel):
    """Request body for updating a lead's call outcome."""
    phone_or_email: str  # Lead identifier (email or phone)
    call_status: str     # e.g. "Completed", "No Answer", "Busy"
    call_outcome: str    # e.g. "Interested", "Callback", "Not Interested", "No Answer"
    called_at: str | None = None  # ISO datetime; default now


@app.post("/api/leads/call-outcome")
async def update_lead_call_outcome(body: CallOutcomeRequest):
    """Update call status and outcome for a lead (by email or phone). Updates sheet and score."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    if not body.phone_or_email.strip():
        raise HTTPException(status_code=400, detail="phone_or_email is required")
    try:
        from datetime import datetime
        from backend.services import SheetsService
        svc = SheetsService()
        called_at = body.called_at or datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        svc.update_lead_call_outcome(
            body.phone_or_email.strip(),
            body.call_status.strip(),
            body.call_outcome.strip(),
            called_at,
        )
        return {"ok": True, "phone_or_email": body.phone_or_email, "call_outcome": body.call_outcome}
    except Exception as e:
        logging.getLogger(__name__).exception("update_lead_call_outcome failed: %s", e)
        raise HTTPException(status_code=502, detail=f"Could not update call outcome: {e!s}")


# ==================== AI CALL CENTER (Vapi) ====================
# Qualify leads with AI; you call qualified leads manually later.


class AIQualifyRequest(BaseModel):
    """Start an AI qualification call for a lead."""
    phone_or_email: str  # Lead identifier (email or phone) to look up and call


@app.post("/api/ai-call/qualify")
async def ai_qualify_lead(body: AIQualifyRequest):
    """Start an outbound AI qualification call to the lead's phone. Requires Vapi config (API key, phone number, webhook URL)."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    if not body.phone_or_email.strip():
        raise HTTPException(status_code=400, detail="phone_or_email is required")
    try:
        from backend.services import SheetsService
        from backend.services.ai_call_center import start_qualification_call
        svc = SheetsService()
        leads = svc.get_leads()
        phone_or_email_lower = body.phone_or_email.strip().lower()
        lead = None
        for row in leads:
            if (str(row.get("Email") or "").strip().lower() == phone_or_email_lower or
                    str(row.get("Phone") or "").strip().lower() == phone_or_email_lower):
                lead = row
                break
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")
        result = start_qualification_call(lead)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to start call"))
        return {"ok": True, "call_id": result.get("call_id"), "message": result.get("message", "AI qualification call started")}
    except HTTPException:
        raise
    except Exception as e:
        logging.getLogger(__name__).exception("ai_qualify_lead failed: %s", e)
        raise HTTPException(status_code=502, detail=f"Could not start AI call: {e!s}")


@app.post("/api/ai-call/webhook")
async def ai_call_webhook(request: Request):
    """Vapi webhook: handle tool-calls (record_qualification) to update lead call outcome."""
    try:
        body = await request.json()
    except Exception:
        return {}
    msg = body.get("message") or {}
    msg_type = msg.get("type")
    call_obj = msg.get("call") or body.get("call") or {}

    if msg_type == "tool-calls":
        # Vapi sends toolCallList / toolWithToolCallList; we update sheet and return results
        tool_list = msg.get("toolCallList") or msg.get("toolWithToolCallList") or []
        customer_number = (call_obj.get("customer") or {}).get("number") or ""
        if not customer_number:
            customer_number = (call_obj.get("phoneNumber") or "").strip()
        results = []
        for item in tool_list:
            tool_call = item.get("toolCall") or item
            name = (item.get("name") or tool_call.get("name") or "").strip()
            tool_call_id = (tool_call.get("id") or item.get("id") or "").strip()
            params = tool_call.get("parameters") or item.get("parameters") or {}
            if name == "record_qualification" and customer_number:
                outcome = (params.get("outcome") or "no answer").strip().lower()
                # Map to sheet values (interested, callback, not interested, no answer)
                call_outcome = outcome if outcome in ("interested", "callback", "not interested", "no answer") else "no answer"
                try:
                    from datetime import datetime
                    from backend.services import SheetsService
                    svc = SheetsService()
                    called_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                    svc.update_lead_call_outcome(
                        customer_number,
                        "Completed",
                        call_outcome,
                        called_at,
                    )
                except Exception as e:
                    logging.getLogger(__name__).exception("webhook update_lead_call_outcome: %s", e)
                results.append({"name": name, "toolCallId": tool_call_id, "result": '{"status": "recorded"}'})
            else:
                results.append({"name": name, "toolCallId": tool_call_id, "result": "{}"})
        return {"results": results}
    return {}


# ==================== TEMPLATES API ====================

@app.get("/api/templates")
async def list_templates():
    """List all email templates."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        return svc.get_templates()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load templates: {e!s}")


@app.get("/api/templates/{template_id}")
async def get_template(template_id: str):
    """Get a specific template."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        template = svc.get_template(template_id)
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        return template
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load template: {e!s}")


@app.post("/api/templates")
async def create_template(body: TemplateCreate):
    """Create a new email template."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        # Check if ID already exists
        existing = svc.get_template(body.template_id)
        if existing:
            raise HTTPException(status_code=409, detail="Template ID already exists")
        template = svc.create_template(body.template_id, body.name, body.subject, body.body)
        return template
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not create template: {e!s}")


@app.put("/api/templates/{template_id}")
async def update_template(template_id: str, body: TemplateUpdate):
    """Update an existing template."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        template = svc.update_template(template_id, body.name, body.subject, body.body)
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        return template
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not update template: {e!s}")


@app.delete("/api/templates/{template_id}")
async def delete_template(template_id: str):
    """Delete a template."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        deleted = svc.delete_template(template_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Template not found")
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not delete template: {e!s}")


# ==================== SEQUENCES API ====================

@app.get("/api/sequences")
async def list_sequences():
    """List all sequences."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        return svc.get_sequences()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load sequences: {e!s}")


@app.get("/api/sequences/{sequence_id}")
async def get_sequence(sequence_id: str):
    """Get a specific sequence."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        seq = svc.get_sequence(sequence_id)
        if not seq:
            raise HTTPException(status_code=404, detail="Sequence not found")
        return seq
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load sequence: {e!s}")


@app.post("/api/sequences")
async def create_sequence(body: SequenceCreate):
    """Create a new sequence with steps."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        existing = svc.get_sequence(body.sequence_id)
        if existing:
            raise HTTPException(status_code=409, detail="Sequence ID already exists")
        steps = [s.model_dump() for s in body.steps]
        seq = svc.create_sequence(body.sequence_id, body.name, steps, body.entry_rule)
        return seq
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not create sequence: {e!s}")


@app.delete("/api/sequences/{sequence_id}")
async def delete_sequence(sequence_id: str):
    """Delete a sequence."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        deleted = svc.delete_sequence(sequence_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Sequence not found")
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not delete sequence: {e!s}")


@app.post("/api/sequences/enroll")
async def enroll_leads_in_sequence(body: SequenceEnrollRequest):
    """Enroll leads in a sequence."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        seq = svc.get_sequence(body.sequence_id)
        if not seq:
            raise HTTPException(status_code=404, detail="Sequence not found")
        enrolled = []
        for lead_key in body.lead_keys:
            result = svc.enroll_lead_in_sequence(lead_key, body.sequence_id)
            enrolled.append(result)
        return {"ok": True, "enrolled": len(enrolled)}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not enroll leads: {e!s}")


@app.get("/api/sequences/progress")
async def get_sequence_progress(lead_key: str | None = None, sequence_id: str | None = None):
    """Get sequence progress records."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from backend.services import SheetsService
        svc = SheetsService()
        progress = svc.get_sequence_progress(lead_key=lead_key, sequence_id=sequence_id)
        return progress
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load progress: {e!s}")


@app.post("/api/sequences/run")
async def run_sequences():
    """Run all due sequence steps (email only for now)."""
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from datetime import datetime, timedelta
        from backend.services import SheetsService
        from backend.services.email import EmailService

        svc = SheetsService()
        email_svc = EmailService()

        due_steps = svc.get_due_sequence_steps()
        if not due_steps:
            return {"ok": True, "processed": 0, "message": "No due steps"}

        processed = 0
        errors = []

        for progress in due_steps:
            lead_key = progress.get("LeadKey", "")
            sequence_id = progress.get("SequenceId", "")
            step_index = int(progress.get("StepIndex", 0))

            # Get sequence and current step
            seq = svc.get_sequence(sequence_id)
            if not seq:
                errors.append(f"Sequence {sequence_id} not found")
                continue

            steps = seq.get("steps", [])
            if step_index >= len(steps):
                # Completed all steps
                svc.update_sequence_progress(lead_key, sequence_id, step_index, "", "Completed")
                continue

            step = steps[step_index]
            step_type = step.get("Type", "email")

            # Find lead by key (Company|Address)
            leads = svc.get_leads()
            lead = None
            for l in leads:
                company = str(l.get("Company", "")).strip()
                address = str(l.get("Address", "")).strip()
                key = f"{company}|{address}"
                if key == lead_key:
                    lead = l
                    break

            if not lead:
                errors.append(f"Lead {lead_key} not found")
                continue

            # Check condition
            condition = step.get("Condition", "").strip()
            if condition:
                # Simple condition parsing: "ReplyStatus != Interested"
                if "ReplyStatus != Interested" in condition:
                    if str(lead.get("ReplyStatus", "")).strip().lower() == "interested":
                        # Skip this lead, mark as completed
                        svc.update_sequence_progress(lead_key, sequence_id, step_index, "", "Skipped")
                        continue

            if step_type == "email":
                template_id = step.get("TemplateId", "")
                if not template_id:
                    errors.append(f"No template for step {step_index} in {sequence_id}")
                    continue

                email = str(lead.get("Email", "")).strip()
                if not email:
                    errors.append(f"Lead {lead_key} has no email")
                    continue

                rendered = svc.render_template(template_id, lead)
                if not rendered:
                    errors.append(f"Template {template_id} not found")
                    continue

                # Send email
                msg_id = email_svc.send(to_email=email, subject=rendered["subject"], body=rendered["body"])
                if msg_id:
                    sent_on = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                    svc.update_lead_sent(email, sent_on, msg_id, campaign=f"Sequence:{sequence_id}")
                    processed += 1
                else:
                    errors.append(f"Failed to send email to {email}")
                    continue

            elif step_type == "call":
                # Call step: no automatic action (user calls manually and logs outcome via UI).
                # Just advance to next step so the lead progresses in the sequence.
                pass

            # Advance to next step
            delay_days = int(step.get("DelayDays", 0))
            next_run = datetime.utcnow() + timedelta(days=delay_days)
            next_run_str = next_run.strftime("%Y-%m-%d %H:%M:%S")
            svc.update_sequence_progress(lead_key, sequence_id, step_index + 1, next_run_str, "Active")

        return {"ok": True, "processed": processed, "errors": errors}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not run sequences: {e!s}")


# ==================== INBOX API ====================

class TriageRequest(BaseModel):
    reply_status: str  # "Interested", "Not Interested", "Replied", "Bounced"
    lead_email: str | None = None  # Optional: if provided, match to this lead


@app.get("/api/inbox/replies")
async def list_inbox_replies(days: int = 7, max_results: int = 50, filter_outreach: bool = True, use_ai: bool = True):
    """List recent replies in Gmail inbox with lead matching and AI classification.
    
    Args:
        days: Number of days to look back
        max_results: Maximum number of emails to fetch
        filter_outreach: If True, only return outreach-related emails
        use_ai: If True and OpenAI is configured, use AI classification
    """
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    try:
        from backend.services import (
            GmailInboxService, SheetsService,
            classify_emails_batch, classify_emails_batch_ai,
            filter_outreach_emails, get_inbox_summary,
        )
        inbox_svc = GmailInboxService()
        sheets_svc = SheetsService()

        replies = inbox_svc.list_recent_replies(days=days, max_results=max_results)
        leads = sheets_svc.get_leads()

        # Match each reply to a lead
        for reply in replies:
            matched_lead = inbox_svc.match_reply_to_lead(reply, leads)
            reply["matched_lead"] = None
            if matched_lead:
                reply["matched_lead"] = {
                    "Company": matched_lead.get("Company", ""),
                    "Email": matched_lead.get("Email", ""),
                    "Name": matched_lead.get("Name", ""),
                }

        # Classify emails
        if use_ai and cfg.OPENAI_API_KEY:
            classified = await classify_emails_batch_ai(replies, leads)
        else:
            classified = classify_emails_batch(replies, leads)
        
        # Get summary for notifications
        summary = get_inbox_summary(classified)
        
        # Filter to outreach-related only if requested
        if filter_outreach:
            results = filter_outreach_emails(classified)
        else:
            results = classified

        return {
            "emails": results,
            "summary": summary,
            "total_fetched": len(replies),
            "ai_enabled": bool(cfg.OPENAI_API_KEY),
        }
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load replies: {e!s}")


@app.get("/api/inbox/notifications")
async def get_inbox_notifications(days: int = 7):
    """Get notification summary for important inbox items."""
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    try:
        from backend.services import (
            GmailInboxService, SheetsService,
            classify_emails_batch, classify_emails_batch_ai,
            get_inbox_summary,
        )
        inbox_svc = GmailInboxService()
        sheets_svc = SheetsService()

        replies = inbox_svc.list_recent_replies(days=days, max_results=50)
        leads = sheets_svc.get_leads()

        # Match and classify
        for reply in replies:
            matched_lead = inbox_svc.match_reply_to_lead(reply, leads)
            reply["matched_lead"] = None
            if matched_lead:
                reply["matched_lead"] = {
                    "Company": matched_lead.get("Company", ""),
                    "Email": matched_lead.get("Email", ""),
                    "Name": matched_lead.get("Name", ""),
                }

        # Classify emails (use AI if available)
        if cfg.OPENAI_API_KEY:
            classified = await classify_emails_batch_ai(replies, leads)
        else:
            classified = classify_emails_batch(replies, leads)
        
        summary = get_inbox_summary(classified)
        return summary
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load notifications: {e!s}")


@app.post("/api/inbox/replies/{reply_id}/triage")
async def triage_reply(reply_id: str, body: TriageRequest):
    """Triage a reply: mark lead as Interested/Not Interested/Replied/Bounced."""
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    missing = validate_config()
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing config: {', '.join(missing)}")
    try:
        from datetime import datetime
        from backend.services import GmailInboxService, SheetsService
        
        inbox_svc = GmailInboxService()
        sheets_svc = SheetsService()

        # If lead_email provided, use it; otherwise try to find from reply
        lead_email = body.lead_email
        if not lead_email:
            # Try to get from reply
            replies = inbox_svc.list_recent_replies(days=30, max_results=100)
            for r in replies:
                if r.get("id") == reply_id:
                    leads = sheets_svc.get_leads()
                    matched = inbox_svc.match_reply_to_lead(r, leads)
                    if matched:
                        lead_email = matched.get("Email", "")
                    break

        if not lead_email:
            raise HTTPException(status_code=400, detail="Could not determine lead email. Please provide lead_email.")

        # Update lead with reply status
        replied_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        sheets_svc.update_lead_reply(lead_email, body.reply_status, replied_at)

        return {"ok": True, "lead_email": lead_email, "reply_status": body.reply_status}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not triage reply: {e!s}")


@app.get("/api/inbox/message/{email_id}")
async def get_inbox_message(email_id: str):
    """Get full body of an email message."""
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    try:
        from backend.services import GmailInboxService
        inbox_svc = GmailInboxService()
        body = inbox_svc.get_message_body(email_id)
        return {"body": body}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not load message: {e!s}")


# ==================== EMAIL MONITOR API ====================

@app.get("/api/monitor/status")
async def get_monitor_status():
    """Get email monitor status."""
    from backend.services import get_email_monitor
    monitor = get_email_monitor()
    return monitor.status


@app.post("/api/monitor/start")
async def start_monitor():
    """Start the email monitor background task."""
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    try:
        from backend.services import get_email_monitor
        monitor = get_email_monitor()
        success = await monitor.start()
        return {"ok": success, "status": monitor.status}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not start monitor: {e!s}")


@app.post("/api/monitor/stop")
async def stop_monitor():
    """Stop the email monitor background task."""
    try:
        from backend.services import get_email_monitor
        monitor = get_email_monitor()
        success = await monitor.stop()
        return {"ok": success, "status": monitor.status}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not stop monitor: {e!s}")


@app.post("/api/monitor/check")
async def check_emails_now():
    """Manually trigger an email check."""
    if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
        raise HTTPException(status_code=400, detail="Gmail credentials not configured")
    try:
        from backend.services import get_email_monitor
        monitor = get_email_monitor()
        result = await monitor.check_now()
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not check emails: {e!s}")


# ==================== TELEGRAM API ====================

@app.get("/api/telegram/status")
async def get_telegram_status():
    """Get Telegram configuration status."""
    from backend.services import get_telegram_notifier
    notifier = get_telegram_notifier()
    status = await notifier.test_connection()
    return {
        "configured": notifier.is_configured(),
        **status,
    }


@app.post("/api/telegram/test")
async def test_telegram():
    """Send a test notification to Telegram."""
    from backend.services import get_telegram_notifier
    notifier = get_telegram_notifier()

    if not notifier.is_configured():
        raise HTTPException(
            status_code=400,
            detail="Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env"
        )

    try:
        success = await notifier.send_message(
            "🧪 <b>Test Notification</b>\n\n"
            "This is a test message from Nexgentics LEADS.\n"
            "If you see this, Telegram notifications are working!"
        )
        if success:
            return {"ok": True, "message": "Test notification sent"}
        else:
            raise HTTPException(status_code=502, detail="Failed to send notification")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not send test: {e!s}")


# Mount static files last so API routes take precedence
if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


def main():
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=True,
    )


if __name__ == "__main__":
    main()
