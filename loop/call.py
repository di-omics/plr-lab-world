"""Call a running gateway from a shell, 1 tool at a time, over MCP.

    LOOP_RUN=loop/runs/mine uv run python -m loop.gateway --port 8931    # in another terminal
    uv run python -m loop.call --port 8931                               # the lab and its tools
    uv run python -m loop.call --port 8931 run_dye_check '{"handler": "el406"}'

For trying the lab by hand, and for an agent that has a shell but no MCP client.
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import socket

from mcp import Client

PATIENCE_S = 900  # a round takes about 20 s, and more on a busy machine. A request that is cut
#                   short puts the run on hold, so it is better to wait too long


async def call(port: int, tool: str, args: dict) -> tuple[str, bool]:
    """What to print, and whether the tool itself failed. A refusal or a hold is an answer."""
    async with Client(f"http://127.0.0.1:{port}/mcp",
                      read_timeout_seconds=PATIENCE_S) as client:
        if tool:
            result = await client.call_tool(tool, args)
            if result.is_error:
                return "the tool failed: " + " ".join(
                    block.text for block in result.content if block.type == "text"), True
            return json.dumps(result.structured_content, indent=1), False
        about = [client.instructions or ""]
        for t in (await client.list_tools()).tools:
            takes = ", ".join(t.input_schema.get("properties", {})) or "nothing"
            about.append(f"\n{t.name} (takes: {takes})\n{inspect.cleandoc(t.description or '')}")
        return "\n".join(about), False


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("tool", nargs="?", default="")
    parser.add_argument("args", nargs="?", default="{}", help="the arguments, as JSON")
    given = parser.parse_args()
    try:
        args = json.loads(given.args)
        problem = "" if isinstance(args, dict) else "that is JSON, but not an object"
    except ValueError as e:
        problem = str(e)
    if problem:
        raise SystemExit("the arguments have to be 1 JSON object, such as "
                         f"'{{\"handler\": \"el406\"}}' ({problem})")
    try:
        socket.create_connection(("127.0.0.1", given.port), 5).close()
    except OSError:
        raise SystemExit(f"there is no gateway on port {given.port} (yet)")
    text, failed = asyncio.run(call(given.port, given.tool, args))
    print(text)
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
