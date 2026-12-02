"""What an agent can see and do."""
import asyncio

import pytest
from mcp import Client

from loop import harness as h
from loop.agent import Stopped, run
from loop.gateway import build, tidy
from loop.model import Model
from loop.scenarios import SCENARIOS

TOOLS = {"lab_status": True, "run_dye_check": False, "apply_correction": False,
         "ask_for_service": False, "read_model": True, "run_round": False, "nominate": False,
         "read_record": True}


def with_client(harness, use):
    async def go():
        async with Client(build(harness)) as client:
            async def tool(name, **args):
                return (await client.call_tool(name, args)).structured_content

            return await use(client, tool)

    return asyncio.run(go())


def test_an_agent_sees_8_tools_and_no_instrument(lab):
    async def use(client, tool):
        return (await client.list_tools()).tools

    tools = with_client(lab().harness, use)
    assert {t.name: t.annotations.read_only_hint for t in tools} == TOOLS
    assert all(t.annotations.destructive_hint for t in tools if not TOOLS[t.name])
    assert all(t.description for t in tools)


def test_a_refusal_and_a_hold_are_answers(lab):
    it = lab()

    async def use(client, tool):
        refused = await tool("run_round", side_groups=list(range(1, 11)))
        it.bend["el406.dispense"] = TimeoutError()
        held = await tool("run_dye_check", handler="el406")
        return refused, held, await tool("lab_status")

    refused, held, status = with_client(it.harness, use)
    assert refused["ok"] is False and "certificate" in refused["refused"]
    assert held["ok"] is False and "on hold" in held["hold"]
    assert status["ok"] and "on hold" in status["hold"]


def test_2_requests_at_once_are_done_1_after_the_other(lab):
    it = lab()

    async def use(client, tool):
        return await asyncio.gather(tool("run_dye_check", handler="el406"),
                                    tool("run_dye_check", handler="star"))

    assert [a["verdict"] for a in with_client(it.harness, use)] == ["pass", "pass"]
    loads = [n for n, s in enumerate(it.steps) if s == "person.prepare_dye_plate"]
    wastes = [n for n, s in enumerate(it.steps) if s == "reader.read_plate"]
    assert loads[0] < wastes[0] < wastes[1] < loads[1]


def test_answers_hold_no_raw_reads_and_no_correction_numbers(lab):
    it = lab([{"part": "star", "number": 6, "gain": -0.2}])

    async def use(client, tool):
        return await tool("run_dye_check", handler="star")

    answer = with_client(it.harness, use)
    assert answer["verdict"] == "correct" and "reads" not in answer and "correction" not in answer


def test_answers_say_what_they_changed(lab):
    """The limits, the parts at fault, what was corrected, and what happened to the rounds."""
    it = lab([{"part": "star", "number": 6, "gain": -0.2, "after_plates": 1}])

    async def use(client, tool):
        for handler in ("el406", "star"):
            first = await tool("run_dye_check", handler=handler)
        await tool("run_round", side_groups=list(range(1, 11)))
        half = await tool("run_dye_check", handler="el406")
        failed = await tool("run_dye_check", handler="star")
        fixed = await tool("apply_correction", check=failed["check"])
        return first, half, failed, fixed

    first, half, failed, fixed = with_client(it.harness, use)
    assert first["rounds"] == {} and half["rounds"] == {"ASSAY-01": "open"}
    assert first["limits_error_and_cv_pct"] == {"2 uL": [8, 8], "5 uL": [6, 6], "20 uL": [5, 4]}
    assert first["limits"].keys() <= first["plate"].keys() | first["reader"].keys()
    assert all(first["plate"].get(k, first["reader"].get(k)) <= most
               for k, most in first["limits"].items())
    assert failed["rounds"] == {"ASSAY-01": "set aside"}
    assert (failed["verdict"], failed["part"], failed["numbers"]) == ("correct", "star", [6])
    asked = fixed["channels_1_to_8_now_asked_for"]["20 uL"]
    assert asked[5] > 24 and asked[:5] + asked[6:] == [20] * 7


def test_the_model_says_how_sure_it_is_of_its_5_best(lab):
    it = lab()
    it.qualify()
    it.do("run_round", list(range(1, 11)))

    async def use(client, tool):
        return await tool("read_model")

    answer = with_client(it.harness, use)
    for kind in ("strongest_expected", "strongest_measured"):
        assert len(answer[kind]) == 5
        assert all(0 < b["sd"] < 0.2 and len(b["readings"]) == 1 for b in answer[kind])
    nothing = with_client(lab().harness, use)
    assert nothing["strongest_expected"] == nothing["strongest_measured"] == []


def test_tidy_rounds_and_makes_keys_text():
    assert tidy({1: [1.23456, (2.0, "x")]}) == {"1": [1.235, [2.0, "x"]]}


# -- the scripted agent, through the gateway ------------------------------------------------------

EXPECTED = {  # scenario: (services asked for, corrections applied, rounds set aside)
    "healthy": ([], 0, 0),
    "first_day": ([("el406", 4)], 1, 0),
    "weak_channel": ([], 1, 0),
    "low_volume": ([], 1, 0),
    "short_draws": ([("star", 2)], 0, 0),
    "late_channel": ([], 1, 3),
    "weak_tube": ([("el406", 4)], 0, 0),
    "slow_pump": ([], 1, 0),
    "weak_stock": ([], 0, 0),
    "reader_rows": ([("reader", None)], 0, 0),
}


def test_every_scenario_has_an_expectation():
    assert EXPECTED.keys() == SCENARIOS.keys()


@pytest.mark.parametrize("scenario", EXPECTED)
def test_each_scenario_is_fixed_the_right_way_and_ends_in_a_nomination(lab, scenario):
    it = lab([dict(f) for f in SCENARIOS[scenario][1]], seed=7)
    asked = []

    async def use(client, tool):
        async def watched(name, **args):
            asked.append((name, args))
            return await tool(name, **args)

        return await run(watched)

    nominated = with_client(it.harness, use)
    services, corrections, aside = EXPECTED[scenario]
    assert [(a["part"], a["number"]) for n, a in asked if n == "ask_for_service"] == services
    assert sum(n == "apply_correction" for n, _ in asked) == corrections
    assert [r.status for r in it.harness.rounds] == ["set aside"] * aside + ["closed"] * 3
    assert nominated in it.harness.results()
    # 5 sd, not 3: even when nothing is wrong, some runs have a core more than 3 sd off (README).
    real = it.bench.state["truth"]["cores"]
    for c in Model(it.harness.results()).cores():
        assert abs(c["effect"] - (real[c["core"] - 1] - sum(real) / 8)) < 5 * c["sd"]


def test_without_the_dye_check_a_weak_channel_becomes_a_chemistry_rule(lab):
    """The plates pass every control they have, and the model is sure of a wrong number."""
    it = lab([{"part": "star", "number": 6, "gain": -0.4}], seed=7, study="controls")

    async def use(client, tool):
        return await run(tool, check=False)

    assert with_client(it.harness, use)
    assert [r.set_aside for r in it.harness.rounds] == [""] * 3
    real = it.bench.state["truth"]["cores"]
    core = Model(it.harness.results()).cores()[5]
    assert core["effect"] - (real[5] - sum(real) / 8) < -8 * core["sd"]


def test_the_agent_stops_at_a_hold(lab):
    it = lab()
    it.bend["star.transfer"] = TimeoutError()

    async def use(client, tool):
        with pytest.raises(Stopped, match="on hold"):
            await run(tool)

    with_client(it.harness, use)
    assert it.steps.count("star.transfer") == 1


def test_the_agent_stops_when_plates_run_out(lab, monkeypatch):
    monkeypatch.setattr(h, "MAX_DYE_PLATES", 3)
    it = lab()

    async def use(client, tool):
        with pytest.raises(Stopped, match="dye plates are used"):
            await run(tool)

    with_client(it.harness, use)


@pytest.mark.parametrize("unusable", [(1, 2), (2, 3)])
def test_the_agent_checks_the_el406_again_after_the_reader_was_serviced(lab, unusable):
    """2 STAR plates in a row cannot be trusted, at the start or at the end. That blames the
    reader, and its service ends the EL406's pass, which the STAR's next check needs."""
    it, plates = lab(diluent_ok=False), []

    async def call(instrument, tool, args, real=it.harness.call):
        if tool == "prepare_dye_plate":
            plates.append(args["handler"])
        answer = await real(instrument, tool, args)
        if tool == "read_plate" and args["protocol"] == "dye" and plates[-1] == "star" \
                and plates.count("star") in unusable:
            answer = answer | {"values": [0.5] * 384}
        return answer

    it.harness.call = call

    async def use(client, tool):
        return await run(tool)

    assert with_client(it.harness, use) in it.harness.results()
