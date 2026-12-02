"""The study behind the numbers in README.md. No drivers, so it takes minutes, not days.

    uv run python -m loop.study              # run it all and write results/ (a few minutes)
    uv run python -m loop.study --summary    # print the tables from results/
    uv run python -m loop.study --readme     # put the tables from results/ into README.md

Part 1, checks: 1 dye plate per simulated bench, judged 3 ways. The call is right if the handler
is blamed when it is at fault, and not blamed when it is not. All 3 use the same limits.
  CV and median  at the assay's volume, the CV of all wells and each channel or tube against the
                 middle one: the 2 limits of read_check.py in agentic-lab-guide, together
  1 volume       at the assay's volume, the error of each channel or tube against hand-pipetted
                 wells of the same dye, and its CV: the idea of la05 in lab-automation-evals
  this check     dye.py: the plate, then the reader, then the handler at 3 volumes
The first 2 use only the first read. The published versions have their own volumes, plates and
limits, so this compares ideas, not those tools.

Part 2, blind spots: 1 dye plate per bench again, with something wrong that the check cannot
see, or can only see when it is large. What the check says about the first plate is counted.

Part 3, campaigns: 3 rounds and a nomination, run 3 ways. A plate that fails its controls is
thrown out, and a run stops without an answer when its 6 assay plates are used up. A core is
misjudged if its effect is more than 3 of the model's own standard deviations from the truth.
  Z-prime    only Z-prime, at least 0.5
  controls   Z-prime, and controls that agree across the row pairs: no extra plates needed
  dye check  all the rules in harness.py

Every fault size is made up, so the rates describe this simulation and no real lab. In most
rows, the channel, tube, row, row pair or column that is at fault moves from bench to bench.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Callable

from mcp import Client

from . import assay, dye, library
from .agent import ROUNDS, Stopped, run
from .bench import Bench, BenchMemory
from .fast import FAST, Local
from .gateway import build
from .harness import Harness
from .model import Model
from .plates import ELEMENTS, column_of, element_of
from .record import load

RESULTS = Path(__file__).resolve().parent / "results"
CHECKS, CAMPAIGNS = 200, 100  # benches per row
ASSAY_UL = {"star": assay.DOSE_UL, "el406": assay.CELLS_UL}
ARMS = {"z_prime": "Z-prime", "controls": "Controls", "": "Dye check"}  # harness.py, `study`

Faults = Callable[[int], list[dict]]  # which element is at fault -> the faults
NOTHING = -1.1  # a gain that delivers nothing at all


def reader_rows(gain: float, *firsts: int, size: int = 1) -> list[dict]:
    """Reader faults: each one starts at a row and covers `size` rows."""
    return [{"part": "reader", "rows": [first, first + size - 1], "gain": gain}
            for first in firsts]


def reader_faults(handler: str) -> dict[str, tuple[str, str, bool, Faults]]:
    name = handler.upper()
    return {
        f"{handler}_reader": (
            handler, f"reader 10% low on 1 row pair, {name} fine", False,
            lambda n: reader_rows(-0.10, 2 * n - 1, size=2)),
        f"{handler}_mirror": (
            handler, f"reader 10% low on 2 mirrored row pairs, {name} fine", False,
            lambda n: reader_rows(-0.10, 2 * n - 1, 17 - 2 * n, size=2)),
        f"{handler}_rows": (
            handler, f"reader 6% low on 2 mirrored rows, {name} fine", False,
            lambda n: reader_rows(-0.06, n, 17 - n)),
        f"{handler}_columns": (
            handler, f"reader 6% low on 2 mirrored columns, {name} fine", False,
            lambda n: [{"part": "reader", "columns": [c, c], "gain": -0.06}
                       for c in (n + 2, 23 - n)]),
        f"{handler}_edge": (
            handler, f"reader 4% low in its outermost wells, {name} fine", False,
            lambda n: [{"part": "reader", "rings": 1, "gain": -0.04}]),
        f"{handler}_block": (
            handler, f"reader 10% low in 1 block (rows C to H, columns 2 to 11), {name} fine",
            False, lambda n: [{"part": "reader", "rows": [3, 8], "columns": [2, 11],
                               "gain": -0.10}])}


CHECK_ROWS: dict[str, tuple[str, str, bool, Faults]] = {
    # name: (handler, what is wrong, is the handler at fault, the faults)
    "star_healthy": ("star", "nothing", False, lambda n: []),
    "star_low": ("star", "1 channel 20% low", True,
                 lambda n: [{"part": "star", "number": n, "gain": -0.20}]),
    "star_high": ("star", "1 channel 15% high", True,
                  lambda n: [{"part": "star", "number": n, "gain": 0.15}]),
    "star_head_low": ("star", "all 8 channels 12% low", True,
                      lambda n: [{"part": "star", "number": "all", "gain": -0.12}]),
    "star_offset": ("star", "all 8 channels 0.4 uL short at every volume", True,
                    lambda n: [{"part": "star", "number": "all", "offset": -0.4}]),
    "star_short": ("star", "1 channel draws only half, 3 times in 10", True,
                   lambda n: [{"part": "star", "number": n, "short": 0.3}]),
    "star_empty": ("star", "all 8 channels deliver nothing", True,
                   lambda n: [{"part": "star", "number": "all", "gain": NOTHING}]),
    "star_dye": ("star", "every dye stock 12% weak, STAR fine", False,
                 lambda n: [{"part": "dye", "handler": "star", "number": k, "gain": -0.12}
                            for k in (1, 2, 3)]),
    **reader_faults("star"),
    "el406_healthy": ("el406", "nothing", False, lambda n: []),
    "el406_low": ("el406", "1 tube 20% low", True,
                  lambda n: [{"part": "el406", "number": n, "gain": -0.20}]),
    "el406_pump": ("el406", "all 8 tubes 10% low", True,
                   lambda n: [{"part": "el406", "number": "all", "gain": -0.10}]),
    "el406_scatter": ("el406", "1 tube with a CV of about 14%", True,
                      lambda n: [{"part": "el406", "number": n, "cv": 0.12}]),
    "el406_empty": ("el406", "all 8 tubes deliver nothing, as if the pump did not turn", True,
                    lambda n: [{"part": "el406", "number": "all", "gain": NOTHING}]),
    "el406_dye": ("el406", "dye bottle 12% weak, EL406 fine", False,
                  lambda n: [{"part": "dye", "handler": "el406", "number": 1, "gain": -0.12}]),
    **reader_faults("el406"),
}
MIDDLE = {"part": "reader", "rows": [7, 10], "columns": [7, 18]}
BLIND_ROWS: dict[str, tuple[str, Callable[[str], list[dict]], dict[str, float]]] = {
    # name: (what is wrong, the faults for a handler, what is different about the hand)
    **{f"hand_{'low' if off < 0 else 'high'}_{abs(off):.0%}": (
        f"hand pipette {abs(off):.0%} {'low' if off < 0 else 'high'}, handler fine",
        lambda handler: [], {"hand_bias": off}) for off in (-0.01, -0.02, -0.03, -0.04, 0.04)},
    "hand_hides": ("hand pipette 10% low, handler 12% low",
                   lambda handler: [{"part": handler, "number": "all", "gain": -0.12}],
                   {"hand_bias": -0.10}),
    **{f"hand_cv_{cv:.0%}": (f"CV by hand {cv:.0%}, handler fine", lambda handler: [],
                             {"hand_cv": cv}) for cv in (0.02, 0.03, 0.04)},
    **{f"middle_{low:.0%}": (
        f"reader {low:.0%} low in the middle (rows G to J, columns 7 to 18), handler fine",
        lambda handler, low=low: [MIDDLE | {"gain": -low}], {}) for low in (0.04, 0.06, 0.08)},
    "rows_4%": ("reader 4% low on 2 mirrored rows (C and N), handler fine",
                lambda handler: reader_rows(-0.04, 3, 14), {}),
    "blocks_10%": ("reader 10% low in 2 mirrored blocks between the hand-pipetted columns (rows C "
                   "to F in columns 4 to 9, rows K to N in columns 16 to 21), handler fine",
                   lambda handler: [{"part": "reader", "rows": [3, 6], "columns": [4, 9],
                                     "gain": -0.10},
                                    {"part": "reader", "rows": [11, 14], "columns": [16, 21],
                                     "gain": -0.10}], {}),
    "rare_short": ("1 channel or tube draws only half, 3 times in 100",
                   lambda handler: [{"part": handler, "number": 3, "short": 0.03}], {}),
}
CAMPAIGN_ROWS: dict[str, tuple[str, Faults]] = {
    "healthy": ("nothing", lambda n: []),
    "tube": ("1 EL406 tube 20% low", lambda n: [{"part": "el406", "number": n, "gain": -0.20}]),
    "tube_small": ("1 EL406 tube 10% low",
                   lambda n: [{"part": "el406", "number": n, "gain": -0.10}]),
    "channel": ("1 STAR channel 20% low",
                lambda n: [{"part": "star", "number": n, "gain": -0.20}]),
    "channel_40": ("1 STAR channel 40% low",
                   lambda n: [{"part": "star", "number": n, "gain": -0.40}]),
    "short": ("1 STAR channel draws only half, 3 times in 10",
              lambda n: [{"part": "star", "number": n, "short": 0.3}]),
    "reader": ("reader 10% low on 2 rows, in every read",
               lambda n: reader_rows(-0.10, 2 * n - 1, size=2)),
    "reader_cells": ("reader 6% low on 2 rows, but only when it reads cells",
                     lambda n: [f | {"protocol": "cells"}
                                for f in reader_rows(-0.06, 2 * n - 1, size=2)]),
    "late_tube": ("1 EL406 tube 20% low, starting after the first assay plate",
                  lambda n: [{"part": "el406", "number": n, "gain": -0.20, "after_plates": 1}]),
}


def at_fault(seed: int) -> int:
    return seed % 8 + 1


def bench_and_harness(seed: int, faults: list[dict], arm: str = ""
                      ) -> tuple[BenchMemory, Harness]:
    where = BenchMemory(seed, faults)
    return where, Harness(Local([kind(where) for kind in FAST]), study=arm)


# -- part 1 ----------------------------------------------------------------------------------


def simpler_checks(design: dye.Design, first: list[float]) -> dict[str, bool]:
    """Would 2 simpler checks blame the handler? Both look only at the volume the assay uses."""
    volume = ASSAY_UL[design.handler]
    most_error, most_cv = design.limits[volume]
    columns = dye.handler_columns(design)
    share = {name: 1 + off / 100 for name, off in dye.wells_off(design, first).items()
             if columns[column_of(name)] == volume}  # of the target, by wells of the same dye
    wells = {e: [x for name, x in share.items() if element_of(name) == e] for e in ELEMENTS}
    means = {e: statistics.mean(values) for e, values in wells.items()}
    middle = statistics.median(means.values())
    return {
        "relative": middle <= 0 or dye.cv(list(share.values())) > most_cv
        or any(abs(100 * (m / middle - 1)) > most_error for m in means.values()),
        "one_volume": any(abs(100 * (means[e] - 1)) > most_error or dye.cv(wells[e]) > most_cv
                          for e in ELEMENTS)}


def check_once(job: tuple[str, int]) -> dict[str, Any]:
    row, seed = job
    handler, _, fault, faults = CHECK_ROWS[row]
    _, harness = bench_and_harness(seed, faults(at_fault(seed)))
    harness.diluent_ok = True  # each plate stands alone here, and gets the diluent it should
    asyncio.run(harness.run_dye_check(handler))
    report = harness.checks["DYE-01"]
    blames = simpler_checks(dye.DESIGNS[handler], report["reads"]["first"])
    blames["this_check"] = report["part"] == handler
    return {"row": row, "seed": seed, "verdict": report["verdict"], "part": report["part"],
            "numbers": " ".join(map(str, report["numbers"])),
            **{name: int(blamed == fault) for name, blamed in blames.items()}}


# -- part 2 ----------------------------------------------------------------------------------


def blind_once(job: tuple[str, str, int]) -> dict[str, Any]:
    row, handler, seed = job
    _, faults, hand = BLIND_ROWS[row]
    where, harness = bench_and_harness(seed, faults(handler))
    where.bench.state |= hand
    harness.diluent_ok = True
    report = asyncio.run(harness.run_dye_check(handler))
    return {"row": row, "handler": handler, "seed": seed, "verdict": report["verdict"],
            "part": report["part"]}


# -- part 3 ----------------------------------------------------------------------------------


def campaign_once(job: tuple[str, int, str]) -> dict[str, Any]:
    row, seed, arm = job
    number = at_fault(seed)
    where, harness = bench_and_harness(seed, CAMPAIGN_ROWS[row][1](number), arm)

    async def go() -> str:
        async with Client(build(harness)) as client:
            async def tool(name: str, **args: Any) -> dict[str, Any]:
                return (await client.call_tool(name, args)).structured_content

            try:
                return await run(tool, check=not arm)
            except Stopped:
                return ""

    nominated, best = asyncio.run(go()), best_possible(where.bench)
    out: dict[str, Any] = {
        "row": row, "seed": seed, "arm": arm or "dye_check", "nominated": nominated,
        "best": best,
        "assay_plates": len(harness.rounds), "dye_plates": len(harness.checks),
        "low_z_plates": sum(r.z_prime < 0.5 for r in harness.rounds),
        "replicate_cv": round(statistics.mean(r.replicate_cv_pct for r in harness.rounds), 2)
        if harness.rounds else ""}
    used = [r for r in harness.rounds if not r.set_aside]
    for rounds in range(1, ROUNDS + 1):  # what the model believed after each round in use
        effect, sd, worst, wrong = judge(where, used[:rounds], number) \
            if len(used) >= rounds else ("", "", "", "")
        out |= {f"error_{rounds}": effect, f"sd_{rounds}": sd}
        if rounds == ROUNDS:
            out |= {"worst_error": worst, "misjudged": wrong}
    out["regret"] = round(where.bench.pec50(best) - where.bench.pec50(nominated), 4) \
        if nominated else ""
    return out


def judge(where: BenchMemory, rounds: list, number: int) -> tuple[float, float, float, int]:
    """(error of the core in the affected rows, the model's sd for it, the largest error of any
    core, how many cores are misjudged)."""
    results: dict[str, list[float]] = {}
    for r in rounds:
        for name, value in r.compounds.items():
            results.setdefault(name, []).append(value["pec50"])
    real = where.bench.state["truth"]["cores"]
    middle = sum(real) / len(real)
    cores = Model(results).cores()
    off = [c["effect"] - (real[c["core"] - 1] - middle) for c in cores]
    return (round(off[number - 1], 4), round(cores[number - 1]["sd"], 4),
            round(max(abs(x) for x in off), 4),
            sum(abs(x) > 3 * c["sd"] for x, c in zip(off, cores)))


def best_possible(bench: Bench) -> str:
    """The strongest of all 768 compounds, tested or not."""
    return max((library.compound(c, s) for c in range(1, library.CORES + 1)
                for s in range(1, library.SIDE_GROUPS + 1)), key=bench.pec50)


# -- results ---------------------------------------------------------------------------------


def write(name: str, rows: list[dict[str, Any]]) -> None:
    with open(RESULTS / name, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read(name: str) -> list[dict[str, str]]:
    with open(RESULTS / name, newline="") as fh:
        return list(csv.DictReader(fh))


def limits_table() -> list[str]:
    """Every limit of the dye check, taken from the gates and the designs."""
    out = ["| Question | What is measured | Most allowed |", "|---|---|---|"]
    for question, what, name, unit in (
            ("1. The plate", "How much the 2 reads differ from well to well", "reads_apart_pct",
             "%"),
            ("", "Standard deviation of the blanks", "blank_sd_od", " OD"),
            ("", "How far a standard is off the line", "standard_off_pct", "%"),
            ("", "CV of the stock wells, for each stock", "stock_cv_pct", "%"),
            ("", "How far a stock is off", "stock_off_pct", "%"),
            ("2. The reader", "Difference between the 2 reads in a row or column", "turn_pct", "%"),
            ("", "How far the hand-pipetted wells in 2 rows are off the others", "hand_rows_pct",
             "%"),
            ("", "Difference between 2 hand-pipetted columns", "hand_columns_pct", "%"),
            ("", "How far a column is off, for at least 6 of the 8 channels or tubes together "
                 f"and by more than {dye.STANDS_OUT:g} standard errors", "column_pct", "%")):
        out.append(f"| {question} | {what} | {dye.LIMITS[name]:g}{unit} |")
    for design in dye.DESIGNS.values():
        uL = [f"{v:g}" for v in design.volumes]
        which = f"{design.handler.upper()}, each {design.element} at {', '.join(uL)} uL"
        for n, what in enumerate(("error", "CV")):
            question = "3. The handler" if design.handler == "star" and not n else ""
            out.append(f"| {question} | {which}: {what} | " + ", ".join(
                f"{design.limits[v][n]:g}%" for v in design.volumes) + " |")
    return out + ["| | An error that can be corrected, counting earlier corrections | "
                  f"{dye.LARGEST_CORRECTION_PCT:g}% |"]


def checks_table() -> list[str]:
    """Each number: how many of the 200 plates got the right call. Last, what this check said."""
    out = ["| Handler | What is wrong | CV and median | 1 volume | This check | What this check "
           "said |", "|---|---|---|---|---|---|"]
    rows = read("checks.csv")
    for name, (handler, what, _, _) in CHECK_ROWS.items():
        mine = [r for r in rows if r["row"] == name]
        cells = [str(sum(int(r[k]) for r in mine)) for k in ("relative", "one_volume",
                                                             "this_check")]
        said = Counter(outcome(r) for r in mine).most_common()
        out.append(f"| {handler.upper()} | {what} | " + " | ".join(cells) + " | "
                   + ", ".join(f"{word} {n}" for word, n in said) + " |")
    return out


def blind_table() -> list[str]:
    """What the check said about the first plate, out of 200 for each handler."""
    out = ["| What is wrong | STAR | EL406 |", "|---|---|---|"]
    rows = read("blind_spots.csv")
    for name, (what, _, _) in BLIND_ROWS.items():
        cells = []
        for handler in dye.DESIGNS:
            said = Counter(outcome(r) for r in rows
                           if (r["row"], r["handler"]) == (name, handler)).most_common()
            cells.append(", ".join(f"{word} {n}" for word, n in said))
        out.append(f"| {what} | {' | '.join(cells)} |")
    return out


def outcome(row: dict[str, str]) -> str:
    if row["verdict"] == "person":
        return "service the reader" if row["part"] == "reader" else "service"
    return {"correct": "correction", "repeat": "new plate"}.get(row["verdict"], row["verdict"])


def campaigns(row: str, arm: str) -> list[dict[str, str]]:
    return [r for r in read("campaigns.csv") if r["row"] == row and r["arm"] == (arm or
                                                                                "dye_check")]


def campaigns_table() -> list[str]:
    """Each cell: how many runs misjudged a core, of the runs that gave an answer, and the
    largest error of a core in pEC50, averaged over those runs."""
    out = ["| What is wrong | " + " | ".join(ARMS.values())
           + " | Plates (dye check): dye + assay |", "|---|---|---|---|---|"]
    for row, (what, _) in CAMPAIGN_ROWS.items():
        cells = []
        for arm in ARMS:
            done = [r for r in campaigns(row, arm) if r["nominated"]]
            if done:
                wrong = sum(int(r["misjudged"]) > 0 for r in done)
                largest = statistics.mean(float(r["worst_error"]) for r in done)
                cells.append(f"{wrong} of {len(done)} ({largest:.2f})")
            else:
                cells.append("no answer")
        plates = " + ".join(f"{statistics.mean(int(r[k]) for r in campaigns(row, '')):.1f}"
                            for k in ("dye_plates", "assay_plates"))
        out.append(f"| {what} | {' | '.join(cells)} | {plates} |")
    return out


def confidence_table(row: str = "channel_40", arm: str = "controls") -> list[str]:
    """How wrong and how sure the model is after each round, without the dye check."""
    out = ["| After round | Error of the affected core | The model's own sd | Error / sd |",
           "|---|---|---|---|"]
    rows = [r for r in campaigns(row, arm) if r["error_3"]]
    for n in range(1, ROUNDS + 1):
        error = statistics.mean(float(r[f"error_{n}"]) for r in rows)
        sd = statistics.mean(float(r[f"sd_{n}"]) for r in rows)
        out.append(f"| {n} | {error:+.2f} | {sd:.3f} | {abs(error) / sd:.1f} |")
    return out


def nominee_line() -> list[str]:
    """How far the nominated compound is from the best one, smallest and largest row average."""
    said = {}
    for arm in ARMS:
        gaps = []
        for row in CAMPAIGN_ROWS:
            done = [float(r["regret"]) for r in campaigns(row, arm) if r["nominated"]]
            if done:
                gaps.append(statistics.mean(done))
        said[arm] = f"{min(gaps):.2f} to {max(gaps):.2f}"
    return ["On average, the pEC50 of the nominated compound is a little below that of the "
            f"strongest of all 768: {said['z_prime']} below with Z-prime only, "
            f"{said['controls']} with the controls, and {said['']} with the dye check."]


def best_core_table() -> list[str]:
    """Only runs where the fault sits on the core of the best compound: how many nominated a
    compound on that core, of those that gave an answer."""
    out = ["| What is wrong | " + " | ".join(ARMS.values()) + " |", "|---|---|---|---|"]
    for row, (what, _) in CAMPAIGN_ROWS.items():
        cells = []
        for arm in ARMS:
            done = [r for r in campaigns(row, arm) if r["nominated"]
                    and library.parse(r["best"])[0] == at_fault(int(r["seed"]))]
            kept = sum(library.parse(r["nominated"])[0] == library.parse(r["best"])[0]
                       for r in done)
            cells.append(f"{kept} of {len(done)}" if done else "no answer")
        out.append(f"| {what} | {' | '.join(cells)} |")
    return out


def sample_line() -> list[str]:
    """What the recorded run in sample/ is made of."""
    events, ok, why = load(Path(__file__).resolve().parent / "sample" / "record.jsonl")
    if not ok:
        raise SystemExit(f"the sample record does not verify: {why}")
    done = [e for e in events if json.loads(e["evidence"]).get("phase") == "outcome"]
    frames = sum(json.loads(e["evidence"])["sent"] for e in done if e["instrument"] == "star")
    asked = sum(e["step_op"] == "asked for" for e in events)
    return [f"In the recorded run ([sample/](sample)), {asked} requests from the agent became "
            f"{len(done)} instrument steps and {frames:,} messages to the STARlet. Its record has "
            f"{len(events)} lines, and the hash chain verifies. Looking at the status or the model "
            "changes nothing, so it is not recorded."]


TABLES = {"limits": limits_table, "checks": checks_table, "blind spots": blind_table,
          "campaigns": campaigns_table, "confidence": confidence_table, "nominee": nominee_line,
          "best core": best_core_table, "sample": sample_line}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--summary", action="store_true", help="only print the tables")
    parser.add_argument("--readme", action="store_true", help="only update README.md")
    args = parser.parse_args()
    if not (args.summary or args.readme):
        RESULTS.mkdir(exist_ok=True)
        with Pool() as pool:
            write("checks.csv", pool.map(check_once, [
                (row, seed) for row in CHECK_ROWS for seed in range(CHECKS)], chunksize=20))
            write("blind_spots.csv", pool.map(blind_once, [
                (row, handler, seed) for row in BLIND_ROWS for handler in dye.DESIGNS
                for seed in range(CHECKS)], chunksize=20))
            write("campaigns.csv", pool.map(campaign_once, [
                (row, seed, arm) for row in CAMPAIGN_ROWS for arm in ARMS
                for seed in range(CAMPAIGNS)], chunksize=5))
    if args.readme:
        path = Path(__file__).resolve().parent / "README.md"
        text = path.read_text()
        for name, table in TABLES.items():
            start, end = f"<!-- {name} -->\n", f"<!-- end {name} -->"
            before, _, rest = text.partition(start)
            text = before + start + "\n".join(table()) + "\n" + end + rest.partition(end)[2]
        path.write_text(text)
        return
    for table in TABLES.values():
        print("\n".join(table()) + "\n")


if __name__ == "__main__":
    main()
