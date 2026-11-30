"""Outcome labels for research mode (planned - not used by the live score).

Labels are measured only AFTER the assessment time t, so they never leak into features.
Window: 7 days after t, and a token counts as "dead" after 72 hours with no trades.

These definitions are the plan for the first labelled dataset; see docs/design.md.
"""

from enum import Enum


class Outcome(str, Enum):
    RUG_LIQUIDITY = "rug_liquidity"  # creator-linked wallet removes >= 90% of liquidity at a profit
    RUG_DUMP = "rug_dump"  # creator/insider wallets sell most of their supply into the pool, price falls >= 90%
    RUG_FREEZE = "rug_freeze"  # freeze authority (or a Token-2022 extension) used against holders
    DIED = "died"  # activity stopped but no insider extraction - most memecoins end like this
    ALIVE = "alive"  # still trading at the end of the window


# DIED is kept separate from the rug classes on purpose: almost every new token dies,
# so merging DIED into "rug" would just teach a model to recognise memecoins.
RUG_OUTCOMES = {Outcome.RUG_LIQUIDITY, Outcome.RUG_DUMP, Outcome.RUG_FREEZE}
