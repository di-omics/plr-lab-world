"""What every instrument server shares.

Each server is 1 process, and no 2 of them share an instrument. A real lab needs that rule too: 2
processes on 1 instrument steal each other's replies. The mover has 2 drivers, for the arm and
the track, and the person has none. The servers share nothing but the bench.

There is no switch to real hardware in these servers. Every driver is built on a simulated
transport, and every reply says "simulated": true.

Every step that acts ends in 1 of 4 outcomes:
  completed  the instrument answered, and the answer was read
  refused    nothing was sent
  error      the instrument answered with an error
  unknown    no answer came back, or the step was cut short, so it may have happened
After an error or an unknown the server refuses every later step. It never sends a step twice.
The driver itself may still clean up after a failed step: upstream's EL406 driver homes the
motors and ends the batch, and its STAR driver raises the channels.
"""
from __future__ import annotations

import contextlib
import os
from typing import Any, Awaitable, Callable, Iterator

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from loop.bench import Bench, BenchFile
from loop.words import went_wrong

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
ACTS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                       open_world_hint=False)


class Refused(Exception):
    """Nothing was sent."""


class DeviceError(Exception):
    """The instrument answered with an error."""


class ReplyLost(Exception):
    """The command went out and no answer came back."""


class Instrument:
    """1 instrument. Subclasses name their tools in `reads` and `acts`."""

    name = ""
    reads: tuple[str, ...] = ("status",)
    acts: tuple[str, ...] = ("connect",)

    def __init__(self, bench: Any, fault: str = "") -> None:
        """`fault` is "lost_reply:3" or "device_error:1". It is armed at that acting step, counted
        from 1, and hits the next step its simulator can fail: a transfer (star), dispense
        (el406), store (incubator), read (reader) or move (mover)."""
        self.where = bench  # BenchFile or BenchMemory
        self.connected = False
        self.stopped = ""
        kind, _, step = fault.partition(":")
        self.fault, self.fault_step, self.steps = kind, int(step or 1), 0

    # -- to be filled in by each instrument ------------------------------------------------------

    def sent(self) -> int:
        """How many frames or SDK calls the driver has sent so far."""
        return 0

    def set_fault(self, kind: str) -> None:
        """Arm the simulated instrument with a fault."""

    @contextlib.contextmanager
    def simulated_time(self) -> Iterator[None]:
        """Replace the driver's clock, so a simulated wait takes no real time."""
        yield

    # -- shared ----------------------------------------------------------------------------------

    def reply(self, outcome: str, evidence: str, sent: int = 0, **data: Any) -> dict[str, Any]:
        return {"outcome": outcome, "evidence": evidence, "instrument": self.name,
                "sent": sent, "simulated": True, **data}

    async def act(self, step: Callable[..., Awaitable[tuple[str, dict]]], *args: Any,
                  connecting: bool = False) -> dict[str, Any]:
        """Run 1 step on the bench and say how it ended. `step` returns (evidence, data)."""
        if self.stopped:
            return self.reply("refused", f"stopped: {self.stopped}")
        if not self.connected and not connecting:
            return self.reply("refused", f"{self.name} is not connected")
        before = self.sent()
        if not connecting:
            self.steps += 1
            if self.fault and self.steps == self.fault_step:
                self.set_fault(self.fault)
        try:
            with self.where.open() as bench, self.simulated_time():
                evidence, data = await step(bench, *args)
        except Refused as e:
            return self.reply("refused", str(e), self.sent() - before)
        except DeviceError as e:
            self.stopped = f"the instrument reported an error ({e})"
            return self.reply("error", str(e), self.sent() - before)
        except ReplyLost as e:
            self.stopped = f"an answer never came back ({e})"
            return self.reply("unknown", str(e), self.sent() - before)
        except BaseException as e:  # whatever else a driver raises, or a cancelled step
            what = went_wrong(e)
            self.stopped = f"a step was cut short ({what})"
            if not isinstance(e, Exception):
                raise
            return self.reply("unknown", f"{what}; it may have happened", self.sent() - before)
        return self.reply("completed", evidence, self.sent() - before, **data)

    async def status(self) -> dict[str, Any]:
        """Say whether the instrument is connected and whether it has stopped. Sends nothing."""
        return {"instrument": self.name, "connected": self.connected, "stopped": self.stopped,
                "simulated": True}

    async def connect(self) -> dict[str, Any]:
        """Connect and initialize. On a real instrument this can move it."""
        return await self.act(self._connect, connecting=True)

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        self.connected = True
        return f"{self.name} connected", {}


def require_plate(bench: Bench, nest: str, plate: str) -> None:
    """Refuse unless this plate really is on this nest."""
    here = bench.plate_at(nest)
    if here != plate:
        raise Refused(f"{plate} is not on the {nest} nest; it holds {here or 'nothing'}")


def serve(instrument: type[Instrument]) -> None:
    """Run 1 instrument as an MCP server over stdio. LOOP_BENCH is the bench file."""
    path = os.environ.get("LOOP_BENCH")
    if not path:
        raise SystemExit("set LOOP_BENCH to a bench file (python -m loop.run makes one)")
    device = instrument(BenchFile(path), os.environ.get("LOOP_DEVICE_FAULT", ""))
    server = MCPServer(f"loop-{device.name}", log_level="ERROR",
                       instructions=f"{device.name}, simulated. Driven by loop.harness.")
    for tool in device.reads:
        server.tool(name=tool, annotations=READ_ONLY)(getattr(device, tool))
    for tool in device.acts:
        server.tool(name=tool, annotations=ACTS)(getattr(device, tool))
    server.run()
