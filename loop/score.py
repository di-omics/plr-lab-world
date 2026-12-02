"""Run the dye check on a real liquid handler: print the plate, then judge 2 reads of it.

    uv run python -m loop.score star --recipe                # the dye, and the order of the steps
    uv run python -m loop.score star --layout > plate.csv    # what goes into each well
    uv run python -m loop.score star first.csv second.csv    # the verdict

Each read is a CSV of 16 rows with 24 numbers and nothing else: no header and no row letters.
The numbers are raw absorbance near 554 nm, with row A at the top, and with the reader's path
length correction and blank correction off. For the second read, turn the plate by half a turn
and save it just as the reader reports it. Do not turn the numbers back.

If you asked for other volumes than 2, 5 and 20 uL (star) or 20, 30 and 40 uL (el406), for example
after a correction, say so. Otherwise the next correction would undo the first:

    uv run python -m loop.score star a.csv b.csv --asked 6=2.5,6.25,25    # channel 6 only
    uv run python -m loop.score el406 a.csv b.csv --asked all=22,33,44    # all 8 tubes

No drivers and no robot are needed, so this fits any liquid handler with 8 channels that moves 2,
5 and 20 uL ("star"), or any 8-tube dispenser that moves 20, 30 and 40 uL ("el406").

NO REAL PLATE HAS BEEN JUDGED WITH THIS YET. Every limit is made up (dye.py): run it on handlers
you trust first, and set your own.
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path
from typing import Optional

from . import dye
from .plates import ALL_WELLS, ELEMENTS, column_of, element_of

GRAMS_PER_MOL = 479.01  # Rhodamine B, as in agentic-lab-guide code/dye_design.py
Asked = dict[float, list[float]]  # volume: what was asked of elements 1 to 8
SCALE = {"reads_apart_pct", "blank_sd_od", "standard_off_pct"}  # without these, no number stands


SOURCE_WELLS = {
    True: ["- Each channel draws only from its own source wells, so a source well of the wrong "
           "strength looks just like a bad channel. If your handler can, draw each stock from 1 "
           "shared trough. If not, give each stock 2 wells per channel and draw 7 times from "
           "each, so none runs dry. Fill all the wells of a stock from 1 well-mixed tube just "
           "before use, check that every column holds the right stock, and cover the plate.",
           "- Before you correct or service 1 channel, refill its source wells and make a new "
           "plate."],
    False: ["- Rhodamine B can stick to plastic and soak into some soft tubing, such as "
            "silicone, and that looks like a low volume. Before you act on a low result, prime "
            "the tubes, collect some dye from them, and compare it with dye from the bottle at "
            "the same dilution."]}


def layout(design: dye.Design) -> list[dict[str, str]]:
    """What each of the 384 wells gets, apart from diluent."""
    hand = {w["well"]: w for w in dye.hand_wells(design)}
    stock_of, columns = dict(zip(design.volumes, design.stock_of)), dye.handler_columns(design)
    rows = []
    for name in ALL_WELLS:
        if name in hand:
            w = hand[name]
            rows.append({"well": name, "by": "hand",
                         "what": f"{w['uL']:g} uL of " + hand_liquid(design, w)})
        else:
            uL = columns[column_of(name)]
            rows.append({"well": name, "by": f"{design.element} {element_of(name)}",
                         "what": f"{uL:g} uL of stock {stock_of[uL]}"})
    return rows


def hand_liquid(design: dye.Design, w: dict) -> str:
    uM = 1000 * w["nmol"] / w["uL"]
    if not w["nmol"]:
        return "diluent (blank)"
    if not w["stock"]:
        return f"standard solution at {uM:.3g} uM"
    as_it_is = uM > 0.999 * 1000 * design.stocks[w["stock"] - 1]
    return f"stock {w['stock']}, " + ("as it is" if as_it_is else f"diluted by hand to {uM:.3g} uM")


def recipe(design: dye.Design) -> str:
    part, wells, channels = design.element, dye.hand_wells(design), design.adjust_each
    target = 1000 * dye.TARGET_NMOL / design.hand_uL
    levels = ", ".join(f"{1000 * n / design.hand_uL:.3g}" for n in dye.LEVELS)
    lines = [
        "Rhodamine B in 1 diluent, used for everything. Wear gloves and eye protection, and follow "
        "your safety data sheet.",
        "Use a clear-bottom 384-well plate that holds at least 110 uL per well.", "",
        "MAKE", ""]
    for n, per_uL in enumerate(design.stocks, 1):
        uses = [v for v, stock in zip(design.volumes, design.stock_of) if stock == n]
        draws = 14 * sum(uses)
        hand = sum(w["stock"] == n for w in wells)
        strength = 1000 * per_uL
        lines += [
            f"Stock {n}: {strength:.3g} uM ({per_uL * GRAMS_PER_MOL:.3g} ug/mL), for "
            f"{', '.join(f'{v:g}' for v in uses)} uL. Each {part} takes {draws:g} uL of it"
            + (f" ({8 * draws / 1000:.3g} mL for all 8)." if 8 * draws >= 1000
               else f" ({8 * draws:g} uL for all 8).")
            + f" Add up to {dye.LARGEST_CORRECTION_PCT:g}% more if it gives too much, plus the "
            + ("dead volume." if channels else "dead volume and what priming takes."),
            f"  By hand: {hand} wells of {design.hand_uL:g} uL "
            + ("as it is." if strength < 1.001 * target else
               f"at {target:.3g} uM, so dilute it 1 in {strength / target:.3g}.")]
    lines += [
        f"Standard solution, made separately from the stocks: {levels} uM, 3 wells of "
        f"{design.hand_uL:g} uL each.",
        "", "HOW TO KEEP THE SCALE RIGHT", "",
        "- Take the hand wells and the handler's wells from the same stock tubes.",
        "- The hand-pipetted stock wells set the scale. If your pipette is 5% off, every volume "
        "will look about 5% off. If a dilution is off, so is every volume that uses that stock.",
        "- It works the other way too: a bad handler that is off by about as much as your "
        "pipette can pass.",
        "- So keep the pipette and the dilutions within about 1%, and the CV by hand at 2% or "
        "less. In the simulation, "
        + ("a pipette only 2% low got about 1 in 3 good STARlets \"corrected\", and at 4% "
           "nearly all." if channels else
           "a pipette 3% low got about 1 in 4 good EL406s \"corrected\", and at 4% most.")
        + " Check the pipette by weight at this volume, and make the dilutions by weight.",
        "- The standard solution only shows that the reader answers in a straight line.",
        *SOURCE_WELLS[channels],
        "- Never run dye through a line, cassette or tubing that will carry cells, unless you "
        "know that it washes out. If you use a separate cassette for dye, the one for cells "
        "stays unchecked.",
        "", "RUN", "",
        "1. Pipette columns 1, 12 and 24 by hand (--layout says what goes into each well).",
        f"2. Add {design.diluent_uL:g} uL of diluent to all 384 wells without touching the liquid "
        "in them. It keeps all wells about equally deep, so the curved surface of the liquid "
        "hardly matters, and its exact volume hardly matters either. But look that every well "
        "got it: a blocked nozzle leaves its wells too shallow, and they read low."
        + (" A good channel would look bad. If you use a tube dispenser, check it first (el406), "
           "and prime it with diluent." if channels else " Prime the tubes with diluent first."),
        f"3. Let the handler fill the other 21 columns (--layout). Each {part} fills 2 rows: 1 "
        "fills A and B, 2 fills C and D, and so on."
        + (" Use fresh tips for every pass." if channels else
           " First switch to the dye, and prime every tube until what comes out reads like dye "
           "from the bottle at the same dilution. Otherwise the first columns get diluent. Which "
           "rows a tube fills is inferred from PyLabRobot, not checked. Before you service a tube, "
           "dispense dye from 1 tube at a time into an empty plate, and look which rows it fills."),
        "4. Shake until the dye is spread out, and spin down bubbles. 1 bubble, speck or scratch "
        "is enough to fail a good " + part + ".",
        "5. Read absorbance near 554 nm. Turn the plate by half a turn and read it again. Save "
        "the raw absorbance, with path length correction and blank correction off: after half a "
        "turn, other wells sit where the reader expects the blanks. "
        "Save each read as 16 rows of 24 numbers, with no header and no row letters, just as "
        "the reader reports it: do not turn the second one back.",
        "",
        f"In the plate modelled here, 1 nmol of dye reads about 0.9, so the top standard is near "
        f"{0.9 * dye.LEVELS[-1] + 0.05:.2g}. Check once that your reader answers in a straight "
        "line that far. Keep the plate out of the light between the reads."]
    return "\n".join(lines)


def load(path: Path) -> list[float]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:  # some programs add a mark
            rows = [[cell for cell in row if cell.strip()] for row in csv.reader(fh)]
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        sys.exit(f"{path}: cannot be read ({e})")
    rows = [row for row in rows if row]
    if len(rows) != 16 or any(len(row) != 24 for row in rows):
        sys.exit(f"{path}: expected 16 rows of 24 numbers and nothing else: no header, no row "
                 "letters")
    try:
        values = [float(cell) for row in rows for cell in row]
    except ValueError as e:
        sys.exit(f"{path}: {e}")
    if not all(-0.5 < v < 10 for v in values):  # also catches "nan" and "inf"
        sys.exit(f"{path}: these do not look like absorbance values"
                 + (". Was blank correction on? Turn it off and save the raw absorbance"
                    if sum(v < 0 for v in values) > len(values) // 10 else ""))
    return values


def asked_for(design: dye.Design, given: list[str]) -> Asked:
    """Read --asked: "6=2.5,6.25,25" for channel 6, or "all=22,33,44" for all 8."""
    asked: Asked = {v: [v] * 8 for v in design.volumes}
    for text in given:
        who, _, numbers = text.partition("=")
        try:
            elements = list(ELEMENTS) if who == "all" else [int(who)]
            uL = [float(x) for x in numbers.split(",")]
            if not (set(elements) <= set(ELEMENTS) and (design.adjust_each or who == "all")
                    and len(uL) == len(design.volumes) and uL == sorted(set(uL))
                    and all(design.can_ask[0] <= x <= design.can_ask[1] for x in uL)
                    and (not design.whole_uL or all(x == int(x) for x in uL))):
                raise ValueError(text)
        except ValueError:
            sys.exit(f"--asked {text}: give " + ("1 to 8 or all" if design.adjust_each else "all")
                     + f", then = and {len(design.volumes)} "
                     + ("volumes in whole uL" if design.whole_uL else "volumes")
                     + f" from {design.can_ask[0]:g} to {design.can_ask[1]:g} uL, the smallest "
                     f"first, for example all={','.join(f'{v:g}' for v in design.volumes)}")
        for volume, x in zip(design.volumes, uL):
            for e in elements:
                asked[volume][e - 1] = x
    return asked


def mistaken(design: dye.Design, first: list[float], second: list[float]) -> str:
    """Would the plate make sense if the files had been mixed up? Only a hint: the reads still
    have to be saved the right way, because nothing can be said about the reader otherwise."""
    if first == second:
        return "Before making a new plate, check the files: both are the same read twice."
    for a, b, what in (
            (second, first, "the 2 files are in the wrong order"),
            (first, second[::-1], "the second read was turned back, or the plate was never "
                                  "turned"),
            (first[::-1], second, "the plate was turned before the first read too")):
        if dye.score(design, a, b)["verdict"] != "repeat":
            return f"Before making a new plate, check the files: it looks as if {what}."
    return "Before making a new plate, check that these are 2 reads of the same plate."


def fit(design: dye.Design, report: dict) -> float:
    """How far the middle channel or tube is off, as a share of its limit: below 1 is inside."""
    return statistics.median(max(abs(v["error_pct"]) / design.limits[float(uL)][0]
                                 for uL, v in e["volumes"].items()) for e in report["elements"])


def other_layout(design: dye.Design, first: list[float], second: list[float],
                 mine: dict) -> str:
    """If all 8 are outside their limits: would the other layout make more sense of the plate?
    Only if it fits better, not just differently: path length correction that was left on puts
    all 8 outside their limits in either layout."""
    for other in dye.DESIGNS.values():
        if other is not design:
            report = dye.score(other, first, second)
            if (report["verdict"] in ("pass", "correct")
                    or any(e["ok"] for e in report.get("elements", []))) \
                    and "elements" in report and fit(other, report) < fit(design, mine):
                return (f"Is this the {other.handler} layout? All 8 {design.element}s are outside "
                        "their limits here, and that layout fits this plate better.")
    return ("Before you act on all 8, check that path length correction was off: with it on, "
            "all 8 can look off.")


def _cell(volume: dict) -> str:
    """The error and the CV at 1 volume, always 18 characters wide."""
    error, cv = round(volume["error_pct"], 1) + 0.0, volume["cv_pct"]  # + 0.0: never "-0.0"
    return ((f"{error:+7.1f}%" if abs(error) < 9999.95 else f"{error:+7.0f}%") + ", CV "
            + (f"{cv:4.1f}%" if cv < 99.95 else f"{cv:4.0f}%" if cv < dye.OFF_SCALE else "   - "))


def told(design: dye.Design, report: dict, asked: Optional[Asked] = None) -> str:
    lines = [f"{dye.IN_WORDS[report['verdict']]}: {report['why']}"]
    if report["verdict"] == "person":
        lines.append("service: " + (dye.named(design, report["numbers"]) if report["numbers"]
                                    else "the reader"))
    strength = ", ".join(f"stock {n} {100 * max(0.0, x):.0f}%" for n, x in enumerate(
        report["plate"]["stock_strength"], 1))
    if "stock_off_pct" in report["failed"] and not SCALE & set(report["failed"]):
        lines.append(f"dye in the hand-pipetted stock wells, against the standard solution: "
                     f"{strength}")
    if "elements" in report:
        lines.append(f"{design.element:8s}" + "".join(
            f"{f'{v:g} uL':>18s}" for v in design.volumes))
        for e in report["elements"]:
            cells = "".join(_cell(v) for v in e["volumes"].values())
            lines.append(f"{e['element']:<8d}{cells}{'' if e['ok'] else '  <- outside'}")
        lines.append("limits  " + "".join(
            f"{f'+/-{error:g}%':>8s}, CV {f'{cv:g}%':>5s}" for error, cv in design.limits.values()))
        lines.append(f"dye in the hand-pipetted stock wells, against the standard solution: "
                     f"{strength}. Volumes are measured against these wells, so if the pipette "
                     "or a dilution was off, so is every volume")
    if report["correction"]:
        lines.append("what to ask for next, then check again with a new plate:")
        for e in (report["numbers"] if design.adjust_each else [1]):
            asks = ", ".join(_ask(design, report["correction"], e, v) for v in design.volumes)
            lines.append(f"  {design.element} {e if design.adjust_each else '1 to 8'}: {asks}")
        lines.append("these are whole uL, because PyLabRobot's EL406 driver drops the rest. Steps "
                     "of 1 uL need a 1 uL cassette, which stops at 50 uL. 5 and 10 uL cassettes "
                     "take larger steps. If yours cannot deliver these volumes, calibrate it "
                     "again instead" if design.whole_uL
                     else f"leave the other {design.element}s as they are")
        was = asked or {v: [v] * 8 for v in design.volumes}
        plain = all(x == v for v, all_8 in was.items() for x in all_8)
        lines.append("this counts from " + ("the volumes in the layout" if plain else
                                            "the volumes given with --asked")
                     + (". If you asked for anything else, say so with --asked, or these numbers "
                        "are wrong" if plain else ""))
    return "\n".join(lines)


def _ask(design: dye.Design, correction: dict, element: int, uL: float) -> str:
    exactly = dye.ask_for(correction, element, uL)
    if design.whole_uL:
        return f"{dye.to_ask(design, correction, element, uL):g} for {uL:g} uL ({exactly:.2f})"
    return f"{exactly:.2f} for {uL:g} uL"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("design", choices=dye.DESIGNS)
    parser.add_argument("reads", nargs="*", type=Path, help="the first and the second read")
    parser.add_argument("--layout", action="store_true", help="print the plate as CSV")
    parser.add_argument("--recipe", action="store_true", help="print how to make and run it")
    parser.add_argument("--asked", action="append", default=[], metavar="N=uL,uL,uL",
                        help="what you asked for, if it was not the layout's volumes; repeat it "
                             "for each channel")
    args = parser.parse_args()
    design = dye.DESIGNS[args.design]
    if args.layout:
        writer = csv.DictWriter(sys.stdout, ["well", "by", "what"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(layout(design))
    elif args.recipe:
        print(recipe(design))
    elif len(args.reads) == 2:
        first, second = load(args.reads[0]), load(args.reads[1])
        asked = asked_for(design, args.asked)
        report = dye.score(design, first, second, asked)
        print(told(design, report, asked))
        if SCALE & set(report["failed"]):
            print(mistaken(design, first, second))
        elif "elements" in report and not any(e["ok"] for e in report["elements"]):
            print(other_layout(design, first, second, report))
        sys.exit(0 if report["verdict"] == "pass" else 1)
    else:
        parser.error("give 2 reads, or --layout, or --recipe")


if __name__ == "__main__":
    main()
