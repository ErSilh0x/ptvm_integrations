from dotenv import load_dotenv
import platform
from pathlib import Path
from types import SimpleNamespace
import os
load_dotenv()


# --- .env value parsers -------------------------------------------------
def _as_bool(value, default=False):
    """Parse a truthy/falsey .env string into a bool."""
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "t")


def _as_int(value, default):
    """Parse an int from .env, falling back to `default` on bad/empty input."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_list(value):
    """Split a comma-separated .env string into a clean list (drops blanks)."""
    if not value:
        return []
    return [item.strip() for item in str(value).split(",") if item.strip()]


# --- MP / AD settings (loaded from .env) ------------------------
settings = SimpleNamespace(
    MP_HOST = os.getenv("MP_HOST"),
    MP_LOGIN = os.getenv("MP_LOGIN"),
    MP_PWD = os.getenv("MP_PWD"),
    CLIENTSECRETKEY = os.getenv("CLIENTSECRETKEY"),
    ASSETS_GROUP = os.getenv("ASSETS_GROUP"),

    AD_SERVER = os.getenv("AD_SERVER"),
    AD_USER = os.getenv("AD_USER"),
    AD_PASSWORD = os.getenv("AD_PASSWORD"),
    TEMPOU_DN = os.getenv("TEMPOU_DN")
)


# --- Mail / notifier settings (loaded from .env) ------------------------
# Used by notifier.py to send report notifications. SMTP is the only
# protocol implemented today; MAIL_PROTOCOL exists so an IMAP client can be
# selected here later without touching call sites.
mail = SimpleNamespace(
    PROTOCOL = (os.getenv("MAIL_PROTOCOL") or "smtp").strip().lower(),

    # SMTP server / credentials
    SMTP_HOST = os.getenv("SMTP_HOST"),
    SMTP_PORT = _as_int(os.getenv("SMTP_PORT"), 587),
    SMTP_LOGIN = os.getenv("SMTP_LOGIN"),
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD"),

    # Transport security toggles
    USE_SSL = _as_bool(os.getenv("SMTP_USE_SSL"), False),      # implicit TLS on connect (port 465)
    USE_TLS = _as_bool(os.getenv("SMTP_USE_TLS"), True),       # STARTTLS upgrade (port 587)
    VERIFY_CERT = _as_bool(os.getenv("SMTP_VERIFY_CERT"), True),  # False => accept any/self-signed cert
    TIMEOUT = _as_int(os.getenv("SMTP_TIMEOUT"), 30),

    # Addressing (fully .env-driven; MAIL_FROM defaults to the login)
    MAIL_FROM = os.getenv("MAIL_FROM") or os.getenv("SMTP_LOGIN"),
    MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME") or "",
    MAIL_TO = _as_list(os.getenv("MAIL_TO")),
    MAIL_CC = _as_list(os.getenv("MAIL_CC")),
    MAIL_BCC = _as_list(os.getenv("MAIL_BCC")),

    # Subject handling
    SUBJECT_PREFIX = os.getenv("MAIL_SUBJECT_PREFIX") or "",
    DEFAULT_SUBJECT = os.getenv("MAIL_DEFAULT_SUBJECT") or "MaxPatrol 10 VM notification",
)

# --- Catalog settings ------------------------
system = platform.system()
if system == 'Windows':
    BASE_DIR = Path(__file__).resolve().parent
    OUT_CSV = BASE_DIR / r"out_csv\\" # for exporting assets to CSV
elif system == 'Linux':
    BASE_DIR = Path(__file__).resolve().parent
    OUT_CSV = BASE_DIR / r"out_csv/"
