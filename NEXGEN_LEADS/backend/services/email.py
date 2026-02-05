"""Gmail SMTP service for sending cold outreach emails."""

import base64
import logging
import re
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

from backend import config as cfg

logger = logging.getLogger(__name__)


def _wrap_links_for_tracking(text: str, message_id: str, base_url: str) -> str:
    """Replace http(s) URLs in text with tracking redirect URLs. base_url must not end with /."""
    base = (base_url or "").rstrip("/")
    if not base or not message_id:
        return text
    # Match URLs that are not already our track/click URLs
    def repl(match):
        url = match.group(0)
        if "/api/track/" in url:
            return url
        encoded = base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")
        return f"{base}/api/track/click?mid={message_id}&url={encoded}"
    return re.sub(r"https?://[^\s<>\"']+", repl, text)


def _text_to_html(plain: str) -> str:
    """Escape and convert plain text to minimal HTML."""
    import html
    return html.escape(plain).replace("\n", "<br>\n")


class EmailService:
    def __init__(self) -> None:
        self.user = cfg.GMAIL_USER
        self.password = cfg.GMAIL_APP_PASSWORD
        self.sender_name = cfg.SENDER_NAME
        self.sender_address = cfg.SENDER_ADDRESS

    def send(
        self,
        to_email: str,
        subject: str,
        body: str,
    ) -> str | None:
        """
        Send an email via Gmail SMTP.
        When TRACKING_BASE_URL is set, sends multipart (plain + HTML) with open pixel and click-wrapped links.
        Returns message_id if successful, None otherwise.
        """
        if not self.user or not self.password:
            logger.error("Gmail credentials not configured")
            return None

        # Generate message_id before send so we can embed it in tracking URLs
        message_id = f"<{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.1@nexgentics>"
        tracking_base = (getattr(cfg, "TRACKING_BASE_URL", None) or "").strip().rstrip("/")

        if tracking_base:
            body_plain = _wrap_links_for_tracking(body, message_id, tracking_base)
            body_html = _text_to_html(body_plain)
            pixel_url = f"{tracking_base}/api/track/open?mid={message_id}"
            body_html += f'<br><img src="{pixel_url}" width="1" height="1" alt="" style="display:block;width:1px;height:1px;" />'
            msg = MIMEMultipart("alternative")
            msg.attach(MIMEText(body_plain, "plain", "utf-8"))
            msg.attach(MIMEText(body_html, "html", "utf-8"))
        else:
            msg = MIMEText(body, "plain", "utf-8")

        msg["Subject"] = subject
        msg["From"] = formataddr((self.sender_name, self.user))
        msg["To"] = to_email

        try:
            logger.info(f"Sending email to {to_email}...")
            with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
                server.login(self.user, self.password)
                server.sendmail(self.user, [to_email], msg.as_string())
            logger.info(f"Email sent successfully to {to_email}")
            return message_id
        except smtplib.SMTPAuthenticationError as e:
            logger.error(f"Gmail auth failed: {e}")
            return None
        except smtplib.SMTPRecipientsRefused as e:
            logger.error(f"Recipient refused: {to_email} - {e}")
            return None
        except Exception as e:
            logger.error(f"Email send failed to {to_email}: {type(e).__name__}: {e}")
            return None
