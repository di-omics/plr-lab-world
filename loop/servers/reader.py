"""BMG LABTECH PHERAstar FSX stand-in as an MCP server.

    LOOP_BENCH=run/bench.json python -m loop.servers.reader

NOT DECODED. PyLabRobot has no PHERAstar driver and nobody here knows its commands. This server
drives the unverified draft class of stations/reader against the synthetic reader there. The
frame envelope is upstream's BMG framing; every command is a placeholder, the text "TODO_n". The
method for recovering the real commands is in stations/reader/drive.py.

The real reader does read absorbance (220 to 1000 nm, BMG's PHERAstar FSX page). Here it runs 1
of 2 stored protocols: "dye" (absorbance near 554 nm) or "cells" (a made-up live-cell reporter).
"""
from __future__ import annotations

from typing import Any, Literal

from pylabrobot.bmg_labtech.protocol.errors import FrameError
from pylabrobot.bmg_labtech.protocol.framing import ftdi_extract_payload

from loop.bench import Bench
from loop.servers.common import DeviceError, Instrument, ReplyLost, require_plate, serve
from stations.reader.pherastar_draft import (
    TODO_3_READ_PLATE,
    PHERAstarDraft,
    ReaderDeviceError,
    ReaderRefused,
    ReplyLost as DraftReplyLost,
)
from stations.reader.sim import (
    FLAG_PLATE,
    TODO_3,
    TODO_DATA_ID,
    SimTransport,
    SyntheticReader,
    reply,
    wrap,
)

Protocol = Literal["dye", "cells"]
PROTOCOLS: dict[str, int] = {"dye": 1, "cells": 2}  # made-up numbers of the stored protocols


class BenchReader(SyntheticReader):
    """The synthetic reader of stations/reader, reading the plate that is really on its tray."""

    bench: Bench

    def handle(self, frame: bytes) -> bytes | None:
        payload = ftdi_extract_payload(frame)
        protocol = next((p for p, n in PROTOCOLS.items() if payload == TODO_3 + bytes([n])), None)
        self.plate_on_tray = self.bench.plate_at("reader") is not None
        if protocol is None:
            answer = super().handle(frame)
            self.bench.state["tray_out"] = self.tray_out
            return answer
        fault, self.fault = self.fault, None if self.fault == "lost_reply" else self.fault
        answer = super().handle(wrap(TODO_3))  # refuses, fails and counts as it always does
        if answer is None or ftdi_extract_payload(answer)[0] != TODO_DATA_ID:
            return answer
        if fault == "lost_reply":
            return None
        values = self.bench.read(self.bench.plate_at("reader") or "", protocol)
        counts = [round(v * 1000) if protocol == "dye" else round(v) for v in values]
        body = b"".join(min(0xFFFF, c).to_bytes(2, "big") for c in counts)
        return wrap(reply(TODO_DATA_ID, 0, FLAG_PLATE, body))


class ReaderDraft(PHERAstarDraft):
    """The draft class, plus a read that names a stored protocol. Still only placeholders."""

    async def read_stored(self, number: int) -> list[int]:
        _, body = await self._command(TODO_3_READ_PLATE + bytes([number]))
        if len(body) != 768:
            raise FrameError(f"expected 384 values, got {len(body)} bytes")
        return [int.from_bytes(body[i:i + 2], "big") for i in range(0, 768, 2)]


class Reader(Instrument):
    name = "reader"
    acts = ("connect", "open_tray", "read_plate")

    def __init__(self, bench: Any, fault: str = "") -> None:
        super().__init__(bench, fault)
        self.sim, self.frames = BenchReader(), []

    def sent(self) -> int:
        return len(self.frames)

    def set_fault(self, kind: str) -> None:
        self.sim.fault = kind

    async def _connect(self, bench: Bench) -> tuple[str, dict]:
        def tap(tag: str, data: bytes) -> None:
            if tag == "send":
                self.frames.append(bytes(data))

        self.draft = ReaderDraft(transport=SimTransport(self.sim, tap))
        await self.draft.setup()
        self.sim.bench = bench  # setup only opens the link, so ask for an answer too
        out = (await self.draft.request_status())["tray_out"]
        self.connected = True
        return (f"tray {'out' if out else 'in'}. This is an unverified draft on a synthetic "
                "reader, and its commands are TODO_n placeholders"), {}

    async def open_tray(self) -> dict[str, Any]:
        """Put the tray out, so a plate can be placed, turned or taken away."""
        return await self.act(self._open_tray)

    async def _open_tray(self, bench: Bench) -> tuple[str, dict]:
        await self._drive(bench, "open", "dye")
        return "tray out", {}

    async def read_plate(self, plate: str, protocol: Protocol) -> dict[str, Any]:
        """Take the tray in and read the plate once with a stored protocol.

        Returns 384 values in the reader's own order, row by row. A plate that was turned is
        still read from the reader's top left corner.
        """
        return await self.act(self._read_plate, plate, protocol)

    async def _read_plate(self, bench: Bench, plate: str, protocol: str) -> tuple[str, dict]:
        require_plate(bench, "reader", plate)
        first = self.sent()
        counts = await self._drive(bench, "read", protocol)
        values = [c / 1000 for c in counts] if protocol == "dye" else counts
        return (f"384 values, {'OD' if protocol == 'dye' else 'counts'}",
                {"values": values, "wire": self._wire(first)})

    def _wire(self, first: int) -> list[str]:
        """The read frame of this call, placeholder payload and all."""
        return [f.hex(" ") for f in self.frames[first:] if TODO_3 in f][:1]

    async def _drive(self, bench: Bench, what: str, protocol: str) -> list[int]:
        self.sim.bench = bench
        try:
            if what == "open":
                await self.draft.ensure_tray_out()
                return []
            await self.draft.ensure_tray_in()
            return await self.draft.read_stored(PROTOCOLS[protocol])
        except DraftReplyLost as e:
            raise ReplyLost(f"{what}: {e}") from None
        except (ReaderRefused, ReaderDeviceError) as e:  # frames were sent, and it answered
            raise DeviceError(f"{what}: {e}") from None


if __name__ == "__main__":
    serve(Reader)
