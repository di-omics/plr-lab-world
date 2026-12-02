"""Start 1 MCP server per instrument and give the harness 1 way to call them all."""
from __future__ import annotations

import contextlib
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, AsyncIterator

from mcp import Client, StdioServerParameters, stdio_client

from .harness import INSTRUMENTS, Call

ROOT = Path(__file__).resolve().parent.parent
STEP_TIMEOUT_S = 600  # 1 step can be a whole plate of pipetting


class ServerError(Exception):
    """A server failed inside a step. Nobody knows how far it got."""


@contextlib.asynccontextmanager
async def instruments(bench: Path, logs: Path, faults: dict[str, str] | None = None
                      ) -> AsyncIterator[Call]:
    """Yield call(instrument, tool, args). `bench` is only passed on: nothing here opens it.

    `faults` arms a simulated instrument: {"star": "lost_reply:1"} loses the answer to its next
    transfer, from its first acting step on (servers/common.py).
    """
    logs.mkdir(parents=True, exist_ok=True)
    async with AsyncExitStack() as stack:
        clients: dict[str, Client] = {}
        for name in INSTRUMENTS:
            env = {"LOOP_BENCH": str(bench.resolve())}
            if faults and name in faults:
                env["LOOP_DEVICE_FAULT"] = faults[name]
            server = StdioServerParameters(command=sys.executable, cwd=ROOT, env=env,
                                           args=["-W", "ignore", "-m", f"loop.servers.{name}"])
            log = stack.enter_context(open(logs / f"{name}.log", "a"))
            clients[name] = await stack.enter_async_context(
                Client(stdio_client(server, errlog=log), read_timeout_seconds=STEP_TIMEOUT_S))

        async def call(instrument: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
            result = await clients[instrument].call_tool(tool, args)
            if result.is_error:
                raise ServerError(" ".join(
                    block.text for block in result.content if block.type == "text"))
            return result.structured_content

        yield call
