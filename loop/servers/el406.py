"""Agilent BioTek EL406 as an MCP server: the real upstream EL406 driver on a simulated FTDI link.

    LOOP_BENCH=run/bench.json python -m loop.servers.el406

Only the peristaltic dispenser and the shaker are used. Upstream writes a dispense volume as a
whole number of uL and drops the rest (peristaltic_dispenser.py, `.u16(int(volume))`), so this
server refuses a fraction instead of letting it disappear. The wire carries no liquid name
either: what comes out is whatever is in the line, and only the person who connected the bottle
can say what that is.
"""
from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from typing import Any, Iterator
from unittest import mock

from pylabrobot.agilent.biotek.el406 import EL406
from pylabrobot.agilent.biotek.el406 import el406 as driver_module
from pylabrobot.agilent.biotek.el406.errors import EL406DeviceError
from pylabrobot.resources.cellvis.plates import cellvis_384_wellplate_120uL_Fb

from loop.bench import Bench
from loop.plates import well
from loop.servers.common import DeviceError, Instrument, Refused, ReplyLost, require_plate, serve
from stations.seed.sim import NAMES, SimEL406, UnknownFrame, VirtualClock

SHAKE = 0xA3  # el406.py, shake: 12 bytes, seconds in bytes 2-3
PRIME, DISPENSE = 0x90, 0x8F


class BenchEL406(SimEL406):
    """The simulated EL406 of stations/seed, now dispensing and shaking on the bench."""

    bench: Bench
    loaded = ""

    def _handle(self, frame: bytes) -> None:
        with mock.patch.dict(NAMES, {SHAKE: "SHAKE"}):  # stations/seed never shakes
            super()._handle(frame)

    def _execute(self, cmd: int, data: bytes) -> bytes:
        if cmd != SHAKE:
            return super()._execute(cmd, data)
        if not self.batch_open or data[0] != self.plate_type or len(data) != 12:
            raise UnknownFrame(f"a shake outside a batch, or not 12 bytes: {data.hex()}")
        self._busy_polls = 1
        if int.from_bytes(data[2:4], "little"):
            self.bench.state["plates"][self.loaded]["mixed"] = True
        return b""

    def _prime(self, data: bytes) -> None:
        super()._prime(data)
        self.bench.prime(int.from_bytes(data[1:3], "little"))

    def _dispense(self, data: bytes) -> None:
        super()._dispense(data)
        if self.error_code:
            return
        volume, mask = int.from_bytes(data[1:3], "little"), int.from_bytes(data[12:18], "little")
        for column in (c for c in range(1, 25) if mask >> (c - 1) & 1):
            for row in range(1, 17):
                self.bench.dispense(self.loaded, well(row, column), volume)


class El406(Instrument):
    name = "el406"
    acts = ("connect", "prime", "dispense", "shake")

    def __init__(self, bench: Any, fault: str = "") -> None:
        super().__init__(bench, fault)
        self.sim, self.clock = BenchEL406(), VirtualClock()

    def sent(self) -> int:
        return len(self.sim.frames)

    def set_fault(self, kind: str) -> None:
        self.sim.fault = kind

    @contextlib.contextmanager
    def simulated_time(self) -> Iterator[None]:
        with mock.patch.object(driver_module, "time",
                               SimpleNamespace(monotonic=self.clock.monotonic)), \
                mock.patch.object(driver_module, "asyncio",
                                  SimpleNamespace(sleep=self.clock.sleep, Lock=asyncio.Lock)):
            yield

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        self.el406 = EL406(name="el406")
        self.el406.io = self.sim  # the only swap
        self.plate = cellvis_384_wellplate_120uL_Fb(name="plate")
        await self.el406.setup()
        self.el406.set_plate(self.plate)
        self.connected = True
        return "communication tested, state initialized, reset", {}

    async def prime(self, uL: int) -> dict[str, Any]:
        """Prime the peristaltic lines with whatever bottle is connected (1 to 3000 uL)."""
        return await self.act(self._prime, uL)

    async def _prime(self, bench: Bench, uL: int) -> tuple[str, dict]:
        if not 1 <= uL <= 3000:
            raise Refused(f"prime 1 to 3000 uL, got {uL}")
        first = self.sent()
        await self._drive(bench, "", "prime", uL)
        return f"primed {uL} uL; the wire names no liquid", {"wire": self._wire(first, PRIME)}

    async def dispense(self, plate: str, columns: dict[int, float]) -> dict[str, Any]:
        """Dispense into whole columns of the plate on the carrier: {column: uL per well}.

        Whole uL only, because that is all the wire can carry.
        """
        return await self.act(self._dispense, plate, columns)

    async def _dispense(self, bench: Bench, plate: str,
                        columns: dict[int, float]) -> tuple[str, dict]:
        require_plate(bench, "el406", plate)
        for column, uL in columns.items():
            if not 1 <= column <= 24 or uL != int(uL) or not 1 <= uL <= 100:
                raise Refused(f"columns 1 to 24 and whole uL from 1 to 100, got {column}: {uL}")
        first = self.sent()
        await self._drive(bench, plate, "dispense", columns)
        return (f"{16 * len(columns)} wells in {len(columns)} columns",
                {"wells": 16 * len(columns), "wire": self._wire(first, DISPENSE)})

    async def shake(self, plate: str, seconds: int) -> dict[str, Any]:
        """Shake the plate on the carrier (1 to 600 s), so what was added is spread out."""
        return await self.act(self._shake, plate, seconds)

    async def _shake(self, bench: Bench, plate: str, seconds: int) -> tuple[str, dict]:
        require_plate(bench, "el406", plate)
        if not 1 <= seconds <= 600:
            raise Refused(f"shake 1 to 600 s, got {seconds}")
        first = self.sent()
        await self._drive(bench, plate, "shake", seconds)
        return f"shaken {seconds} s", {"wire": self._wire(first, SHAKE)}

    def _wire(self, first: int, command: int) -> list[str]:
        """The first frame of this kind in this call, as the driver wrote it, in hex."""
        return [f.hex(" ") for f in self.sim.frames[first:]
                if int.from_bytes(f[2:4], "little") == command][:1]

    async def _drive(self, bench: Bench, plate: str, what: str, value: Any) -> None:
        self.sim.bench, self.sim.loaded = bench, plate
        try:
            if what == "prime":
                await self.el406.peristaltic_dispenser.prime(volume=value)
            elif what == "dispense":
                await self.el406.peristaltic_dispenser.dispense(volumes=value)
            else:
                await self.el406.shake(duration=value)
        except TimeoutError as e:
            raise ReplyLost(f"{what}: {e}; liquid may have moved") from None
        except EL406DeviceError as e:
            raise DeviceError(f"{what}: {e}") from None


if __name__ == "__main__":
    serve(El406)
