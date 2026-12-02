"""The plate mover as an MCP server: upstream's XArm6 on a linear track, both simulated.

    LOOP_BENCH=run/bench.json python -m loop.servers.mover

The arm is upstream's driver. The track is stations/rail/linear_track.py, an unverified class,
because PyLabRobot has no driver for this track. Both call the maker's SDK, and only the SDK
object is simulated. Every nest is taught at the same arm pose; the track decides which one is in
front. Poses and positions are made up.
"""
from __future__ import annotations

import asyncio
import sys
from typing import Any, Literal, Optional
from unittest import mock

from pylabrobot.resources import Coordinate, Rotation
from pylabrobot.ufactory.xarm6 import XArm6, XArm6Error

from loop.bench import Bench
from loop.servers.common import DeviceError, Instrument, Refused, ReplyLost, require_plate, serve
from stations.rail.linear_track import LinearTrack, LinearTrackError, LinearTrackTimeout
from stations.rail.sim import SimLinearTrack
from stations.xarm.drive import _sdk_module
from stations.xarm.sim import SimXArmAPI

Nest = Literal["hotel", "el406", "incubator", "star", "reader", "waste"]
TRACK_MM: dict[str, int] = {"hotel": 0, "el406": 120, "incubator": 250, "star": 400,
                            "reader": 550, "waste": 680}
NEST = Coordinate(x=300, y=200, z=100)
ABOVE = Coordinate(z=80)
# How long to wait for the SDK. Nothing gets lost unless a fault says so, so without that one a
# slow computer is simply given time.
PATIENCE_S, PATIENCE_IF_LOST_S = 600.0, 2.0
PILES = ("hotel", "waste")  # places that hold any number of plates


class RailArm(SimXArmAPI):
    """The simulated arm of stations/xarm: the nest it reaches depends on the track."""

    def __init__(self, track: SimLinearTrack) -> None:
        pose = (NEST.x, NEST.y, NEST.z)
        super().__init__({}, plate_at="", fault_pose=pose)
        self.track, self.grip_pose = track, pose

    def _nest_here(self) -> Optional[str]:
        if any(abs(a - b) >= 0.5 for a, b in zip(self.pose[:3], self.grip_pose)):
            return None
        return next((n for n, mm in TRACK_MM.items() if mm == self.track.pos), None)


class Mover(Instrument):
    name = "mover"
    acts = ("connect", "move_plate", "turn_plate")

    def __init__(self, bench: Any, fault: str = "") -> None:
        super().__init__(bench, fault)
        self.track_sim = SimLinearTrack(travel_mm=700)
        self.sim, self.patience = RailArm(self.track_sim), PATIENCE_S

    def sent(self) -> int:
        return len(self.sim.calls) + len(self.track_sim.calls)

    def set_fault(self, kind: str) -> None:
        self.sim.fault = kind
        self.patience = PATIENCE_IF_LOST_S if kind == "lost_reply" else PATIENCE_S

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        self.track = LinearTrack(travel_mm=700, arm=self.track_sim,
                                 reply_timeout=PATIENCE_S, poll_interval=0)
        self.arm = XArm6(ip="192.168.1.220")  # made-up address, never contacted
        await self.track.setup()
        await self.track.home()
        with mock.patch.dict(sys.modules, _sdk_module(self.sim)):
            await self.arm.setup()
        self.connected = True
        return "track homed, arm ready", {}

    async def move_plate(self, plate: str, source: Nest, target: Nest) -> dict[str, Any]:
        """Carry a plate from 1 nest to another. The target nest must be free."""
        return await self.act(self._move, plate, source, target, False)

    async def turn_plate(self, plate: str, nest: Nest) -> dict[str, Any]:
        """Lift a plate, turn it by half a turn and put it back on the same nest."""
        return await self.act(self._move, plate, nest, nest, True)

    async def _move(self, bench: Bench, plate: str, source: str, target: str,
                    turn: bool) -> tuple[str, dict]:
        data = bench.state["plates"].get(plate)
        if source in PILES:
            if data is None or data["at"] != source:
                raise Refused(f"{plate} is not in the {source}")
        else:
            require_plate(bench, source, plate)
        if source == target and not turn:
            raise Refused("source and target are the same nest")
        if target not in PILES and target != source and bench.plate_at(target):
            raise Refused(f"{bench.plate_at(target)} is on the {target} nest")
        if "reader" in (source, target) and not bench.state["tray_out"]:
            raise Refused("the reader's tray is in; open it first")
        await self._drive(data, source, target, turn)
        return (f"on the {target} nest" + (", turned by half a turn" if turn else ""),
                {"wire": self._wire()})

    def _wire(self) -> list[str]:
        """The SDK call that just put the plate down, as the driver made it."""
        return [c for c in self.sim.calls
                if c.startswith("set_position") and f"z={NEST.z:g}," in c][-1:]

    async def _drive(self, data: dict, source: str, target: str, turn: bool) -> None:
        down, placed = Rotation(x=180, y=0, z=0), Rotation(x=180, y=0, z=180 if turn else 0)
        self.sim.plate_at = source
        try:
            await self.track.move_to(TRACK_MM[source])
            await self._arm(self.arm.move_to_location(NEST + ABOVE, down))
            await self._arm(self.arm.move_gripper(width=self.arm.max_gripper_width))
            await self._arm(self.arm.pick_up_at_location(NEST, down, resource_width=80))
            await self._arm(self.arm.move_to_location(NEST + ABOVE, down))
            await self.track.move_to(TRACK_MM[target])
            await self._arm(self.arm.move_to_location(NEST + ABOVE, placed))
            await self._arm(self.arm.drop_at_location(NEST, placed, resource_width=80))
            await self._arm(self.arm.move_to_location(NEST + ABOVE, placed))
        except (asyncio.TimeoutError, LinearTrackTimeout):
            self.sim.release_hung()
            raise ReplyLost(f"no answer within {self.patience:g} s; the plate may be on "
                            f"{source}, {target} or in the gripper") from None
        except (XArm6Error, LinearTrackError) as e:
            raise DeviceError(str(e)) from None
        finally:  # the plate is wherever the simulated arm really left it
            data["at"] = {"gripper": "the gripper"}.get(self.sim.plate_at, self.sim.plate_at)
        data["turned"] = data["turned"] != turn

    async def _arm(self, step: Any) -> None:
        await asyncio.wait_for(step, self.patience)


if __name__ == "__main__":
    serve(Mover)
