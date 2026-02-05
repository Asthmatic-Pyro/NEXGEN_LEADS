"""Gmail inbox service for reading and triaging replies."""

import email
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Any

from backend import config as cfg


def _decode_header_value(value: str | None) -> str:
    """Decode email header value (handles encoded headers)."""
    if not value:
        return ""
    decoded_parts = []
    for part, encoding in decode_header(value):
        if isinstance(part, bytes):
            decoded_parts.append(part.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded_parts.append(part)
    return "".join(decoded_parts)


def _get_email_body(msg: email.message.Message) -> str:
    """Extract plain text body from email message."""
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            if content_type == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    body = payload.decode(charset, errors="replace")
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            body = payload.decode(charset, errors="replace")
    return body[:1000]  # Limit to first 1000 chars


def _extract_email_address(header: str) -> str:
    """Extract email address from header like 'Name <email@example.com>'."""
    if not header:
        return ""
    match = re.search(r"<([^>]+)>", header)
    if match:
        return match.group(1).strip().lower()
    # Might be just the email
    return header.strip().lower()


class GmailInboxService:
    """Service for reading replies from Gmail inbox using IMAP."""

    def __init__(self) -> None:
        self._imap: imaplib.IMAP4_SSL | None = None

    def _connect(self) -> imaplib.IMAP4_SSL:
        """Connect to Gmail IMAP server."""
        if self._imap is None:
            self._imap = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            self._imap.login(cfg.GMAIL_USER, cfg.GMAIL_APP_PASSWORD)
        return self._imap

    def _disconnect(self) -> None:
        """Disconnect from IMAP server."""
        if self._imap:
            try:
                self._imap.logout()
            except Exception:
                pass
            self._imap = None

    def list_recent_replies(self, days: int = 7, max_results: int = 50) -> list[dict[str, Any]]:
        """
        List recent emails in the inbox that are likely replies to our outreach.
        Looks for emails from external addresses (not from our address).
        
        Returns list of dicts with: id, from_email, from_name, subject, snippet, date, in_reply_to
        """
        results = []
        try:
            imap = self._connect()
            imap.select("INBOX")

            # Search for recent emails
            since_date = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
            search_criteria = f'(SINCE "{since_date}")'
            
            status, data = imap.search(None, search_criteria)
            if status != "OK":
                return []

            email_ids = data[0].split()
            # Get most recent first
            email_ids = list(reversed(email_ids[-max_results:]))

            our_email = (cfg.GMAIL_USER or "").strip().lower()

            for email_id in email_ids:
                try:
                    status, msg_data = imap.fetch(email_id, "(RFC822)")
                    if status != "OK":
                        continue
                    
                    raw_email = msg_data[0][1]
                    msg = email.message_from_bytes(raw_email)
                    
                    from_header = _decode_header_value(msg.get("From", ""))
                    from_email = _extract_email_address(from_header)
                    
                    # Skip emails from ourselves
                    if from_email == our_email:
                        continue
                    
                    # Extract from name
                    from_name = from_header.replace(f"<{from_email}>", "").strip().strip('"').strip()
                    if not from_name:
                        from_name = from_email.split("@")[0] if from_email else ""

                    subject = _decode_header_value(msg.get("Subject", ""))
                    date_str = msg.get("Date", "")
                    in_reply_to = msg.get("In-Reply-To", "")
                    references = msg.get("References", "")
                    message_id = msg.get("Message-ID", "")
                    
                    # Get body snippet
                    body = _get_email_body(msg)
                    snippet = body[:200].replace("\n", " ").replace("\r", "").strip()
                    
                    # Parse date
                    parsed_date = ""
                    if date_str:
                        try:
                            from email.utils import parsedate_to_datetime
                            dt = parsedate_to_datetime(date_str)
                            parsed_date = dt.strftime("%Y-%m-%d %H:%M:%S")
                        except Exception:
                            parsed_date = date_str[:25]

                    results.append({
                        "id": email_id.decode() if isinstance(email_id, bytes) else str(email_id),
                        "message_id": message_id,
                        "from_email": from_email,
                        "from_name": from_name,
                        "subject": subject,
                        "snippet": snippet,
                        "date": parsed_date,
                        "in_reply_to": in_reply_to,
                        "references": references,
                    })
                except Exception:
                    continue

            return results
        except Exception as e:
            raise Exception(f"Failed to list replies: {e!s}")
        finally:
            self._disconnect()

    def match_reply_to_lead(self, reply: dict[str, Any], leads: list[dict[str, Any]]) -> dict[str, Any] | None:
        """
        Try to match a reply to a lead.
        Matches by:
        1. From email matches lead Email
        2. In-Reply-To or References contains a MessageId from leads
        """
        from_email = (reply.get("from_email") or "").strip().lower()
        in_reply_to = reply.get("in_reply_to", "") or ""
        references = reply.get("references", "") or ""

        for lead in leads:
            lead_email = str(lead.get("Email") or "").strip().lower()
            lead_msg_id = str(lead.get("MessageId") or "").strip()

            # Match by email
            if lead_email and lead_email == from_email:
                return lead

            # Match by message ID reference
            if lead_msg_id:
                if lead_msg_id in in_reply_to or lead_msg_id in references:
                    return lead

        return None

    def get_message_body(self, email_id: str) -> str:
        """Get full body of an email by ID."""
        try:
            imap = self._connect()
            imap.select("INBOX")
            
            status, msg_data = imap.fetch(email_id.encode(), "(RFC822)")
            if status != "OK":
                return ""
            
            raw_email = msg_data[0][1]
            msg = email.message_from_bytes(raw_email)
            return _get_email_body(msg)
        except Exception as e:
            return f"Error: {e!s}"
        finally:
            self._disconnect()
