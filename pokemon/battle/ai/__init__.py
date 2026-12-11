"""Boss battle AI.

Public API (unchanged from the old single-file ``ai`` module): ``choose_next_actions`` / ``choose_actions`` /
``choose_replacements``.  New: pass an :class:`AIProfile` (goodness + personality) or set ``engine.ai_profile``.
"""
from .legacy import expected_damage, move_score, replacement_score  # noqa: F401  (kept for backwards compatibility)
from .policy import (Decision, choose_actions, choose_next_actions, choose_replacements, decide,  # noqa: F401
                     decide_replacement)
from .profile import (AIProfile, DEFAULT_PROFILE, PRESETS, Personality, TRAIT_HELP, TRAITS,  # noqa: F401
                      parse_personality, pick_by_goodness, random_personality)
