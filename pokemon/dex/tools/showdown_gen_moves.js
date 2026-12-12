#!/usr/bin/env node
// Dumps every move's battle-relevant fields, as each generation had them, from a *built* Pokemon Showdown
// checkout (`node build` in the checkout first). Used by `pokedex_builder.py --showdown-gens`.
//
//   node pokemon/dex/tools/showdown_gen_moves.js /path/to/pokemon-showdown > gen_moves.json
//
// Output: {"1": {"<Move Name>": {...}}, ..., "9": {...}}; fields are Showdown's, lightly normalized.
const path = require('path');
const root = path.resolve(process.argv[2] || 'pokemon-showdown');
const {Dex} = require(path.join(root, 'dist', 'sim', 'dex')); // the Dex alone: no simulator deps needed

const FLAGS = ['contact', 'sound', 'bullet', 'punch', 'bite', 'pulse', 'powder', 'dance', 'recharge', 'slicing',
	'wind', 'bypasssub', 'protect', 'charge', 'heal', 'reflectable', 'snatch', 'mirror', 'gravity', 'defrost'];

function secondaryOf(m) {
	const s = m.secondaries || (m.secondary ? [m.secondary] : []);
	return s.map(x => ({chance: x.chance ?? 100, status: x.status, volatileStatus: x.volatileStatus,
		boosts: x.boosts, self: x.self && x.self.boosts ? {boosts: x.self.boosts} : undefined}));
}

const out = {};
for (let gen = 1; gen <= 9; gen++) {
	const dex = Dex.mod('gen' + gen);
	const moves = {};
	for (const m of dex.moves.all()) {
		if (m.isNonstandard && m.isNonstandard !== 'Unobtainable') continue; // not in this generation
		if (m.isZ || m.isMax) continue;
		moves[m.name] = {
			type: m.type, category: m.category, basePower: m.basePower, accuracy: m.accuracy, pp: m.pp,
			priority: m.priority, target: m.target, critRatio: m.critRatio || 1, multihit: m.multihit,
			drain: m.drain, recoil: m.recoil, heal: m.heal, status: m.status, volatileStatus: m.volatileStatus,
			boosts: m.boosts, selfBoost: m.selfBoost && m.selfBoost.boosts, selfBoosts: m.self && m.self.boosts,
			secondaries: secondaryOf(m), ohko: !!m.ohko, damage: m.damage,
			flags: FLAGS.filter(f => m.flags[f]),
			zMove: m.zMove, maxMove: m.maxMove, thawsTarget: !!m.thawsTarget,
		};
	}
	out[gen] = moves;
}
process.stdout.write(JSON.stringify(out));
