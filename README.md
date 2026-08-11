# Aegis Mythic Plus Discord Bot

A Python 3.12 and `discord.py` bot for organizing World of Warcraft Mythic+
groups in one configured guild. Events are published in one configured channel
and persisted in SQLite.

## Features

- Any guild member who can use `/lfm` can create an event
- Exact key levels or ranges, guild-local time input, and Discord-local display
- Persistent Tank, Healer, and DPS signup buttons
- One Tank, one Healer, three DPS, with ordered waitlists capped at 25 users
  per role
- Automatic waitlist promotion when a member leaves or changes role
- Event editing and cancellation by the creator, configured manager roles, or
  members with Discord's **Manage Server** permission
- Signups close at event start; events archive 12 hours later
- Events can be scheduled up to 14 days ahead

## Discord Setup

Create an application and bot in the Discord Developer Portal. Install it in the
guild with the `bot` and `applications.commands` scopes. Grant the bot these
permissions in the configured event channel:

- View Channel
- Send Messages
- Embed Links
- Read Message History

The bot enables only the non-privileged guilds intent. Leave **Message Content
Intent**, **Server Members Intent**, and **Presence Intent** disabled; the
command and button workflows use interactions and do not need that event data.

`/lfm` is synchronized directly to the configured guild at startup and normally
appears immediately. Discord command permission overrides can restrict who may
invoke it.

## Configuration

Create the runtime configuration and replace every sample Discord ID:

```bash
cp config/bot.example.json config/bot.json
```

The fields in `config/bot.json` are:

- `guild_id`: server in which `/lfm` is synchronized and accepted
- `event_channel_id`: text channel where event messages are published
- `timezone`: IANA timezone used to interpret wizard dates and times
- `manager_role_ids`: roles allowed to edit or cancel any upcoming event;
  creators and members with **Manage Server** can also manage events
- `dungeons`: selectable dungeons; `id` is persisted and must remain stable,
  `name` labels event posts, and `short_name` labels upcoming-event entries
- `key_levels`: unique positive levels accepted as exact values or range
  endpoints; ranges may include intermediate levels not listed here

Discord limits the dungeon select to 25 entries. The application also caps
`key_levels` at 25 configured entries, although key levels are entered as text.
The event wizard accepts `+10` or `+8-+10`, a future `DD.MM.YYYY` date, and a
24-hour `HH:MM` time no more than 14 days ahead.

`DISCORD_TOKEN` is required. `AEGIS_CONFIG_PATH` and `AEGIS_DATABASE_PATH`
default to `config/bot.json` and `data/aegis.db`, resolved from the process's
current working directory. The application reads the environment directly and
does not load `.env` files.

Do not commit `.env` or `config/bot.json`.

## Docker Deployment

Compose automatically reads the project-root `.env` for `${DISCORD_TOKEN}`
interpolation:

```bash
cp .env.example .env
docker compose build
docker compose up -d
docker compose logs -f bot
```

Compose passes the token to the container and sets the paths to
`/app/config/bot.json` and `/data/aegis.db`; the path values in `.env.example`
are therefore relevant only to direct local runs. `config/` is mounted read-only
and the `aegis-data` volume persists the database across container replacement.

Stop the bot with `docker compose down`. This preserves the named volume. Do not
use `docker compose down --volumes` unless persisted events should be deleted.
The health check verifies the process, application schema version, and SQLite
read/write locking; inspect it with `docker compose ps`.

### Backup And Restore

Create a consistent online backup, copy it to the repository root, and remove
the temporary volume copy:

```bash
docker compose exec bot sh -c 'rm -f /data/aegis-backup.db /data/aegis-backup.db-wal /data/aegis-backup.db-shm && sqlite3 /data/aegis.db ".timeout 5000" ".backup /data/aegis-backup.db"'
docker compose cp bot:/data/aegis-backup.db ./aegis-backup.db
docker compose exec bot rm -f /data/aegis-backup.db /data/aegis-backup.db-wal /data/aegis-backup.db-shm
```

Restore while the bot is stopped. The temporary Compose container validates the
backup, removes the old database and any WAL/SHM sidecars, and uses SQLite's
backup API to populate the named volume:

```bash
docker compose down
docker compose run --rm --no-deps -v "$PWD:/backup:ro" --entrypoint sh bot -c 'test "$(sqlite3 /backup/aegis-backup.db "PRAGMA integrity_check;")" = ok && rm -f /data/aegis.db /data/aegis.db-wal /data/aegis.db-shm && sqlite3 /backup/aegis-backup.db ".backup /data/aegis.db"'
docker compose up -d
docker compose ps
```

Keep database volumes on a local filesystem because network filesystems can
violate SQLite locking assumptions.

## Local Development

Use Python 3.12 and install exactly from the lockfile:

```bash
uv sync --all-groups --locked
cp config/bot.example.json config/bot.json
export DISCORD_TOKEN="your-token"
uv run aegis-bot
```

For direct runs, export `AEGIS_CONFIG_PATH` and `AEGIS_DATABASE_PATH` when
starting outside the repository root. `uv run python -m aegis_mythic_plus_dbot`
is equivalent to `uv run aegis-bot`.

Run the locked checks in order:

```bash
uv sync --all-groups --locked
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest
```

Runtime logs go to stdout and stderr. Invalid configuration or database startup
failures abort startup with an explanatory error.
