"""Hamilton STARlet as an MCP server: the real upstream STARDriver on a simulated USB link.

    LOOP_BENCH=run/bench.json python -m loop.servers.star

The deck is made up from PyLabRobot's public carriers and labware: 5 racks of 50 uL tips, a
96-well source plate and the 384-well plate. Heights are upstream's defaults. Everything else
about a draw or a dispense comes from upstream's liquid class, picked in star_volume.py.
"""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any, Iterator
from unittest import mock

from pydantic import BaseModel, Field
from pylabrobot.hamilton.protocol.text import router
from pylabrobot.hamilton.star import STARDriver, STARlet
from pylabrobot.hamilton.star.driver.errors import STARFirmwareError
from pylabrobot.resources import cor_96_wellplate_360uL_Fb
from pylabrobot.resources.cellvis.plates import cellvis_384_wellplate_120uL_Fb
from pylabrobot.resources.hamilton import (
    STARLetDeck,
    hamilton_96_tiprack_50uL,
    hamilton_plate_carrier_L5_ac,
    hamilton_tip_carrier_L5,
)

from loop.bench import Bench
from loop.plates import well
from loop.servers.common import DeviceError, Instrument, Refused, ReplyLost, require_plate, serve
from loop.star_volume import TIP_UL, liquid, liquid_class
from stations.star.drive import _point
from stations.star.sim import SimulatedSTARlet

RACKS = 5
SOURCE_NEST = "star source"  # where a person puts the 96-well source plate


class Pass(BaseModel):
    """1 pass of the 8-channel head: fresh tips, 1 draw, 1 dispense."""

    source_column: int = Field(ge=1, le=12, description="column of the 96-well source plate")
    column: int = Field(ge=1, le=24, description="column of the 384-well plate")
    half: int = Field(ge=1, le=2, description="1 fills rows A, C, E ...; 2 fills rows B, D, F ...")
    uL: list[float] = Field(min_length=8, max_length=8,
                            description="what to ask of channels 1 to 8")


class BenchSTARlet(SimulatedSTARlet):
    """The simulated STARlet of stations/star, now moving liquid on the bench."""

    bench: Bench
    source = plate = ""

    def __init__(self) -> None:
        super().__init__()
        self.held: list[dict] = [{} for _ in range(8)]

    def _where(self, place: str) -> tuple[str, str]:
        labware, name = place.split(":")
        return (self.source if labware == "source" else self.plate), name

    def _C0_AS(self, p: dict) -> str | None:
        answer = super()._C0_AS(p)
        if answer is None or not answer.startswith("er"):  # a lost answer: the draw happened
            for n, place in self._targets(p, self.wells):
                self.held[n] = self.bench.star_draw(
                    n + 1, liquid(int(p["av"][n])), *self._where(place))
        return answer

    def _C0_DS(self, p: dict) -> str:
        for n, place in self._targets(p, self.wells):
            self.bench.star_push(self.held[n], *self._where(place))
        return super()._C0_DS(p)


class _StillClock:
    """The reply router's clock. It stands still, so that a slow or sleeping computer cannot make
    an answer look lost. It jumps when the simulator does lose one."""

    def __init__(self, sim: SimulatedSTARlet) -> None:
        self.sim = sim

    def time(self) -> float:
        return self.sim.clock_offset


class _ShortIdle:
    """asyncio for the reply router, whose 10 ms idle pause would be most of a simulated run."""

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(min(seconds, 0.001))


class Star(Instrument):
    name = "star"
    acts = ("connect", "transfer")

    def __init__(self, bench: Any, fault: str = "") -> None:
        super().__init__(bench, fault)
        self.sim = BenchSTARlet()

    def sent(self) -> int:
        return len(self.sim.frames)

    def set_fault(self, kind: str) -> None:
        self.sim.fault = kind

    @contextlib.contextmanager
    def simulated_time(self) -> Iterator[None]:
        with mock.patch.object(router, "time", _StillClock(self.sim)), \
                mock.patch.object(router, "asyncio", _ShortIdle()):
            yield

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        deck = STARLetDeck()
        tip_carrier = hamilton_tip_carrier_L5(name="tip_carrier")
        self.racks = [hamilton_96_tiprack_50uL(name=f"tips_{n + 1}") for n in range(RACKS)]
        for n, rack in enumerate(self.racks):
            tip_carrier[n] = rack
        deck.assign_child_resource(tip_carrier, track=3)
        plate_carrier = hamilton_plate_carrier_L5_ac(name="plate_carrier")
        plate_carrier[0] = self.source = cor_96_wellplate_360uL_Fb(name="source")
        plate_carrier[2] = self.plate = cellvis_384_wellplate_120uL_Fb(name="plate")
        deck.assign_child_resource(plate_carrier, track=11)
        self.star = STARlet(deck=deck, driver=STARDriver(io=self.sim))
        await self.star.setup()
        # What stands where. Amounts of liquid are the bench's business, so the simulator's own
        # count is kept out of the way: its source wells never run out.
        self.layout = {
            "wells": {f"{p.name}:{w.get_identifier()}": _point(w, deck)
                      for p in (self.source, self.plate) for w in p.children},
            "tip_spots": {f"{r.name}:{s.get_identifier()}": _point(s, deck)
                          for r in self.racks for s in r.children},
            "volumes": {f"source:{w.get_identifier()}": 1e9 for w in self.source.children}}
        self.connected = True
        return "channels initialized", {}

    async def transfer(self, source: str, plate: str, passes: list[Pass]) -> dict[str, Any]:
        """Transfer from a 96-well source plate to the 384-well plate on the deck, pass by pass.

        Every pass takes fresh tips, draws once and dispenses once, with all 8 channels. Channel n
        draws from row n of the source plate and fills row 2n-1 (half 1) or 2n (half 2).
        At most 60 passes: 5 racks of tips. A person is assumed to refill them between plates.
        """
        return await self.act(self._transfer, source, plate, passes)

    async def _transfer(self, bench: Bench, source: str, plate: str,
                        passes: list[Pass]) -> tuple[str, dict]:
        require_plate(bench, SOURCE_NEST, source)
        require_plate(bench, "star", plate)
        if not 1 <= len(passes) <= RACKS * 12:
            raise Refused(f"1 to {RACKS * 12} passes, got {len(passes)}")
        if any(not 0.5 <= v <= TIP_UL for p in passes for v in p.uL):
            raise Refused(f"every volume must be 0.5 to {TIP_UL} uL for these tips")
        first = self.sent()
        await self._drive(bench, source, plate, passes)
        return (f"{len(passes)} passes, {8 * len(passes)} transfers",
                {"transfers": 8 * len(passes), "wire": self._wire(first)})

    def _wire(self, first: int) -> list[str]:
        """The first draw and the first dispense of this call, as the driver wrote them."""
        frames = self.sim.frames[first:]
        return [next(f for f in frames if f.startswith(c)) for c in ("C0AS", "C0DS")]

    async def _drive(self, bench: Bench, source: str, plate: str, passes: list[Pass]) -> None:
        self.sim.bench, self.sim.source, self.sim.plate = bench, source, plate
        self.sim.load(**self.layout)  # fresh tips
        pipettes, classes = self.star.pipettes, [liquid_class()] * 8
        for n, p in enumerate(passes):
            tips = self.racks[n // 12]
            into = [self.plate.get_well(well(2 * ch + p.half, p.column)) for ch in range(8)]
            out_of = self.source[f"A{p.source_column}:H{p.source_column}"]
            try:
                await pipettes.pick_up_tips(tips[f"A{n % 12 + 1}:H{n % 12 + 1}"])
                await pipettes.aspirate(out_of, p.uL, hamilton_liquid_classes=classes)
                await pipettes.dispense(into, p.uL, hamilton_liquid_classes=classes)
                await pipettes.return_tips()
            except TimeoutError as e:  # the driver names the command it was waiting for
                lost = str(e).rpartition("command ")[2][:4]
                raise ReplyLost(f"pass {n + 1} of {len(passes)}: no answer to {lost}; liquid "
                                "may have moved") from None
            except STARFirmwareError as e:
                raise DeviceError(f"pass {n + 1} of {len(passes)}: {e}"[:160]) from None


if __name__ == "__main__":
    serve(Star)
