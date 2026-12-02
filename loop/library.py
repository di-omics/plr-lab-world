"""The made-up compound library: 8 cores x 96 side groups = 768 possible compounds.

A core is 1 row of the source plate and a side group is 1 column, the way a matrix library is
laid out. Each side group has 2 descriptors between 0 and 1. All of this is public to the model.
How strong each compound really is belongs to the bench (bench.py), and stays hidden.
"""
from __future__ import annotations

import random

CORES = 8
SIDE_GROUPS = 96
PER_ROUND = 10  # side groups made per round, 1 per source column; 2 columns stay for controls

_rng = random.Random("loop library 1")
DESCRIPTORS = [(round(_rng.random(), 3), round(_rng.random(), 3)) for _ in range(SIDE_GROUPS)]


def compound(core: int, side: int) -> str:
    """The name of a compound. Cores and side groups count from 1."""
    if not 1 <= core <= CORES or not 1 <= side <= SIDE_GROUPS:
        raise ValueError(f"core 1-{CORES} and side group 1-{SIDE_GROUPS}, got {core} and {side}")
    return f"C{core}-S{side:02d}"


def parse(name: str) -> tuple[int, int]:
    """(core, side group) of a compound name."""
    try:
        core, side = name.split("-")
        pair = int(core.removeprefix("C")), int(side.removeprefix("S"))
        if compound(*pair) == name:
            return pair
    except ValueError:
        pass
    raise ValueError(f"{name!r} is not a compound name such as C3-S17")
