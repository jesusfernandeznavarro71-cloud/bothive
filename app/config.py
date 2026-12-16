import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("BOTHIVE_DATA_DIR", BASE_DIR / "data"))
SERVERS_DIR = DATA_DIR / "servers"
DB_PATH = DATA_DIR / "bothive.db"
SECRET_FILE = DATA_DIR / "secret_key"

DATA_DIR.mkdir(parents=True, exist_ok=True)
SERVERS_DIR.mkdir(parents=True, exist_ok=True)


def _load_secret() -> str:
    env = os.environ.get("BOTHIVE_SECRET_KEY")
    if env:
        return env
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text().strip()
    value = secrets.token_urlsafe(48)
    SECRET_FILE.write_text(value)
    try:
        SECRET_FILE.chmod(0o600)
    except OSError:
        pass
    return value


SECRET_KEY = _load_secret()

APP_NAME = "BotHive"
APP_TAGLINE = "Free & reliable Discord bot hosting"
FREE_DOMAIN = "bhive.dev"
BASE_URL = os.environ.get("BOTHIVE_BASE_URL", "http://localhost:12000")

SESSION_COOKIE = "bh_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days

DISCORD_CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.environ.get(
    "DISCORD_REDIRECT_URI", f"{BASE_URL}/auth/discord/callback"
)
DISCORD_ENABLED = bool(DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET)

WELCOME_CREDITS = 200
REFERRAL_CREDITS = 5

# Emails that always hold administrator rights. Comma-separated via env.
ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.environ.get(
        "BOTHIVE_ADMIN_EMAILS",
        "admin@bothive.dev,jesusfernandeznavarro71@gmail.com",
    ).split(",")
    if e.strip()
}
# Password used only if an allowlisted admin account has to be auto-created.
ADMIN_TEMP_PASSWORD = os.environ.get("BOTHIVE_ADMIN_PASSWORD", "ChangeMe!2026")

# Runtime catalog offered when creating a server.
RUNTIMES = {
    "node": {
        "label": "Node.js",
        "versions": ["22", "20", "18"],
        "default_file": "index.js",
        "install_command": "npm install --no-audit --no-fund",
        "run_prefix": "node",
    },
    "python": {
        "label": "Python",
        "versions": ["3.12", "3.11", "3.10"],
        "default_file": "main.py",
        "install_command": "pip install --no-cache-dir -r requirements.txt",
        "run_prefix": "python3",
    },
}
