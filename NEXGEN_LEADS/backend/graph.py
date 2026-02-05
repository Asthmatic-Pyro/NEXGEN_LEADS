"""
LangGraph workflow for Nexgentics Cold Outreach.

Flow: get_leads -> filter_unsent -> limit_batch -> send_batch
"""

import time
from datetime import datetime
from typing import TypedDict

from langgraph.graph import StateGraph, END

from backend import config as cfg
from backend.services import EmailService, SheetsService


class Lead(TypedDict, total=False):
    Name: str
    Company: str
    Email: str
    PainPoint: str
    EmailSent: str
    SentOn: str
    MessageId: str


class OutreachState(TypedDict, total=False):
    leads: list[Lead]
    unsent: list[Lead]
    batch: list[Lead]
    sent_count: int
    errors: list[str]


def _get_subject(lead: Lead) -> str:
    name = lead.get("Name", "")
    company = lead.get("Company", "")
    if cfg.SUBJECT_VARIANT == "it_chaos":
        return f"{name}, is IT chaos costing you?"
    if cfg.SUBJECT_VARIANT == "downtime":
        return f"{company} downtime fix?"
    return f"{name}, quick tip for {company}"


def _get_body(lead: Lead) -> str:
    name = lead.get("Name", "")
    company = lead.get("Company", "")
    pain = lead.get("PainPoint") or "rising cyber threats and Windows downtime costs"
    return f"""Hi {name},

I noticed lots of Ohio SMBs like {company} are dealing with {pain} in 2026.

At Nexgentics (Cincinnati, OH), we help fix that fast—proactive monitoring, security basics, no big contracts.

Quick win: Here's a 1-page checklist to spot your biggest risks (no strings). Open to a 10-min chat if it fits?

Best,
Nexgentics
{cfg.SENDER_ADDRESS}"""


def get_leads(state: OutreachState) -> OutreachState:
    """Node: Fetch leads from Google Sheets."""
    try:
        svc = SheetsService()
        leads = svc.get_leads()
        return {"leads": leads, "errors": state.get("errors", [])}
    except Exception as e:
        return {"leads": [], "errors": state.get("errors", []) + [str(e)]}


def filter_unsent(state: OutreachState) -> OutreachState:
    """Node: Keep only leads where EmailSent != Yes."""
    leads = state.get("leads", [])
    unsent = [
        l for l in leads
        if str(l.get("EmailSent", "")).strip().lower() != "yes"
    ]
    return {"unsent": unsent}


def limit_batch(state: OutreachState) -> OutreachState:
    """Node: Take first BATCH_SIZE unsent leads."""
    unsent = state.get("unsent", [])
    batch = unsent[:cfg.BATCH_SIZE]
    return {"batch": batch}


def send_batch(state: OutreachState) -> OutreachState:
    """Node: Send emails to batch with delay between each."""
    batch = state.get("batch", [])
    errors = list(state.get("errors", []))
    sent_count = 0
    email_svc = EmailService()
    sheets_svc = SheetsService()

    for i, lead in enumerate(batch):
        email = lead.get("Email", "").strip()
        if not email:
            errors.append(f"Lead {i}: no email")
            continue

        subject = _get_subject(lead)
        body = _get_body(lead)
        send_to = (cfg.TEST_EMAIL_OVERRIDE or "").strip() or email
        msg_id = email_svc.send(to_email=send_to, subject=subject, body=body)

        if msg_id:
            sent_on = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            try:
                sheets_svc.update_lead_sent(email, sent_on, msg_id)
            except Exception as e:
                errors.append(f"Update row for {email}: {e}")
            sent_count += 1
        else:
            errors.append(f"Failed to send to {email}")

        # Delay before next send (skip after last)
        if i < len(batch) - 1 and cfg.DELAY_MINUTES > 0:
            time.sleep(cfg.DELAY_MINUTES * 60)

    return {"sent_count": sent_count, "errors": errors}


def create_outreach_graph() -> StateGraph:
    """Build the LangGraph workflow."""
    graph = StateGraph(OutreachState)

    graph.add_node("get_leads", get_leads)
    graph.add_node("filter_unsent", filter_unsent)
    graph.add_node("limit_batch", limit_batch)
    graph.add_node("send_batch", send_batch)

    graph.set_entry_point("get_leads")
    graph.add_edge("get_leads", "filter_unsent")
    graph.add_edge("filter_unsent", "limit_batch")
    graph.add_edge("limit_batch", "send_batch")
    graph.add_edge("send_batch", END)

    return graph.compile()
