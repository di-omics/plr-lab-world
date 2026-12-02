"""LiCONiC STX44 as an MCP server: upstream's legacy backend on a simulated serial link.

Upstream calls the class Experimental, and marks its shaker, gas, swap-station and sensor methods
as untested. None of those are used here.

    LOOP_BENCH=run/bench.json python -m loop.servers.incubator

The loop has 1 plate in the incubator at a time, in cassette 1, position 1.
"""
from __future__ import annotations

import contextlib
import warnings
from types import SimpleNamespace
from typing import Any, Iterator
from unittest import mock

from pylabrobot.legacy.storage import ExperimentalLiconicBackend, Incubator as PlrIncubator
from pylabrobot.legacy.storage.liconic import liconic_backend as driver_module
from pylabrobot.legacy.storage.liconic.racks import liconic_rack_17mm_22
from pylabrobot.resources import Coordinate
from pylabrobot.resources.cellvis.plates import cellvis_384_wellplate_120uL_Fb

from loop.bench import INSIDE, Bench
from loop.servers.common import DeviceError, Instrument, Refused, ReplyLost, require_plate, serve
from stations.inc.sim import SimSTX44, VirtualClock


class Incubator(Instrument):
    name = "incubator"
    acts = ("connect", "store", "wait", "fetch")

    def __init__(self, bench: Any, fault: str = "") -> None:
        super().__init__(bench, fault)
        self.sim, self.clock = SimSTX44(plate=None), VirtualClock()

    def sent(self) -> int:
        return len(self.sim.commands)

    def set_fault(self, kind: str) -> None:
        self.sim.fault = kind

    @contextlib.contextmanager
    def simulated_time(self) -> Iterator[None]:
        with mock.patch.object(driver_module, "time", SimpleNamespace(time=self.clock.time)), \
                mock.patch.object(driver_module, "asyncio",
                                  SimpleNamespace(sleep=self.clock.sleep)), \
                warnings.catch_warnings():
            warnings.simplefilter("ignore")  # upstream warns that racks are set up by hand
            yield

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        backend = ExperimentalLiconicBackend(model="STX44_IC", port="/dev/ttyUSB0")
        backend.io = self.sim  # the only swap
        self.rack = liconic_rack_17mm_22(name="cassette_1")
        self.stx = PlrIncubator(backend=backend, name="stx44", size_x=600, size_y=600, size_z=700,
                                racks=[self.rack], loading_tray_location=Coordinate(0, 0, 0))
        await self.stx.setup()
        self.connected = True
        return "handling activated, ready", {}

    async def store(self, plate: str) -> dict[str, Any]:
        """Take the plate in from the transfer station."""
        return await self.act(self._store, plate)

    async def _store(self, bench: Bench, plate: str) -> tuple[str, dict]:
        require_plate(bench, "incubator", plate)
        if bench.plate_at(INSIDE):
            raise Refused(f"{bench.plate_at(INSIDE)} is already inside")
        first = self.sent()
        await self._drive(bench, "store", plate)
        return "in cassette 1, position 1", {"wire": self._wire(first, "ST 1904")}

    async def wait(self, hours: float) -> dict[str, Any]:
        """Let time pass with the plate inside (simulated hours), then read the temperature."""
        return await self.act(self._wait, hours)

    async def _wait(self, bench: Bench, hours: float) -> tuple[str, dict]:
        if not 0 < hours <= 72:
            raise Refused(f"wait more than 0 and at most 72 hours, got {hours}")
        if not bench.plate_at(INSIDE):
            raise Refused("there is no plate inside")
        bench.wait(hours)
        celsius = await self._drive(bench, "read", "")
        return f"{hours:g} h passed, {celsius} deg C", {"celsius": celsius}

    async def fetch(self, plate: str) -> dict[str, Any]:
        """Bring the plate back out to the transfer station."""
        return await self.act(self._fetch, plate)

    async def _fetch(self, bench: Bench, plate: str) -> tuple[str, dict]:
        if bench.plate_at(INSIDE) != plate:
            raise Refused(f"{plate} is not inside")
        if bench.plate_at("incubator"):
            raise Refused(f"{bench.plate_at('incubator')} is on the transfer station")
        first = self.sent()
        await self._drive(bench, "fetch", plate)
        return "on the transfer station", {"wire": self._wire(first, "ST 1905")}

    def _wire(self, first: int, command: str) -> list[str]:
        return [c for c in self.sim.commands[first:] if c == command][:1]

    async def _drive(self, bench: Bench, what: str, plate: str) -> Any:
        data = bench.state["plates"].get(plate, {})
        try:
            if what == "read":
                return await self.stx.get_temperature()
            if what == "store":
                if self.stx.loading_tray.resource is not None:
                    self.stx.loading_tray.resource.unassign()  # the last plate, long gone
                self.stx.loading_tray.assign_child_resource(
                    cellvis_384_wellplate_120uL_Fb(name=plate))
                self.sim.plate = "transfer"
                await self.stx.take_in_plate(self.rack.sites[0])
            else:
                await self.stx.fetch_plate_to_loading_tray(plate)
        except RuntimeError as e:
            if "No response" not in str(e):
                raise
            raise ReplyLost(f"{what}: {e}; the plate may have moved") from None
        except Exception as e:
            if not type(e).__module__.endswith("liconic.errors"):
                raise
            raise DeviceError(f"{what}: {type(e).__name__}: {e}") from None
        finally:  # the plate is wherever the simulated incubator really put it
            if data:
                data["at"] = {"transfer": "incubator", "shovel": "the incubator's shovel"}.get(
                    self.sim.plate or "", INSIDE)
        return None


if __name__ == "__main__":
    serve(Incubator)
