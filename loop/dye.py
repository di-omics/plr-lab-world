"""The Rhodamine B check: 1 dye plate that decides whether a liquid handler may touch an assay.

A well that got less dye absorbs less light. The check takes 1 plate with 384 wells per handler,
read twice, the second time after half a turn.

  columns 1, 12, 24   pipetted by hand: blanks, standards from a standard solution, and each
                      dye stock diluted by hand
  the other 21        filled by the handler, 7 columns per volume, the volumes taking turns, so
                      each channel or tube gives 14 wells per volume
  every well          also gets the same amount of diluent. The EL406 adds it, to the STAR's
                      plate too, so the harness has the EL406 checked first

The result is read in this order, and a later question is not asked when an earlier one fails:

  1. Can this plate be read at all?     The 2 reads have to agree, and so do the blanks, the
                                        standards and the stock wells.
  2. Is it the reader?                  A handler's error turns with the plate. A reader's stays.
                                        Then, is there a pattern that the dye from 1 bad channel
                                        or tube cannot make? Either across the hand-pipetted
                                        wells, where the handler put no dye, or in a column,
                                        where at least 6 of the 8 are off together. Then the
                                        plate is made again.
  3. Is it the handler?                 Every channel or tube, at every volume.

Asked in another order, a reader fault can look like a bad channel, and correcting that channel
would create the very error the check was looking for. Some reader faults still can: README.md
lists them.

What sets the scale: the hand-pipetted stock wells. They hold the same dye the handler moves, so
a volume is the ratio of 2 wells of the same dye, and neither the stock's real strength nor the
standard solution's matters. The hand pipette and the hand dilutions do. The standards show that
the reader answers in a straight line. A stock more than 20% off does stop the check: beyond
that, some wells could fall outside the standards.

The diluent keeps every well between 52 and 90 uL. A curved surface and a tapered well change
how deep the liquid is, and with it the reading: by up to 4% between 20 and 40 uL, but by less
than 1.5% between 52 and 90 uL.

The layout is a single-dye photometric check. ISO 23783-2:2022 lists a method of that kind
(https://www.iso.org/standard/76958.html), and this one does not claim to conform to it. Every
limit below is made up: set your own from your own plates.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from autonomous_lab.qc import Basis, Comparison, Criterion, Decision, Gate, evaluate

from .plates import ALL_WELLS, ELEMENTS, ROWS, column_of, element_of, row_of, turned, well

OFF_SCALE = 999.0  # stands in for a number that cannot be worked out, and fails every limit
TARGET_NMOL = 1.0  # dye in a stock well, and in a STAR well on target: about 0.9 OD
HAND_COLUMNS = (1, 12, 24)
HAND_STARTS = (5, 12, 0)  # where the blanks start in each: not in the middle of column 12, so
#                           wells with dye sit in the middle of the plate and at its edges
BLANKS = 4
LEVELS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0)  # standards, in nmol
STOCK_WELLS = 6  # per hand column, shared between the stocks
LARGEST_CORRECTION_PCT = 25.0  # of what was asked for, so corrections add up
STOCK_OFF_PCT = 20.0  # how far off a stock may be; the wells then stay inside the standards
MIN_STRIP = 8  # wells with dye in them, for a row or a column to say anything about the reader
STANDS_OUT = 5.0  # standard errors, before a column counts as off: scatter alone moves it too

# What a verdict is called when a person reads it. "correct" alone can sound like "all fine".
IN_WORDS = {"pass": "PASS", "correct": "NEEDS CORRECTION", "person": "NEEDS A PERSON",
            "repeat": "REPEAT THE PLATE"}


@dataclass(frozen=True)
class Design:
    """What is checked on 1 handler, and how far off is too far."""

    handler: str
    element: str  # what 1 of its 8 parts is called
    volumes: tuple[float, ...]  # uL; a certificate covers only what lies between them
    stocks: tuple[float, ...]  # nmol per uL
    stock_of: tuple[int, ...]  # which stock each volume uses, from 1
    limits: dict[float, tuple[float, float]]  # uL: (largest error %, largest CV %)
    can_ask: tuple[float, float]  # the smallest and largest uL that can be asked for at all
    whole_uL: bool  # can it only be asked for whole uL?
    hand_uL: float  # what a person pipettes into each hand well
    diluent_uL: float  # what every well gets after that, hand wells included
    adjust_each: bool  # can 1 channel or tube be corrected without the others?


DESIGNS = {
    # 3 stocks, so that every on-target well holds the same amount of dye. Those wells end at 52
    # to 70 uL and 14 to 19 uM, and the stock wells at 70 uL and 14 uM. The smallest volume is
    # the one the assay uses. The largest leaves room in a 50 uL tip for a correction upwards.
    "star": Design("star", "channel", (2.0, 5.0, 20.0), (0.5, 0.2, 0.05), (1, 2, 3),
                   {2.0: (8, 8), 5.0: (6, 6), 20.0: (5, 4)}, (0.5, 50.0), whole_uL=False,
                   hand_uL=20.0, diluent_uL=50.0, adjust_each=True),
    # 1 bottle feeds all 8 tubes, and 1 pump drives them, so they can only be corrected together.
    # On-target wells end at 70 to 90 uL and 10 to 15 uM, and the stock wells at 80 uL and 13 uM.
    "el406": Design("el406", "tube", (20.0, 30.0, 40.0), (1 / 30,), (1, 1, 1),
                    {20.0: (6, 6), 30.0: (5, 5), 40.0: (5, 5)}, (1.0, 100.0), whole_uL=True,
                    hand_uL=30.0, diluent_uL=50.0, adjust_each=False),
}


def hand_wells(design: Design) -> list[dict]:
    """What a person pipettes: 16 wells in each hand column, in a different order in each.

    A stock is diluted by hand, if it has to be, until a well holds the target amount of dye.
    """
    pattern = [{"nmol": 0.0, "stock": 0}] * BLANKS
    pattern += [{"nmol": level, "stock": 0} for level in LEVELS]
    pattern += [{"nmol": TARGET_NMOL, "stock": n % len(design.stocks) + 1}
                for n in range(STOCK_WELLS)]
    return [{"well": well((n + start) % 16 + 1, column), "uL": design.hand_uL, **what}
            for start, column in zip(HAND_STARTS, HAND_COLUMNS)
            for n, what in enumerate(pattern)]


def handler_columns(design: Design) -> dict[int, float]:
    """The volume each of the handler's 21 columns gets."""
    free = [c for c in range(1, 25) if c not in HAND_COLUMNS]
    return {c: design.volumes[n % len(design.volumes)] for n, c in enumerate(free)}


def source_column(stock: int, half: int) -> int:
    """The column of the 96-well source plate a pass draws from.

    Each stock fills 2 columns, 1 for each half of a plate column, so a well gives 7 draws and
    not 14. At 20 uL and 25% too much, 14 draws would take 350 uL and run a well dry.
    """
    return 2 * stock - 2 + half


def _gate(name: str, protects: str, *limits: tuple[str, float, str, Decision]) -> Gate:
    return Gate(name=name, after_step="read dye plate", blocks=protects, criteria=tuple(
        Criterion(name=key, measurement=key, comparison=Comparison.AT_MOST, bound=bound,
                  rationale=why, basis=Basis.INTUITION, on_fail=decision)
        for key, bound, why, decision in limits))


# autonomous-lab's gates, in the order they are asked. Every limit has the basis "intuition", the
# lowest of its 4 levels of evidence: none of them has been earned with real plates yet.
PLATE_GATE = _gate(
    "dye plate usable", "every number after it",
    ("reads_apart_pct", 2.0, "2 reads of 1 plate agree from well to well", Decision.RETRY),
    ("blank_sd_od", 0.010, "blanks that differ cannot be subtracted", Decision.RETRY),
    ("standard_off_pct", 5.0, "if the standards are not on a line, no other well is",
     Decision.RETRY),
    ("stock_cv_pct", 6.0, "stock wells that differ cannot set the scale", Decision.RETRY),
    ("stock_off_pct", STOCK_OFF_PCT, "beyond that, some wells could fall outside the standards",
     Decision.RETRY))
READER_GATE = _gate(
    "reader", "the handler, from being blamed for the reader",
    ("turn_pct", 2.0, "an error that stays put when the plate turns is the reader's",
     Decision.ESCALATE))
PATTERN_GATE = _gate(
    "patterns", "a channel or a tube, from being blamed for what 1 of them cannot do",
    ("hand_rows_pct", 3.0, "the handler put no dye into these wells", Decision.RETRY),
    ("hand_columns_pct", 2.5, "the same, from the edges of the plate to its middle",
     Decision.RETRY),
    ("column_pct", 3.0, "all 8 channels or tubes fill every column", Decision.RETRY))
HANDLER_GATE = _gate(
    "handler", "cells, compounds and a day in the incubator",
    ("cv_share", 1.0, "a correction cannot fix scatter", Decision.ESCALATE),
    ("error_share", 1.0, "a steady error can be corrected, then checked again",
     Decision.RECOVER),
    ("uncorrectable", 0.0, "too far off, not on a line, 1 tube alone, or no room in the tip",
     Decision.ESCALATE))

# Every limit of the first 2 questions, by name.
LIMITS = {c.name: c.bound for gate in (PLATE_GATE, READER_GATE, PATTERN_GATE)
          for c in gate.criteria}


def score(design: Design, first: list[float], second: list[float],
          asked: Optional[dict[float, list[float]]] = None) -> dict:
    """Read a dye plate. `first` and `second` are 384 OD values in the reader's order, the second
    after half a turn. `asked` is what was really asked of each element at each volume, if that
    was corrected: {volume: [8 values]}. Returns measurements and a verdict:

      pass     the handler may be used, between the smallest and the largest volume checked
      correct  the error is steady and small enough to correct; then check again
      person   something has to be serviced: `part` and `numbers` say what
      repeat   the plate itself cannot be trusted; prepare a new one
    """
    a = dict(zip(ALL_WELLS, first))
    b = {turned(place): value for place, value in zip(ALL_WELLS, second)}
    both = {name: (a[name] + b[name]) / 2 for name in ALL_WELLS}
    report: dict = {"handler": design.handler, "verdict": "", "why": "", "part": "",
                    "numbers": [], "correction": None}

    plate, nmol = _plate(design, both)
    plate["reads_apart_pct"] = _reads_apart(nmol, a, b)
    report["plate"] = plate
    if not _ask(report, PLATE_GATE, plate, "repeat"):
        report["why"] = f"the plate cannot be trusted: {_plate_in_words(plate, report['failed'])}"
        return report

    strength = plate["stock_strength"]
    delivered = _delivered(design, nmol, strength)
    report["reader"] = reader = (_reader(nmol, a, b) | _hand(design, nmol, strength)
                                 | _columns(delivered))
    if not _ask(report, READER_GATE, reader, "person"):
        report["part"] = "reader"
        report["why"] = (f"the reader is {_pct(reader['turn_pct'], LIMITS['turn_pct'])} off at "
                         f"{reader['strips']}. That stays in place when the plate turns, so it "
                         f"is not the {design.handler}, which is not judged")
        return report
    if not _ask(report, PATTERN_GATE, reader, "repeat"):
        report["why"] = f"the plate cannot be trusted: {_pattern_in_words(design, reader)}"
        return report

    report["elements"] = elements = _elements(design, delivered)
    values, off, service, spoiled, correction, _ = _handler(
        design, elements, asked, _elements(design, delivered, leave_out_odd=True))
    report["handler_values"] = values
    if _ask(report, HANDLER_GATE, values, "correct"):
        report["verdict"] = "pass"
        report["why"] = (f"every {design.element} is inside its limits from "
                         f"{design.volumes[0]:g} to {design.volumes[-1]:g} uL")
        return report
    report["part"] = design.handler
    if report["decision"] == Decision.ESCALATE.value:
        report.update(verdict="person", numbers=sorted(service))
        report["why"] = _service_in_words(design, elements, off, service, spoiled)
    else:
        report.update(correction=correction, numbers=sorted(off))
        report["why"] = (_each_in_words(design, off, "are off")
                         + ". This is steady across the plate, so it can be corrected")
    return report


def _ask(report: dict, gate: Gate, values: dict, otherwise: str) -> bool:
    result = evaluate(gate, {k: v for k, v in values.items() if isinstance(v, (int, float))})
    report.update(decision=result.decision.value, gate=gate.name, why=result.reason,
                  failed=list(result.failed))
    if not result.ok:
        report["verdict"] = otherwise
    return result.ok


# -- 1. the plate ----------------------------------------------------------------------------


def _plate(design: Design, od: dict[str, float]) -> tuple[dict, dict[str, float]]:
    """Fit the standards, then turn every well into nmol of dye."""
    hand = hand_wells(design)
    blanks = [od[w["well"]] for w in hand if not w["stock"] and w["nmol"] == 0]
    points = [(w["nmol"], od[w["well"]]) for w in hand if not w["stock"]]
    # A straight line that is not forced through 0. A pipetting error is a share of the volume,
    # so the points are weighted by it; blanks count like the lowest standard.
    intercept, slope = line(points, [1 / max(x, LEVELS[0]) ** 2 for x, _ in points])
    if slope <= 0:
        return {"blank_sd_od": statistics.stdev(blanks), "standard_off_pct": OFF_SCALE,
                "stock_cv_pct": OFF_SCALE, "stock_off_pct": OFF_SCALE,
                "stock_strength": [OFF_SCALE] * len(design.stocks)}, {}
    nmol = {name: (value - intercept) / slope for name, value in od.items()}
    off = [100 * (statistics.mean(nmol[w["well"]] for w in hand
                                  if not w["stock"] and w["nmol"] == level) / level - 1)
           for level in LEVELS]
    stocks = [[nmol[w["well"]] / w["nmol"] for w in hand if w["stock"] == n + 1]
              for n in range(len(design.stocks))]
    strength = [statistics.mean(wells) for wells in stocks]
    return {
        "blank_sd_od": statistics.stdev(blanks),
        "standard_off_pct": max(abs(x) for x in off),
        # Not of a stock that holds almost nothing: it scatters, and has to be made again anyway.
        # A stock that is off but scatters may be fine, and its wells pipetted wrong by hand.
        "stock_cv_pct": max((cv(wells) for wells, x in zip(stocks, strength)
                             if x * TARGET_NMOL >= LEVELS[0]), default=0.0),
        "stock_off_pct": 100 * max(abs(x - 1) for x in strength),
        # What each stock holds, as a share of what it should: 0.9 is 10% weak. That is against
        # the standard solution, so if every stock is off alike, suspect that one.
        "stock_strength": strength,
        "od_per_nmol": slope,
    }, nmol


def _ratio(nmol: dict[str, float], a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """The first read against the second one, for every well with at least as much dye as the
    lowest standard. In an empty well, the reader's own noise would be a large share of it, and
    a handler that delivers nothing would be blamed on the reader."""
    return {name: math.log(max(a[name], 0.001) / max(b[name], 0.001))
            for name, x in nmol.items() if x >= LEVELS[0]}


def _reads_apart(nmol: dict[str, float], a: dict[str, float], b: dict[str, float]) -> float:
    """How much the 2 reads of a well differ, from well to well, in percent.

    Each well is compared with its neighbour in the same row. A reader that is off over a row, a
    block or half the plate is off for both, so that cancels out. What is left is the reader's
    noise, or 2 reads that are not of the same plate.
    """
    ratio = _ratio(nmol, a, b)
    steps = [abs(x - ratio[beside]) for name, x in ratio.items()
             if (beside := f"{name[0]}{column_of(name) + 1}") in ratio]
    return 100 * _spread(steps) / math.sqrt(2) if steps else 0.0


def _plate_in_words(plate: dict, failed: list[str]) -> str:
    """What is wrong, without what only follows from it: if the standards are off, nothing can
    be said about the stocks."""
    reads_as = {n: f"{max(0.0, 100 * x):.0f}%" for n, x in enumerate(plate["stock_strength"], 1)
                if 100 * abs(x - 1) > STOCK_OFF_PCT}
    strength = plate["stock_strength"]
    if reads_as and 0 < max(strength) < 1.15 * min(strength):
        worst = max(reads_as, key=lambda n: abs(strength[n - 1] - 1))
        stocks = (f"the standard solution, or {'every stock' if len(strength) > 1 else 'the dye'}"
                  ", has to be made again, because the dye reads as "
                  f"{reads_as[worst]} of what it should be")
    else:
        stocks = ", and ".join(f"stock {n} has to be made again, because it reads as {share} of "
                               "what it should be" for n, share in reads_as.items())
    said = {"reads_apart_pct": f"the 2 reads differ by {plate['reads_apart_pct']:.1f}% from well "
                               "to well. Either they are not of the same plate, or the reader "
                               "is noisy",
            "blank_sd_od": f"the blanks differ by {plate['blank_sd_od']:.2g} OD",
            "standard_off_pct": "the standards do not rise with the dye"
                                if plate["standard_off_pct"] >= OFF_SCALE else
                                f"a standard is {plate['standard_off_pct']:.0f}% off the line",
            "stock_cv_pct": f"the wells of 1 stock have a CV of {plate['stock_cv_pct']:.0f}%, so "
                            "they say nothing about its strength until they are pipetted again",
            "stock_off_pct": stocks}
    if "stock_cv_pct" in failed:  # the stock may well be fine
        failed = [name for name in failed if name != "stock_off_pct"]
    for together in (("reads_apart_pct",), ("blank_sd_od", "standard_off_pct"),
                     ("stock_cv_pct", "stock_off_pct")):
        if set(together) & set(failed):
            return ", and ".join(said[name] for name in together if name in failed)
    raise ValueError(f"no words for {failed}")


# -- 2. the reader ---------------------------------------------------------------------------


def _reader(nmol: dict[str, float], a: dict[str, float], b: dict[str, float]) -> dict:
    """Compare the 2 reads, row by row and column by column.

    The same wells are read in 2 different places, so dye and volume cancel out. What is left
    belongs to the reader. It cannot say which of 2 mirrored rows or columns is off, because half
    a turn swaps them, so it names both. An error that looks the same after half a turn, such as
    2 mirrored rows, cancels too. Only a pattern across the plate can show that one.

    Each row and column counts without its 2 highest and 2 lowest wells. So 1 speck that is there
    in only 1 of the reads is not blamed on the reader, and a reader that is off in a part of a
    row or column, such as a block of the plate, still is.
    """
    ratio = _ratio(nmol, a, b)
    if not ratio:
        return {"turn_pct": 0.0, "strips": "", "drift_pct": 0.0}
    middle = statistics.median(ratio.values())
    strips: dict[str, list[float]] = {}
    for name, r in ratio.items():
        row, column = row_of(name), column_of(name)
        for strip, flipped in (
                (f"row {ROWS[min(row, 17 - row) - 1]} or {ROWS[max(row, 17 - row) - 1]}", row > 8),
                (f"column {min(column, 25 - column)} or {max(column, 25 - column)}",
                 column > 12)):
            strips.setdefault(strip, []).append(middle - r if flipped else r - middle)
    off = {strip: 100 * statistics.mean(sorted(values)[2:-2]) for strip, values in strips.items()
           if len(values) >= MIN_STRIP} or {"": 0.0}
    order = sorted(off, key=lambda strip: -abs(off[strip]))
    bad = [strip for strip in order if abs(off[strip]) > abs(off[order[0]]) / 2]
    return {"turn_pct": abs(off[order[0]]), "drift_pct": 100 * middle,
            "strips": ", ".join(bad[:2]) + (f" and {len(bad) - 2} more" if len(bad) > 2 else "")}


def _hand(design: Design, nmol: dict[str, float], strength: list[float]) -> dict:
    """Look for a pattern across the hand-pipetted wells, where the handler put no dye.

    This catches reader errors that the turn cancels, where a hand-pipetted well can see them: in
    any 2 mirrored rows, from the edges (columns 1 and 24) to the middle (column 12), and in the
    middle itself. It cannot tell the reader from the hand that pipetted, so it asks for a new
    plate first. The EL406 adds the diluent, so a tube that is nearly blocked can make a pattern
    too.
    """
    off = {w["well"]: 100 * (nmol[w["well"]] / (
               w["nmol"] * (strength[w["stock"] - 1] if w["stock"] else 1)) - 1)
           for w in hand_wells(design) if w["nmol"]}
    middle = statistics.median(off.values())

    def mean(chosen: Callable[[str], bool]) -> float:
        return statistics.mean(x for name, x in off.items() if chosen(name)) - middle

    rows = {f"rows {_pair(e)}": mean(lambda name: element_of(name) == e) for e in ELEMENTS}
    rows |= {f"rows {ROWS[r - 1]} and {ROWS[16 - r]}": mean(
        lambda name: row_of(name) in (r, 17 - r)) for r in range(1, 9)}
    worst = max(rows, key=lambda place: abs(rows[place]))
    columns = {c: mean(lambda name: column_of(name) == c) for c in HAND_COLUMNS}
    low, high = min(columns, key=columns.get), max(columns, key=columns.get)
    return {"hand_rows_pct": abs(rows[worst]), "hand_rows": worst,
            "hand_columns_pct": columns[high] - columns[low],
            "hand_columns": f"columns {min(low, high)} and {max(low, high)}"}


def _columns(delivered: dict[float, dict[str, float]]) -> dict:
    """Is there a column where at least 6 of the 8 channels or tubes are off together?

    1, 2 or 3 bad ones cannot do that. This catches reader errors that the turn cancels, if they
    cover most of a column without hand-pipetted wells. Each well is compared with the other
    wells of its channel or tube at that volume, so what is wrong with 1 of them cancels out. The
    column is then compared with the middle column of that volume. Its highest and lowest well
    are left out, so 1 speck does not count. Scatter alone moves a column too, so it also has to
    stand out from that. And at least 6 of the 8 have to be off the same way as the column, by
    more than half as much.

    Each column is read once in its own place and once in the mirrored one. So with both reads
    together, a reader moves 2 mirrored columns alike. If only 1 column stands out, and its
    mirrored column is less than a quarter as far off, and clearly so, it is not the reader:
    `column_alone`.
    """
    worst, where, shifts, errors, standing = 0.0, 0, {}, {}, set()
    for volume, uL in delivered.items():
        usual = {e: statistics.median(x for name, x in uL.items() if element_of(name) == e)
                 for e in ELEMENTS}
        off: dict[int, dict[int, list[float]]] = {}  # column -> element -> its wells there
        for name, x in uL.items():
            off.setdefault(column_of(name), {}).setdefault(element_of(name), []).append(
                100 * (x - usual[element_of(name)]) / volume)
        kept = {column: sorted(x for wells in by.values() for x in wells)[1:-1]
                for column, by in off.items()}
        mean = {column: statistics.mean(values) for column, values in kept.items()}
        middle = statistics.median(mean.values())
        standard_error = math.sqrt(statistics.mean(
            statistics.variance(values) / len(values) for values in kept.values()))
        for column, x in mean.items():
            shift = shifts[column] = x - middle
            errors[column] = standard_error
            along = sum((statistics.mean(wells) - middle) / shift > 0.5
                        for wells in off[column].values()) if shift else 0
            if along >= 6 and abs(shift) > max(LIMITS["column_pct"], STANDS_OUT * standard_error):
                standing.add(column)
            if along >= 6 and abs(shift) > max(abs(worst), STANDS_OUT * standard_error):
                worst, where = shift, column
    # A reader error over a part of several columns moves the middle of each volume, so then
    # more than 1 column stands out. Column 13's mirrored column is pipetted by hand: never alone.
    mirror = 25 - where
    alone = (bool(worst) and standing <= {where} and mirror in shifts
             and shifts[mirror] / worst < 0.25
             and abs(worst - shifts[mirror]) > 3 * math.hypot(errors[where], errors[mirror]))
    return {"column_pct": abs(worst), "column": where, "column_alone": alone}


def _pattern_in_words(design: Design, reader: dict) -> str:
    worst = max(PATTERN_GATE.criteria, key=lambda c: reader[c.name] / c.bound).name
    off = _pct(reader[worst], LIMITS[worst])
    if worst == "column_pct":
        return (f"column {reader['column']} is {off} off for at least 6 of the 8 "
                f"{design.element}s together, and 1 bad {design.element} cannot do that")
    return ((f"hand-pipetted wells in {reader['hand_rows']} read {off} off the others"
             if worst == "hand_rows_pct" else
             f"the hand-pipetted {reader['hand_columns']} read {off} apart")
            + f". The {design.handler} put no dye there, so it is the reader, the hand or the "
              "diluent from the el406")


def _pair(element: int) -> str:
    return f"{ROWS[2 * element - 2]}-{ROWS[2 * element - 1]}"


# -- 3. the handler --------------------------------------------------------------------------


def _delivered(design: Design, nmol: dict[str, float], strength: list[float]
               ) -> dict[float, dict[str, float]]:
    """What the handler put into each of its wells, in uL, for each volume."""
    out: dict[float, dict[str, float]] = {volume: {} for volume in design.volumes}
    per_uL = {volume: design.stocks[stock - 1] * strength[stock - 1]
              for volume, stock in zip(design.volumes, design.stock_of)}
    for column, volume in handler_columns(design).items():
        for row in range(1, 17):
            name = well(row, column)
            out[volume][name] = nmol[name] / per_uL[volume]
    return out


def _elements(design: Design, delivered: dict[float, dict[str, float]],
              leave_out_odd: bool = False) -> list[dict]:
    """What each channel or tube delivered at each volume. With `leave_out_odd`, as if the 1 well
    that alone makes its CV too large were not there."""
    out = []
    for e in ELEMENTS:
        by_volume = {}
        for volume, wells in delivered.items():
            at = {name: x for name, x in wells.items() if element_of(name) == e}
            most_error, most_cv = design.limits[volume]
            middle = statistics.median(at.values())
            odd = max(at, key=lambda name: abs(at[name] - middle))
            rest = {name: x for name, x in at.items() if name != odd}
            # 1 bubble, speck or scratch is enough for a large CV. Name that well.
            if not cv(list(at.values())) > most_cv >= cv(list(rest.values())):
                odd = ""
            elif leave_out_odd:
                at, odd = rest, ""
            uL = list(at.values())
            error, spread = 100 * (statistics.mean(uL) / volume - 1), cv(uL)
            by_volume[f"{volume:g}"] = {
                "mean_uL": statistics.mean(uL), "error_pct": error, "cv_pct": spread,
                "ok": abs(error) <= most_error and spread <= most_cv, "odd_well": odd}
        out.append({"element": e, "volumes": by_volume,
                    "ok": all(v["ok"] for v in by_volume.values())})
    return out


def _handler(design: Design, elements: list[dict], asked: Optional[dict[float, list[float]]],
             without_odd: Optional[list[dict]] = None
             ) -> tuple[dict, dict[int, str], dict[int, list], set[int], Optional[dict], set[int]]:
    """The gate's numbers. Then the elements that are off and by how much, and those that need
    service and why, each with the worst one first. Then the tubes that the correction would
    spoil, if that is why all 8 need service. Then the correction, and the elements that are too
    far off for one. `without_odd` are the same elements without their odd wells."""
    cells = {(e["element"], v): e["volumes"][f"{v:g}"] for e in elements for v in design.volumes}
    was = {(e, v): asked[v][e - 1] if asked else v for e, v in cells}
    uL = {place: c["mean_uL"] for place, c in cells.items()}
    error = {place: c["error_pct"] for place, c in cells.items()}
    # Against what was asked, so corrections add up. Without one, this is the error.
    total = {place: 100 * (x / was[place] - 1) for place, x in uL.items()}

    def outside(v: float, error_pct: float) -> bool:
        return abs(error_pct) > design.limits[v][0]

    off = {e for (e, v), x in error.items() if outside(v, x)}
    far = {e for (e, _), x in total.items() if e in off and abs(x) > LARGEST_CORRECTION_PCT}
    scattered = {e for (e, v), c in cells.items() if c["cv_pct"] > design.limits[v][1]}

    # A correction is a straight line: 1 for each channel, or 1 for all 8 tubes, through the
    # middle tube at each volume. It is tried out here first, because it is worth offering only
    # if everything ends up inside its limits. A tube that scatters needs service anyway, and
    # says nothing about the pump, so it is left out of the middle.
    steady = set(ELEMENTS) - scattered or set(ELEMENTS)
    lines = [line([(was[e, v], uL[e, v] if design.adjust_each else
                    statistics.median(uL[n, v] for n in steady)) for v in design.volumes],
                  [1 / was[e, v] ** 2 for v in design.volumes]) for e in ELEMENTS]
    rising = {e for e, (_, slope) in zip(ELEMENTS, lines) if slope > 0}
    ask = {(e, v): to_ask(design, {"lines": lines}, e, v) for e, v in cells if e in rising}
    after = {(e, v): 100 * ((uL[e, v] + lines[e - 1][1] * (x - was[e, v])) / v - 1)
             for (e, v), x in ask.items()}
    still_off = {e for (e, v), x in after.items() if outside(v, x)}
    if not design.adjust_each and all(
            abs(statistics.median(total[e, v] for e in steady)) <= LARGEST_CORRECTION_PCT
            for v in design.volumes):
        # The 25% are of the pump, which all 8 share. A tube that is beyond them only because
        # of the pump is fixed by the shared correction too.
        far &= still_off
    # Does the line itself miss a volume, whatever the other tubes do?
    bent = set(ELEMENTS) - rising | (still_off if design.adjust_each else {
        e for e in rising if any(
            outside(v, statistics.median(after[n, v] for n in rising & steady or rising))
            for v in design.volumes)})
    # Some volumes cannot be asked for, because a tip holds only so much.
    no_room = {e for (e, _), x in ask.items()
               if not design.can_ask[0] <= x <= design.can_ask[1]}

    split, harm, now = False, still_off & steady, off & steady
    if design.adjust_each:
        stuck = off & (bent | no_room)
    elif bent | no_room or any(abs(statistics.median(total[e, v] for e in steady))
                               > LARGEST_CORRECTION_PCT for v in design.volumes):
        stuck = off  # all 8 would share a correction that nobody can ask for, or that is too large
    elif harm <= now or now <= harm:
        # The correction would only help, and what stays off needs service. Or it would only
        # harm, and what is off now does: with 2 bad tubes, no correction is worth asking for.
        stuck = min(harm, now, key=len)
    else:  # it would help some and harm others, and either side can be the one that is wrong
        stuck, split = set(ELEMENTS), True

    # Would it still be too far off without its odd wells? The same rules decide, the shared
    # pump of the EL406 included. If not, its odd well is the reason, at whichever volume.
    anyway = far
    if without_odd and far and any(c["odd_well"] for c in cells.values()):
        anyway = _handler(design, without_odd, asked)[5]

    def too_far(e: int) -> bool:
        """Too far off for a correction, and not only because of 1 of its own wells."""
        return e in far and (e in anyway or not any(
            cells[e, v]["odd_well"] for v in design.volumes))

    def says_little(e: int, v: float) -> bool:
        """Is the CV of this element at this volume beside the point? Only where it is too far
        off anyway: that is what it is serviced for, and is said first."""
        return too_far(e) and outside(v, error[e, v]) and abs(total[e, v]) > LARGEST_CORRECTION_PCT

    def reasons(e: int) -> list[tuple[str, str]]:
        """What is wrong with an element that needs service: each number, and why a correction
        cannot fix it. If only its odd well puts it too far off, its CV names that well."""
        said = []
        if too_far(e):
            v = max(design.volumes, key=lambda v: abs(total[e, v]))
            said.append((f"{_pct(total[e, v], LARGEST_CORRECTION_PCT, '+')} at {v:g} uL"
                         + ("" if was[e, v] == v else ", counting its earlier correction"),
                         f"it is more than {LARGEST_CORRECTION_PCT:g}% off"))
        scatter = [v for v in design.volumes if cells[e, v]["cv_pct"] > design.limits[v][1]
                   and not says_little(e, v)]
        real = [v for v in scatter if not cells[e, v]["odd_well"]]
        if real:
            v = max(real, key=lambda v: cells[e, v]["cv_pct"] / design.limits[v][1])
            said.append((f"CV {_pct(cells[e, v]['cv_pct'], design.limits[v][1])} at {v:g} uL",
                         "it scatters from well to well"))
        elif scatter:  # each of them only because of 1 well: name every one
            wells = [cells[e, v]["odd_well"] for v in scatter]
            said.append(("CV " + " and ".join(
                f"{_pct(cells[e, v]['cv_pct'], design.limits[v][1])} at {v:g} uL" for v in scatter)
                + f", but only because of well{'s' * (len(wells) > 1)} {' and '.join(wells)}: "
                f"look at {'them' if len(wells) > 1 else 'it'} first", ""))
        if not said and not split:
            said.append((worst[e], "no straight line fits its 3 volumes" if e in bent else
                         "the volume it would take cannot be asked for" if e in no_room else
                         "1 pump drives all 8 tubes, so 1 cannot be corrected alone"))
        return said

    worst, share, error_share = {}, {}, {}
    for e in ELEMENTS:
        v = max(design.volumes, key=lambda v: abs(error[e, v]) / design.limits[v][0])
        worst[e] = f"{_pct(error[e, v], design.limits[v][0], '+')} at {v:g} uL"
        error_share[e] = abs(error[e, v]) / design.limits[v][0]
        share[e] = max(error_share[e], *(cells[e, v]["cv_pct"] / design.limits[v][1]
                                         for v in design.volumes if not says_little(e, v)), 0.0)
    values = {"cv_share": max(c["cv_pct"] / design.limits[v][1] for (_, v), c in cells.items()),
              "error_share": max(abs(x) / design.limits[v][0] for (_, v), x in error.items()),
              "uncorrectable": len(far | stuck)}
    # A channel inside its limits is left alone. Moving it would add the error of this plate's
    # hand-pipetted wells to a channel that was fine.
    correction = {"lines": [[float(x) for x in pair] if e in off or not design.adjust_each
                            else None for e, pair in zip(ELEMENTS, lines)]}
    by_size = sorted(ELEMENTS, key=lambda e: -share[e])
    by_error = sorted(ELEMENTS, key=lambda e: -error_share[e])  # "off" is about the error alone
    return (values, {e: worst[e] for e in by_error if e in off},
            {e: reasons(e) for e in by_size if e in far | scattered | stuck},
            harm - now if split else set(), correction if off else None, far)


def named(design: Design, numbers: Iterable[int]) -> str:
    """Elements by number: "tube 4", "tubes 1, 2 and 3" or "all 8 tubes"."""
    each = [str(n) for n in sorted(numbers)]
    if len(each) == len(ELEMENTS):
        return f"all 8 {design.element}s"
    return (f"{design.element}{'s' if len(each) > 1 else ''} "
            + " and ".join(filter(None, (", ".join(each[:-1]), each[-1]))))


def _each_in_words(design: Design, said: dict[int, str], all_8: str) -> str:
    """Every element with what is said about it. If it is all 8, only the worst one."""
    if len(said) == len(ELEMENTS):
        worst = next(iter(said))
        return f"{named(design, said)} {all_8}, most of all {design.element} {worst}: {said[worst]}"
    return "; ".join(f"{design.element} {e}: {said[e]}" for e in sorted(said))


def _service_in_words(design: Design, elements: list[dict], off: dict[int, str],
                      service: dict[int, list], spoiled: set[int]) -> str:
    """Only what needs service, each element with its own numbers. The rest can wait."""
    if all(v["error_pct"] < -90 for e in elements for v in e["volumes"].values()):
        look_at = "source plate and the tips" if design.adjust_each else "bottle and the line"
        return (f"all 8 {design.element}s deliver almost nothing. Before any service, look at "
                f"the {look_at}")
    # A part that needs service only for its odd wells is not the one to name first.
    service = dict(sorted(service.items(), key=lambda item: all(not r for _, r in item[1])))
    why = {reason for pairs in service.values() for _, reason in pairs}
    said = {e: " and ".join(number + (f" ({reason})" if reason and len(why) > 1 else "")
                            for number, reason in pairs) for e, pairs in service.items() if pairs}
    sentences = [_each_in_words(design, said, "need service")] if said else []
    if why - {""}:
        sentences.append("A correction cannot fix this"
                         + (f": {min(why)}" if len(why) == 1 else ""))
    if spoiled:
        worst = next(iter(off))
        sentences.append(
            f"{named(design, off)} {'are' if len(off) > 1 else 'is'} off, most of all "
            f"{design.element} {worst}: {off[worst]}. 1 pump drives all 8, and a correction "
            f"would put {named(design, spoiled)} outside the limits instead. 1 plate cannot "
            "show which of them are wrong, so all 8 need service, as with a new cassette")
    if later := set(off) - set(service):
        sentences.append(f"{named(design, later)} can be corrected after that")
    return ". ".join(sentences[:1] + [text[0].upper() + text[1:] for text in sentences[1:]])


def wells_off(design: Design, *reads: list[float]) -> dict[str, float]:
    """How far each well the handler filled is from its volume, in percent, from the first read
    or from both. For the plate maps and the simpler checks of the study: nothing is judged.
    Empty if the standards say nothing at all."""
    od = dict(zip(ALL_WELLS, reads[0]))
    if len(reads) == 2:
        od = {name: (od[name] + reads[1][ALL_WELLS.index(turned(name))]) / 2 for name in od}
    plate, nmol = _plate(design, od)
    if not nmol:
        return {}
    return {name: 100 * (uL / volume - 1)
            for volume, wells in _delivered(design, nmol, plate["stock_strength"]).items()
            for name, uL in wells.items()}


def ask_for(correction: Optional[dict], element: int, uL: float) -> float:
    """What to ask of a channel or tube so that it delivers `uL`.

    A correction is a straight line per element, delivered = a + b x asked, because an offset
    and a gain error need different answers: 1 factor cannot fix both 2 uL and 20 uL. An element
    without a line is asked for exactly `uL`.
    """
    pair = correction["lines"][element - 1] if correction else None
    if pair is None:
        return uL
    a, b = pair
    return (uL - a) / b


def combined(old: Optional[dict], new: dict) -> dict:
    """A new correction on top of an old one. An element the new one leaves alone keeps its
    line. The others get their new one, which already counts from what was asked of them."""
    before = old["lines"] if old else [None] * 8
    return {"lines": [after or was for after, was in zip(new["lines"], before)]}


def after_service(design: Design, correction: Optional[dict], number: int) -> Optional[dict]:
    """What is left of a correction once 1 element was serviced: the line of that element goes,
    and every other line stays. Otherwise servicing a healthy channel would undo the correction
    of a bad one. The EL406's line belongs to its pump and not to a tube, so it stays."""
    if correction is None or not design.adjust_each:
        return correction
    lines = [None if e == number else pair for e, pair in zip(ELEMENTS, correction["lines"])]
    return {"lines": lines} if any(lines) else None


def to_ask(design: Design, correction: Optional[dict], element: int, uL: float) -> float:
    """`ask_for`, rounded if the handler takes only whole uL."""
    asked = ask_for(correction, element, uL)
    return float(round(asked)) if design.whole_uL else asked


# -- arithmetic ------------------------------------------------------------------------------


def line(points: list[tuple[float, float]], weights: Iterable[float]) -> tuple[float, float]:
    """Weighted least squares. Returns (intercept, slope)."""
    w = list(weights)
    total = sum(w)
    mx = sum(k * x for k, (x, _) in zip(w, points)) / total
    my = sum(k * y for k, (_, y) in zip(w, points)) / total
    slope = (sum(k * (x - mx) * (y - my) for k, (x, y) in zip(w, points))
             / sum(k * (x - mx) ** 2 for k, (x, _) in zip(w, points)))
    return my - slope * mx, slope


def cv(values: list[float]) -> float:
    """Coefficient of variation in percent: how much the wells scatter around their own mean."""
    mean = statistics.mean(values)
    return 100 * statistics.stdev(values) / mean if mean > 0 else OFF_SCALE


def _pct(x: float, limit: float, sign: str = "") -> str:
    """A whole percentage, with 1 more digit if it would look as if it were not over its limit."""
    return f"{x:{sign}.{int(round(abs(x)) <= limit)}f}%"


def _spread(distances: list[float]) -> float:
    """The standard deviation that fits the middle one of these distances, so that a few odd
    wells do not count."""
    return 1.4826 * statistics.median(distances)
