import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DUNGEON_FIELD_LIMITS = {
    "id": 100,
    "name": 100,
    # A 19-digit event id and two 19-digit key levels use 63 other characters
    # in an upcoming embed field name, leaving 193 of Discord's 256-character cap.
    "short_name": 193,
}


@dataclass(frozen=True, slots=True)
class Dungeon:
    id: str
    name: str
    short_name: str


@dataclass(frozen=True, slots=True)
class Config:
    discord_token: str
    guild_id: int
    event_channel_id: int
    timezone: ZoneInfo
    manager_role_ids: tuple[int, ...]
    dungeons: tuple[Dungeon, ...]
    key_levels: tuple[int, ...]
    database_path: Path

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> "Config":
        values = os.environ if environment is None else environment
        token = values.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise RuntimeError("DISCORD_TOKEN must be set")

        config_path = Path(values.get("AEGIS_CONFIG_PATH", "config/bot.json"))
        database_path = Path(values.get("AEGIS_DATABASE_PATH", "data/aegis.db"))
        try:
            decoded: object = json.loads(config_path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise RuntimeError(
                f"Configuration file not found: {config_path}"
            ) from error
        except json.JSONDecodeError as error:
            raise RuntimeError(f"Invalid JSON in {config_path}: {error}") from error

        if not isinstance(decoded, dict):
            raise RuntimeError("Configuration root must be a JSON object")
        raw = cast(dict[str, object], decoded)

        guild_id = _positive_int(raw, "guild_id")
        channel_id = _positive_int(raw, "event_channel_id")
        timezone_name = raw.get("timezone")
        if not isinstance(timezone_name, str) or not timezone_name.strip():
            raise RuntimeError("timezone must be a non-empty IANA timezone name")
        try:
            timezone = ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as error:
            raise RuntimeError(f"Unknown timezone: {timezone_name}") from error

        role_values = raw.get("manager_role_ids", [])
        if not isinstance(role_values, list):
            raise RuntimeError("manager_role_ids must be an array")
        role_values = cast(list[object], role_values)
        manager_role_ids = tuple(
            _id_value(value, "manager_role_ids") for value in role_values
        )

        dungeon_values = raw.get("dungeons")
        if not isinstance(dungeon_values, list) or not dungeon_values:
            raise RuntimeError("dungeons must be a non-empty array")
        dungeon_values = cast(list[object], dungeon_values)
        if len(dungeon_values) > 25:
            raise RuntimeError("dungeons cannot contain more than 25 entries")
        dungeons = tuple(_dungeon(value) for value in dungeon_values)
        dungeon_ids = [dungeon.id for dungeon in dungeons]
        if len(set(dungeon_ids)) != len(dungeon_ids):
            raise RuntimeError("dungeon ids must be unique")

        key_values = raw.get("key_levels")
        if not isinstance(key_values, list) or not key_values:
            raise RuntimeError("key_levels must be a non-empty array")
        key_values = cast(list[object], key_values)
        if len(key_values) > 25:
            raise RuntimeError("key_levels cannot contain more than 25 entries")
        key_levels = tuple(
            sorted({_id_value(value, "key_levels") for value in key_values})
        )
        if len(key_levels) != len(key_values):
            raise RuntimeError("key_levels must be unique")

        return cls(
            discord_token=token,
            guild_id=guild_id,
            event_channel_id=channel_id,
            timezone=timezone,
            manager_role_ids=manager_role_ids,
            dungeons=dungeons,
            key_levels=key_levels,
            database_path=database_path,
        )


def _positive_int(raw: dict[str, object], key: str) -> int:
    return _id_value(raw.get(key), key)


def _id_value(value: object, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RuntimeError(f"{key} must contain positive integers")
    return value


def _dungeon(value: object) -> Dungeon:
    if not isinstance(value, dict):
        raise RuntimeError("each dungeon must be an object")
    dungeon = cast(dict[str, object], value)
    fields: list[str] = []
    for key, limit in _DUNGEON_FIELD_LIMITS.items():
        field = dungeon.get(key)
        if not isinstance(field, str) or not field.strip():
            raise RuntimeError(f"dungeon {key} must be a non-empty string")
        normalized = field.strip()
        if len(normalized) > limit:
            raise RuntimeError(
                f"dungeon {key} cannot contain more than {limit} characters"
            )
        fields.append(normalized)
    return Dungeon(*fields)
