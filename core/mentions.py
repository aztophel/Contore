# TODO: move this into core.text
from __future__ import annotations

CMD_IDS: dict[str, int] = {}


def register_synced_commands(commands) -> None:
    for c in commands:
        CMD_IDS[c.name] = c.id


def cmd_mention(qualified_name: str) -> str:
    top_level = qualified_name.split(" ", 1)[0]
    cmd_id = CMD_IDS.get(top_level)
    return f"</{qualified_name}:{cmd_id}>" if cmd_id else f"`/{qualified_name}`"
