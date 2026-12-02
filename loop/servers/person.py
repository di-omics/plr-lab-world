"""A simulated person at the bench, reached the same way as the instruments.

    LOOP_BENCH=run/bench.json python -m loop.servers.person

Some steps only a person can do or vouch for: pipetting the standards by hand, connecting a
bottle, servicing a channel. The record marks them as witnessed, never as confirmed by an
instrument. The simulated person does exactly what is asked and nothing else: asked to service
the wrong channel, they service the wrong channel, and the fault stays.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from loop import library
from loop.bench import BOTTLES, DOSE_PMOL_PER_UL, REFERENCE_PMOL_PER_UL, Bench, empty
from loop.servers.common import Instrument, Refused, serve
from loop.servers.star import SOURCE_NEST


class HandWell(BaseModel):
    """1 well a person fills by hand."""

    well: str
    uL: float = Field(ge=5, le=100, description="enough for a hand pipette to be good at")
    nmol: float = Field(ge=0, le=5, description="dye this well should hold; 0 for a blank")
    stock: int = Field(default=0, ge=0, le=3, description="0: the standard solution. 1 to 3: "
                       "this dye stock, diluted by hand so the well holds nmol")


class Person(Instrument):
    name = "person"
    acts = ("connect", "connect_bottle", "new_plate", "prepare_dye_plate", "load_dye_stocks",
            "load_compounds", "service")

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        self.connected = True
        return "a simulated person is at the bench", {}

    async def connect_bottle(self, liquid: Literal["diluent", "dye", "cells"]) -> dict[str, Any]:
        """Connect a bottle to the dispenser. The line still holds the old liquid until primed."""
        return await self.act(self._connect_bottle, liquid)

    async def _connect_bottle(self, bench: Bench, liquid: str) -> tuple[str, dict]:
        if liquid not in BOTTLES:
            raise Refused(f"there is no bottle of {liquid}")
        bench.state["bottle"] = liquid
        return f"the {liquid} bottle is connected", {}

    async def new_plate(self, plate: str) -> dict[str, Any]:
        """Put a new, empty 384-well plate in the hotel."""
        return await self.act(self._new_plate, plate)

    async def _new_plate(self, bench: Bench, plate: str) -> tuple[str, dict]:
        self._add(bench, plate, "384", "hotel")
        return f"{plate} is in the hotel", {}

    async def prepare_dye_plate(self, plate: str, handler: Literal["star", "el406"],
                                wells: list[HandWell],
                                stocks_nmol_per_uL: list[float]) -> dict[str, Any]:
        """Fill the hand-pipetted wells of a new dye plate with a calibrated pipette."""
        return await self.act(self._prepare, plate, handler, wells, stocks_nmol_per_uL)

    async def _prepare(self, bench: Bench, plate: str, handler: str, wells: list[HandWell],
                       stocks: list[float]) -> tuple[str, dict]:
        if any(w.stock > len(stocks) for w in wells):
            raise Refused("a well asks for a stock that was not described")
        self._add(bench, plate, "384", "hotel")
        for w in wells:
            nmol = w.nmol
            if w.stock:  # a weak or strong stock shows up in the wells made from it
                asked = stocks[w.stock - 1]
                nmol *= bench.stock(handler, w.stock, asked) / asked
            bench.hand_pipette(plate, w.well, w.uL, {"dye": nmol / w.uL})
        return f"{len(wells)} wells pipetted by hand; {plate} is in the hotel", {}

    async def load_dye_stocks(self, plate: str, stocks_nmol_per_uL: list[float]) -> dict[str, Any]:
        """Put a source plate with the dye stocks on the pipetting deck. Each one fills 2 columns:
        stock 1 columns 1 and 2, stock 2 columns 3 and 4, and so on."""
        return await self.act(self._load_dye_stocks, plate, stocks_nmol_per_uL)

    async def _load_dye_stocks(self, bench: Bench, plate: str,
                               stocks: list[float]) -> tuple[str, dict]:
        self._put_source(bench, plate)
        for n, asked in enumerate(stocks, 1):
            for row in "ABCDEFGH":
                for column in (2 * n - 1, 2 * n):
                    bench.add(plate, f"{row}{column}", empty() | {
                        "uL": 300.0, "dye": 300 * bench.stock("star", n, asked)})
        return f"{len(stocks)} dye stocks on the deck, 2 columns each", {}

    async def load_compounds(self, plate: str, side_groups: list[int]) -> dict[str, Any]:
        """Put a source plate on the deck: rows are cores 1 to 8, columns 1 to 10 the side groups
        asked for, column 11 the vehicle and column 12 the reference compound."""
        return await self.act(self._load_compounds, plate, side_groups)

    async def _load_compounds(self, bench: Bench, plate: str,
                              side_groups: list[int]) -> tuple[str, dict]:
        if len(set(side_groups)) != library.PER_ROUND:
            raise Refused(f"{library.PER_ROUND} different side groups, got {side_groups}")
        self._put_source(bench, plate)
        for core, row in enumerate("ABCDEFGH", 1):
            for column, side in enumerate(side_groups, 1):
                self._fill(bench, plate, f"{row}{column}", library.compound(core, side),
                           DOSE_PMOL_PER_UL)
            self._fill(bench, plate, f"{row}11", "vehicle", 0.0)
            self._fill(bench, plate, f"{row}12", "reference", REFERENCE_PMOL_PER_UL)
        return f"{library.CORES * library.PER_ROUND} compounds and 2 controls on the deck", {}

    async def service(self, part: Literal["star", "el406", "reader"],
                      number: int | None = None) -> dict[str, Any]:
        """Service 1 channel of the STAR, 1 tube of the EL406, or the reader (no number)."""
        return await self.act(self._service, part, number)

    async def _service(self, bench: Bench, part: str, number: int | None) -> tuple[str, dict]:
        bench.fix(part, number)  # the person cannot see whether that was the problem either
        which = {"star": f"star channel {number}", "el406": f"el406 tube {number}"}
        return f"{which.get(part, part)} serviced", {}

    @staticmethod
    def _fill(bench: Bench, plate: str, name: str, compound: str, pmol_per_uL: float) -> None:
        bench.add(plate, name, empty() | {"uL": 100.0, "pmol": 100 * pmol_per_uL,
                                          "compound": compound})

    def _put_source(self, bench: Bench, plate: str) -> None:
        old = bench.plate_at(SOURCE_NEST)
        self._add(bench, plate, "96", SOURCE_NEST)
        if old:
            bench.state["plates"][old]["at"] = "waste"

    @staticmethod
    def _add(bench: Bench, plate: str, kind: str, at: str) -> None:
        try:
            bench.add_plate(plate, kind, at)
        except ValueError as e:
            raise Refused(str(e)) from None


if __name__ == "__main__":
    serve(Person)
