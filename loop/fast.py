"""The same instruments without their drivers: same checks, same bench, no frames.

The study (study.py) runs thousands of plates, too many for the real drivers. Here connecting, the
driver's own steps, the count of what was sent and the text of the wire are replaced. Refusals
and everything that happens to the liquid stay the same code. test_fast.py runs both ways and
compares every well, and every answer the harness gives.
"""
from __future__ import annotations

import contextlib
from typing import Any, Iterator

from pydantic import validate_call

from .bench import INSIDE, Bench
from .plates import well
from .servers.common import Instrument
from .servers.el406 import El406
from .servers.incubator import Incubator
from .servers.mover import Mover
from .servers.person import Person
from .servers.reader import Reader
from .servers.star import Pass, Star
from .star_volume import liquid, on_the_wire


class NoDriver(Instrument):
    """Leaves out everything that belongs to a driver or its simulated transport."""

    def __init__(self, bench: Any) -> None:
        Instrument.__init__(self, bench)

    def sent(self) -> int:
        return 0

    @contextlib.contextmanager
    def simulated_time(self) -> Iterator[None]:
        yield

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        self.connected = True
        return f"{self.name} without its driver", {}

    def _wire(self, *_: Any) -> list[str]:
        return []


class FastStar(NoDriver, Star):
    async def _drive(self, bench: Bench, source: str, plate: str, passes: list[Pass]) -> None:
        for p in passes:
            held = [bench.star_draw(ch, liquid(on_the_wire(uL)), source,
                                    f"{'ABCDEFGH'[ch - 1]}{p.source_column}")
                    for ch, uL in enumerate(p.uL, 1)]
            for ch, tip in enumerate(held):
                bench.star_push(tip, plate, well(2 * ch + p.half, p.column))


class FastEl406(NoDriver, El406):
    async def _drive(self, bench: Bench, plate: str, what: str, value: Any) -> None:
        if what == "prime":
            bench.prime(value)
        elif what == "shake":
            bench.state["plates"][plate]["mixed"] = True
        else:
            for column, uL in sorted(value.items()):
                for row in range(1, 17):
                    bench.dispense(plate, well(row, column), int(uL))


class FastIncubator(NoDriver, Incubator):
    async def _drive(self, bench: Bench, what: str, plate: str) -> Any:
        if what == "read":
            return 37.0
        bench.state["plates"][plate]["at"] = INSIDE if what == "store" else "incubator"
        return None


class FastReader(NoDriver, Reader):
    async def _drive(self, bench: Bench, what: str, protocol: str) -> list[int]:
        bench.state["tray_out"] = what == "open"
        if what == "open":
            return []
        values = bench.read(bench.plate_at("reader") or "", protocol)
        return [min(0xFFFF, round(v * 1000) if protocol == "dye" else round(v)) for v in values]


class FastMover(NoDriver, Mover):
    async def _drive(self, data: dict, source: str, target: str, turn: bool) -> None:
        data["at"], data["turned"] = target, data["turned"] != turn


class FastPerson(NoDriver, Person):
    pass


FAST = (FastMover, FastEl406, FastIncubator, FastStar, FastReader, FastPerson)


class Local:
    """Instruments in this process, called by name the way the harness calls its MCP servers."""

    def __init__(self, instruments: list[Instrument]) -> None:
        self.tools = {(i.name, tool): validate_call(getattr(i, tool))
                      for i in instruments for tool in i.reads + i.acts}

    async def __call__(self, instrument: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return await self.tools[instrument, tool](**args)
