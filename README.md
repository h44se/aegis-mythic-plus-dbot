# Aegis Mythic Plus Discord Bot

A Python 3.12 and `discord.py` bot for organizing World of Warcraft Mythic+
groups. Events are published in one configured Discord channel and persisted in
SQLite.

## Features

- A private `/lfm` panel for creating, listing, editing, and cancelling events
- Exact key levels and key-level ranges
- Guild-timezone input with Discord-local timestamps
- Persistent Tank, Healer, and DPS signup buttons
- One Tank, one Healer, three DPS, and ordered per-role waitlists
- Automatic waitlist promotion when a member leaves or changes role
- Creator and configured manager-role event controls
- Signups close at event start; events archive 12 hours later
- Events can be scheduled up to 14 days ahead

## Discord Application

Create an application and bot in the Discord Developer Portal. Install it in the
guild with the `bot` and `applications.commands` scopes. The bot needs these
permissions in the configured event channel:

- View Channel
- Send Messages
- Embed Links
- Read Message History

The command is synchronized directly to the configured guild at startup, so it
normally appears immediately.

## Configuration

Copy the example and replace every sample Discord ID:

```bash
cp config/bot.example.json config/bot.json
```

`guild_id` identifies the Discord server. `event_channel_id` identifies the
only channel where event messages are published. Times entered in the wizard
use the configured IANA timezone, such as `Europe/Berlin`.

Dungeon IDs must be unique and stable because they are persisted in existing
events. Discord select menus limit both dungeons and configured key levels to 25
entries.

The token is a secret and is supplied separately:

```bash
cp .env.example .env
```

Do not commit `.env` or `config/bot.json`.

## Docker Deployment

The image contains Python 3.12, the application dependencies, and SQLite. It
runs as a non-root user with a read-only root filesystem. The database is stored
on the `aegis-data` named volume at `/data/aegis.db`; replacing or recreating the
container therefore does not remove events.

```bash
docker compose build
docker compose up -d
docker compose logs -f bot
```

Stop the bot gracefully with:

```bash
docker compose down
```

This preserves the named volume. Do not use `docker compose down --volumes`
unless the database should also be deleted.

The container health check confirms that the bot process is running and that
SQLite can read and acquire a write lock on the database. Inspect it with:

```bash
docker compose ps
```

### Database Backup

Use SQLite's online backup command rather than copying a live database file:

```bash
docker compose exec bot sqlite3 /data/aegis.db ".backup '/data/aegis-backup.db'"
docker compose cp bot:/data/aegis-backup.db ./aegis-backup.db
```

To restore, stop the container, replace `/data/aegis.db` in the volume with the
backup, and start the container again. Keep a backup before upgrading the bot.
SQLite database volumes should be local; network filesystems can violate its
file-locking assumptions.

## Local Development

Install Python and dependencies:

```bash
uv sync --all-groups
cp config/bot.example.json config/bot.json
export DISCORD_TOKEN="your-token"
uv run aegis-bot
```

Alternatively:

```bash
uv run python -m aegis_mythic_plus_dbot
```

Run all checks:

```bash
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest
```

Runtime logs are written to stdout and stderr. Configuration and database
failures abort startup with an explanatory error.
