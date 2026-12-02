"""The study's shortcut against the real drivers: the same plates, down to the last well."""
import asyncio

from loop.bench import BenchMemory
from loop.fast import FAST, Local
from loop.harness import Harness
from loop.servers.el406 import El406
from loop.servers.incubator import Incubator
from loop.servers.mover import Mover
from loop.servers.person import Person
from loop.servers.reader import Reader
from loop.servers.star import Star

DRIVEN = (Mover, El406, Incubator, Star, Reader, Person)
FAULTS = [{"part": "el406", "number": "all", "gain": -0.10}]  # so that a correction is used too


def campaign(kinds):
    """A failed check, its correction, 2 passes and 1 round. Returns (bench state, answers)."""
    where = BenchMemory(5, [dict(f) for f in FAULTS])
    harness = Harness(Local([kind(where) for kind in kinds]), clock=lambda: None)

    async def go():
        answers = [await harness.run_dye_check("el406")]
        answers.append(harness.apply_correction("DYE-01"))
        answers.append(await harness.run_dye_check("el406"))
        answers.append(await harness.run_dye_check("star"))
        answers.append(await harness.run_round([3, 14, 15, 26, 35, 58, 79, 89, 93, 96]))
        return answers

    return where.bench.state, asyncio.run(go())


def test_the_real_drivers_and_the_shortcut_give_the_same_plates_and_answers():
    driven_bench, driven = campaign(DRIVEN)
    fast_bench, fast = campaign(FAST)
    assert [a.get("verdict") for a in driven] == ["correct", None, "pass", "pass", None]
    assert driven == fast
    assert driven_bench["plates"].keys() == fast_bench["plates"].keys()
    for plate, data in driven_bench["plates"].items():
        assert data == fast_bench["plates"][plate], plate
    assert driven_bench == fast_bench
