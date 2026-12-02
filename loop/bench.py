"""The simulated bench: plates, what is really in each well, hidden faults and a clock.

This is the physical side. Only the simulated instruments, the simulated person and the scoring
of a finished run may open it. The harness, the dye check, the model and the agent never do:
they see what a real lab would see, the instruments' replies (test_walls.py checks the imports).

Numbers. From public sources:
- 110,000 per M per cm for Rhodamine B near 554 nm, the starting value of the Agentic Lab Guide
  (github.com/di-omics/agentic-lab-guide, code/dye_design.py; its source measured it in
  methanol). The check never relies on it: hand-pipetted stock wells on every plate set the scale.
- The shape of a well: PyLabRobot's cellvis_384_wellplate_120uL_Fb. It is square, and tapers from
  3.7 mm at the opening to 3.3 mm at the floor, 11.38 mm below.
- What the STAR's piston travel means in liquid: upstream's own liquid class (star_volume.py).
Everything else here is made up and round, and labelled as such where it is used.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import random
from pathlib import Path
from typing import Iterator, Optional

from . import library
from .plates import ALL_WELLS, column_of, element_of, row_of, turned

NESTS = ("hotel", "el406", "incubator", "star", "reader", "waste")
INSIDE = "inside the incubator"

EXTINCTION = 110_000  # per M per cm
OPENING_MM, FLOOR_MM, DEPTH_MM = 3.7, 3.3, 11.38
DIP_MM = 0.2  # made up: how far the curved surface hangs below a flat one

# Made up: what each bottle holds, per uL.
BOTTLES = {
    "diluent": {},
    "dye": {"dye": 1 / 30},  # nmol per uL, so 30 uL carries 1 nmol
    "cells": {"cells": 300.0},
}
PRIME_UL = 500  # made up: what it takes to fill the dispenser's lines with a new liquid
DOSE_PMOL_PER_UL = 1.6  # made up: 2 uL into 30 uL gives 100 nM
REFERENCE_PMOL_PER_UL = 100.0  # made up: far above what a full response needs
REFERENCE_PEC50 = 8.0

# Made up: how a healthy channel or tube behaves. gain and offset vary a little between them.
HEALTHY = {
    "star": {"gain_sd": 0.010, "offset_sd": 0.03, "cv": 0.012, "sd": 0.05},
    "el406": {"gain_sd": 0.008, "offset_sd": 0.0, "cv": 0.020, "sd": 0.20},
}
HAND_BIAS_SD, HAND_CV = 0.005, 0.015  # made up: a person with a calibrated pipette


def empty() -> dict:
    return {"uL": 0.0, "dye": 0.0, "cells": 0.0, "pmol": 0.0, "compound": ""}


def od_per_nmol(uL: float) -> float:
    """What 1 nmol of dye adds to the absorbance of a well that holds `uL`.

    The reader looks straight down, so absorbance is concentration times depth. In a straight
    well the volume would cancel out. Here the well tapers, and the surface is curved, so it
    nearly does: 0.92 at 52 uL, 0.92 at 70 uL and 0.91 at 90 uL, but only 0.88 at 20 uL.
    """
    if uL <= 0:
        return 0.0
    taper = (OPENING_MM - FLOOR_MM) / DEPTH_MM
    depth = ((3 * taper * uL + FLOOR_MM ** 3) ** (1 / 3) - FLOOR_MM) / taper
    return EXTINCTION * 1e-3 / uL * max(0.0, depth - DIP_MM) / 10


def reads_wrong(fault: dict, place: str, protocol: str) -> bool:
    """Does a fault of the reader affect this place? It names rows, columns, or rings of wells
    around the edge. A place belongs to the reader, whichever well of the plate is there. The
    fault is in every kind of read, unless it names a protocol: "dye" or "cells"."""
    if fault.get("protocol", protocol) != protocol:
        return False
    row, column = row_of(place), column_of(place)
    if "rings" in fault:
        return min(row, 17 - row, column, 25 - column) <= fault["rings"]
    first, last = fault.get("rows", (1, 16))
    left, right = fault.get("columns", (1, 24))
    return first <= row <= last and left <= column <= right


class Bench:
    """Everything physical about 1 run. Draws depend only on the seed and how often each channel,
    tube, hand or reader was used, so the same steps always give the same plate."""

    def __init__(self, state: dict) -> None:
        self.state = state

    @classmethod
    def new(cls, seed: int, faults: Optional[list[dict]] = None) -> "Bench":
        rng = random.Random(f"{seed}:bench")
        elements = {
            handler: [{"gain": rng.gauss(0, h["gain_sd"]), "offset": rng.gauss(0, h["offset_sd"]),
                       "cv": h["cv"], "sd": h["sd"], "short": 0.0} for _ in range(8)]
            for handler, h in HEALTHY.items()}
        truth = {"cores": [rng.gauss(0, 0.2) for _ in range(library.CORES)],
                 "peak": [rng.uniform(0.25, 0.75), rng.uniform(0.25, 0.75)]}
        return cls({
            "seed": seed, "hours": 0.0, "draws": {}, "plates": {}, "bottle": "diluent",
            "line": "diluent", "tray_out": False, "dosed_plates": 0, "elements": elements,
            "hand_bias": rng.gauss(0, HAND_BIAS_SD), "hand_cv": HAND_CV, "truth": truth,
            "faults": [{"fixed": False, "after_plates": 0, **f} for f in faults or []]})

    # -- chance -------------------------------------------------------------------------------

    def rng(self, what: str) -> random.Random:
        """A fresh source of chance for the next use of `what`, the same on every machine."""
        n = self.state["draws"][what] = self.state["draws"].get(what, 0) + 1
        return random.Random(f"{self.state['seed']}:{what}:{n}")

    # -- faults -------------------------------------------------------------------------------

    def faults(self, part: str) -> list[dict]:
        """The faults of a part that are there now."""
        return [f for f in self.state["faults"] if f["part"] == part and not f["fixed"]
                and self.state["dosed_plates"] >= f["after_plates"]]

    def fix(self, part: str, number: object) -> bool:
        """A person repairs exactly the thing that was named. True if it was at fault."""
        found = [f for f in self.faults(part) if f.get("number") == number]
        for f in found:
            f["fixed"] = True
        return bool(found)

    # -- liquid -------------------------------------------------------------------------------

    def moved(self, handler: str, element: int, uL: float) -> float:
        """What channel or tube `element` (1 to 8) really moves when it should move `uL`."""
        e = dict(self.state["elements"][handler][element - 1])
        for f in self.faults(handler):
            if f["number"] in (element, "all"):
                for key in ("gain", "offset", "cv", "short"):
                    e[key] += f.get(key, 0.0)
        rng = self.rng(f"{handler}:{element}")
        noise, luck = rng.gauss(0, math.hypot(e["sd"], e["cv"] * uL)), rng.random()
        if e["gain"] <= -1:
            return 0.0
        out = uL * (1 + e["gain"]) + e["offset"] + noise
        return max(0.0, out / 2 if luck < e["short"] else out)

    def contents(self, plate: str, name: str) -> dict:
        return self.state["plates"][plate]["wells"].setdefault(name, empty())

    def take(self, plate: str, name: str, uL: float) -> dict:
        """Remove up to `uL` from a well and return what came out."""
        w = self.contents(plate, name)
        share = min(1.0, uL / w["uL"]) if w["uL"] > 0 else 0.0
        out = empty() | {k: w[k] * share for k in ("uL", "dye", "cells", "pmol")}
        out["compound"] = w["compound"]
        for k in ("uL", "dye", "cells", "pmol"):
            w[k] -= out[k]
        return out

    def add(self, plate: str, name: str, what: dict) -> None:
        w = self.contents(plate, name)
        if what["compound"]:
            if w["compound"] not in ("", what["compound"]):
                raise ValueError(f"{plate} {name} would hold 2 compounds; not modelled")
            w["compound"] = what["compound"]
        for k in ("uL", "dye", "cells", "pmol"):
            w[k] += what[k]

    def add_plate(self, plate: str, kind: str, at: str) -> None:
        if plate in self.state["plates"]:
            raise ValueError(f"there is already a plate {plate}")
        self.state["plates"][plate] = {
            "kind": kind, "at": at, "turned": False, "mixed": True, "hours_before_dose": 0.0,
            "hours_after_dose": 0.0, "dosed": False, "wells": {}}

    def plate_at(self, nest: str) -> Optional[str]:
        return next((p for p, d in self.state["plates"].items() if d["at"] == nest), None)

    def star_draw(self, channel: int, uL: float, plate: str, name: str) -> dict:
        """A pipetting channel draws what should be `uL` of liquid. Returns what is in the tip."""
        return self.take(plate, name, self.moved("star", channel, uL))

    def star_push(self, held: dict, plate: str, name: str) -> None:
        """A tip is emptied into a well."""
        self.add(plate, name, held)
        data = self.state["plates"][plate]
        data["mixed"] = False
        if held["compound"] and not data["dosed"]:
            data["dosed"] = True
            self.state["dosed_plates"] += 1

    def prime(self, uL: float) -> None:
        """The dispenser's lines take on the liquid of the bottle, if the prime is long enough."""
        if uL >= PRIME_UL:
            self.state["line"] = self.state["bottle"]

    def dispense(self, plate: str, name: str, uL: float) -> None:
        """1 dispenser tube delivers into 1 well. What comes out is what the line holds."""
        got = self.moved("el406", element_of(name), uL)
        per_uL = dict(BOTTLES[self.state["line"]])
        if "dye" in per_uL:
            per_uL["dye"] = self.stock("el406", 1, per_uL["dye"])
        self.add(plate, name, empty() | {"uL": got} | {k: v * got for k, v in per_uL.items()})

    def hand_pipette(self, plate: str, name: str, uL: float, per_uL: dict) -> None:
        """A person pipettes with a calibrated pipette: close, not perfect."""
        got = uL * (1 + self.state["hand_bias"]
                    + self.rng("hand").gauss(0, self.state["hand_cv"]))
        self.add(plate, name, empty() | {"uL": got} | {k: v * got for k, v in per_uL.items()})

    def stock(self, handler: str, number: int, nmol_per_uL: float) -> float:
        """What a dye stock really holds, per uL. Stocks count from 1."""
        return nmol_per_uL * (1 + sum(f["gain"] for f in self.faults("dye")
                                      if f["handler"] == handler and f["number"] == number))

    # -- time ---------------------------------------------------------------------------------

    def wait(self, hours: float) -> None:
        self.state["hours"] += hours
        for data in self.state["plates"].values():
            if data["at"] == INSIDE:
                data["hours_after_dose" if data["dosed"] else "hours_before_dose"] += hours

    # -- reading ------------------------------------------------------------------------------

    def read(self, plate: str, protocol: str) -> list[float]:
        """384 values in the reader's order. If the plate was turned, so are the values."""
        data = self.state["plates"][plate]
        rng = self.rng("reader")
        out = []
        for place in ALL_WELLS:
            name = turned(place) if data["turned"] else place
            value = self._dye(plate, name, rng) if protocol == "dye" else \
                self._cells(plate, name, rng)
            for f in self.faults("reader"):
                if reads_wrong(f, place, protocol):
                    value *= 1 + f["gain"]
            out.append(value)
        return out

    def _dye(self, plate: str, name: str, rng: random.Random) -> float:
        """Absorbance near 554 nm, in OD. Background, noise and ceiling are made up."""
        w = self.state["plates"][plate]["wells"].get(name, empty())
        nmol = w["dye"]
        if not self.state["plates"][plate]["mixed"]:
            nmol *= max(0.0, rng.gauss(1, 0.12))  # made up: dye that was never spread out
        od = 0.045 + od_per_nmol(w["uL"]) * nmol
        return min(3.5, max(0.0, od * rng.gauss(1, 0.004) + rng.gauss(0, 0.002)))

    def _cells(self, plate: str, name: str, rng: random.Random) -> float:
        """Counts from a made-up live-cell reporter: no reagent to add, read directly."""
        data = self.state["plates"][plate]
        w = data["wells"].get(name, empty())
        attached = min(1.0, data["hours_before_dose"] / 16)
        answered = 1 - math.exp(-2 * data["hours_after_dose"])
        level = 1 + 4 * answered * self._effect(w)
        return 400 + w["cells"] * attached * level * max(0.0, rng.gauss(1, 0.05))

    def _effect(self, w: dict) -> float:
        if not w["compound"] or w["compound"] == "vehicle" or w["uL"] <= 0:
            return 0.0
        nM = w["pmol"] / w["uL"] * 1000
        if nM <= 0:
            return 0.0
        pec50 = REFERENCE_PEC50 if w["compound"] == "reference" else self.pec50(w["compound"])
        return nM / (nM + 10 ** (9 - pec50))

    # -- the hidden truth, for the bench itself and for scoring a finished run -----------------

    def pec50(self, name: str) -> float:
        """How strong a compound really is: its core, its side group, and a little of its own."""
        core, side = library.parse(name)
        x, y = library.DESCRIPTORS[side - 1]
        px, py = self.state["truth"]["peak"]
        own = random.Random(f"{self.state['seed']}:{name}").gauss(0, 0.06)
        return (7.0 + self.state["truth"]["cores"][core - 1]
                + 0.3 - 1.2 * ((x - px) ** 2 + (y - py) ** 2) + own)


class BenchFile:
    """The bench as a file, shared by the instrument processes of 1 run, 1 at a time."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    @classmethod
    def create(cls, path: str | Path, seed: int, faults: Optional[list[dict]] = None
               ) -> "BenchFile":
        new = cls(path)
        with open(new.path, "x") as fh:  # never overwrite a bench
            json.dump(Bench.new(seed, faults).state, fh)
        return new

    @contextlib.contextmanager
    def open(self) -> Iterator[Bench]:
        with open(self.path.with_suffix(".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            bench = Bench(json.loads(self.path.read_text()))
            try:
                yield bench
            finally:  # what happened to a plate has happened, even if the step then failed
                part = self.path.with_suffix(".part")
                part.write_text(json.dumps(bench.state))
                os.replace(part, self.path)


class BenchMemory:
    """The same bench without the file, for the study (study.py)."""

    def __init__(self, seed: int, faults: Optional[list[dict]] = None) -> None:
        self.bench = Bench.new(seed, faults)

    @contextlib.contextmanager
    def open(self) -> Iterator[Bench]:
        yield self.bench
