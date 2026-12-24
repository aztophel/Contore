from __future__ import annotations

from discord import AllowedMentions, Embed, Interaction, User, app_commands

from core import i18n
from core.text import cmd_mention
from core.views import Yes

from pokemon.commands import repository, transfer
from pokemon.commands.display import item_display, pokedisplay
from pokemon.commands.evolution import maybe_trigger_trade_evolution
from pokemon.commands.groups import pokemon_group
from pokemon.commands.milestones import check_and_notify_milestones
from pokemon.commands.resolve import resolve_owned_pokemon, respond
from pokemon.dex.items_repo import MEGA_STONES
from pokemon.dex.species import get_default_repository as get_species_repo
from pokemon.ui.battle_registry import ACTIVE_BATTLES


@pokemon_group.command(name="trade", description="Offer one of your Pokémon in exchange for one of theirs")
@app_commands.describe(your_pokemon="Pokémon ID, nickname, or species name", their_pokemon_id="Pokémon ID")
async def pokemon_trade(ctx: Interaction, user: User, your_pokemon: str, their_pokemon_id: int):
    lang = await i18n.get_user_language(ctx.user.id)
    if ctx.user.id in ACTIVE_BATTLES:
        await respond(ctx, i18n.tr(lang, "pokemon.trading.in_battle"), ephemeral=True)
        return
    if user.id == ctx.user.id:
        owner_hint = ""
        other = await repository.get_pokemon(their_pokemon_id)
        if other and other["owner_id"] != ctx.user.id:
            owner_hint = i18n.sentence_separator(lang) + i18n.tr(lang, "pokemon.trading.owner_hint", their_pokemon_id=their_pokemon_id, owner_id=other['owner_id'])
        await respond(ctx, i18n.tr(lang, "pokemon.trading.self_trade", owner_hint=owner_hint), ephemeral=True, allowed_mentions=AllowedMentions.none())
        return

    if not await repository.has_starter(ctx.user.id):
        await respond(ctx,
            i18n.tr(lang, "pokemon.trading.not_started", command=cmd_mention('pokemon starter')),
            ephemeral=True
        )
        return
    if not await repository.has_starter(user.id):
        await respond(ctx,
            i18n.tr(lang, "pokemon.trading.partner_not_started", user_mention=user.mention, command=cmd_mention('pokemon starter')), ephemeral=True
        )
        return

    mine = await resolve_owned_pokemon(ctx, your_pokemon)
    if not mine or mine["owner_id"] != ctx.user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.trading.no_match", your_pokemon=your_pokemon), ephemeral=True)
        return
    your_pokemon_id = mine["id"]

    theirs = await repository.get_pokemon(their_pokemon_id)
    if not theirs or theirs["owner_id"] != user.id:
        await respond(ctx, i18n.tr(lang, "pokemon.trading.not_theirs", user=user.display_name), ephemeral=True)
        return

    public = await i18n.get_public_language(ctx.guild_id, ctx.user.id)
    species_repo = get_species_repo()
    mine_sp = species_repo.get(mine["species_id"])
    theirs_sp = species_repo.get(theirs["species_id"])
    mine_name = mine_sp.name if mine_sp else "?"
    theirs_name = theirs_sp.name if theirs_sp else "?"

    embed = Embed(title=i18n.tr(public, "pokemon.trading.title"), color=0xF52754)
    embed.add_field(
        name=i18n.tr(public, "pokemon.trading.offers", user=ctx.user.display_name),
        value=f"{pokedisplay(mine)} ({mine_name}) \u200b · \u200b Lv.{mine['level']}"
    )
    embed.add_field(
        name=i18n.tr(public, "pokemon.trading.gives", user=user.display_name),
        value=f"{pokedisplay(theirs)} ({theirs_name}) \u200b · \u200b Lv.{theirs['level']}"
    )

    yes = Yes(
        lang=public,
        users=[user.id],
        confirm={"embed": Embed(description=i18n.tr(public, "pokemon.trading.accepted"), colour=0xFFD500)},
        deny={"embed": Embed(description=i18n.tr(public, "pokemon.trading.declined"), colour=0xFF0000)},
        allow_cancel=True, cancel_users=[ctx.user.id],
        cancel={"embed": Embed(colour=0x888888, description=i18n.tr(public, "pokemon.trading.retracted", user_mention=ctx.user.mention))},
        timeout=None
    )
    await respond(ctx, user.mention, embed=embed, view=yes, allowed_mentions=AllowedMentions(users=True))
    await yes.wait()
    if not yes.value:
        return

    mine = await repository.get_pokemon(your_pokemon_id)
    theirs = await repository.get_pokemon(their_pokemon_id)
    if not mine or mine["owner_id"] != ctx.user.id or not theirs or theirs["owner_id"] != user.id:
        await respond(ctx, i18n.tr(public, "pokemon.trading.invalid"))
        return

    if await repository.pokemon_is_gts_listed(your_pokemon_id) or await repository.pokemon_is_gts_listed(their_pokemon_id):
        await respond(ctx, i18n.tr(public, "pokemon.trading.invalid"))
        return
    if not await repository.swap_pokemon(your_pokemon_id, ctx.user.id, their_pokemon_id, user.id):
        await respond(ctx, i18n.tr(public, "pokemon.trading.invalid"))
        return

    base_friendship_mine = mine_sp.base_friendship if mine_sp else 70
    base_friendship_theirs = theirs_sp.base_friendship if theirs_sp else 70
    await transfer.apply_transfer_friendship(base_friendship_mine, your_pokemon_id, ctx.user.id, user.id)
    await transfer.apply_transfer_friendship(base_friendship_theirs, their_pokemon_id, user.id, ctx.user.id)

    dex1 = await repository.get_pokedex_seen(ctx.user.id)
    dex1.add(theirs["species_id"])
    await repository.set_pokedex_seen(ctx.user.id, dex1)
    dex2 = await repository.get_pokedex_seen(user.id)
    dex2.add(mine["species_id"])
    await repository.set_pokedex_seen(user.id, dex2)

    await check_and_notify_milestones(ctx.client, ctx.user.id, dex1)
    await check_and_notify_milestones(ctx.client, user.id, dex2)

    for pid, new_owner_id in ((your_pokemon_id, user.id), (their_pokemon_id, ctx.user.id)):
        p_check = await repository.get_pokemon(pid)
        if p_check and p_check.get("held_item") in MEGA_STONES:
            stone_name = p_check["held_item"]
            if await repository.has_item(new_owner_id, stone_name, exclude_pokemon_id=pid):
                await repository.set_held_item(pid, None)
                sp = species_repo.get(p_check["species_id"])
                await ctx.followup.send(i18n.tr(public, "pokemon.trading.stone_destroyed", item=item_display(stone_name), sp=sp.name if sp else '?'))

    await transfer.auto_add_received_to_team(user.id, your_pokemon_id)
    await transfer.auto_add_received_to_team(ctx.user.id, their_pokemon_id)

    generation = await repository.guild_generation(ctx.guild_id)
    await maybe_trigger_trade_evolution(ctx.client, your_pokemon_id, partner_species_id=theirs["species_id"], generation=generation)
    await maybe_trigger_trade_evolution(ctx.client, their_pokemon_id, partner_species_id=mine["species_id"], generation=generation)

    await ctx.channel.send(await i18n.t(ctx.user.id, "trading.complete", user=ctx.user.mention, partner=user.mention))


async def setup(bot) -> None:
    pass
