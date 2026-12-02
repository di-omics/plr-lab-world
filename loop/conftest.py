"""Shared by the tests: a harness on a bench without drivers, and calls that can be bent."""
import asyncio

import pytest

from loop.bench import BenchMemory
from loop.fast import FAST, Local
from loop.harness import Harness


class Lab:
    """A harness, its bench and every step it sent. `bend` can change or fail an answer.

    Most tests check the STAR on its own, so to them the EL406 has just passed. The tests of that
    rule start without it.
    """

    def __init__(self, faults=(), seed=3, folder=None, study="", diluent_ok=True):
        self.where = BenchMemory(seed, list(faults))
        self.bench = self.where.bench
        self.local = Local([kind(self.where) for kind in FAST])
        self.steps: list[str] = []
        self.bend = {}  # step name -> function(answer) -> answer, or an exception to raise
        self.harness = Harness(self.call, folder, study, clock=lambda: None)
        self.harness.diluent_ok |= diluent_ok

    async def call(self, instrument, tool, args):
        step = f"{instrument}.{tool}"
        self.steps.append(step)
        answer = await self.local(instrument, tool, args)
        await asyncio.sleep(0)  # like a real call, let anything else that is waiting run
        bend = self.bend.get(step)
        if isinstance(bend, BaseException):
            raise bend
        return bend(answer) if bend else answer

    def do(self, request, *args, **kwargs):
        result = getattr(self.harness, request)(*args, **kwargs)
        return asyncio.run(result) if asyncio.iscoroutine(result) else result

    def qualify(self):
        for handler in ("el406", "star"):
            assert self.do("run_dye_check", handler)["verdict"] == "pass"


@pytest.fixture
def lab():
    return Lab
