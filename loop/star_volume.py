"""How the STAR turns an asked volume into piston travel on the wire, and back into liquid.

Upstream corrects the asked volume with a liquid class, rounds the piston travel to 0.01 uL
(pylabrobot/hamilton/liquid_class_resolver.py, get_volumes_and_classes) and writes it in whole
tenths of a uL (pylabrobot/hamilton/star/driver/features/pipettes.py, tenths). So the wire
cannot carry every volume. Around 2 uL the next step up or down is 4% away, and 2 uL itself
falls between 2 steps: it needs 1.95 uL of travel, goes out as 2.0, and moves 2.04 uL.
"""
from __future__ import annotations

from functools import lru_cache

from pylabrobot.hamilton.star.liquid_classes.mapping import get_star_liquid_class
from pylabrobot.resources.liquid import Liquid

TIP_UL = 50  # the nominal size of the tips the loop uses


@lru_cache(maxsize=1)
def liquid_class():
    """Upstream's class for 50 uL tips without filter, water, dispensed at the surface with a
    blow-out. Upstream's default is no blow-out, and it has no such class for these tips, so
    servers/star.py passes this one in. The driver finds the same one if it is told to blow
    out."""
    return get_star_liquid_class(tip_volume=TIP_UL, is_core=False, is_tip=True, has_filter=False,
                                 liquid=Liquid.WATER, jet=False, blow_out=True)


def on_the_wire(uL: float) -> int:
    """The number the driver writes for an asked volume: piston travel in tenths of a uL."""
    return round(round(liquid_class().compute_corrected_volume(uL), 2) * 10)


def liquid(tenths: int) -> float:
    """The liquid a healthy channel moves for a number on the wire: the class read backwards."""
    travel = tenths / 10
    points = sorted((piston, uL) for uL, piston in liquid_class().curve.items())
    for (p0, v0), (p1, v1) in zip(points, points[1:]):
        if travel <= p1 or (p1, v1) == points[-1]:
            return max(0.0, v0 + (travel - p0) * (v1 - v0) / (p1 - p0))
    raise AssertionError("a liquid class has at least 2 points")
