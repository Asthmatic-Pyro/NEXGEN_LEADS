"""Telegram notification service for outreach email alerts."""

import asyncio
import logging
from typing import Any

import httpx

from backend import config as cfg

log = logging.getLogger(__name__)


class TelegramNotifier:
    """Service for sending Telegram notifications."""

    def __init__(self, bot_token: str | None = None, chat_id: str | None = None):
        self.bot_token = bot_token or cfg.TELEGRAM_BOT_TOKEN
        self.chat_id = chat_id or cfg.TELEGRAM_CHAT_ID
        self.base_url = f"https://api.telegram.org/bot{self.bot_token}"

    def is_configured(self) -> bool:
        """Check if Telegram is configured."""
        return bool(self.bot_token and self.chat_id)

    async def send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        """Send a message to the configured Telegram chat."""
        if not self.is_configured():
            log.warning("Telegram not configured - skipping notification")
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": text,
                        "parse_mode": parse_mode,
                        "disable_web_page_preview": True,
                    },
                    timeout=10.0,
                )
                if response.status_code == 200:
                    log.info("Telegram notification sent successfully")
                    return True
                else:
                    log.error(f"Telegram API error: {response.status_code} - {response.text}")
                    return False
        except Exception as e:
            log.error(f"Failed to send Telegram notification: {e}")
            return False

    def send_message_sync(self, text: str, parse_mode: str = "HTML") -> bool:
        """Synchronous wrapper for send_message."""
        return asyncio.run(self.send_message(text, parse_mode))

    async def notify_new_email(self, email_data: dict[str, Any]) -> bool:
        """Send notification for a new outreach-related email."""
        classification = email_data.get("classification", {})
        importance = classification.get("importance", "low")
        cls_type = classification.get("classification", "unknown")
        reason = classification.get("reason", "")

        from_name = email_data.get("from_name", "Unknown")
        from_email = email_data.get("from_email", "")
        subject = email_data.get("subject", "(no subject)")
        snippet = email_data.get("snippet", "")[:150]
        matched_lead = email_data.get("matched_lead")

        # Emoji based on importance/classification
        if importance == "high":
            emoji = "🔥"
        elif cls_type == "interested":
            emoji = "✅"
        elif cls_type == "question":
            emoji = "❓"
        elif cls_type == "not_interested":
            emoji = "❌"
        else:
            emoji = "📧"

        # Build message
        message = f"{emoji} <b>New Outreach Email</b>\n\n"
        message += f"<b>From:</b> {_escape_html(from_name)}\n"
        message += f"<b>Email:</b> {_escape_html(from_email)}\n"
        message += f"<b>Subject:</b> {_escape_html(subject)}\n\n"

        if matched_lead:
            company = matched_lead.get("Company", "")
            message += f"<b>Matched Lead:</b> {_escape_html(company)}\n"

        message += f"<b>Classification:</b> {cls_type.replace('_', ' ').title()}\n"
        message += f"<b>Importance:</b> {importance.title()}\n"

        if reason:
            message += f"<b>AI Analysis:</b> {_escape_html(reason)}\n"

        message += f"\n<i>{_escape_html(snippet)}...</i>"

        return await self.send_message(message)

    async def notify_summary(self, summary: dict[str, Any]) -> bool:
        """Send a summary notification of new emails."""
        outreach_count = summary.get("outreach_related", 0)
        important_count = summary.get("important_count", 0)
        interested_count = summary.get("interested_count", 0)
        question_count = summary.get("question_count", 0)

        if outreach_count == 0:
            return True  # Nothing to notify

        emoji = "🔥" if important_count > 0 else "📬"

        message = f"{emoji} <b>Inbox Update</b>\n\n"
        message += f"<b>New outreach emails:</b> {outreach_count}\n"

        if important_count > 0:
            message += f"<b>🚨 Important:</b> {important_count}\n"
        if interested_count > 0:
            message += f"<b>✅ Interested:</b> {interested_count}\n"
        if question_count > 0:
            message += f"<b>❓ Questions:</b> {question_count}\n"

        # Include top important emails
        important_emails = summary.get("important_emails", [])
        if important_emails:
            message += "\n<b>Needs attention:</b>\n"
            for email in important_emails[:3]:
                from_name = email.get("from_name", "Unknown")
                subject = email.get("subject", "(no subject)")[:40]
                message += f"• {_escape_html(from_name)}: {_escape_html(subject)}\n"

        return await self.send_message(message)

    async def test_connection(self) -> dict[str, Any]:
        """Test the Telegram bot connection."""
        if not self.is_configured():
            return {"ok": False, "error": "Telegram not configured"}

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/getMe",
                    timeout=10.0,
                )
                if response.status_code == 200:
                    data = response.json()
                    if data.get("ok"):
                        bot_info = data.get("result", {})
                        return {
                            "ok": True,
                            "bot_name": bot_info.get("first_name", ""),
                            "bot_username": bot_info.get("username", ""),
                        }
                return {"ok": False, "error": f"API error: {response.status_code}"}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def _escape_html(text: str) -> str:
    """Escape HTML special characters for Telegram."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# Singleton instance
_notifier: TelegramNotifier | None = None


def get_telegram_notifier() -> TelegramNotifier:
    """Get or create the Telegram notifier singleton."""
    global _notifier
    if _notifier is None:
        _notifier = TelegramNotifier()
    return _notifier
