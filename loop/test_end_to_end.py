"""Real processes: agent > MCP > gateway > MCP > 6 instrument servers > drivers > simulators."""
import asyncio
import sys

from mcp import Client, StdioServerParameters, stdio_client

from loop.bench import BenchFile
from loop.clients import ROOT
from loop.record import load


def test_a_lost_answer_holds_the_run_across_every_process(tmp_path):
    """The EL406 passes its check. Then the STAR's answer is lost in the middle of its own."""
    BenchFile.create(tmp_path / "bench.json", seed=7)
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "loop.gateway"], cwd=ROOT,
        env={"LOOP_RUN": str(tmp_path), "LOOP_FAULTS": "star=lost_reply:1"})

    async def go():
        with open(tmp_path / "gateway.log", "w") as log:
            async with Client(stdio_client(server, errlog=log)) as client:
                async def tool(name, **args):
                    return (await client.call_tool(name, args)).structured_content

                return [await tool("run_dye_check", handler="el406"),
                        await tool("run_dye_check", handler="star"),
                        await tool("run_dye_check", handler="el406"),
                        await tool("read_record", last=1)]

    el406, star, after, record = asyncio.run(go())
    assert el406["verdict"] == "pass"
    assert "star.transfer: unknown" in star["hold"] and "C0AS" in star["hold"]
    assert after["hold"] == star["hold"]
    assert record["verifies"] and record["unanswered"] == []
    events, ok, _ = load(tmp_path / "record.jsonl")
    assert ok and events[-1]["decision"] == "hold"
    assert events[-2]["step_op"] == "star.transfer" and "unknown" in events[-2]["evidence"]
