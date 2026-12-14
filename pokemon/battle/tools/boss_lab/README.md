# Boss lab

A headless harness for calibrating the boss battler AI (`pokemon/battle/ai/`). It builds real `BattleEngine`
battles with no Discord client or database, generates balanced team pairs, and lets a human fight the boss from a
terminal.

## The calibration loop

A **round** = three battles, each with its own brand-new (AI team, player team) pair. A round is **satisfactory
only if the boss wins all three**. Every time the AI is changed, start a new round: it always gets three new pairs.

```bash
python -m pokemon.battle.tools.boss_lab round new                 # 3 new verified-fair pairs (takes a few minutes: see below)
python -m pokemon.battle.tools.boss_lab show 1                    # your team in full, boss team preview
python -m pokemon.battle.tools.boss_lab state 1                   # position + numbered options
python -m pokemon.battle.tools.boss_lab act 1 3                   # play option 3 in battle 1  (also: act 1 move earthquake / switch Skarmory)
python -m pokemon.battle.tools.boss_lab play 1                    # or play interactively in one process
python -m pokemon.battle.tools.boss_lab round status              # results and VERDICT
python -m pokemon.battle.tools.boss_lab analyze 1                 # after the battle: what the boss was thinking each turn
```

Options for `round new`: `--goodness 0..1` (default 1.0), `--personality <preset|random|traits>` (default `random`,
rolled once per battle), `--seed N`, `--no-verify` (skip the fairness check, much faster).

Battles are saved as action logs under `.boss_lab/` (override with `BOSS_LAB_DIR`) and replayed deterministically, so you
can stop and resume at any time and every command is a fresh process.

### How pairs are built
* Teams come from ~95 curated, **validated** sets (`sets.py`: species, ability, item and moves are checked against the
  bot's own data and the engine's implemented items) arranged by role templates (balance, offense, stall, weather...).
* A pair never shares a species and its two teams' base-stat totals are within 3.5%.
* **Fairness check:** each candidate pair is played AI-vs-AI in both seat orders; it is only used if the two teams
  split the games (neither team wins regardless of seat) and the games don't stall past 60 turns. A boss that loses a
  lopsided pair says nothing about the AI, so lopsided pairs are never served.

## AI configuration: goodness and personality

Both are stored per boss (`pokemon_boss_configs.ai_goodness`, `.ai_personality`) and set with `/pokeboss set`
(`goodness`, `personality` options) or `/pokeboss ai <user> [goodness] [personality]` (omit both to view).

**Goodness** (0.0 - 1.0): 1.0 = always its best move (exact argmax of its search values); 0.5 = uniformly random legal
move; 0.0 = always its worst move. In between it samples from softmax(beta * value) with
`beta = 4 * tan(pi * (goodness - 0.5))`, so quality rises smoothly and monotonically. Applies to move choice, voluntary
switches and forced replacements alike.

**Personality**: ten 0..1 traits (0.5 = neutral) that change what the boss values and how it plays:
`aggression, caution, switchiness, setup, status, hazards, risk, unpredictability, foresight, read`.
Use a preset (`balanced, aggressive, hyper-offense, defensive, stall, tactician, gambler, trickster, sweeper`),
`random` (or `random:<preset>`; rolled fresh each fight so the same boss varies), explicit traits
(`aggression=0.8,caution=0.2`), or a preset plus overrides (`tactician risk=0.9`). A small per-turn "mood" jitter also
nudges every trait so even a fixed personality isn't rote. `python -m pokemon.battle.tools.boss_lab.personality_report` prints a
behavioural fingerprint of each preset.

## How the AI plays
Each turn it snapshots the live engine into a lightweight model (damage formula mirrors the engine; ~99% agreement on
sampled hits) and runs depth-limited **simultaneous-move expectiminimax**: every turn is a zero-sum matrix game over
both sides' moves *and switches*, solved exactly (LP). Hit/miss, KO-or-not and big secondary effects are branched;
hazards, screens, weather, recovery, setup, pivots, phazing, Protect, status, items and common abilities are modelled.
The equilibrium mix is blended with a humanlike prior (attack with the best move, switch out of bad matchups) so it
exploits predictable players while staying hedged. Forced replacements are chosen by lookahead too.

## Known limits (read before trusting a result)
* **Singles only.** Doubles fall back to the previous heuristic AI. Wild encounters also keep the old cheap AI.
* The boss reads the player's full moveset, item and ability (like in-game trainer AI); it does not guess hidden info.
* The model approximates exotic moves/abilities (two-turn moves, Counter-style moves, Mega Evolution is ignored).
* The AI does not value PP, so very long stall games can burn it.
* Search is CPU-bound (~0.3-1.5 s/turn); the bot runs it in a worker thread so the event loop stays free.
