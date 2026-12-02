"""What the wire can carry, checked against the real drivers' own bytes."""
import asyncio

import pytest
from pylabrobot.agilent.biotek.el406 import EL406
from pylabrobot.resources.cellvis.plates import cellvis_384_wellplate_120uL_Fb

from loop.bench import BenchMemory
from loop.servers.star import Pass, Star
from loop.star_volume import liquid, on_the_wire

VOLUMES = [2.0, 2.1, 2.5, 3.3, 5.0, 12.4, 20.0, 25.0]


def test_the_star_numbers_are_the_ones_the_real_driver_writes():
    async def go():
        where = BenchMemory(1)
        star = Star(where)
        await star.connect()
        where.bench.add_plate("SOURCE", "96", "star source")
        where.bench.add_plate("PLATE", "384", "star")
        for row in "ABCDEFGH":
            where.bench.contents("SOURCE", f"{row}1")["uL"] = 300.0
        answer = await star.transfer("SOURCE", "PLATE", [
            Pass(source_column=1, column=1, half=1, uL=VOLUMES)])
        assert answer["outcome"] == "completed", answer
        return answer["wire"]

    draw, push = asyncio.run(go())
    expected = " ".join(f"{on_the_wire(v):05}" for v in VOLUMES)
    assert f"av{expected}" in draw and f"dv{expected}" in push


def test_2_uL_falls_between_2_steps_of_the_star():
    assert on_the_wire(2.0) == 20 and liquid(20) == pytest.approx(2.04)
    step = liquid(21) - liquid(20)
    assert step / 2.0 == pytest.approx(0.04, abs=0.001)


@pytest.mark.parametrize("uL", [1.0, 5.0, 10.0, 20.0, 30.0, 50.0])
def test_reading_the_liquid_class_backwards_gives_the_volume_back(uL):
    assert liquid(on_the_wire(uL)) == pytest.approx(uL, rel=0.01)


def test_upstream_drops_a_fraction_for_the_el406():
    """The reason servers/el406.py refuses fractions: 26.9 uL would go out as 26."""
    el406 = EL406(name="el406")
    el406.set_plate(cellvis_384_wellplate_120uL_Fb(name="plate"))
    data = el406.peristaltic_dispenser._build_peristaltic_dispense_command(
        plate=el406.plate, volume=26.9, flow_rate=2)
    assert int.from_bytes(data[1:3], "little") == 26
