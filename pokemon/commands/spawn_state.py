from __future__ import annotations

from core import i18n

active_spawns: dict[tuple[int, int], dict] = {}


async def update_wild_spawn_embed(channel_id: int | None, message_id: int | None, spawn: dict, outcome_key: str) -> None:
    spawn["claimed"] = True
    spawn["in_battle"] = False
    if channel_id and active_spawns.get((channel_id, message_id)) is spawn:
        active_spawns.pop((channel_id, message_id), None)

    view = spawn.get("view")
    if not view or not view.message:
        return
    for item in view.children:
        item.disabled = True
    try:
        embed = view.message.embeds[0]
        embed.color = 0x888888
        embed.description = i18n.tr(view.lang, outcome_key)
        await view.message.edit(embed=embed, view=view, attachments=[])
    except Exception:
        pass
