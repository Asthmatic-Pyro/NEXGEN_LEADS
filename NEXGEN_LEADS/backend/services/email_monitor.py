"""Background email monitor service for checking new outreach emails."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Set

from backend import config as cfg
from backend.services.gmail_inbox import GmailInboxService
from backend.services.sheets import SheetsService
from backend.services.email_classifier import (
    classify_emails_batch,
    classify_emails_batch_ai,
    filter_outreach_emails,
    get_inbox_summary,
)
from backend.services.telegram_notifier import get_telegram_notifier

log = logging.getLogger(__name__)


class EmailMonitor:
    """Background service that monitors inbox for new outreach emails."""

    def __init__(self):
        self._running = False
        self._task: asyncio.Task | None = None
        self._seen_email_ids: Set[str] = set()
        self._last_check: datetime | None = None
        self._check_interval_minutes = cfg.EMAIL_CHECK_INTERVAL_MINUTES or 5
        self._notifier = get_telegram_notifier()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def status(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "last_check": self._last_check.isoformat() if self._last_check else None,
            "check_interval_minutes": self._check_interval_minutes,
            "seen_emails_count": len(self._seen_email_ids),
            "telegram_configured": self._notifier.is_configured(),
        }

    async def start(self) -> bool:
        """Start the email monitoring background task."""
        if self._running:
            log.info("Email monitor already running")
            return True

        if not cfg.GMAIL_USER or not cfg.GMAIL_APP_PASSWORD:
            log.error("Gmail not configured - cannot start monitor")
            return False

        self._running = True
        self._task = asyncio.create_task(self._monitor_loop())
        log.info(f"Email monitor started (checking every {self._check_interval_minutes} minutes)")

        # Send startup notification
        if self._notifier.is_configured():
            await self._notifier.send_message(
                "📬 <b>Email Monitor Started</b>\n\n"
                f"Checking for new outreach emails every {self._check_interval_minutes} minutes.\n"
                "You'll be notified when relevant emails arrive."
            )

        return True

    async def stop(self) -> bool:
        """Stop the email monitoring background task."""
        if not self._running:
            log.info("Email monitor not running")
            return True

        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        log.info("Email monitor stopped")

        # Send stop notification
        if self._notifier.is_configured():
            await self._notifier.send_message(
                "⏹️ <b>Email Monitor Stopped</b>\n\n"
                "You will no longer receive email notifications."
            )

        return True

    async def check_now(self) -> dict[str, Any]:
        """Manually trigger an email check."""
        return await self._check_for_new_emails()

    async def _monitor_loop(self):
        """Main monitoring loop."""
        # Initial check to populate seen emails (don't notify for existing)
        await self._initial_sync()

        while self._running:
            try:
                await self._check_for_new_emails()
            except Exception as e:
                log.error(f"Error in email monitor: {e}")

            # Wait for next check
            await asyncio.sleep(self._check_interval_minutes * 60)

    async def _initial_sync(self):
        """Initial sync to populate seen email IDs without notifying."""
        log.info("Performing initial email sync...")
        try:
            inbox_svc = GmailInboxService()
            emails = inbox_svc.list_recent_replies(days=1, max_results=50)

            # Mark all current emails as seen
            for email in emails:
                email_id = email.get("id") or email.get("message_id", "")
                if email_id:
                    self._seen_email_ids.add(email_id)

            log.info(f"Initial sync complete - {len(self._seen_email_ids)} existing emails marked as seen")
            self._last_check = datetime.now()

        except Exception as e:
            log.error(f"Initial sync failed: {e}")

    async def _check_for_new_emails(self) -> dict[str, Any]:
        """Check for new outreach-related emails and send notifications."""
        result = {
            "checked_at": datetime.now().isoformat(),
            "new_emails": 0,
            "outreach_emails": 0,
            "notifications_sent": 0,
            "errors": [],
        }

        try:
            inbox_svc = GmailInboxService()
            sheets_svc = SheetsService()

            # Fetch recent emails
            emails = inbox_svc.list_recent_replies(days=1, max_results=30)
            result["total_fetched"] = len(emails)

            # Get leads for matching
            try:
                leads = sheets_svc.get_leads()
            except Exception:
                leads = []  # Continue without lead matching if sheets fails

            # Match emails to leads
            for email in emails:
                matched_lead = inbox_svc.match_reply_to_lead(email, leads)
                email["matched_lead"] = None
                if matched_lead:
                    email["matched_lead"] = {
                        "Company": matched_lead.get("Company", ""),
                        "Email": matched_lead.get("Email", ""),
                        "Name": matched_lead.get("Name", ""),
                    }

            # Find new emails (not seen before)
            new_emails = []
            for email in emails:
                email_id = email.get("id") or email.get("message_id", "")
                if email_id and email_id not in self._seen_email_ids:
                    new_emails.append(email)
                    self._seen_email_ids.add(email_id)

            result["new_emails"] = len(new_emails)

            if not new_emails:
                self._last_check = datetime.now()
                return result

            # Classify new emails
            if cfg.OPENAI_API_KEY:
                classified = await classify_emails_batch_ai(new_emails, leads)
            else:
                classified = classify_emails_batch(new_emails, leads)

            # Filter to outreach-related
            outreach_emails = filter_outreach_emails(classified)
            result["outreach_emails"] = len(outreach_emails)

            # Send notifications for outreach emails
            if outreach_emails and self._notifier.is_configured():
                for email in outreach_emails:
                    try:
                        await self._notifier.notify_new_email(email)
                        result["notifications_sent"] += 1
                        # Small delay between notifications to avoid rate limits
                        await asyncio.sleep(0.5)
                    except Exception as e:
                        result["errors"].append(f"Notification failed: {e}")

            self._last_check = datetime.now()
            log.info(
                f"Email check complete: {len(new_emails)} new, "
                f"{len(outreach_emails)} outreach, "
                f"{result['notifications_sent']} notifications sent"
            )

        except Exception as e:
            log.error(f"Email check failed: {e}")
            result["errors"].append(str(e))

        return result


# Singleton instance
_monitor: EmailMonitor | None = None


def get_email_monitor() -> EmailMonitor:
    """Get or create the email monitor singleton."""
    global _monitor
    if _monitor is None:
        _monitor = EmailMonitor()
    return _monitor
