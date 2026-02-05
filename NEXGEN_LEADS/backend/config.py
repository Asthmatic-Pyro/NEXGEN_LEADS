"""Load configuration from environment variables. Supports desktop config directory."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Project root (parent of backend/)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def get_config_dir() -> Path:
    """Writable config directory for desktop use. Prefers project root when .env exists."""
    if os.getenv("NEXGENTICS_CONFIG_DIR"):
        return Path(os.environ["NEXGENTICS_CONFIG_DIR"]).resolve()
    project_env = PROJECT_ROOT / ".env"
    if project_env.exists():
        return PROJECT_ROOT
    # Desktop: use app data
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".config"
    return (base / "Nexgentics").resolve()


def _env_path() -> Path:
    return get_config_dir() / ".env"


def _load_dotenv() -> None:
    """Load .env from config dir and optionally project root."""
    load_dotenv(_env_path())
    if get_config_dir() != PROJECT_ROOT:
        load_dotenv(PROJECT_ROOT / ".env")  # overlay project .env if different


def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _get_int(key: str, default: int = 0) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


def _reload_values() -> None:
    """Reload config from env (call after writing new .env)."""
    _load_dotenv()
    # Update module-level vars so any "from backend import config" sees new values
    _sa = _get("GOOGLE_SERVICE_ACCOUNT_JSON")
    _sa_resolved = (
        str((get_config_dir() / _sa).resolve())
        if _sa and not Path(_sa).is_absolute()
        else (_sa or "")
    )
    globals()["GOOGLE_SHEET_ID"] = _get("GOOGLE_SHEET_ID")
    globals()["GOOGLE_SHEET_NAME"] = _get("GOOGLE_SHEET_NAME", "Sheet1")
    globals()["GOOGLE_SHEET_NAME_DISCOVERED"] = _get("GOOGLE_SHEET_NAME_DISCOVERED")
    globals()["GOOGLE_SERVICE_ACCOUNT_JSON"] = _sa_resolved
    globals()["GMAIL_USER"] = _get("GMAIL_USER")
    globals()["GMAIL_APP_PASSWORD"] = _get("GMAIL_APP_PASSWORD")
    globals()["SENDER_NAME"] = _get("SENDER_NAME", "Nexgentics")
    globals()["SENDER_ADDRESS"] = _get("SENDER_ADDRESS", "PO Box 14523, Cincinnati, OH 45250")
    globals()["BATCH_SIZE"] = _get_int("BATCH_SIZE", 20)
    globals()["DELAY_MINUTES"] = _get_int("DELAY_MINUTES", 2)
    globals()["SUBJECT_VARIANT"] = _get("SUBJECT_VARIANT", "quick_tip")
    globals()["TEST_EMAIL_OVERRIDE"] = _get("TEST_EMAIL_OVERRIDE")
    globals()["GOOGLE_PLACES_API_KEY"] = _get("GOOGLE_PLACES_API_KEY")
    globals()["OPENAI_API_KEY"] = _get("OPENAI_API_KEY")
    globals()["TELEGRAM_BOT_TOKEN"] = _get("TELEGRAM_BOT_TOKEN")
    globals()["TELEGRAM_CHAT_ID"] = _get("TELEGRAM_CHAT_ID")
    globals()["EMAIL_CHECK_INTERVAL_MINUTES"] = _get_int("EMAIL_CHECK_INTERVAL_MINUTES", 5)
    globals()["VAPI_API_KEY"] = _get("VAPI_API_KEY")
    globals()["VAPI_PHONE_NUMBER_ID"] = _get("VAPI_PHONE_NUMBER_ID")
    globals()["VAPI_WEBHOOK_URL"] = _get("VAPI_WEBHOOK_URL")
    globals()["TRACKING_BASE_URL"] = _get("TRACKING_BASE_URL")


_load_dotenv()

# Initial values (use module attributes so reload works)
GOOGLE_SHEET_ID = _get("GOOGLE_SHEET_ID")
GOOGLE_SHEET_NAME = _get("GOOGLE_SHEET_NAME", "Sheet1")
GOOGLE_SHEET_NAME_DISCOVERED = _get("GOOGLE_SHEET_NAME_DISCOVERED")
_sa = _get("GOOGLE_SERVICE_ACCOUNT_JSON")
GOOGLE_SERVICE_ACCOUNT_JSON = (
    str((get_config_dir() / _sa).resolve())
    if _sa and not Path(_sa).is_absolute()
    else (_sa or "")
)
GMAIL_USER = _get("GMAIL_USER")
GMAIL_APP_PASSWORD = _get("GMAIL_APP_PASSWORD")
SENDER_NAME = _get("SENDER_NAME", "Nexgentics")
SENDER_ADDRESS = _get("SENDER_ADDRESS", "PO Box 14523, Cincinnati, OH 45250")
BATCH_SIZE = _get_int("BATCH_SIZE", 20)
DELAY_MINUTES = _get_int("DELAY_MINUTES", 2)
SUBJECT_VARIANT = _get("SUBJECT_VARIANT", "quick_tip")
TEST_EMAIL_OVERRIDE = _get("TEST_EMAIL_OVERRIDE")
GOOGLE_PLACES_API_KEY = _get("GOOGLE_PLACES_API_KEY")
OPENAI_API_KEY = _get("OPENAI_API_KEY")

# Telegram notifications
TELEGRAM_BOT_TOKEN = _get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _get("TELEGRAM_CHAT_ID")
EMAIL_CHECK_INTERVAL_MINUTES = _get_int("EMAIL_CHECK_INTERVAL_MINUTES", 5)

# AI call center (Vapi) – qualify leads with AI; call qualified leads manually later
VAPI_API_KEY = _get("VAPI_API_KEY")
VAPI_PHONE_NUMBER_ID = _get("VAPI_PHONE_NUMBER_ID")
VAPI_WEBHOOK_URL = _get("VAPI_WEBHOOK_URL")

# Open/click tracking: base URL for tracking pixel and click redirect (e.g. https://your-domain.com). Leave empty to disable.
TRACKING_BASE_URL = _get("TRACKING_BASE_URL")


def validate_config() -> list[str]:
    """Return list of missing or invalid config keys."""
    errors = []
    if not GOOGLE_SHEET_ID:
        errors.append("GOOGLE_SHEET_ID")
    if not GOOGLE_SERVICE_ACCOUNT_JSON:
        errors.append("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not GMAIL_USER:
        errors.append("GMAIL_USER")
    if not GMAIL_APP_PASSWORD:
        errors.append("GMAIL_APP_PASSWORD")
    return errors


def get_service_account_path() -> Path:
    """Path where we save uploaded service account JSON."""
    d = get_config_dir() / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    return d / "google-service-account.json"


def get_service_account_email() -> str:
    """Read service account client_email from JSON (for sharing instructions)."""
    path = GOOGLE_SERVICE_ACCOUNT_JSON
    if not path or not Path(path).exists():
        return ""
    try:
        import json
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return (data.get("client_email") or "").strip()
    except Exception:
        return ""
