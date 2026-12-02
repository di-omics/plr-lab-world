"""Run the whole loop once and print what happened.

    uv run python -m loop.run                          # first_day, every layer (about 2 min)
    uv run python -m loop.run --scenario late_channel  # the scenarios are listed below
    uv run python -m loop.run --fast                   # the same rules without the drivers (~1 s)
    uv run python -m loop.run --fast --without-dye-check --scenario weak_channel  # what it costs
    uv run python -m loop.run --lose star              # lose an answer from the STAR: a hold
    uv run python -m loop.run --new loop/runs/mine     # only make a folder, for your own agent

Through every layer: scripted agent > MCP > harness > MCP > 6 instrument servers > drivers >
simulated instruments. The hidden truth is read only after the run has ended. The exit code is 1
if a run through every layer ends without a nomination or its record does not verify, unless
--lose asked for a hold.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters, stdio_client

from . import dye, library
from .agent import Stopped, run
from .bench import Bench, BenchFile, BenchMemory
from .clients import ROOT
from .fast import FAST, Local
from .gateway import build
from .harness import Harness
from .model import Model
from .record import load
from .scenarios import SCENARIOS

RUNS = Path(__file__).resolve().parent / "runs"


def new_folder(path: Path, scenario: str, seed: int) -> Path:
    try:
        path.mkdir(parents=True)
    except FileExistsError:
        sys.exit(f"{path} is already there, and a run never reuses a folder: choose a new name")
    BenchFile.create(path / "bench.json", seed, SCENARIOS[scenario][1])
    return path


def next_folder(scenario: str, seed: int) -> Path:
    number = 1
    while (RUNS / f"{scenario}-{seed}-{number}").exists():
        number += 1
    return RUNS / f"{scenario}-{seed}-{number}"


def told(name: str, args: dict[str, Any], answer: dict[str, Any]) -> str:
    """1 line about 1 request and its answer."""
    request = f"{name}({', '.join(f'{k}={v}' for k, v in args.items() if k != 'why')})"
    if not answer["ok"]:
        return f"{request}\n      -> {answer.get('refused') or answer.get('hold')}"
    if name == "run_dye_check":
        said = f"{answer['check']} {dye.IN_WORDS[answer['verdict']]}: {answer['why']}"
    elif name == "run_round":
        said = (f"{answer['plate']} {answer['status']}: Z-prime {answer['z_prime']}, controls of "
                f"every row pair within {answer['rows_pct']}% of the middle one, replicate CV "
                f"{answer['replicate_cv_pct']}%"
                + (f" ({answer['set_aside']})" if answer["set_aside"] else ""))
    elif name == "nominate":
        said = f"nominated {answer['nominated']} from {', '.join(answer['rounds'])}"
    else:
        said = answer.get("done") or answer.get("next") or "ok"
    return f"{request}\n      -> {said}"


async def drive(client: Client, rounds_only: bool = False, quiet: bool = False) -> str:
    async def tool(name: str, **args: Any) -> dict[str, Any]:
        result = await client.call_tool(name, args)
        answer = result.structured_content
        if not quiet and name not in ("lab_status", "read_model"):
            print("  " + told(name, args, answer), flush=True)
        return answer

    try:
        return await run(tool, check=not rounds_only)
    except Stopped as e:
        print(f"  the agent stopped: {e}")
        return ""


def truth(bench: Bench, scenario: str, results: dict[str, list[float]], nominated: str) -> str:
    """What was really going on, read from the bench after the run."""
    lines = [f"hidden truth: {SCENARIOS[scenario][0]}"]
    if results:
        real = bench.state["truth"]["cores"]
        middle = sum(real) / len(real)
        lines.append("core    really  learned")
        for c in Model(results).cores():
            effect = real[c["core"] - 1] - middle
            wrong = "  <- wrong" if abs(c["effect"] - effect) > 3 * c["sd"] else ""
            lines.append(f"  C{c['core']}   {effect:+.2f}   {c['effect']:+.2f} +/- "
                         f"{c['sd']:.2f}{wrong}")
    if nominated:
        everything = [library.compound(c, s) for c in range(1, library.CORES + 1)
                      for s in range(1, library.SIDE_GROUPS + 1)]
        best = max(everything, key=bench.pec50)
        lines.append(f"{nominated} really has a pEC50 of {bench.pec50(nominated):.2f}; the best "
                     f"of all {len(everything)} is {best} with {bench.pec50(best):.2f}")
    return "\n".join(lines)


async def through_every_layer(folder: Path, scenario: str, lose: str) -> bool:
    """Returns whether a compound was nominated and the record verifies."""
    env = {"LOOP_RUN": str(folder)} | ({"LOOP_FAULTS": f"{lose}=lost_reply:1"} if lose else {})
    server = StdioServerParameters(command=sys.executable, args=["-m", "loop.gateway"],
                                   cwd=ROOT, env=env)
    (folder / "servers").mkdir()
    with open(folder / "servers" / "gateway.log", "a") as log:
        async with Client(stdio_client(server, errlog=log)) as client:
            nominated = await drive(client)
            model = (await client.call_tool("read_model", {})).structured_content
            rounds = (await client.call_tool("lab_status", {})).structured_content["rounds"]
    events, ok, why = load(folder / "record.jsonl")
    print(f"run record: {len(events)} lines, "
          f"{'the hash chain verifies' if ok else 'BROKEN: ' + why}")
    with BenchFile(folder / "bench.json").open() as bench:
        print(truth(bench, scenario, {}, nominated))
        if nominated:
            real = bench.state["truth"]["cores"]
            for c in model["cores"]:
                effect = real[c["core"] - 1] - sum(real) / len(real)
                print(f"  C{c['core']}  really {effect:+.2f}  learned {c['effect']:+.2f} "
                      f"+/- {c['sd']:.2f}")
    print(f"rounds: {', '.join(r['plate'] + ' ' + r['status'] for r in rounds) or 'none'}")
    return bool(nominated) and ok


async def without_drivers(scenario: str, seed: int, study: str) -> None:
    where = BenchMemory(seed, SCENARIOS[scenario][1])
    harness = Harness(Local([kind(where) for kind in FAST]), study=study)
    async with Client(build(harness)) as client:
        nominated = await drive(client, rounds_only=bool(study))
    print(truth(where.bench, scenario, harness.results(), nominated))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="scenarios:\n" + "\n".join(f"  {name:13s} {what}"
                                           for name, (what, _) in SCENARIOS.items()))
    parser.add_argument("--scenario", choices=SCENARIOS, default="first_day", metavar="NAME")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--fast", action="store_true", help="leave out the drivers")
    parser.add_argument("--without-dye-check", action="store_true",
                        help="with --fast: only the plate's own controls")
    parser.add_argument("--lose", choices=("star", "el406", "incubator", "reader", "mover"),
                        default="", help="lose the answer to this instrument's first transfer, "
                        "dispense, store, read or move")
    parser.add_argument("--new", metavar="FOLDER", help="make a run folder and stop")
    args = parser.parse_args()
    if args.without_dye_check and not args.fast:
        parser.error("--without-dye-check needs --fast: the gateway always has its rules")
    if args.lose and (args.fast or args.new):
        parser.error("--lose needs the drivers, so it does not go with --fast or --new")
    if args.new:
        print(f"LOOP_RUN={new_folder(Path(args.new), args.scenario, args.seed)}")
        return
    print(f"{args.scenario}, seed {args.seed}. Everything is simulated.")
    started, done = time.time(), True
    if args.fast:
        asyncio.run(without_drivers(args.scenario, args.seed,
                                    "controls" if args.without_dye_check else ""))
    else:
        folder = new_folder(next_folder(args.scenario, args.seed), args.scenario, args.seed)
        done = asyncio.run(through_every_layer(folder, args.scenario, args.lose))
        print(f"folder: {os.path.relpath(folder)}")
    print(f"took {time.time() - started:.0f} s")
    sys.exit(0 if done or args.lose else 1)


if __name__ == "__main__":
    main()
