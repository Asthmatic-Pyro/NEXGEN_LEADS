"""Google Sheets service for leads."""

import re
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from backend import config as cfg

# Expected title row for leads worksheets. Check runs every time we add leads.
# Address is required for dedupe (company+address). Phone/DiscoveryQuery from Discover; email scraped from website.
# New columns for qualifying/sequences: Score, CallStatus, CallOutcome, LastCallAt, ReplyStatus, ReplyAt, Campaign
# Tracking: OpenedAt, OpenCount, ClickedAt, ClickCount
LEADS_HEADER_ROW = [
    "Name", "Company", "Address", "Email", "Phone", "Website", "PainPoint",
    "EmailSent", "SentOn", "MessageId", "DiscoveryQuery",
    "Score", "CallStatus", "CallOutcome", "LastCallAt",
    "ReplyStatus", "ReplyAt", "Campaign",
    "OpenedAt", "OpenCount", "ClickedAt", "ClickCount"
]

# Column indices (0-based) for the header (22 columns: A–V)
COL_IDX = {
    "Name": 0, "Company": 1, "Address": 2, "Email": 3, "Phone": 4, "Website": 5, "PainPoint": 6,
    "EmailSent": 7, "SentOn": 8, "MessageId": 9, "DiscoveryQuery": 10,
    "Score": 11, "CallStatus": 12, "CallOutcome": 13, "LastCallAt": 14,
    "ReplyStatus": 15, "ReplyAt": 16, "Campaign": 17,
    "OpenedAt": 18, "OpenCount": 19, "ClickedAt": 20, "ClickCount": 21,
}

# Templates sheet header
TEMPLATES_HEADER_ROW = ["TemplateId", "Name", "Subject", "Body", "CreatedAt", "UpdatedAt"]

# Sequences sheet header
SEQUENCES_HEADER_ROW = ["SequenceId", "Name", "StepOrder", "Type", "TemplateId", "DelayDays", "Condition", "EntryRule"]

# SequenceProgress sheet header
SEQUENCE_PROGRESS_HEADER_ROW = ["LeadKey", "SequenceId", "StepIndex", "NextRunAt", "Status", "StartedAt"]


def compute_lead_score(lead: dict) -> int:
    """Compute lead score based on engagement signals."""
    score = 0
    # +1 for having email
    if (lead.get("Email") or lead.get("email") or "").strip():
        score += 1
    # +1 for having phone
    if (lead.get("Phone") or lead.get("phone") or "").strip():
        score += 1
    # +1 if email was sent
    if str(lead.get("EmailSent") or "").strip().lower() == "yes":
        score += 1
    # +1 if email was opened
    if (lead.get("OpenCount") or lead.get("open_count") or 0) or (lead.get("OpenedAt") or ""):
        try:
            n = int(lead.get("OpenCount") or lead.get("open_count") or 0)
        except (TypeError, ValueError):
            n = 1
        if n > 0:
            score += 1
    # +1 if link was clicked
    if (lead.get("ClickCount") or lead.get("click_count") or 0) or (lead.get("ClickedAt") or ""):
        try:
            n = int(lead.get("ClickCount") or lead.get("click_count") or 0)
        except (TypeError, ValueError):
            n = 1
        if n > 0:
            score += 1
    # +2 if call outcome is Interested
    call_outcome = str(lead.get("CallOutcome") or "").strip().lower()
    if call_outcome == "interested":
        score += 2
    elif call_outcome == "callback":
        score += 1
    # +3 if reply status is Interested
    reply_status = str(lead.get("ReplyStatus") or "").strip().lower()
    if reply_status == "interested":
        score += 3
    elif reply_status == "replied":
        score += 1
    return score


def _normalize_place_key(company: str, address: str) -> tuple[str, str]:
    """Normalize company and address for deduplication: strip, lower, collapse whitespace."""
    c = re.sub(r"\s+", " ", (company or "").strip().lower())
    a = re.sub(r"\s+", " ", (address or "").strip().lower())
    return (c, a)


class SheetsService:
    def __init__(self) -> None:
        self._client: gspread.Client | None = None

    def _get_client(self) -> gspread.Client:
        if self._client is None:
            creds = Credentials.from_service_account_file(
                cfg.GOOGLE_SERVICE_ACCOUNT_JSON,
                scopes=[
                    "https://www.googleapis.com/auth/spreadsheets",
                    "https://www.googleapis.com/auth/drive.readonly",
                ],
            )
            self._client = gspread.authorize(creds)
        return self._client

    def get_leads(self) -> list[dict[str, Any]]:
        """Fetch all rows from the leads sheet."""
        return self._get_records_from_worksheet(cfg.GOOGLE_SHEET_NAME or "Sheet1")

    def count_by_discovery_key(self, discovery_key: str) -> int:
        """Count rows in the leads sheet where DiscoveryQuery equals discovery_key (for pagination skip)."""
        if not discovery_key or not discovery_key.strip():
            return 0
        key = discovery_key.strip().lower()
        try:
            rows = self._get_records_from_worksheet(cfg.GOOGLE_SHEET_NAME or "Sheet1")
            return sum(
                1
                for r in rows
                if (str(r.get("DiscoveryQuery") or r.get("discovery_query") or "").strip().lower() == key)
            )
        except Exception:
            return 0

    def _get_records_from_worksheet(self, sheet_name: str) -> list[dict[str, Any]]:
        """Fetch all rows from a worksheet by name (same spreadsheet)."""
        client = self._get_client()
        wks = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(sheet_name)
        rows = wks.get_all_records()
        return [dict(r) for r in rows]

    def get_existing_place_keys(self, sheet_names: list[str]) -> set[tuple[str, str]]:
        """Build set of (normalized company, normalized address_or_email) for deduplication.
        Each row contributes (company, email) and, if present, (company, address).
        Incoming place is duplicate if (company, address) or (company, email) is in this set.
        """
        keys: set[tuple[str, str]] = set()
        for name in sheet_names:
            if not name or not name.strip():
                continue
            try:
                for row in self._get_records_from_worksheet(name.strip()):
                    company = str(row.get("Company") or row.get("company") or "").strip()
                    email = str(row.get("Email") or row.get("email") or "").strip()
                    address = str(
                        row.get("Address") or row.get("address")
                        or row.get("FormattedAddress") or row.get("formatted_address")
                        or ""
                    ).strip()
                    c, _ = _normalize_place_key(company, "")
                    if not c:
                        continue
                    if email:
                        keys.add((c, _normalize_place_key("", email)[1]))
                    if address:
                        keys.add((c, _normalize_place_key("", address)[1]))
            except Exception:
                pass
        return keys

    def update_lead_sent(
        self, email: str, sent_on: str, message_id: str = "", campaign: str = ""
    ) -> None:
        """Mark a lead as sent and set SentOn + MessageId + Campaign. Also update Score."""
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        records = sheet.get_all_records()
        for i, row in enumerate(records):
            if str(row.get("Email", "")).strip().lower() == email.strip().lower():
                row_idx = i + 2  # 1-indexed + header
                # Columns (22 total): H=EmailSent, I=SentOn, J=MessageId, L=Score, R=Campaign
                sheet.update_acell(f"H{row_idx}", "Yes")
                sheet.update_acell(f"I{row_idx}", sent_on)
                sheet.update_acell(f"J{row_idx}", message_id)
                if campaign:
                    sheet.update_acell(f"R{row_idx}", campaign)
                # Update score
                row["EmailSent"] = "Yes"
                new_score = compute_lead_score(row)
                sheet.update_acell(f"L{row_idx}", str(new_score))
                return

    @staticmethod
    def _normalize_phone_digits(s: str) -> str:
        """Normalize for matching: digits only, last 10 for US."""
        digits = re.sub(r"\D", "", str(s or ""))
        return digits[-10:] if len(digits) >= 10 else digits

    def update_lead_call_outcome(
        self, phone_or_email: str, call_status: str, call_outcome: str, called_at: str
    ) -> None:
        """Update call status/outcome for a lead (by phone or email). Also update Score."""
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        records = sheet.get_all_records()
        phone_or_email_clean = phone_or_email.strip()
        phone_or_email_lower = phone_or_email_clean.lower()
        input_phone_digits = self._normalize_phone_digits(phone_or_email_clean)
        for i, row in enumerate(records):
            row_phone = str(row.get("Phone", "")).strip()
            row_email = str(row.get("Email", "")).strip().lower()
            match = (
                row_phone.lower() == phone_or_email_lower
                or row_email == phone_or_email_lower
                or (input_phone_digits and self._normalize_phone_digits(row_phone) == input_phone_digits)
            )
            if match:
                row_idx = i + 2
                # M=CallStatus, N=CallOutcome, O=LastCallAt, L=Score
                sheet.update_acell(f"M{row_idx}", call_status)
                sheet.update_acell(f"N{row_idx}", call_outcome)
                sheet.update_acell(f"O{row_idx}", called_at)
                # Update score
                row["CallOutcome"] = call_outcome
                new_score = compute_lead_score(row)
                sheet.update_acell(f"L{row_idx}", str(new_score))
                return

    def update_lead_reply(
        self, email: str, reply_status: str, replied_at: str, snippet: str = ""
    ) -> None:
        """Update reply status for a lead (by email). Also update Score."""
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        records = sheet.get_all_records()
        for i, row in enumerate(records):
            if str(row.get("Email", "")).strip().lower() == email.strip().lower():
                row_idx = i + 2
                # P=ReplyStatus, Q=ReplyAt, L=Score
                sheet.update_acell(f"P{row_idx}", reply_status)
                sheet.update_acell(f"Q{row_idx}", replied_at)
                # Update score
                row["ReplyStatus"] = reply_status
                new_score = compute_lead_score(row)
                sheet.update_acell(f"L{row_idx}", str(new_score))
                return

    def update_lead_opened(self, message_id: str) -> bool:
        """Record an email open for the lead with this MessageId. Sets OpenedAt, increments OpenCount. Returns True if updated."""
        if not (message_id or "").strip():
            return False
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        records = sheet.get_all_records()
        mid_clean = message_id.strip()
        for i, row in enumerate(records):
            if str(row.get("MessageId") or "").strip() == mid_clean:
                row_idx = i + 2
                from datetime import datetime
                opened_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                try:
                    count = int(row.get("OpenCount") or row.get("open_count") or 0)
                except (TypeError, ValueError):
                    count = 0
                count += 1
                sheet.update_acell(f"S{row_idx}", opened_at)
                sheet.update_acell(f"T{row_idx}", str(count))
                row["OpenedAt"] = opened_at
                row["OpenCount"] = count
                new_score = compute_lead_score(row)
                sheet.update_acell(f"L{row_idx}", str(new_score))
                return True
        return False

    def update_lead_clicked(self, message_id: str) -> bool:
        """Record a link click for the lead with this MessageId. Sets ClickedAt, increments ClickCount. Returns True if updated."""
        if not (message_id or "").strip():
            return False
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        records = sheet.get_all_records()
        mid_clean = message_id.strip()
        for i, row in enumerate(records):
            if str(row.get("MessageId") or "").strip() == mid_clean:
                row_idx = i + 2
                from datetime import datetime
                clicked_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                try:
                    count = int(row.get("ClickCount") or row.get("click_count") or 0)
                except (TypeError, ValueError):
                    count = 0
                count += 1
                sheet.update_acell(f"U{row_idx}", clicked_at)
                sheet.update_acell(f"V{row_idx}", str(count))
                row["ClickedAt"] = clicked_at
                row["ClickCount"] = count
                new_score = compute_lead_score(row)
                sheet.update_acell(f"L{row_idx}", str(new_score))
                return True
        return False

    def get_leads_filtered(self, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Fetch leads with optional filtering. Filters: has_phone, has_email, min_score, 
        call_outcome, reply_status, email_sent, discovery_query, campaign."""
        leads = self.get_leads()
        if not filters:
            return leads
        filtered = []
        for lead in leads:
            # has_phone filter
            if filters.get("has_phone") and not (lead.get("Phone") or "").strip():
                continue
            # has_email filter
            if filters.get("has_email") and not (lead.get("Email") or "").strip():
                continue
            # min_score filter
            min_score = filters.get("min_score")
            if min_score is not None:
                lead_score = int(lead.get("Score") or 0)
                if lead_score < min_score:
                    continue
            # call_outcome filter
            call_outcome_filter = filters.get("call_outcome")
            if call_outcome_filter:
                if str(lead.get("CallOutcome") or "").strip().lower() != call_outcome_filter.lower():
                    continue
            # reply_status filter
            reply_status_filter = filters.get("reply_status")
            if reply_status_filter:
                if str(lead.get("ReplyStatus") or "").strip().lower() != reply_status_filter.lower():
                    continue
            # email_sent filter
            email_sent_filter = filters.get("email_sent")
            if email_sent_filter is not None:
                is_sent = str(lead.get("EmailSent") or "").strip().lower() == "yes"
                if email_sent_filter and not is_sent:
                    continue
                if not email_sent_filter and is_sent:
                    continue
            # discovery_query filter
            dq_filter = filters.get("discovery_query")
            if dq_filter:
                if dq_filter.lower() not in str(lead.get("DiscoveryQuery") or "").lower():
                    continue
            # campaign filter
            campaign_filter = filters.get("campaign")
            if campaign_filter:
                if str(lead.get("Campaign") or "").strip().lower() != campaign_filter.lower():
                    continue
            filtered.append(lead)
        return filtered

    def recompute_all_scores(self) -> int:
        """Recompute scores for all leads. Returns count of updated leads."""
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(cfg.GOOGLE_SHEET_NAME)
        self._ensure_header_row(sheet)
        records = sheet.get_all_records()
        updates = []
        for i, row in enumerate(records):
            new_score = compute_lead_score(row)
            row_idx = i + 2
            updates.append({"range": f"K{row_idx}", "values": [[str(new_score)]]})
        if updates:
            sheet.batch_update(updates, value_input_option="USER_ENTERED")
        return len(updates)

    def append_leads(self, rows: list[dict[str, Any]]) -> None:
        """Append lead rows to the sheet. No deduplication. Each row: Name, Company, Email, PainPoint (optional)."""
        if not rows:
            return
        self._append_values_to_worksheet(cfg.GOOGLE_SHEET_NAME or "Sheet1", rows)

    def _ensure_header_row(self, sheet: gspread.Worksheet) -> None:
        """Title-row check: if first row is missing or not the expected title row, add LEADS_HEADER_ROW at the top.
        Called every time we add leads so the sheet always has proper column labels before read/append.
        Handles migration from older formats to current 22-column format (incl. OpenedAt, OpenCount, ClickedAt, ClickCount).
        """
        all_values = sheet.get_all_values()
        first_row = list(all_values[0]) if all_values else []
        has_header = (
            len(first_row) >= 3
            and (first_row[0] or "").strip().lower() == "name"
            and (first_row[1] or "").strip().lower() == "company"
        )
        if has_header:
            col2 = (first_row[2] or "").strip().lower()
            col5 = (first_row[5] or "").strip().lower() if len(first_row) > 5 else ""
            # Check for 17-col format (no Website): insert Website at column F
            if len(first_row) == 17 and col5 == "painpoint":
                sheet.insert_cols([["Website"]], col=6, value_input_option="USER_ENTERED")
            # Check if we need to add the new columns (Score, CallStatus, etc.)
            elif len(first_row) == 10 and col2 == "address":
                # Old 10-col format: insert Website and add the 7 new columns
                sheet.insert_cols([["Website"]], col=6, value_input_option="USER_ENTERED")
                new_cols = ["Score", "CallStatus", "CallOutcome", "LastCallAt", "ReplyStatus", "ReplyAt", "Campaign"]
                sheet.update("L1:R1", [new_cols], value_input_option="USER_ENTERED")
            elif len(first_row) == 9 and col2 == "email":
                # Current 9-col (Name, Company, Email, ...): insert Address at C, Website at F
                sheet.insert_cols([["Address"]], col=3, value_input_option="USER_ENTERED")
                sheet.insert_cols([["Website"]], col=6, value_input_option="USER_ENTERED")
                new_cols = ["Score", "CallStatus", "CallOutcome", "LastCallAt", "ReplyStatus", "ReplyAt", "Campaign"]
                sheet.update("L1:R1", [new_cols], value_input_option="USER_ENTERED")
            elif len(first_row) == 8:
                # Old 8-col (no Phone): insert Phone, Address, Website
                sheet.insert_cols([["Address"]], col=3, value_input_option="USER_ENTERED")
                sheet.insert_cols([["Phone"]], col=5, value_input_option="USER_ENTERED")
                sheet.insert_cols([["Website"]], col=6, value_input_option="USER_ENTERED")
                new_cols = ["Score", "CallStatus", "CallOutcome", "LastCallAt", "ReplyStatus", "ReplyAt", "Campaign"]
                sheet.update("L1:R1", [new_cols], value_input_option="USER_ENTERED")
            elif len(first_row) < 8:
                sheet.update("A1:V1", [LEADS_HEADER_ROW], value_input_option="USER_ENTERED")
            elif len(first_row) < len(LEADS_HEADER_ROW):
                # Partial header - extend with missing columns (e.g. 18 -> 22 for tracking)
                missing_count = len(LEADS_HEADER_ROW) - len(first_row)
                missing_cols = LEADS_HEADER_ROW[-missing_count:]
                # Column letters: 0-based index 18 -> S, 21 -> V
                start_col = chr(ord("A") + len(first_row))
                end_col = chr(ord("A") + len(LEADS_HEADER_ROW) - 1)
                sheet.update(f"{start_col}1:{end_col}1", [missing_cols], value_input_option="USER_ENTERED")
            return
        if not first_row or all((c or "").strip() == "" for c in first_row):
            sheet.update("A1:V1", [LEADS_HEADER_ROW], value_input_option="USER_ENTERED")
        else:
            sheet.insert_row(LEADS_HEADER_ROW, 1)

    def _append_values_to_worksheet(self, sheet_name: str, rows: list[dict[str, Any]]) -> None:
        """Append rows to a worksheet (same columns as leads). Always runs title-row check first, then appends."""
        if not rows:
            return
        client = self._get_client()
        sheet = client.open_by_key(cfg.GOOGLE_SHEET_ID).worksheet(sheet_name)
        self._ensure_header_row(sheet)
        values = []
        for r in rows:
            discovery_query = str(r.get("discovery_key") or r.get("DiscoveryQuery") or r.get("discovery_query") or "").strip()
            # Compute initial score for new lead
            initial_score = compute_lead_score(r)
            values.append([
                str(r.get("name") or r.get("Name") or ""),
                str(r.get("company") or r.get("Company") or ""),
                str(r.get("address") or r.get("Address") or ""),
                str(r.get("email") or r.get("Email") or ""),
                str(r.get("phone") or r.get("Phone") or ""),
                str(r.get("website") or r.get("Website") or ""),  # Website from Places API
                str(r.get("PainPoint") or r.get("pain_point") or ""),
                "No",  # EmailSent
                "",    # SentOn
                "",    # MessageId
                discovery_query,
                str(initial_score),  # Score
                "",    # CallStatus
                "",    # CallOutcome
                "",    # LastCallAt
                "",    # ReplyStatus
                "",    # ReplyAt
                str(r.get("Campaign") or r.get("campaign") or ""),  # Campaign
                "",    # OpenedAt
                "0",   # OpenCount
                "",    # ClickedAt
                "0",   # ClickCount
            ])
        sheet.append_rows(values, value_input_option="USER_ENTERED")

    def append_leads_dedupe(
        self, rows: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Append only new leads: dedupe by (company, address) and (company, email) against Leads and optional Discovered sheet.
        Returns {"added": int, "skipped_duplicates": int}.
        Always ensures a title row exists before reading for dedup or appending.
        """
        if not rows:
            return {"added": 0, "skipped_duplicates": 0}
        leads_sheet = cfg.GOOGLE_SHEET_NAME or "Sheet1"
        sheet_names = [leads_sheet]
        discovered_name = (cfg.GOOGLE_SHEET_NAME_DISCOVERED or "").strip()
        if discovered_name and discovered_name not in sheet_names:
            sheet_names.append(discovered_name)
        # Check: ensure title row on each sheet before reading for dedup (so get_all_records has proper headers)
        client = self._get_client()
        spreadsheet = client.open_by_key(cfg.GOOGLE_SHEET_ID)
        for sheet_name in sheet_names:
            wks = spreadsheet.worksheet(sheet_name)
            self._ensure_header_row(wks)
        existing = self.get_existing_place_keys(sheet_names)
        new_rows: list[dict[str, Any]] = []
        for r in rows:
            company = str(r.get("company") or r.get("Company") or "").strip()
            address = str(r.get("address") or r.get("Address") or "").strip()
            email = str(r.get("email") or r.get("Email") or "").strip()
            c, _ = _normalize_place_key(company, "")
            if not c:
                new_rows.append(r)
                continue
            addr_key = _normalize_place_key("", address)[1]
            email_key = _normalize_place_key("", email)[1]
            if (c, addr_key) in existing or (c, email_key) in existing:
                continue
            existing.add((c, addr_key))
            if email_key:
                existing.add((c, email_key))
            new_rows.append(r)
        if not new_rows:
            return {"added": 0, "skipped_duplicates": len(rows)}
        self._append_values_to_worksheet(leads_sheet, new_rows)
        if discovered_name:
            try:
                self._append_values_to_worksheet(discovered_name, new_rows)
            except Exception:
                pass
        return {"added": len(new_rows), "skipped_duplicates": len(rows) - len(new_rows)}

    # ==================== TEMPLATES ====================

    def _ensure_templates_sheet(self) -> gspread.Worksheet:
        """Get or create the Templates worksheet."""
        client = self._get_client()
        spreadsheet = client.open_by_key(cfg.GOOGLE_SHEET_ID)
        try:
            sheet = spreadsheet.worksheet("Templates")
        except gspread.WorksheetNotFound:
            sheet = spreadsheet.add_worksheet(title="Templates", rows=100, cols=10)
            sheet.update("A1:F1", [TEMPLATES_HEADER_ROW], value_input_option="USER_ENTERED")
        return sheet

    def get_templates(self) -> list[dict[str, Any]]:
        """Get all email templates."""
        sheet = self._ensure_templates_sheet()
        records = sheet.get_all_records()
        return [dict(r) for r in records]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        """Get a specific template by ID."""
        templates = self.get_templates()
        for t in templates:
            if str(t.get("TemplateId", "")).strip() == template_id.strip():
                return t
        return None

    def create_template(self, template_id: str, name: str, subject: str, body: str) -> dict[str, Any]:
        """Create a new email template."""
        from datetime import datetime
        sheet = self._ensure_templates_sheet()
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        row = [template_id, name, subject, body, now, now]
        sheet.append_row(row, value_input_option="USER_ENTERED")
        return {"TemplateId": template_id, "Name": name, "Subject": subject, "Body": body, "CreatedAt": now, "UpdatedAt": now}

    def update_template(self, template_id: str, name: str | None = None, subject: str | None = None, body: str | None = None) -> dict[str, Any] | None:
        """Update an existing template."""
        from datetime import datetime
        sheet = self._ensure_templates_sheet()
        records = sheet.get_all_records()
        for i, row in enumerate(records):
            if str(row.get("TemplateId", "")).strip() == template_id.strip():
                row_idx = i + 2
                now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
                if name is not None:
                    sheet.update_acell(f"B{row_idx}", name)
                    row["Name"] = name
                if subject is not None:
                    sheet.update_acell(f"C{row_idx}", subject)
                    row["Subject"] = subject
                if body is not None:
                    sheet.update_acell(f"D{row_idx}", body)
                    row["Body"] = body
                sheet.update_acell(f"F{row_idx}", now)
                row["UpdatedAt"] = now
                return dict(row)
        return None

    def delete_template(self, template_id: str) -> bool:
        """Delete a template by ID."""
        sheet = self._ensure_templates_sheet()
        records = sheet.get_all_records()
        for i, row in enumerate(records):
            if str(row.get("TemplateId", "")).strip() == template_id.strip():
                sheet.delete_rows(i + 2)
                return True
        return False

    def render_template(self, template_id: str, lead: dict[str, Any]) -> dict[str, str] | None:
        """Render a template with lead data substituted. Returns {"subject": ..., "body": ...}."""
        template = self.get_template(template_id)
        if not template:
            return None
        subject = template.get("Subject", "")
        body = template.get("Body", "")
        # Substitute placeholders like {name}, {company}, {pain_point}, {address}, {phone}
        replacements = {
            "{name}": str(lead.get("Name") or lead.get("name") or "").strip(),
            "{company}": str(lead.get("Company") or lead.get("company") or "").strip(),
            "{pain_point}": str(lead.get("PainPoint") or lead.get("pain_point") or "rising cyber threats").strip(),
            "{address}": str(lead.get("Address") or lead.get("address") or "").strip(),
            "{phone}": str(lead.get("Phone") or lead.get("phone") or "").strip(),
            "{email}": str(lead.get("Email") or lead.get("email") or "").strip(),
            "{sender_name}": cfg.SENDER_NAME or "Nexgentics",
            "{sender_address}": cfg.SENDER_ADDRESS or "",
        }
        for key, value in replacements.items():
            subject = subject.replace(key, value)
            body = body.replace(key, value)
        return {"subject": subject, "body": body}

    # ==================== SEQUENCES ====================

    def _ensure_sequences_sheet(self) -> gspread.Worksheet:
        """Get or create the Sequences worksheet."""
        client = self._get_client()
        spreadsheet = client.open_by_key(cfg.GOOGLE_SHEET_ID)
        try:
            sheet = spreadsheet.worksheet("Sequences")
        except gspread.WorksheetNotFound:
            sheet = spreadsheet.add_worksheet(title="Sequences", rows=100, cols=10)
            sheet.update("A1:H1", [SEQUENCES_HEADER_ROW], value_input_option="USER_ENTERED")
        return sheet

    def _ensure_sequence_progress_sheet(self) -> gspread.Worksheet:
        """Get or create the SequenceProgress worksheet."""
        client = self._get_client()
        spreadsheet = client.open_by_key(cfg.GOOGLE_SHEET_ID)
        try:
            sheet = spreadsheet.worksheet("SequenceProgress")
        except gspread.WorksheetNotFound:
            sheet = spreadsheet.add_worksheet(title="SequenceProgress", rows=500, cols=10)
            sheet.update("A1:F1", [SEQUENCE_PROGRESS_HEADER_ROW], value_input_option="USER_ENTERED")
        return sheet

    def get_sequences(self) -> list[dict[str, Any]]:
        """Get all sequences (grouped by SequenceId)."""
        sheet = self._ensure_sequences_sheet()
        records = sheet.get_all_records()
        # Group by SequenceId
        sequences: dict[str, dict] = {}
        for r in records:
            seq_id = str(r.get("SequenceId", "")).strip()
            if not seq_id:
                continue
            if seq_id not in sequences:
                sequences[seq_id] = {
                    "SequenceId": seq_id,
                    "Name": str(r.get("Name", "")).strip(),
                    "EntryRule": str(r.get("EntryRule", "")).strip(),
                    "steps": []
                }
            sequences[seq_id]["steps"].append({
                "StepOrder": int(r.get("StepOrder", 0)),
                "Type": str(r.get("Type", "")).strip(),
                "TemplateId": str(r.get("TemplateId", "")).strip(),
                "DelayDays": int(r.get("DelayDays", 0)),
                "Condition": str(r.get("Condition", "")).strip(),
            })
        # Sort steps by order
        for seq in sequences.values():
            seq["steps"].sort(key=lambda x: x["StepOrder"])
        return list(sequences.values())

    def get_sequence(self, sequence_id: str) -> dict[str, Any] | None:
        """Get a specific sequence by ID."""
        sequences = self.get_sequences()
        for s in sequences:
            if s.get("SequenceId") == sequence_id:
                return s
        return None

    def create_sequence(self, sequence_id: str, name: str, steps: list[dict], entry_rule: str = "") -> dict[str, Any]:
        """Create a new sequence with steps."""
        sheet = self._ensure_sequences_sheet()
        rows = []
        for step in steps:
            rows.append([
                sequence_id,
                name,
                int(step.get("StepOrder", 0)),
                str(step.get("Type", "email")),
                str(step.get("TemplateId", "")),
                int(step.get("DelayDays", 0)),
                str(step.get("Condition", "")),
                entry_rule,
            ])
        if rows:
            sheet.append_rows(rows, value_input_option="USER_ENTERED")
        return {"SequenceId": sequence_id, "Name": name, "EntryRule": entry_rule, "steps": steps}

    def delete_sequence(self, sequence_id: str) -> bool:
        """Delete a sequence and all its steps."""
        sheet = self._ensure_sequences_sheet()
        records = sheet.get_all_records()
        rows_to_delete = []
        for i, row in enumerate(records):
            if str(row.get("SequenceId", "")).strip() == sequence_id:
                rows_to_delete.append(i + 2)
        # Delete in reverse order to maintain correct indices
        for row_idx in reversed(rows_to_delete):
            sheet.delete_rows(row_idx)
        return len(rows_to_delete) > 0

    # ==================== SEQUENCE PROGRESS ====================

    def get_sequence_progress(self, lead_key: str | None = None, sequence_id: str | None = None) -> list[dict[str, Any]]:
        """Get sequence progress records, optionally filtered."""
        sheet = self._ensure_sequence_progress_sheet()
        records = sheet.get_all_records()
        result = []
        for r in records:
            if lead_key and str(r.get("LeadKey", "")).strip() != lead_key:
                continue
            if sequence_id and str(r.get("SequenceId", "")).strip() != sequence_id:
                continue
            result.append(dict(r))
        return result

    def enroll_lead_in_sequence(self, lead_key: str, sequence_id: str) -> dict[str, Any]:
        """Enroll a lead in a sequence (start at step 0)."""
        from datetime import datetime
        sheet = self._ensure_sequence_progress_sheet()
        # Check if already enrolled
        existing = self.get_sequence_progress(lead_key=lead_key, sequence_id=sequence_id)
        if existing:
            return existing[0]  # Already enrolled
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        row = [lead_key, sequence_id, 0, now, "Active", now]
        sheet.append_row(row, value_input_option="USER_ENTERED")
        return {"LeadKey": lead_key, "SequenceId": sequence_id, "StepIndex": 0, "NextRunAt": now, "Status": "Active", "StartedAt": now}

    def update_sequence_progress(self, lead_key: str, sequence_id: str, step_index: int, next_run_at: str, status: str) -> bool:
        """Update progress for a lead in a sequence."""
        sheet = self._ensure_sequence_progress_sheet()
        records = sheet.get_all_records()
        for i, row in enumerate(records):
            if str(row.get("LeadKey", "")).strip() == lead_key and str(row.get("SequenceId", "")).strip() == sequence_id:
                row_idx = i + 2
                sheet.update_acell(f"C{row_idx}", str(step_index))
                sheet.update_acell(f"D{row_idx}", next_run_at)
                sheet.update_acell(f"E{row_idx}", status)
                return True
        return False

    def get_due_sequence_steps(self) -> list[dict[str, Any]]:
        """Get all sequence progress records where NextRunAt <= now and Status = Active."""
        from datetime import datetime
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        progress = self.get_sequence_progress()
        due = []
        for p in progress:
            if p.get("Status", "").strip() != "Active":
                continue
            next_run = p.get("NextRunAt", "")
            if next_run and next_run <= now:
                due.append(p)
        return due
