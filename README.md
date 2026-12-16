# BotHive

**Free & reliable Discord bot hosting** — a complete, self-hosted hosting panel in the spirit of services like Katabump, rebuilt from scratch under a new name.

BotHive gives every user a real hosting experience: create a server, pick Node.js or Python, upload or generate code, set secrets, install dependencies, and run the bot 24/7 with a live console, resource metrics, backups and databases.

![status](https://img.shields.io/badge/status-working-brightgreen) ![python](https://img.shields.io/badge/python-3.11%2B-blue) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

## Features

- **Accounts & auth** — email/password with PBKDF2 hashing, signed session cookies, optional Discord OAuth2 login, admin role, login rate limiting.
- **Plans & credits** — Free / Starter / Pro / Advanced / Expert with per-plan RAM, disk, CPU, database, backup and server limits. Upgrades deduct credits; referrals earn credits.
- **Real process supervisor** — each bot runs as its own child process with its own working directory, environment, log file, auto-restart and RSS-based memory ceiling.
- **Live console** — WebSocket streaming of stdout/stderr, stdin command input, log download, connection status, log tail persisted across panel restarts.
- **Single-page server panel** — `/servers/{id}/app` puts Overview, Console, Files, Backups, Databases, Startup, Settings and the support desk on one page. A live console dock mirrors the process output and panel actions on every tab, and tab switches never reload the page.
- **Support desk** — the AI ticket desk ("Hive Assist") is bundled in `app/static/support/` and embedded directly as a panel tab. Triage, replies and status changes are written to the live console.
- **Announcements** — admins publish info, success, warning or critical notices from the admin page; they appear across member pages and can be hidden or deleted.
- **File manager** — browse, edit, upload, download, rename, delete, create files/folders, compress folders to ZIP and extract uploaded ZIPs; path-traversal and zip-slip guarded.
- **Secrets via `.env`** — a `.env` file in the server root is parsed at start and injected into the process. Edit it in the Files tab.
- **Startup tab** — switch between Node.js and Python, pick the runtime version, set the JS/PY entry file, add extra packages and edit the startup command, then save and restart in one click.
- **One-click dependency installs** — `npm install` or `pip install -r requirements.txt`, plus any extra packages from the Startup tab, streamed to the console.
- **Backups** — ZIP snapshots, download, restore, plan-limited slots.
- **Databases** — per-server SQLite databases with connection strings, plan-limited slots.
- **Free subdomain** — every server gets a `name.bhive.dev`-style identifier (display/branding).
- **Renewals** — free-plan servers renew every 4 days; paid plans monthly.
- **Live metric charts** — CPU and memory history for each server, sampled every 2 seconds.
- **Public status pages** — share a read-only `/s/{identifier}` status page with uptime and CPU.
- **Admin panel** — platform totals, panel health, node CPU/RAM/disk, user credit grants, admin toggles, server start/stop/restart, suspend/delete, searchable tables and an activity feed.
- **Marketing site** — landing, pricing, docs and FAQ pages.

## Tech stack

FastAPI · SQLAlchemy 2 · SQLite · Jinja2 templates · vanilla JS/CSS · psutil · uvicorn.
No frontend build step required.

## Quick start

```bash
python3 -m pip install -r requirements.txt
python3 run.py
```

Open <http://localhost:12000>. Change the port with `PORT=8080 python3 run.py`.

The first launch seeds demo data:

| Account | Email | Password |
| --- | --- | --- |
| Admin | `admin@bothive.dev` | `admin1234` |
| Demo | `demo@bothive.dev` | `demo1234` |

A **Demo Bot** server is created for the demo user and started automatically so the console and metrics are populated immediately.

> Change or remove these credentials before any real deployment.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `12000` | HTTP port |
| `BOTHIVE_DATA_DIR` | `./data` | Database, server files, logs, secret key |
| `BOTHIVE_SECRET_KEY` | generated | Session signing key (persisted to `data/secret_key` if unset) |
| `BOTHIVE_BASE_URL` | `http://localhost:12000` | Fallback base URL (referral links use the request host when available) |
| `BOTHIVE_RELOAD` | unset | Set to `1` for auto-reload during development |
| `BOTHIVE_ADMIN_EMAILS` | built-in admin email | Comma-separated emails that are always granted admin on startup |
| `DISCORD_CLIENT_ID` | unset | Enables "Continue with Discord" |
| `DISCORD_CLIENT_SECRET` | unset | Discord OAuth secret |
| `DISCORD_REDIRECT_URI` | `{BASE_URL}/auth/discord/callback` | OAuth redirect |

## How hosting works

```
data/
  bothive.db                 SQLite metadata
  secret_key                 generated session secret
  servers/<id>/
    files/                   the bot's working directory
    console.log              persisted stdout/stderr
    backups/*.zip            snapshots
```

When a server starts, the supervisor:

1. Builds a minimal environment (`PATH`, `HOME`, `PYTHONUNBUFFERED`, `NODE_OPTIONS`, plus your variables).
2. Spawns the startup command in `files/` in a new process group.
3. Streams output to the console WebSocket and `console.log`.
4. Samples CPU/RSS every 2 seconds via `psutil`; kills the tree if RSS exceeds 115% of the plan RAM.
5. Restarts automatically on crash when enabled (3s backoff).

## Project layout

```
app/
  main.py                 app factory, startup seeding, 404 handler
  config.py               paths, runtimes, Discord config
  database.py             engine + session factory
  models.py               User, Server, EnvVar, Backup, Database, Activity
  plans.py                plan catalog
  security.py             hashing, sessions, auth dependencies
  process_manager.py      process supervisor + WebSocket fan-out
  web.py                  Jinja env, filters, render helper
  routers/                auth, dashboard, servers, files, admin
  services/               files, backups, server helpers
  templates/              Jinja templates (marketing + app + server panel)
  static/                 CSS design system and JS (app, console, files)
run.py                    uvicorn entrypoint
```

## API surface (high level)

- `GET /servers/{id}/app` — combined single-page panel (`/servers/{id}` redirects here)
- `POST /servers/{id}/power/{start|stop|restart|kill}` — power actions (JSON)
- `GET /servers/{id}/stats` — live CPU/RAM/disk/uptime (JSON)
- `GET /servers/{id}/metrics` — CPU/memory history samples (JSON)
- `GET /s/{identifier}` — public, read-only server status page
- `WS /ws/servers/{id}/console` — live logs + stdin commands
- `GET/POST /servers/{id}/files/*` — list, read, write, mkdir, newfile, rename, delete, upload, download, compress, decompress
- `POST /servers/{id}/backups/create|restore|delete`, `GET .../download`
- `POST /servers/{id}/databases/create|delete`
- `GET/POST /servers/{id}/startup` — runtime type, version, entry file, extra packages, command
- `POST /servers/{id}/upgrade|renew|settings|reinstall|delete|install`
- `GET /admin` + admin actions

## Plans

| Plan | RAM | Disk | CPU | DBs | Backups | Servers | Renewal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Free | 308 MB | 716 MB | 25% | 0 | 0 | 1 | 4 days |
| Starter | 1512 MB | 4 GB | 150% | 1 | 2 | 2 | 30 days |
| Pro | 2 GB | 8 GB | 200% | 2 | 3 | 3 | 30 days |
| Advanced | 4 GB | 16 GB | 300% | 5 | 5 | 5 | 30 days |
| Expert | 8 GB | 32 GB | 500% | 10 | 10 | 10 | 30 days |

## Security & production notes

BotHive executes user-supplied code. The included supervisor is suitable for a demo, a trusted community, or a single-tenant box — **not** for hostile multi-tenant production without stronger isolation. Before exposing it publicly:

- Run each hosted bot inside a container, VM, or at minimum a dedicated unprivileged user with cgroups/seccomp.
- Terminate TLS in front of the panel and set `BOTHIVE_SECRET_KEY`.
- Replace the seeded accounts and disable self-registration if needed.
- Keep `data/` out of version control (already gitignored).

SFTP is intentionally not implemented; the web file manager covers the same workflows and the filesystem API can be scripted.

## Resetting

Stop the panel and delete `data/`. The next start recreates the schema and demo data.

## License

MIT.
