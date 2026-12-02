"""The harness as 1 MCP server: everything an agent can do, and nothing else.

    LOOP_RUN=loop/runs/mine uv run python -m loop.gateway               # over stdio
    LOOP_RUN=loop/runs/mine uv run python -m loop.gateway --port 8931   # on this machine only

`uv run python -m loop.run --new loop/runs/mine` makes the folder. The gateway starts the 6
instrument servers itself. Give an agent this server and never an instrument server: the rules
live here, and a client that starts an instrument server on its own goes around them.
"""
from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Optional

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from .clients import instruments
from .harness import Harness, Held, Refusal

READS = ToolAnnotations(read_only_hint=True, open_world_hint=False)
ACTS = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                       open_world_hint=False)

INSTRUCTIONS = """\
You run a small in vitro lab. Everything in it is simulated. Find the strongest compound you \
can, using only results you can stand behind.

The library has 8 cores x 96 side groups. 1 round makes 10 side groups on all 8 cores and tests \
the 80 compounds on cells, 4 wells each, at 1 dose, 100 nM. A side group may be made again in a \
later round. Aim for at least 3 rounds that count, then nominate 1 compound that was tested in them.

2 liquid handlers touch every assay plate: the el406 dispenses the cells and the star adds the \
compounds. Each one needs a Rhodamine B dye check that passes before it may be used. That gives \
it a certificate for 3 assay plates. Each one also has to pass again after the last round, \
because a round counts only between 2 passes. lab_status calls a round "open" until then, \
"closed" once it counts, and "set aside" if it never will. Always check the el406 before the \
star: it adds the diluent to the star's dye plate too, so the star's check needs it, and the \
star's certificate ends when the el406 fails, is corrected or is serviced.

When a check does not pass, its verdict says what can help. "correct" means that it needs a \
correction: apply it. "person": ask for service of exactly the part and numbers it names. \
"repeat": the plate was no good, so check again. After a correction or a service, check again. A \
refusal says which rule applies and moves nothing. If the run is on hold, stop and tell a \
person."""


def build(harness: Harness) -> MCPServer:
    server = MCPServer("in-vitro-loop", instructions=INSTRUCTIONS, log_level="ERROR")

    async def answer(request: Callable[[], Any]) -> dict[str, Any]:
        """1 request at a time. A refusal or a hold is an answer, not a failure of the tool."""
        async with harness.lock:
            try:
                result = request()
                if isinstance(result, Awaitable):
                    result = await result
            except Refusal as e:
                return {"ok": False, "refused": str(e)}
            except Held as e:
                return {"ok": False, "hold": str(e)}
        return {"ok": True, **tidy(result)}

    @server.tool(annotations=READS)
    async def lab_status() -> dict[str, Any]:
        """Show certificates, corrections, rounds and their status, plates left, and any hold."""
        return await answer(harness.status)

    @server.tool(annotations=ACTS)
    async def run_dye_check(handler: Literal["el406", "star"]) -> dict[str, Any]:
        """Run a Rhodamine B dye plate on 1 liquid handler and judge it.

        Uses 1 dye plate. The star is checked only if the el406 has passed since the last assay
        plate, and since it or the reader last failed, was corrected or was serviced. Returns a
        verdict (pass, correct, person or repeat), the reason, the part and numbers at fault,
        what was measured on the plate, the reader and each channel or tube, the limits of each,
        and the status of every round afterwards. A pass gives the handler a certificate and
        closes its side of the open rounds. If the handler fails, it loses its certificate, and
        the open rounds it has not closed are set aside. If the el406 fails, the star loses its
        certificate too, because the el406's diluent was on the star's last dye plate. If the
        reader fails, both certificates end and every open round is set aside. A repeat changes
        neither. But if another plate of either handler cannot be trusted before the first
        handler has had a good one, the reader has failed. If that second plate is off only in
        1 column, with a mirrored column that is fine, all 8 channels or tubes of its handler
        need service instead. So do they if both plates are that handler's and off only in the
        same column, the last service its plates led to was the reader's, for that column, and
        it has had no plate since that could be trusted. A wrong dye stock alone never counts.
        """
        return await answer(lambda: harness.run_dye_check(handler))

    @server.tool(annotations=ACTS)
    async def apply_correction(check: str) -> dict[str, Any]:
        """Use the correction from the latest check of a handler, if its verdict was "correct".

        `check` is the check's name, for example DYE-02. Only the parts that were outside their
        limits change, except on the el406, where 1 pump drives all 8 tubes. Returns what each
        part will be asked for. The handler then needs a new check, and after an el406
        correction the star does too.
        """
        return await answer(lambda: harness.apply_correction(check))

    @server.tool(annotations=ACTS)
    async def ask_for_service(part: Literal["el406", "star", "reader"], why: str,
                              number: Optional[int] = None) -> dict[str, Any]:
        """Ask a person to service 1 tube (el406) or channel (star) by number, or the reader.

        The person services exactly what is named. `why` goes into the record, up to 1,000
        characters. Ends the certificate of that handler, or of both for the el406 or the
        reader. Sets aside every open round that the handler, or either handler for the reader,
        has not passed a check after.
        """
        return await answer(lambda: harness.ask_for_service(part, number, why))

    @server.tool(annotations=READS)
    async def read_model() -> dict[str, Any]:
        """Show what the model learned from every round that is not set aside.

        Returns each core's effect on pEC50 compared with the average core. Then the 5 tested
        compounds it expects to be strongest, and the 5 with the highest average reading, each
        with the model's estimate (pec50, sd) and every reading in use, 1 per plate. Then the 10
        side groups it would make next (expected value plus 1 sd, picked 1 at a time, listed by
        number). It is a small statistical model that assumes that core and side group add up
        and that 1 reading has a noise of 0.10. So each sd depends on how many results there
        are, and not on what they say: where the readings and the model disagree, look twice.
        """
        return await answer(harness.model)

    @server.tool(annotations=ACTS)
    async def run_round(side_groups: list[int]) -> dict[str, Any]:
        """Make and test 1 assay plate: 10 different side groups (1 to 96) on all 8 cores.

        Uses 1 assay plate and 17 simulated hours. Needs a certificate for both handlers. Returns
        Z-prime (at least 0.5, or the round is set aside), rows_pct (how far the controls of 1
        row pair are from the middle row pair's, at most 8), the middle CV of the 4 wells of a
        compound, and the 5 highest pEC50 readings of this plate alone (read_model shows every
        reading of the best compounds).
        """
        return await answer(lambda: harness.run_round(side_groups))

    @server.tool(annotations=ACTS)
    async def nominate(compound: str, why: str) -> dict[str, Any]:
        """End the run with 1 compound, such as C3-S07, that was tested in a round that counts.

        `why` goes into the record, up to 1,000 characters. Refused while a round is open: pass
        a check on both handlers, or, if no dye plates are left, a service sets the round aside.
        This cannot be taken back.
        """
        return await answer(lambda: harness.nominate(compound, why))

    @server.tool(annotations=READS)
    async def read_record(last: int = 20) -> dict[str, Any]:
        """Read the last lines of the run record and check that its whole hash chain verifies.
        Its times are real ones. The simulated hours are in the incubator's lines."""
        return await answer(lambda: harness.read_record(last))

    return server


def tidy(value: Any) -> Any:
    """Round floats, so answers stay short."""
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, dict):
        return {str(k): tidy(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [tidy(v) for v in value]
    return value


def device_faults() -> dict[str, str]:
    """LOOP_FAULTS="star=lost_reply:1" loses 1 answer, to show a hold. Simulation only."""
    pairs = (pair.split("=", 1) for pair in os.environ.get("LOOP_FAULTS", "").split(",") if pair)
    return dict(pairs)


async def serve(folder: Path, port: Optional[int]) -> None:
    async with instruments(folder / "bench.json", folder / "servers", device_faults()) as call:
        server = build(Harness(call, folder))
        if port is None:
            await server.run_stdio_async()
        else:
            await server.run_streamable_http_async(host="127.0.0.1", port=port)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, help="serve on 127.0.0.1 instead of stdio")
    folder = os.environ.get("LOOP_RUN", "")
    args = parser.parse_args()
    if not folder or not (Path(folder) / "bench.json").exists():
        raise SystemExit("set LOOP_RUN to a folder made by: "
                         "uv run python -m loop.run --new FOLDER")
    asyncio.run(serve(Path(folder), args.port))


if __name__ == "__main__":
    main()
