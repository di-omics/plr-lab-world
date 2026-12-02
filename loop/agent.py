"""A scripted agent. It uses the gateway's tools like any other agent, and nothing else.

It stands in for a model where the steps have to be the same every time: the tests, the study
and the recorded runs. It follows each verdict, so what it shows is the harness, not judgment.
To put a language model in its place, point an MCP client at the gateway (README.md).
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

Tool = Callable[..., Awaitable[dict[str, Any]]]
ROUNDS = 3
TRIES = 8  # checks of 1 handler in a row before the agent gives up


class Stopped(Exception):
    """A refusal or a hold the script has no answer to."""


async def run(tool: Tool, rounds: int = ROUNDS, check: bool = True) -> str:
    """Work until a compound is nominated and return it. Raises Stopped if that is not possible.

    `check=False` is for the study: straight to the rounds, without a dye check.
    """

    async def ask(name: str, **args: Any) -> dict[str, Any]:
        answer = await tool(name, **args)
        if not answer["ok"]:
            raise Stopped(answer.get("refused") or answer.get("hold"))
        return answer

    async def qualify(handler: str) -> None:
        for _ in range(TRIES):
            report = await ask("run_dye_check", handler=handler)
            if report["verdict"] == "pass":
                return
            if report["verdict"] == "correct":
                await ask("apply_correction", check=report["check"])
            elif report["verdict"] == "person":
                for number in report["numbers"] or [None]:
                    await ask("ask_for_service", part=report["part"], number=number,
                              why=f"{report['check']}: {report['why']}")
                if report["part"] == "reader" and handler == "star":
                    await qualify("el406")  # it adds the diluent, so it goes first (rule 1)
        raise Stopped(f"the {handler} did not pass after {TRIES} checks")

    while True:
        status = await ask("lab_status")
        in_use = [r for r in status["rounds"] if r["status"] != "set aside"]
        if len(in_use) < rounds:
            ready = status["certificates"]
            missing = [h for h in ("el406", "star")
                       if ready.get(h, {"plates_left": 0})["plates_left"] < 1]
            if check and missing:  # 1 at a time: servicing the reader ends both certificates
                await qualify(missing[0])
                continue
            model = await ask("read_model")
            await ask("run_round", side_groups=model["next_side_groups"])
        elif check and any(r["status"] == "open" for r in in_use):
            for handler in ("el406", "star"):
                await qualify(handler)
        else:
            best = (await ask("read_model"))["strongest_expected"][0]["compound"]
            await ask("nominate", compound=best, why="strongest expected of those tested")
            return best
