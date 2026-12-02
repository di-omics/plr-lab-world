"""The run with a Claude agent in charge (blind_run/): its files agree with each other, with the
current code where they should, and with what its README says."""
import asyncio
import collections
import json
import math
import re
import statistics
from pathlib import Path

import pytest
from mcp import Client

from loop import assay, dye, gateway, library, model
from loop import harness as h
from loop.agent import run
from loop.bench import BenchMemory
from loop.fast import FAST, Local
from loop.harness import Harness, Refusal, digest
from loop.plates import ALL_WELLS
from loop.record import load, unanswered

HERE = Path(__file__).resolve().parent / "blind_run"
FAULTS = [{"part": "el406", "number": "all", "gain": -0.10},
          {"part": "star", "number": 2, "short": 0.3, "after_plates": 1}]


def events():
    found, ok, why = load(HERE / "record.jsonl")
    assert ok, why
    return found


def evidence(event):
    return json.loads(event["evidence"])


def close(a, b):
    """Equal, with numbers equal to 9 digits: math libraries differ in the last bits."""
    if isinstance(a, float) or isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    return a == b


def bench():
    """The bench at the end of the run, with its hidden truth."""
    it = BenchMemory(32, []).bench
    it.state = json.loads((HERE / "bench.json").read_text())
    return it


def test_its_record_verifies_and_every_step_was_answered():
    found = events()
    assert len(found) == 846 and unanswered(found) == []


def test_its_raw_reads_match_its_record():
    said = {e["step_op"].split()[0]: evidence(e)["reads_sha256"]
            for e in events() if "reads_sha256" in e["evidence"]}
    files = {p.stem: p for p in (HERE / "reads").iterdir()}
    assert files.keys() == said.keys() and len(files) == 21
    for name, path in files.items():
        assert digest(json.loads(path.read_text())) == said[name], name


def test_its_requests_are_the_ones_its_readme_counts():
    asked = [evidence(e)["request"] for e in events() if e["step_op"] == "asked for"]
    kinds = collections.Counter(request.split()[0] for request in asked)
    assert len(asked) == 24
    assert kinds == {"dye": 15, "round": 6, "apply": 1, "service": 1, "nominate": 1}


def test_the_bench_had_the_2_faults_and_the_current_code_makes_the_same_one():
    state = bench().state
    assert state["seed"] == 32
    assert [{k: v for k, v in f.items() if k != "fixed"} for f in state["faults"]] == [
        {"after_plates": 0} | FAULTS[0], FAULTS[1]]
    assert [f["fixed"] for f in state["faults"]] == [False, True]  # corrected, then serviced
    fresh = BenchMemory(32, FAULTS).bench.state
    assert all(close(fresh[k], state[k]) for k in ("truth", "elements", "hand_bias"))
    assert not close(BenchMemory(33, FAULTS).bench.state["truth"], state["truth"])


def test_the_rounds_that_counted_are_the_ones_its_readme_names():
    status = {e["step_op"].split()[0]: e["step_op"].split(" ", 1)[1] for e in events()
              if e["step_op"].startswith("ASSAY-")
              and e["step_op"].endswith((" closed", " set aside"))}
    assert status == {"ASSAY-01": "set aside"} | {f"ASSAY-0{n}": "closed" for n in range(2, 7)}


def test_it_nominated_the_strongest_compound_and_read_it_on_3_plates():
    truth = bench()
    everything = [library.compound(c, s) for c in range(1, library.CORES + 1)
                  for s in range(1, library.SIDE_GROUPS + 1)]
    ranked = sorted(everything, key=truth.pec50, reverse=True)
    nominated = [evidence(e)["compound"] for e in events() if e["step_op"] == "nominated"]
    assert nominated == ["C8-S47"] == ranked[:1] and ranked[2] == "C8-S67"
    assert (round(truth.pec50("C8-S47"), 2), round(truth.pec50("C8-S67"), 2)) == (7.77, 7.74)
    readings = []
    for plate in ("ASSAY-04", "ASSAY-05", "ASSAY-06"):
        read = json.loads((HERE / "reads" / f"{plate}.json").read_text())
        found = assay.score(read["counts"], read["side_groups"])["compounds"]
        readings.append(round(found["C8-S47"]["pec50"], 2))
    assert readings == [7.92, 7.92, 7.85]


def test_the_scripted_agent_on_the_same_bench_finds_both_faults_but_loses_3_rounds():
    where = BenchMemory(32, FAULTS)
    harness = Harness(Local([kind(where) for kind in FAST]))

    async def scripted():
        async with Client(gateway.build(harness)) as client:
            async def tool(name, **args):
                return (await client.call_tool(name, args)).structured_content
            return await run(tool)

    assert asyncio.run(scripted()) == "C8-S67"
    verdicts = [(c["handler"], c["verdict"], c.get("numbers")) for c in harness.checks.values()]
    assert ("el406", "correct", list(range(1, 9))) in verdicts
    assert ("star", "person", [2]) in verdicts and len(harness.checks) == 8
    assert [r.status for r in harness.rounds] == ["set aside"] * 3 + ["closed"] * 3
    tested = {side for r in harness.rounds for side in r.side_groups}
    assert 36 not in tested  # nor by the agent: see the test of the top 3


def test_the_3_strongest_lie_within_the_noise_of_1_reading_and_the_2nd_was_never_tested():
    truth = bench()
    top = sorted((library.compound(c, s) for c in range(1, library.CORES + 1)
                  for s in range(1, library.SIDE_GROUPS + 1)), key=truth.pec50, reverse=True)[:3]
    assert top == ["C8-S47", "C8-S36", "C8-S67"]
    assert [round(truth.pec50(name), 2) for name in top] == [7.77, 7.76, 7.74]
    assert truth.pec50(top[0]) - truth.pec50(top[2]) < model.NOISE_SD / 2
    tested = {side for e in events() if e["step_op"].endswith(" scored")
              for side in evidence(e)["side_groups"]}
    assert len(tested) == 41 and 36 not in tested


def test_assay_01_was_set_aside_rightly_its_core_2_wells_already_scattered():
    def median_cv(plate, core):
        read = json.loads((HERE / "reads" / f"{plate}.json").read_text())
        wells = dict(zip(ALL_WELLS, read["counts"]))
        return statistics.median(
            100 * statistics.stdev(x) / statistics.mean(x) for x in (
                [wells[w] for w in assay.block(core, column)] for column in range(1, 11)))

    assert (round(median_cv("ASSAY-01", 2), 1), round(median_cv("ASSAY-02", 2), 1)) == (9.6, 4.5)
    assert all(median_cv("ASSAY-01", core) < 6 for core in range(1, 9) if core != 2)


def test_every_star_check_it_made_would_be_refused_today():
    """The STAR may be checked only after the EL406 has passed since the last assay plate and
    since its last correction. None of its 8 came after such a pass."""
    passed, star_checks = False, 0
    for e in events():
        op, said = e["step_op"], evidence(e)
        if op == "asked for" and said["request"] == "dye check on star":
            star_checks += 1
            assert not passed
        elif op.endswith(" judged") and said["handler"] == "el406":
            passed = said["verdict"] == "pass"
        elif op.endswith(" scored") or op == "el406 corrected":
            passed = False
    assert star_checks == 8


def test_today_its_second_request_and_its_first_round_would_be_refused(lab):
    """It checked the STAR while the EL406 still needed its correction, so the STAR would get no
    certificate for the first round."""
    it = lab(FAULTS, seed=32, diluent_ok=False)
    assert it.do("run_dye_check", "el406")["verdict"] == "correct"
    with pytest.raises(Refusal, match="check the el406 first"):
        it.do("run_dye_check", "star")
    it.do("apply_correction", "DYE-01")
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    with pytest.raises(Refusal, match="the star has no certificate"):
        it.do("run_round", [11, 40, 48, 58, 60, 64, 72, 75, 85, 94])


def test_what_its_readme_says_changed_since_is_so(lab):
    it = lab(diluent_ok=False)

    async def ask():
        async with Client(gateway.build(it.harness)) as client:
            tools = {t.name: " ".join(t.description.split())
                     for t in (await client.list_tools()).tools}
            empty = (await client.call_tool("read_record", {})).structured_content
            return tools, empty

    tools, empty = asyncio.run(ask())
    assert empty["ok"] and empty["verifies"] and empty["events"] == 0
    assert h.MAX_WHY == 1000
    assert all("up to 1,000 characters" in tools[name] for name in ("ask_for_service", "nominate"))
    assert "this plate alone" in tools["run_round"]
    assert "every reading in use" in tools["read_model"]
    assert "noise of 0.10" in tools["read_model"] and "listed by number" in tools["read_model"]
    assert "100 nM" in gateway.INSTRUCTIONS and model.NOISE_SD == 0.10
    assert "if no dye plates are left" in tools["nominate"]
    assert {"smallest_uL", "largest_uL"} <= set(h.Certificate.__dataclass_fields__)
    report = it.do("run_dye_check", "el406")
    limited = {c.name for gate in (dye.PLATE_GATE, dye.READER_GATE, dye.PATTERN_GATE)
               for c in gate.criteria}
    assert set(report["limits"]) == limited  # but not the handler's numbers, as the README says
    assert set(report["handler_values"]).isdisjoint(report["limits"])
    it.do("run_dye_check", "star")
    it.do("run_round", list(range(1, 11)))
    found = it.do("model")
    for entry in found["strongest_expected"] + found["strongest_measured"]:
        assert entry["readings"] and {"pec50", "sd"} <= set(entry)


def test_its_readme_says_what_the_files_show():
    text = " ".join((HERE / "README.md").read_text().split())
    report = json.loads((HERE / "agent-report.json").read_text())
    assert len(report["requests"]) == 24 and len(report["confusing"]) == 11
    assert "65% to 80% chance that C8-S47 is the stronger" in report["reasoning"]
    other = " ".join(report["other_commands"])
    assert "lab_status 9 times, read_model 7 times and read_record 4 times" in other
    for said in ("Claude Opus 5.5", "seed 32", "24 requests that act on the lab: 15 dye checks, "
                 "6 rounds, 1 correction, 1 service and 1 nomination", "looked 21 times without "
                 "acting: the tool list once, the status 9 times, the model 7 times and the "
                 "record 4 times", "a median CV of 9.6%, against 4.5% on ASSAY-02",
                 "C8-S47, the strongest of all 768 compounds", "a real pEC50 of 7.77",
                 "7.92, 7.92 and 7.85", "846 lines", "C8-S67, the 3rd strongest (7.74)",
                 "8 dye plates where the agent used 15", "lost all 3 (ASSAY-01 to ASSAY-03)",
                 "(7.77, 7.76 and 7.74)", "65% to 80%", "the same 846 steps", "all 8 of its STAR "
                 "checks would be refused", "11 points"):
        assert said in text, said


def test_no_folder_of_the_computer_it_ran_on_is_in_its_files():
    for path in HERE.rglob("*"):
        if path.is_file():
            text = path.read_text()
            assert text.isascii(), path
            assert not re.search(r"/Users/|/private/|/home/|/tmp/|/var/folders|/Volumes/|~/|"
                                 r"Downloads|scratchpad|[A-Z]:\\", text), path
    assert "cd <its own folder> at the start" in (HERE / "agent-report.json").read_text()
    prompt = (HERE / "prompt.md").read_text()
    assert "Something may or may not be wrong with the lab" in prompt
    assert "<a copy of this repository> <its own folder> && cd <its own folder>" in prompt
