import json
from pathlib import Path

import pytest

from aegis_mythic_plus_dbot.config import Config


def write_config(path: Path, **overrides: object) -> None:
    values: dict[str, object] = {
        "guild_id": 1,
        "event_channel_id": 2,
        "timezone": "Europe/Berlin",
        "manager_role_ids": [3],
        "dungeons": [{"id": "ara-kara", "name": "Ara-Kara", "short_name": "AK"}],
        "key_levels": [10, 2, 5],
    }
    values.update(overrides)
    path.write_text(json.dumps(values), encoding="utf-8")


def test_loads_configuration(tmp_path: Path) -> None:
    path = tmp_path / "bot.json"
    write_config(path)

    config = Config.from_environment(
        {
            "DISCORD_TOKEN": " test-token ",
            "AEGIS_CONFIG_PATH": str(path),
            "AEGIS_DATABASE_PATH": str(tmp_path / "aegis.db"),
        }
    )

    assert config.discord_token == "test-token"
    assert config.guild_id == 1
    assert config.event_channel_id == 2
    assert config.timezone.key == "Europe/Berlin"
    assert config.manager_role_ids == (3,)
    assert config.dungeons[0].id == "ara-kara"
    assert config.key_levels == (2, 5, 10)


@pytest.mark.parametrize("token", ["", "   "])
def test_rejects_missing_discord_token(token: str) -> None:
    with pytest.raises(RuntimeError, match="DISCORD_TOKEN must be set"):
        Config.from_environment({"DISCORD_TOKEN": token})


def test_rejects_unknown_timezone(tmp_path: Path) -> None:
    path = tmp_path / "bot.json"
    write_config(path, timezone="Middle/Earth")

    with pytest.raises(RuntimeError, match="Unknown timezone"):
        Config.from_environment(
            {"DISCORD_TOKEN": "token", "AEGIS_CONFIG_PATH": str(path)}
        )


@pytest.mark.parametrize(
    ("field", "limit"),
    [("id", 100), ("name", 100), ("short_name", 193)],
)
def test_accepts_dungeon_field_length_limit(
    tmp_path: Path, field: str, limit: int
) -> None:
    path = tmp_path / "bot.json"
    dungeon = {"id": "id", "name": "name", "short_name": "short"}
    dungeon[field] = "x" * limit
    write_config(path, dungeons=[dungeon])

    config = Config.from_environment(
        {"DISCORD_TOKEN": "token", "AEGIS_CONFIG_PATH": str(path)}
    )

    assert getattr(config.dungeons[0], field) == "x" * limit


@pytest.mark.parametrize(
    ("field", "limit"),
    [("id", 100), ("name", 100), ("short_name", 193)],
)
def test_rejects_dungeon_field_over_length_limit(
    tmp_path: Path, field: str, limit: int
) -> None:
    path = tmp_path / "bot.json"
    dungeon = {"id": "id", "name": "name", "short_name": "short"}
    dungeon[field] = "x" * (limit + 1)
    write_config(path, dungeons=[dungeon])

    with pytest.raises(RuntimeError, match=rf"dungeon {field}.*{limit}"):
        Config.from_environment(
            {"DISCORD_TOKEN": "token", "AEGIS_CONFIG_PATH": str(path)}
        )
