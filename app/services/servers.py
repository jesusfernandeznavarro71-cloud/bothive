from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..config import RUNTIMES
from ..models import EnvVar, Server, User
from ..process_manager import RuntimeSpec, dir_size, manager
from .backups import files_dir

PACKAGE_RE = re.compile(r"^[A-Za-z0-9@][A-Za-z0-9._@/+\-<>=~!]*$")


def get_owned_server(db, server_id: int, user: User) -> Server | None:
    server = db.get(Server, server_id)
    if server is None:
        return None
    if server.user_id != user.id and not user.is_admin:
        return None
    return server


def server_view(server: Server) -> dict:
    mp = manager.get(server.id)
    return {
        "server": server,
        "live_status": mp.status,
        "stats": dict(mp.stats),
        "uptime": mp.uptime,
        "disk_used": dir_size(server_files_dir(server)),
    }


def server_files_dir(server: Server) -> Path:
    return files_dir(server.id)


def read_dotenv(root: Path) -> dict[str, str]:
    """Read KEY=value pairs from a .env file in the server root."""
    path = root / ".env"
    if not path.is_file():
        return {}
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return {}
    env: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        env[key] = value
    return env


def server_env(server: Server, env_vars: list[EnvVar]) -> dict[str, str]:
    """Merge legacy database variables with the server's .env file."""
    env = {v.key: v.value for v in env_vars}
    env.update(read_dotenv(server_files_dir(server)))
    return env


def build_spec(server: Server, env_vars: list[EnvVar]) -> RuntimeSpec:
    env = server_env(server, env_vars)
    return RuntimeSpec(
        server_id=server.id,
        runtime=server.runtime,
        command=server.startup_command,
        cwd=str(server_files_dir(server)),
        env=env,
        memory_limit_mb=server.memory_limit_mb,
        auto_restart=server.auto_restart,
    )


def runtime_prefix(runtime: str, version: str | None = None) -> str:
    """Prefer a version-specific interpreter when it exists on the host."""
    family = "python" if runtime == "python" else "node"
    candidates = [f"{family}{version}"] if version else []
    candidates += ["python3", "python"] if runtime == "python" else ["node"]
    for candidate in candidates:
        if shutil.which(candidate):
            return candidate
    return RUNTIMES[runtime]["run_prefix"]


def default_startup(runtime: str, main_file: str, version: str | None = None) -> str:
    return f"{runtime_prefix(runtime, version)} {main_file}"


def clean_packages(raw: str) -> tuple[str, str | None]:
    """Normalize a package list and reject shell metacharacters."""
    tokens = (raw or "").split()
    for token in tokens:
        if not PACKAGE_RE.match(token):
            return "", token
    return " ".join(tokens), None


def seed_files(server: Server, user: User) -> None:
    """Create a small, runnable starter project for a new server."""
    root = server_files_dir(server)
    root.mkdir(parents=True, exist_ok=True)
    if server.runtime == "node":
        (root / "package.json").write_text(
            "{\n"
            '  "name": "bothive-bot",\n'
            '  "version": "1.0.0",\n'
            '  "main": "index.js",\n'
            '  "scripts": { "start": "node index.js" },\n'
            '  "dependencies": { "discord.js": "^14.16.3" }\n'
            "}\n",
            encoding="utf-8",
        )
        (root / "index.js").write_text(
            "// BotHive starter bot (discord.js)\n"
            "// Add your bot token as the DISCORD_TOKEN environment variable.\n"
            "const { Client, GatewayIntentBits } = require('discord.js');\n\n"
            "const token = process.env.DISCORD_TOKEN;\n"
            "if (!token) {\n"
            "  console.error('Missing DISCORD_TOKEN environment variable.');\n"
            "  process.exit(1);\n"
            "}\n\n"
            "const client = new Client({ intents: [GatewayIntentBits.Guilds] });\n"
            "client.once('ready', () => console.log(`Logged in as ${client.user.tag}`));\n"
            "client.login(token);\n",
            encoding="utf-8",
        )
    else:
        (root / "requirements.txt").write_text("discord.py>=2.3.2\n", encoding="utf-8")
        (root / "main.py").write_text(
            "# BotHive starter bot (discord.py)\n"
            "# Add your bot token as the DISCORD_TOKEN environment variable.\n"
            "import os\n"
            "import discord\n\n"
            "token = os.environ.get('DISCORD_TOKEN')\n"
            "if not token:\n"
            "    raise SystemExit('Missing DISCORD_TOKEN environment variable.')\n\n"
            "intents = discord.Intents.default()\n"
            "client = discord.Client(intents=intents)\n\n"
            "@client.event\n"
            "async def on_ready():\n"
            "    print(f'Logged in as {client.user}')\n\n"
            "client.run(token)\n",
            encoding="utf-8",
        )
    (root / ".env").write_text(
        "# Secrets for this server. One KEY=value per line.\n"
        "# Restart the server after changing this file.\n"
        "DISCORD_TOKEN=\n",
        encoding="utf-8",
    )
    readme = (
        f"# {server.name}\n\n"
        "This project was created by BotHive.\n\n"
        "1. Open `.env` in the Files tab and set `DISCORD_TOKEN`.\n"
        "2. Click Install to fetch dependencies.\n"
        "3. Press Start and watch the Console.\n"
    )
    (root / "README.md").write_text(readme, encoding="utf-8")
