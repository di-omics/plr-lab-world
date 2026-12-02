"""The made-up cell assay: the plate map, what is asked of the STAR, and how a read is scored.

1 source column becomes 2 columns of the 384-well plate, and 1 source row becomes 2 rows, so
every compound lands in a block of 4 wells. All 4 come from the same channel. Replicates
therefore agree with each other even when that channel is wrong.

Each compound is tested at 1 dose, 100 nM, and its pEC50 is worked out from that, assuming a Hill
slope of 1 and the same full effect as the reference. Both are true of the made-up compounds and
often not of real ones: a real project would follow up with dose-response curves. The compounds
are assumed to be diluted in medium beforehand, so the solvent in them has no effect.
"""
from __future__ import annotations

import math
import statistics
from typing import Callable

from . import library
from .plates import ALL_WELLS, ROWS, well

CELLS_UL = 30.0  # per well, from the dispenser
DOSE_UL = 2.0  # per well, from the STAR: 100 nM in the well
NEUTRAL_PEC50 = 7.0  # a compound this strong gives half the full effect at 100 nM
OVERNIGHT_H, ANSWER_H = 16.0, 1.0
VEHICLE, REFERENCE = 11, 12  # source columns
MIN_Z_PRIME = 0.5  # the usual bar (Zhang, Chung and Oldenburg, J Biomol Screen 4:67-73, 1999)
MAX_ROWS_PCT = 8.0  # made up: how far 1 row pair's controls may sit from the middle row pair's


def passes(ask: Callable[[int, float], float]) -> list[dict]:
    """The STAR's 48 passes. `ask(channel, uL)` says what to ask for, correction included."""
    uL = [ask(channel, DOSE_UL) for channel in range(1, 9)]
    return [{"source_column": source, "column": column, "half": half, "uL": uL}
            for source in range(1, 13) for column in (2 * source - 1, 2 * source)
            for half in (1, 2)]


def block(core: int, source_column: int) -> list[str]:
    """The 4 wells 1 source well ends up in."""
    return [well(row, column) for row in (2 * core - 1, 2 * core)
            for column in (2 * source_column - 1, 2 * source_column)]


def score(counts: list[float], side_groups: list[int]) -> dict:
    """Judge a plate by its own controls, then estimate a pEC50 for each compound from 4 wells.

    2 questions go to the controls. Z-prime asks whether the plate can tell a full effect from
    none. The row check compares the controls of each row pair with those of the middle one. It
    sees a dispenser tube that gives too few cells, because the controls get too few as well. It
    cannot see a pipetting channel that gives too little compound: a vehicle has no effect at any
    volume, and the reference has its full effect even at half the volume. A third control near
    its EC50 in every row pair could see a large loss. This plate does not have one.
    """
    read = dict(zip(ALL_WELLS, counts))
    vehicle, reference = (
        [read[w] for core in range(1, 9) for w in block(core, column)]
        for column in (VEHICLE, REFERENCE))
    low, high = statistics.mean(vehicle), statistics.mean(reference)
    emptiest = min(statistics.mean(read[w] for w in block(core, column))
                   for core in range(1, 9) for column in range(1, 13))
    if high <= low or emptiest <= 0:  # upside down, or 4 wells that read nothing at all
        return {"z_prime": -999.0, "rows_pct": 999.0, "rows": "", "replicate_cv_pct": 999.0,
                "compounds": {}}
    level = {core: statistics.mean(
        statistics.mean(read[w] for w in block(core, column)) / whole
        for column, whole in ((VEHICLE, low), (REFERENCE, high))) for core in range(1, 9)}
    middle = statistics.median(level.values())
    core_off = max(level, key=lambda core: abs(level[core] / middle - 1))

    compounds, spreads = {}, []
    for core in range(1, 9):
        for column, side in enumerate(side_groups, 1):
            wells = [read[w] for w in block(core, column)]
            effect = min(0.97, max(0.03, (statistics.mean(wells) - low) / (high - low)))
            spreads.append(100 * statistics.stdev(wells) / statistics.mean(wells))
            compounds[library.compound(core, side)] = {
                "effect": effect, "pec50": NEUTRAL_PEC50 + math.log10(effect / (1 - effect))}
    return {
        "z_prime": 1 - 3 * (statistics.stdev(vehicle) + statistics.stdev(reference))
        / (high - low),
        "rows_pct": 100 * abs(level[core_off] / middle - 1),
        "rows": f"{ROWS[2 * core_off - 2]}-{ROWS[2 * core_off - 1]}",
        "replicate_cv_pct": statistics.median(spreads),
        "compounds": compounds}
