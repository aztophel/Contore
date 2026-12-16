from __future__ import annotations

import asyncio
import random

from discord import Activity, ActivityType, ButtonStyle, Embed, Interaction, SelectOption, app_commands
from discord.app_commands import allowed_contexts
from discord.ext import commands
from discord.ui import Button, Select, View

from core import i18n
from core.text import cmd_mention


def _paginate_help_sections(category_title: str, category_summary: str, sections: list[tuple[str, str]],
                            lang: str = i18n.DEFAULT_LANGUAGE) -> list[Embed]:
    embeds: list[Embed] = []
    current = Embed(title=category_title, description=category_summary, color=0x2C2F33)
    current_len = len(category_title) + len(category_summary)
    for heading, body in sections:
        body = body.strip()
        chunks = [body[i:i + 1000] for i in range(0, len(body), 1000)] or [""]
        for i, chunk in enumerate(chunks):
            field_name = heading if i == 0 else i18n.tr(lang, "help.continued", heading=heading)
            field_len = len(field_name) + len(chunk)
            if len(current.fields) >= 24 or current_len + field_len > 5500:
                embeds.append(current)
                current = Embed(title=category_title, color=0x2C2F33)
                current_len = len(category_title)
            current.add_field(name=field_name, value=chunk or "\u200b", inline=False)
            current_len += field_len
    embeds.append(current)
    for i, e in enumerate(embeds):
        e.set_footer(text=i18n.tr(lang, "help.page", page=i + 1, pages=len(embeds)))
    return embeds


HELP_DOCS: dict[str, dict] | None = None

_HELP_COMMANDS = (
    "achievement addcondition",
    "achievement create",
    "achievement grant",
    "achievement scan",
    "achievement schema",
    "achievement setcondition",
    "achievement xpreward",
    "adopt",
    "auto role",
    "botprofile avatar",
    "botprofile banner",
    "botprofile view",
    "date role",
    "disown",
    "divorce",
    "family tree",
    "haiku toggle",
    "language",
    "leave embed",
    "leave message",
    "leave variables",
    "level admin arcanesync",
    "level admin setxp",
    "level admin transferxp",
    "level config levelup",
    "level leaderboard",
    "level reward add",
    "makeparent",
    "marry",
    "message delete",
    "message list",
    "message role",
    "migrate",
    "nitro toggle",
    "proxy autoproxy",
    "proxy create",
    "proxy nick",
    "rank",
    "restriction mode",
    "restriction set",
    "runaway",
    "tag add",
    "tag config",
    "tag embed",
    "tag get",
    "tag list",
    "tag trigger",
    "title",
    "xp config formula",
)

_HELP_TOPICS: dict[str, tuple[str, ...]] = {
    "levelling": ("xp_sources", "ranks_and_leaderboards", "level_up_behavior", "custom_level_formulas", "admin_tools",),
    "achievements": ("manual_vs_automated", "conditions", "custom_metrics_for_other_systems", "secrets_rewards_and_upkeep",),
    "family": ("relationships", "restrictions", "viewing_the_tree",),
    "proxies": ("creating_a_proxy", "per_server_nicknames", "autoproxy",),
    "tags": ("basic_tags", "rich_embed_tags", "triggers", "moderation",),
    "server_setup": ("your_language", "server_profile", "automatic_roles", "leave_messages", "haiku_detection_and_fake_nitro", "moving_to_a_new_server",),
}

_HELP_ORDER = ("pokemon_basics", "pokemon_battling", "pokemon_breeding", "pokemon_growth", "pokemon_economy",
               "levelling", "achievements", "family", "proxies", "social", "tags", "server_setup")


def _help_doc(key: str, lang: str) -> dict:
    topic = _HELP_TOPICS.get(key)
    if topic is None:
        return HELP_DOCS[key]
    mentions = {"cmd_" + name.replace(" ", "_"): cmd_mention(name) for name in _HELP_COMMANDS}
    return {
        "title": i18n.tr(lang, f"help.{key}.title"),
        "summary": i18n.tr(lang, f"help.{key}.summary"),
        "sections": [(i18n.tr(lang, f"help.{key}.{sid}.heading"), i18n.tr(lang, f"help.{key}.{sid}.body", **mentions)) for sid in topic],
    }


def _setup_help_docs():
    global HELP_DOCS
    HELP_DOCS = {
    "pokemon_basics": {
        "title": "Pokémon: Getting Started",
        "summary": "Starters, wild spawns, catching, and the Pokédex.",
        "sections": [
            ("Starting out", (
                f"Run {cmd_mention('pokemon starter')} once to pick a starter from any of the six "
                "generations available. You'll get it at level 5 along with 8 Poké Balls, 5 Potions, "
                "3 Revives, and 1,500 Pokedollars to get moving. This can only be done once per user. "
                "If you release your very last Pokémon later, that starting kit (minus the Pokémon "
                "itself) is automatically deducted back from you.")),
            ("Wild spawns", (
                "If a server has spawning enabled, Pokémon appear as their own message with a silhouette "
                "and a Battle! button after enough activity has passed. An admin may control how often this "
                f"happens with {cmd_mention('pokemon config rate')} (a minimum message count between spawns "
                "plus a per-message chance once that threshold is hit), which channel spawns are sent "
                f"to via {cmd_mention('pokemon config channel')}, and whether spawning is even on at all via "
                f"{cmd_mention('pokemon config enable')}. Spawns expire after an hour if nobody engages.")),
            ("Fighting and catching", (
                "Pressing Battle! starts a normal encounter against your active team. Once the wild Pokémon "
                "is weak (or asleep, frozen, etc.) throw a ball from the in-battle Bag menu. Better balls, "
                "lower HP, and status conditions all raise your odds, and some balls have situational bonuses "
                "(Net Ball vs Water/Bug, Dusk Ball at night, Quick Ball on the first turn, and so on). Master "
                f"Balls always work. Use {cmd_mention('pokemon cr')} to get an exact catch percentage for a "
                "specific species/ball/HP/status combination before you commit a rare ball to it.")),
            ("Catch progression", (
                "Critical captures (a single, near-guaranteed shake instead of the usual four checks) unlock and "
                "get more likely as your Pokédex grows (thresholds at 30, 150, 300, 450, and 600 species "
                "seen). Hitting certain Pokédex ranges also pays out a one-time cash and item reward; check "
                f"{cmd_mention('pokedex')} for your progress toward each milestone.")),
            ("Hunting", (
                f"{cmd_mention('pokemon hunt')} skips the passive spawn wait and starts an encounter directly, "
                "optionally biased toward a habitat (forest, ocean, cave, and so on) that shifts which types "
                "show up. It has a one-hour cooldown, but that shortens automatically if you demolish the "
                "wild Pokémon fast; beating it in a single hit drops the cooldown to 40 minutes, two hits to "
                f"50. Toggle a DM reminder for when it's ready with {cmd_mention('pokemon profile notifications')}.")),
        ],
    },
    "pokemon_battling": {
        "title": "Pokeéon: Battling",
        "summary": "Duels, formats, the in-battle menu, and fighting Contore.",
        "sections": [
            ("Starting a duel", (
                f"{cmd_mention('pokemon duel')} challenges another trainer. Formats are Singles (1v1), "
                "Doubles (you and your opponent each field 2 Pokémon), and Doubles 2v2 (four separate "
                "trainers, two per side, set your_partner and opponent_partner for this one). Set practice "
                "to true to spar without HP loss, PP loss, or money changing hands; useful for testing a "
                "team without burning resources, or for mere spars.")),
            ("The in-battle menu", (
                "Fight opens your active Pokémon's moveset (locked moves like charging attacks, Choice-item "
                "locks, and Encore are handled automatically and shown pre-selected). Bag lets you use held "
                "items, healing items, or throw a ball at a wild Pokémon. Switch swaps to a benched party "
                "member, unless something's actively trapping you. Run/Forfeit ends the encounter. Running "
                "from a wild Pokémon isn't guaranteed if it out-speeds you or has a trapping ability.")),
            ("Mechanics coverage", (
                "The battle engine models most of what you'd expect from the actual games through Gen VI: "
                "weather, terrain, entry hazards, screens, abilities (including ability-suppression and "
                "Mold Breaker interactions), held item effects, status conditions, and stat stages. Mega "
                "Evolution needs a Mega Ring in your bag plus the correct stone held by that specific "
                "Pokémon (Rayquaza is the one exception; it just needs to know Dragon Ascent).")),
            ("Fighting Contore", (
                "You may challenge Contore itself the same way you'd challenge a trainer. "
                "Note that Contore may or may not play by the same rules you yourself are beholden to. "
                "Expect an unfair fight.")),
            ("Rewards", (
                "Winning a real duel pays out a cut of the loser's wallet (bigger cut for lower-net-worth "
                "opponents so grinding someone into the ground has diminishing returns); losing costs you "
                "the same amount. Wild encounters instead pay a rarity/level-scaled bounty and Exp. for your "
                "team on a win, and nothing at all on a loss or flee.")),
        ],
    },
    "pokemon_breeding": {
        "title": "Pokémon: Breeding & Eggs",
        "summary": "Egg groups, inheritance rules, and hatching.",
        "sections": [
            ("Compatibility", (
                f"{cmd_mention('pokemon breed')} takes two Pokémon. The second can be your own or, by ID "
                "number, another trainer's (which requires their confirmation). They need to share an egg "
                "group and be opposite genders, unless one of them is Ditto, which can pair with almost "
                "anything with a gender. Undiscovered-group Pokémon can't breed at all.")),
            ("Cost and cooldown", (
                "Breeding costs money scaled to the resulting egg's species rarity, charged up front. Each "
                "parent then needs 6 hours of rest before it can breed again. This cooldown applies per-Pokémon, not "
                "per-trainer, so you can run multiple pairs in parallel with different individuals. You may"
                f"toggle a breeding-ready notification with {cmd_mention('pokemon profile notifications')}, so that"
                "you know when your Pokémon are ready to breed again.")),
            ("What gets inherited", (
                "3 of the egg's 6 IVs are inherited from the parents at random (5 instead of 3 if either "
                "parent holds a Destiny Knot); a parent holding a Power item guarantees its own value for "
                "that one specific stat, consuming one of those inherited slots. Nature passes down if a "
                "parent holds an Everstone. Ability inheritance favors the mother's (or the non-Ditto "
                "parent's) ability with reasonably high odds, scaled down for hidden abilities. The egg "
                "hatches holding the mother's Poké Ball type, with a few ball types that can't be passed "
                "down at all. Move inheritance pulls in anything either parent currently knows that the "
                "baby's species can also legally learn.")),
            ("Hatching", (
                "Hatch time is derived from the species' real hatch-cycle count and is usually somewhere "
                "between 6 and 40-ish hours depending on rarity. Check outstanding eggs with "
                f"{cmd_mention('pokemon profile eggs')}.")),
        ],
    },
    "pokemon_growth": {
        "title": "Pokémon: Stats, EVs, and Evolution",
        "summary": "IVs, EVs, move relearning, and how evolution triggers work.",
        "sections": [
            ("IVs and EVs", (
                "Every Pokémon has 6 IVs (0-31 each, rolled on catch/hatch and fixed for its lifetime unless "
                "you spend an IV Booster or Perfect IV Serum) and 6 EVs (0-255 per stat, 510 total, earned "
                "automatically from wild battle wins based on species). Vitamins raise a single EV stat "
                "directly (capped at 100 EVs from vitamins alone per stat); berries lower one. An EV "
                "Reorganizer lets you freely redistribute your current EV total across stats via a modal "
                "instead of grinding them back down one berry at a time.")),
            ("Move PP and relearning", (
                f"PP Up/PP Max permanently raise a specific move's max PP (capped at 3 PP Ups per move). "
                f"{cmd_mention('pokemon relearn')} lets a Pokémon relearn any level-up move it's since "
                "forgotten, replacing one of its current 4 if it's already full.")),
            ("Evolution", (
                "Evolutions trigger automatically and are always offered as a DM confirmation rather than "
                "happening silently. This covers level-up evolutions (with whatever extra conditions apply: "
                "happiness, time of day, a specific known move, relative Attack/Defense), item-triggered "
                "evolutions, and trade evolutions (which fire automatically once ownership actually changes "
                "hands, including for held-item trade evolutions). A Guise Charm held at evolution time locks "
                "the Pokémon's outward appearance to its pre-evolution look while keeping the new stats and "
                "movepool.")),
        ],
    },
    "pokemon_economy": {
        "title": "Pokémon: Shop, Items, Teams, and Trading",
        "summary": "The economy side: buying gear, managing your roster, and moving Pokémon between trainers.",
        "sections": [
            ("Shop and bag", (
                f"{cmd_mention('pokemon shop')} is organized by category (Poké Balls, Battle Items, Held "
                "Items, Evolution Items, Training Items, Mega Stones, TMs sorted by type, and a "
                "miscellaneous catch-all for form items and plates). TM prices are computed from the actual "
                f"move's power, accuracy, and secondary effects rather than being flat. {cmd_mention('pokemon bag')} "
                f"shows what you're carrying, and {cmd_mention('pokemon item give')} / {cmd_mention('pokemon item take')} "
                "manage what a specific Pokémon is holding.")),
            ("Team management", (
                f"Your active battle team (up to 6) is separate from your full collection. Manage it with "
                f"{cmd_mention('pokemon team view')}, add, remove, clear, and reorder. "
                f"{cmd_mention('pokemon team save')} and {cmd_mention('pokemon team load')} let you keep "
                "named presets for whatever reason you wish and swap between them instantly "
                f"instead of rebuilding by hand. {cmd_mention('pokemon moves')} reorders a Pokémon's moves, and "
                f"{cmd_mention('pokemon heal')} heals one from your bag: leave the item blank and it only uses "
                "items that won't overheal, or name an item to use it regardless.")),
            ("Giving and trading", (
                f"{cmd_mention('pokemon give')} hands a Pokémon to someone for free, with confirmation. "
                f"{cmd_mention('pokemon trade')} swaps two specific Pokémon between two trainers, also with "
                "confirmation on both sides. Either can trigger a trade evolution automatically. If the "
                "receiving trainer would end up holding a duplicate Mega Stone they can't legally have two "
                "of, the extra one is destroyed rather than silently vanishing into their bag.")),
            ("Global Trading System", (
                f"{cmd_mention('gts list')} puts one of your Pokémon up for a specified price. You may ask "
                "for a species, minimum IVs, a nature, an ability, a gender, shininess, money, or any "
                "combination. Contore verifies your ask is actually achievable before accepting it, and the "
                "listed Pokémon is pulled out of your team and collection listings until the listing is "
                f"cancelled or fulfilled. A Pokémon can't be used, traded, or bred while it's on the GTS. "
                f"{cmd_mention('gts addcondition')} adds another (OR) way to satisfy the listing, and "
                f"{cmd_mention('gts removecondition')} takes one back off by its number as shown in "
                f"{cmd_mention('gts mine')}. {cmd_mention('gts browse')} shows active listings and can be "
                "narrowed down by species, a minimum-IV string, nature, ability, gender, and shininess all "
                "at once, plus a `fulfillable_only` filter that only shows listings you can currently "
                f"satisfy with what's in your own collection and wallet. {cmd_mention('gts fulfill')} "
                "completes a trade with confirmation from the original lister and returns the Pokémon to "
                f"normal availability, and {cmd_mention('gts mine')} / {cmd_mention('gts cancel')} manage "
                "your own open listings. Cancelling returns the Pokémon to you immediately.")),
        ],
    },
    "social": {
        "title": "Birthdays, Quotes, and Games",
        "summary": "Birthday tracking, saved quotes, shipping, Truth or Dare, Would You Rather, and community submissions.",
        "sections": [
            ("Birthdays", (
                f"{cmd_mention('birthday set')} accepts either a full date or just month/day if you'd rather "
                f"not share your birth year. {cmd_mention('birthday role')} and {cmd_mention('birthday channel')} "
                "let an admin configure a role applied on the day and/or an announcement channel; /birthdays "
                "lists everyone's upcoming birthday in a server, soonest first.")),
            ("Quotes", (
                "Right-click (or long-press) any message and choose Quote to save it, attachments and all, "
                f"to your personal quotebook. {cmd_mention('quotes view')} supports sorting (by date, "
                "alphabetically, by account ID) and filtering (by date range, by author, or by server).")),
            ("Quote images", (
                "Reply to any message and mention me (for example `@Contore light sunset`) to turn it into a quote "
                f"image, or use the Make it a Quote message command or {cmd_mention('quote')} with a message link or "
                "custom text. The card comes with buttons and menus (theme, colours, font, bold, flip, brightness, "
                "contrast, saturation, blur, text size, portrait placement, size) that only you can use; "
                "`Set as default` remembers your style, and `Save to quotebook` files the original message in "
                f"{cmd_mention('quotes view')}.")),
            ("Shipping", (
                f"{cmd_mention('ship')} shows how well two people go together, as a percentage and a ship name made "
                "from both of their names. Pick one person to ship them with yourself (weirdo), or name a second "
                "person to ship two others. Two people who are very compatible with one another will get fancier "
                "and fancier cards.")),
            ("Truth or Dare and Would You Rather", (
                "The `Truth`, `Dare`, and `🎲` buttons pull from a shared question pool that avoids repeats within "
                "a channel until it's exhausted. Would You Rather renders as a live poll with vote bars that "
                "update in place, plus a `Next Question` button to keep a session going without re-running the "
                "command.")),
            ("Submitting your own questions", (
                f"{cmd_mention('submit truth')}, {cmd_mention('submit dare')}, and {cmd_mention('submit wyr')} "
                "send a proposed question to the mysterious old wizard at the top of the Tower Of Endless Solemnity And Infinite Contemplation for review before it enters the shared pool, with "
                "an option to mark it server-specific (for inside jokes) rather than global. You'll get a DM "
                "once it has been approved or denied.")),
        ],
    },
}

class HelpView(View):
    def __init__(self, user_id: int, lang: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(timeout=300)
        self.user_id = user_id
        self.lang = lang
        self.category: str | None = None
        self.pages: list[Embed] = []
        self.page_idx = 0
        self._build_menu()

    async def interaction_check(self, ctx: Interaction) -> bool:
        if ctx.user.id != self.user_id:
            await ctx.response.send_message(await i18n.t(ctx.user.id, "help.not_yours", command=cmd_mention("help")), ephemeral=True)
            return False
        return True

    def _build_menu(self):
        self.clear_items()
        options = []
        for key in _HELP_ORDER:
            doc = _help_doc(key, self.lang)
            options.append(SelectOption(label=doc["title"], value=key, description=doc["summary"][:100]))
        sel = Select(placeholder=i18n.tr(self.lang, "help.choose_topic"), options=options)
        sel.callback = self._on_category
        self.add_item(sel)
        if self.category:
            prev_btn = Button(label=i18n.tr(self.lang, "help.previous"), style=ButtonStyle.gray, disabled=self.page_idx <= 0)
            next_btn = Button(label=i18n.tr(self.lang, "help.next"), style=ButtonStyle.gray, disabled=self.page_idx >= len(self.pages) - 1)
            prev_btn.callback = self._prev
            next_btn.callback = self._next
            self.add_item(prev_btn)
            self.add_item(next_btn)

    async def _on_category(self, ctx: Interaction):
        self.category = ctx.data["values"][0]
        doc = _help_doc(self.category, self.lang)
        self.pages = _paginate_help_sections(doc["title"], doc["summary"], doc["sections"], self.lang)
        self.page_idx = 0
        self._build_menu()
        await ctx.response.edit_message(embed=self.pages[0], view=self)

    async def _prev(self, ctx: Interaction):
        self.page_idx = max(0, self.page_idx - 1)
        self._build_menu()
        await ctx.response.edit_message(embed=self.pages[self.page_idx], view=self)

    async def _next(self, ctx: Interaction):
        self.page_idx = min(len(self.pages) - 1, self.page_idx + 1)
        self._build_menu()
        await ctx.response.edit_message(embed=self.pages[self.page_idx], view=self)


async def change_status_periodically(bot: commands.Bot, statuses: list[str], status_update: tuple[int, int]):
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            await bot.change_presence(
                activity=Activity(name="custom", state=random.choice(statuses), type=ActivityType.custom))
        except Exception:
            pass
        await asyncio.sleep(random.randint(status_update[0], status_update[1]))


_STATUSES: list[str] = [
    # alfred
    "children are either angels or the spawn of satan",
    "i thought i was biting his ass",
    "omg a snack 🐀",
    "bros a lovecraftian horror that \"cannot be described with mere words\" 😭🙏😭",
    "now all i need is the weed",
    "she only likes fat 60 year olds",
    "grug night. don't let the bed grugs bite",
    "sybau",
    "i have a basement",
    "French porn is like the worst torture method there is",
    "sending 10 crates of lube rn",
    "average batman victim would be looking for gay help services",
    "mmmm ejaculine milk",
    "she's the sniggle at the funeral..",
    "tu coño es mi amor",
    "what if we brted in the Mariana trench..",
    "🍆👉🍑💦",
    "i like the heat daddy",
    "so now i am become brocken",
    "everyokem's a nice guy",
    "proud sperm buster",
    "scott. his ass hair's stench terrifies me.",
    "your ass looks 30 😒",
    "IT'S JERKING OFF",
    "39 buried. 0 found.",
    "you are fingering yourself",
    "sex toes",
    "bob Ross lookin at me after i draw the sex",
    "your dastardly dastard",
    "can i eat your pancreas & can i put my balls in ur jaw",
    "\"Gn (get naked)\" - pep 2024, chrmms eve/chrimms",
    "man crucified after teacher reads discord message to entire class",
    "sneaky self reac",
    "alrighty tighty lefty loosey like ur poosey",
    "thas 𝓯𝓻𝓮𝓪𝓴𝔂",
    "scrub me daddy",
    "the aliussy",

    # takito
    "my dad just farted in the shower",
    "Thats a huge cock",
    "Im gonna perk my tits up and spray my milk all over yall",
    "I opened my headphones and a fucking butterfly appeared outta nowhere",
    "wham bam shangalang",
    "My dad just farded and blamed it on the dawg",
    "I can imagine his asscheeks clapping as he runs away",
    "\"Questioning me\" is such an alpha male reason to mute someone",
    "You axtually suck poopoo ass",
    "Happi birthdayy alfyyy! TOP OF MORNINGG TOP OF MORNINGGG! I HOPE YOU GET A WOMAN THIS YEARRRR",
    "We need a sigma edit for Jack",
    "CHOOSE YOUR HOE ALREADY🗣🗣🗣🗣",
    "Audio Jungle.",
    "Myy demeentia is prgoersing",
    "\"I ONLY WANTED TO STAIN MY JEANS A LIL BROWN\"",
    "Wait since when are you in here",
    "I am appeased.",
    "Your mother",
    "IF YOU LOVE MY DICK SO MUCH JUST MARRY IT",
    "Im the child who got farted on their head",
    "What if we kissed in the mcdonalds..",
    "YOU CANT JUST IMPLODE YOUR BLOOD VESSELS WITH SUGAR",
    "My brain will do a 180 in my skull",
    "Hey girl, are you genshin? Cus id never play you",
    "WHY ARE THERE CONDOM ADS IN MY EARBUDS RN",
    "You bombaclat",
    "I thought you were an old grandma with no teeth",
    "slayyyyy💅💅",
    "UHUH, OF COURSE IF ITS ANAL",
    "My asshole burns. *insert trap music here*",
    "She be gettin sum robo BUSSY",

    # pepsito
    "Chat my mum keeps hitting me and thinks its funny ✌️ 🥹",
    "I AINT FROM ALABAMA",
    "Me gusta muchaches grande",
    "I will peg you boob",
    "The bus driver is such a fucking ragebaiter",
    "Im gonna call it Leon and smack it",
    "Dad...just dad to daughter..her tittiez kinda empty...",
    "WASPS ARE SURROUNDING ME",
    "Count your days Alfred",
    "\"PLEASE PLEASE JUST ONE TOE OKAY?!\" - probably lilly",
    "This fuckass server pmo so bad EVERY 5 minutes @everyone @everyone SHUT THE RUCK UP",
    "I dont think genderman liked that",
    "Im gonna be a good person and send r34 to people from UK to make them feel better",
    "Fuck you Leon get jumped",
    "No wonder hes a femboy",
    "GUYS LET ME OUT OF THE BRIG",
    "Let's just brt together",
    "@Alfred is the rainbow for the gayness",
    "We locked 2 of our classmates in the closet",
    "\"Dont fuck with me, youll only end up fucking yourself\" saying ahh",
    "What in the aids carrying disease is happening",
    "Trump x putin canon anywsy",
    "My sinuses are blowing up",
    "Fuck you discord",

    "you might have a new friend to play with in nine months",
    "i'm boutta commit bacon mumcher genocide",
    "im gonna goon",
    "i'm watching you 🫶",
    "my cat is currently sitting on my balls uncomfortably.",
    "I'll sleep with you baby boy",
    "ill just take a bit of your pp while i wait",
    "you will have to testicular torsion me if you want me to stop",
    "im on it babe",
    "maybe I'll be fatter after i eat u",
    "shut your pussy virgin femboy",
    "sedx",
    "when one hole closes, another opens",

    "MEEEEENSTRUAAAATEEE AAAAARGUHHHJ",
    "Ambattakaaaaaaaaaaam",
    "I give snacks to good girls",
    "Fuck, the pipe is leaking.",
    "Imma glorp the fuck out of you",
    "Im gonna have a shoegasm",
    "Literally suck every speck of my asshole rn",
    "Today alfy is freeuse guys, prepare your schlongs",
    "Ill always enjoy an energy snack consisting of a testicle or 2",
    "Can I eat your vulva",
    "Your genitals will explode at exactly 12:37 AM on the 9th of august, 2037",
    "(I had a shoegasm)",
    "𝘴𝘵𝘢𝘳𝘦𝘴 𝘪𝘯𝘵𝘰 𝘦𝘹𝘱𝘰𝘴𝘦𝘥 𝘵𝘩𝘳𝘰𝘢𝘵 𝘣𝘰𝘯𝘦 god thats sexy",
    "My uterus is gonna burst",
    "icame🗣‼️",
    "A POOP AND A CHOOCKLE",
    "Jarvis, annihilate this cunt",
    "She is technically breedable",
    "𝘶𝘯𝘻𝘪𝘱𝘴 𝘶𝘳𝘦𝘵𝘩𝘳𝘢",
    "We must sacrifice the fetus.",
    "Goodluck being buttfucked tomorrow",
    "Maybe checkmate but with only the mating",
    "Lilly has a feet addiction",
    "Finally, someone new to goon on",

    "Is this a reference to the limited edition all members dick size dildos",
    "I'm jerking off",
    "Some bdsm makes the day light",
    "im clearly the alpha daddy",
    "I have a bigger USB to shove into him",
    "Epstein I told you not to come back",
    "Nya..let daddy take care of this one, kitten.",
    "I'm going back into the womb and leaving the universe",
    "Im gonna go goon just to feel better",
    "where is lilly to suck that fart into her fart jar 🥀",
    "Did you abort my baby??",
    "You dipped my dih in soy sauce last night 🤤",
    "Yes ill leave ur ass alone and bite your dick js like alfy",
    "Can someone hold my hand while im shitting",
    "Im single and ready to pickle buckle up"
]


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._status_task: asyncio.Task | None = None

    async def cog_load(self):
        self._status_task = asyncio.create_task(change_status_periodically(self.bot, _STATUSES, (600, 3600)))

    async def cog_unload(self):
        if self._status_task:
            self._status_task.cancel()

    @app_commands.command(name="help", description="Browse Contore's full documentation")
    @allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def help_command(self, ctx: Interaction):
        if HELP_DOCS is None:
            _setup_help_docs()
        lang = await i18n.get_user_language(ctx.user.id)
        docs = [_help_doc(key, lang) for key in _HELP_ORDER]
        overview = Embed(
            title=i18n.tr(lang, "help.title"),
            description=(
                i18n.tr(lang, "help.intro") + "\n\n"
                + "\n\n".join(f"**{doc['title']}**\n{doc['summary']}" for doc in docs)
            ),
            color=0x2C2F33
        )
        await ctx.response.send_message(embed=overview, view=HelpView(ctx.user.id, lang), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(HelpCog(bot))