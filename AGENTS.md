# Repository Guide

## Toolchain

- Develop against Python 3.12 and manage dependencies with `uv`; install all groups with `uv sync --all-groups`.
- This is one `src/`-layout package. `aegis-bot` and `python -m aegis_mythic_plus_dbot` both enter through `aegis_mythic_plus_dbot.bot:main`.

## Verification

- Run checks in the documented order:
  1. `uv run ruff format --check .`
  2. `uv run ruff check .`
  3. `uv run pyright`
  4. `uv run pytest`
- Run a focused test with `uv run pytest tests/test_database.py::test_concurrent_signups_do_not_overfill_role` or replace the path/node as needed.
- Every pytest invocation collects branch coverage for `aegis_mythic_plus_dbot`; async tests run automatically without an asyncio marker.
- Pyright is strict over both `src` and `tests`. Ruff uses an 88-character line length and the rules configured in `pyproject.toml`.

## Runtime Boundaries

- `config.py` owns environment/JSON validation; `database.py` owns the embedded SQLite schema and persistence; `services/events.py` parses guild-local input; `cogs/lfm.py` owns Discord commands, UI, authorization, publishing, and lifecycle processing.
- The application reads `os.environ` directly and does not load `.env`. Local startup requires `DISCORD_TOKEN`; `AEGIS_CONFIG_PATH` and `AEGIS_DATABASE_PATH` default to working-directory-relative `config/bot.json` and `data/aegis.db`.
- Never expose or edit the workspace's `.env` or `config/bot.json`. Use `.env.example` and `config/bot.example.json` as templates.
- Dungeon IDs are persisted in events and must remain stable. Discord select menus cap configured dungeons and key levels at 25 each.

## Database And Discord

- There is no migration framework: schema creation and version initialization are embedded in `database.py`. Treat schema changes as persistent-data changes and add an explicit upgrade path rather than relying only on `CREATE TABLE IF NOT EXISTS`.
- Signup capacity and waitlist promotion depend on the per-process write lock plus `BEGIN IMMEDIATE`; preserve that transaction boundary when changing signup writes.
- Datetimes are stored as UTC ISO-8601 strings. User-entered event times are interpreted in the configured guild timezone and may be at most 14 days ahead.
- Persistent signup buttons require stable custom IDs and registration of `SignupView` during `setup_hook`; application commands are synchronized directly to the configured guild.
- Unit tests use temporary SQLite databases and synthetic config, so they do not require Discord credentials, network access, or a running service.

## Containers

- Docker excludes `config/` from the image and Compose mounts it read-only. Database state lives in the `aegis-data` volume at `/data/aegis.db`; do not use `docker compose down --volumes` unless deleting persisted events is intended.
