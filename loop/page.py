"""Build loop.html from the recorded run in sample/ and the study in results/.

    uv run python -m loop.page                 # write ../loop.html
    uv run python -m loop.page --out FILE      # write it somewhere else

Everything on the page comes from files: the run record and raw reads of 1 run through every
layer (sample/), and the study's results. The hidden truth comes from the run's scenario and
seed. The page opens offline. To record a new run: uv run python -m loop.run, copy record.jsonl
and reads/ from its folder into sample/, and set SCENARIO and SEED below. Then write
DYE-03-first.csv and DYE-03-second.csv in sample/ again from reads/DYE-03.json, for README's
example of loop.score (test_page.py checks that they match).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import statistics
from pathlib import Path
from typing import Any, Optional

from . import assay, dye, library, study
from .bench import Bench
from .model import Model
from .plates import ALL_WELLS
from .record import load
from .scenarios import SCENARIOS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SAMPLE = HERE / "sample"
SCENARIO, SEED = "first_day", 7  # what the recorded run was started with
WIRE = 118  # characters of a frame to show


def requests(sample: Path = SAMPLE) -> list[dict[str, Any]]:
    """The agent's requests in the record, each with the instrument steps it became, its answer,
    and the rounds that were set aside by then."""
    events, ok, why = load(sample / "record.jsonl")
    if not ok:
        raise SystemExit(f"the sample record does not verify: {why}")
    out: list[dict[str, Any]] = []
    aside: set[str] = set()
    for event in events:
        what, evidence = event["step_op"], json.loads(event["evidence"])
        plate = what.split()[0]
        if what == "asked for":
            out.append({"request": evidence["request"], "steps": [], "answer": "", "then": [],
                        "closed": []})
        elif evidence.get("phase") == "outcome":
            wire = (evidence["wire"] or [""])[0]
            out[-1]["steps"].append({
                "step": what, "said": evidence["evidence"], "sent": evidence["sent"],
                "by": event["attestation"],
                "wire": wire if len(wire) <= WIRE else wire[:WIRE] + " ..."})
        elif what.endswith("judged"):
            out[-1] |= {"plate": plate,
                        "answer": f"{dye.IN_WORDS[evidence['verdict']]}. "
                                  f"{named(evidence['why'])}."}
        elif what.endswith("scored"):
            out[-1] |= {"plate": plate, "answer":
                        f"The round is set aside: {evidence['why']}." if evidence["why"] else
                        f"Z-prime {evidence['z_prime']:.2f}. No row pair's controls are more than "
                        f"{evidence['rows_pct']:.1f}% off the middle one's. The round stays open "
                        "until both handlers pass another check."}
            aside |= {plate} if evidence["why"] else set()
        elif what.endswith("set aside"):
            out[-1]["then"].append(f"{plate} is set aside: {evidence['why']}.")
            aside.add(plate)
        elif what.endswith("closed"):
            out[-1]["closed"].append(plate)
        elif what.endswith("corrected"):
            out[-1]["answer"] = "Corrected. It gets no certificate until a new check passes."
        elif what == "nominated":
            out[-1]["answer"] = nominated(evidence["compound"])
        elif what in ("refused", "hold"):
            out[-1]["answer"] = f"{what.capitalize()}: {evidence['why']}."
        out[-1]["aside"] = sorted(aside)
    for r in out:
        closed, then = r.pop("closed"), r.pop("then")
        if closed:
            then.append(f"Both handlers have now passed on either side of {listed(closed)}, so "
                        f"{'it counts' if len(closed) == 1 else 'they count'}.")
        # A service is answered by its step. Any other request without an answer was cut short.
        answer = r["answer"] or (r["steps"][-1]["said"] + "." if any(
            s["step"] == "person.service" for s in r["steps"]) else "The record ends here.")
        r["answer"] = " ".join(named(text) for text in (answer, *then))
    return out


def nominated(compound: str) -> str:
    core, side = library.parse(compound)
    bench = truth()
    best = study.best_possible(bench)
    return (f"Nominated {compound}: core {core} with side group {side}. The run is over. In the "
            f"hidden truth its pEC50 is {bench.pec50(compound):.2f}, and the strongest of all "
            f"768 compounds is {best} with {bench.pec50(best):.2f}.")


def listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def named(text: str) -> str:
    """The instruments' names as a reader knows them."""
    text = re.sub(r"\bstar\b", "STAR", re.sub(r"\bel406\b", "EL406", text))
    return text[:1].upper() + text[1:]


def truth() -> Bench:
    """The bench the recorded run started with, hidden truth included."""
    return Bench.new(SEED, SCENARIOS[SCENARIO][1])


def dye_plate(reads: dict) -> Optional[dict[str, Any]]:
    """How far each handler-filled well is from its volume, and each element at each volume.
    Nothing can be drawn if the standards say nothing."""
    design = dye.DESIGNS[reads["handler"]]
    asked = dict(zip(design.volumes, reads["asked"]))
    report = dye.score(design, reads["first"], reads["second"], asked)
    off = dye.wells_off(design, reads["first"], reads["second"])
    if not off:
        return None
    rows = [{"element": e["element"], "ok": e["ok"],
             "cells": [[round(v["error_pct"], 1), round(v["cv_pct"], 1), v["ok"]]
                       for v in e["volumes"].values()]} for e in report.get("elements", [])]
    return {"kind": "dye", "element": design.element, "handler": design.handler.upper(),
            "volumes": list(design.volumes), "rows": rows,
            "limits": [list(design.limits[v]) for v in design.volumes],
            "wells": [round(off[w], 1) if w in off else None for w in ALL_WELLS]}


def assay_plate(reads: dict, rounds: list[dict]) -> Optional[dict[str, Any]]:
    """The effect in every well, and what the model has learned from the rounds in use then.
    Nothing can be drawn if the controls are no different."""
    results: dict[str, list[float]] = {}
    for compounds in rounds:
        for name, c in compounds.items():
            results.setdefault(name, []).append(c["pec50"])
    by_name = dict(zip(ALL_WELLS, reads["counts"]))
    low, high = (statistics.mean(by_name[w] for core in range(1, 9)
                                 for w in assay.block(core, column))
                 for column in (assay.VEHICLE, assay.REFERENCE))
    if low == high:
        return None
    return {"kind": "assay", "cores": [[round(c["effect"], 2), round(c["sd"], 2)]
                                       for c in Model(results).cores()],
            "wells": [round(100 * (by_name[w] - low) / (high - low)) for w in ALL_WELLS]}


def data(sample: Path = SAMPLE) -> dict[str, Any]:
    steps, scored = requests(sample), {}
    for r in steps:
        aside = r.pop("aside")
        if "plate" not in r:  # a plate without a verdict was cut short by a hold
            r["no_map"] = ("There is no map, because this plate was never judged."
                           if any(s["step"] in ("person.prepare_dye_plate", "person.new_plate")
                                  for s in r["steps"]) else "This request used no plate.")
            continue
        r["no_map"] = "This plate says too little to draw a map."
        reads = json.loads((sample / "reads" / f"{r['plate']}.json").read_text())
        if "handler" in reads:
            r["map"] = dye_plate(reads)
            continue
        scored[r["plate"]] = assay.score(reads["counts"], reads["side_groups"])["compounds"]
        r["map"] = assay_plate(reads, [c for plate, c in scored.items() if plate not in aside])
    real = truth().state["truth"]["cores"]
    chart = {}
    for arm, key in (("controls", "without"), ("", "with")):
        rows = [r for r in study.campaigns("channel_40", arm) if r["error_3"]]
        chart[key] = [[round(statistics.mean(float(r[f"{what}_{n}"]) for r in rows), 4)
                       for what in ("error", "sd")] for n in (1, 2, 3)]
    sent = sum(s["sent"] for r in steps for s in r["steps"] if s["step"].startswith("star."))
    return {"requests": steps, "chart": chart, "truth": SCENARIOS[SCENARIO][0],
            "cores": [round(x - sum(real) / len(real), 2) for x in real],
            "counts": {"requests": len(steps), "steps": sum(len(r["steps"]) for r in steps),
                       "lines": len(load(sample / "record.jsonl")[0]), "star": sent}}


def checks_rows() -> str:
    """The study's checks table, with the calls that are mostly wrong marked in the text."""
    out = []
    for line in study.checks_table()[2:]:
        handler, what, *numbers, said = (html.escape(c.strip())
                                         for c in line.strip("|").split("|"))
        cells = "".join(f'<td class="num{" low" if 2 * int(c) < study.CHECKS else ""}">{c}</td>'
                        for c in numbers)
        out.append(f"<tr><td>{handler}</td><td>{what}</td>{cells}<td>{said}</td></tr>")
    return "\n".join(out)


def plain_rows(table: list[str]) -> str:
    out = []
    for line in table[2:]:
        first, *cells = (html.escape(c.strip()) for c in line.strip("|").split("|"))
        out.append(f"<tr><td>{first}</td>" + "".join(
            f'<td class="num">{c}</td>' for c in cells) + "</tr>")
    return "\n".join(out)


def build() -> str:
    page = (HERE / "page_src" / "page.html").read_text()
    for name, text in {
            "BASE_CSS": (ROOT / "replay_src" / "replay.css").read_text(),
            "CSS": (HERE / "page_src" / "page.css").read_text(),
            "JS": (HERE / "page_src" / "page.js").read_text(),
            "CHECKS": checks_rows(), "CAMPAIGNS": plain_rows(study.campaigns_table()),
            "BEST_CORE": plain_rows(study.best_core_table()),
            "NOMINEE": html.escape(study.nominee_line()[0]),
            "DATA": json.dumps(data(), separators=(",", ":")).replace("<", "\\u003c")}.items():
        if page.count("{{" + name + "}}") != 1:
            raise SystemExit(f"page.html needs exactly 1 {{{{{name}}}}}")
        page = page.replace("{{" + name + "}}", text)
    if any(ord(c) > 127 for c in page):
        raise SystemExit("the page must be ASCII")
    return page


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "loop.html")
    out = parser.parse_args().out
    out.write_text(build())
    print(f"{out}: {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
