"""The central harness: the only client of every instrument, with the rules in code.

An agent can ask for a few things (gateway.py). For each one the harness checks whether the
rules allow it, turns it into instrument steps, writes a record line before and after every
step, and stops when it cannot tell what happened. The agent decides what to do next. It
cannot change the rules, and it never talks to an instrument.

The rules (each one has a test in test_harness.py):

  1. No cells and no compounds without a certificate for both liquid handlers. Only a dye check
     that passes gives one. The EL406 adds the diluent to the STAR's dye plate too, so the STAR
     is checked only if the EL406 has passed: since the last assay plate, and since the EL406 or
     the reader last failed, was corrected or was serviced.
  2. A certificate covers only volumes between the smallest and the largest one checked.
  3. A certificate lasts for 3 assay plates. It ends at once when its handler is corrected,
     serviced or fails a check, when the reader is serviced or fails, and when an assay plate
     fails its own controls: no more cells are spent until both handlers have been checked.
     The STAR's also ends when the EL406 fails, is corrected or is serviced, because the EL406's
     diluent was on the STAR's last dye plate too.
  4. A correction comes only from a check that ended in "correct", and only from the latest one.
     It gives no certificate: the handler has to pass a new check. It stays until a newer one
     replaces it. The errors that corrections make up for add up, to at most 25% of what was
     asked for. Service of a STAR channel removes only the line of that channel, so nothing can
     undo the correction of another one.
  5. No testing into compliance. After a failed check, the same handler is not checked again
     until its correction was applied or every part the check named was serviced. Service of
     anything else does not count. A plate that cannot be trusted may be made again. If another
     one of either handler cannot be trusted, before the first handler has had one that can, the
     reader has to be serviced first. If that second plate's only fault is 1 column whose
     mirrored column is fine, all 8 channels or tubes of its handler are serviced instead: a
     reader would move both. So are they if both plates are that handler's and off only in the
     same column, the last service that its plates led to was the reader's, for that column,
     and it has had no plate since that could be trusted. A plate that only shows a wrong dye
     stock never counts.
  6. A round counts only between 2 passes. It stays open until both handlers have passed a check
     again after it. If one of them fails, is corrected or is serviced before it has passed, the
     round is set aside. So is every open round when the reader fails or is serviced, and a
     round whose plate fails its own controls: a Z-prime below 0.5, or a row pair whose controls
     are more than 8% off those of the middle row pair.
  7. A nomination rests only on closed rounds, and waits until no round is open.
  8. An error, an answer that never came, a refusal in the middle of a job, or anything
     unexpected inside the harness puts the run on hold, even if that cannot be written down.
     The harness sends nothing more to any instrument. The driver of the step that failed may
     still clean up: upstream's EL406 driver homes the motors and ends the batch, and its STAR
     driver raises the channels. No tool clears a hold: a person looks, and the work goes on in
     a new run.
  9. Plates and services are limited.
"""
from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import inspect
import json
import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator, Optional

from autonomous_lab.provenance import Actor, Attestation

from . import assay, dye, library
from .model import Model
from .plates import ALL_WELLS
from .record import Record, load, unanswered, utc_now
from .words import plain, went_wrong

INSTRUMENTS = ("mover", "el406", "incubator", "star", "reader", "person")
HANDLERS = ("el406", "star")  # in the order they are checked (rule 1)
CERTIFICATE_PLATES = 3
MAX_ASSAY_PLATES, MAX_DYE_PLATES, MAX_SERVICES = 6, 16, 20
MAX_WHY = 1000  # characters of a reason that go into the record
PRIME_UL, SHAKE_S = 500, 60

Call = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]


class Refusal(Exception):
    """The rules do not allow this now. Nothing was sent to any instrument."""


class Held(Exception):
    """The run is on hold."""


@dataclass
class Certificate:
    check: str
    smallest_uL: float
    largest_uL: float
    plates_left: int = CERTIFICATE_PLATES


@dataclass
class Round:
    plate: str
    side_groups: list[int]
    opened_by: dict[str, str]  # handler: the check that allowed it
    z_prime: float = 0.0
    replicate_cv_pct: float = 0.0
    compounds: dict[str, dict] = field(default_factory=dict)
    closed_by: dict[str, str] = field(default_factory=dict)
    set_aside: str = ""

    @property
    def status(self) -> str:
        if self.set_aside:
            return "set aside"
        return "closed" if len(self.closed_by) == len(HANDLERS) else "open"


def careful(request: Callable) -> Callable:
    """For every request that changes something: whatever goes wrong inside it that is not a
    refusal, the run ends up on hold (rule 8)."""
    if inspect.iscoroutinefunction(request):
        @functools.wraps(request)
        async def wrapped(self: "Harness", *args: Any, **kwargs: Any) -> Any:
            with self._or_hold(request.__name__):
                return await request(self, *args, **kwargs)
    else:
        @functools.wraps(request)
        def wrapped(self: "Harness", *args: Any, **kwargs: Any) -> Any:
            with self._or_hold(request.__name__):
                return request(self, *args, **kwargs)
    return wrapped


class Harness:
    def __init__(self, call: Call, folder: Optional[Path] = None, study: str = "",
                 clock: Callable[[], Optional[str]] = utc_now) -> None:
        """`call(instrument, tool, args)` reaches an instrument.

        `study` switches rules off to show what they are for, and the gateway never sets it:
        "controls" leaves out the dye check and keeps the plate's own controls, and "z_prime"
        keeps only Z-prime.
        """
        if study not in ("", "controls", "z_prime"):
            raise ValueError(f"no such study arm: {study!r}")
        self.call, self.study = call, study
        self.lock = asyncio.Lock()  # 1 request at a time
        self.hold = ""
        self.certificates: dict[str, Certificate] = {}
        self.corrections: dict[str, dict] = {}
        self.offers: dict[str, tuple[str, dict]] = {}  # handler: (check, the correction it gave)
        self.to_do: dict[str, set[Optional[int]]] = {}  # part: what to service before a new check
        self.checks: dict[str, dict] = {}
        self.diluent_ok = False  # has the EL406 passed since anything could have changed it?
        # The handler whose last dye plate could not be trusted, with the column it was off in
        # if that was its only fault, else 0. Then, for each handler whose plate was 1 of the 2
        # that led to a reader service, that column or 0, until its plates lead to anything else.
        self.untrusted: dict[str, int] = {}
        self.reader_for: dict[str, int] = {}
        self.services = 0
        self.rounds: list[Round] = []
        self.nominated = ""
        self.connected = False
        self.path = folder / "record.jsonl" if folder else None
        if self.path and self.path.exists():
            self.record = Record(None)
            self.hold = ("this folder already holds a run; a person starts the next one in a "
                         "new folder. " + how_it_ended(self.path))
            return
        self.record = Record(self.path, folder.name if folder else "run", clock)
        if study:
            self._note("rules off", {"why": f"study only, arm {study}: no dye check"},
                       "rules off")

    # -- what an agent can ask for ---------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return {
            "hold": self.hold, "nominated": self.nominated,
            "certificates": {h: vars(c) for h, c in self.certificates.items()},
            "corrected": sorted(self.corrections),
            "correction_offered_by": {h: check for h, (check, _) in self.offers.items()},
            "rounds": [{"plate": r.plate, "status": r.status, "set_aside": r.set_aside,
                        "z_prime": round(r.z_prime, 2), "side_groups": r.side_groups}
                       for r in self.rounds],
            "assay_plates_left": MAX_ASSAY_PLATES - len(self.rounds),
            "dye_plates_left": MAX_DYE_PLATES - len(self.checks),
            "services_left": MAX_SERVICES - self.services,
            "simulated": True}

    @careful
    async def run_dye_check(self, handler: str) -> dict[str, Any]:
        """Run 1 dye plate on 1 handler, then apply rules 1, 3, 5 and 6 to the result."""
        self._allowed(f"dye check on {handler}")
        if handler not in HANDLERS:
            self._refuse(f"there is no handler {handler!r}: use star or el406")
        if handler in self.offers:
            self._refuse(f"the {handler} failed {self.offers[handler][0]}. Checking again without "
                         "doing anything would be testing until it passes: apply the correction "
                         "or ask for service first")
        for part in (handler, "reader"):
            if self.to_do.get(part):
                numbers = ", ".join(str(n) for n in sorted(self.to_do[part], key=str) if n)
                self._refuse(f"the {part} failed a check. Checking again without doing anything "
                             f"would be testing until it passes: ask for service of the {part}"
                             + (f", {numbers}" if numbers else "") + " first")
        if len(self.checks) >= MAX_DYE_PLATES:
            self._refuse(f"all {MAX_DYE_PLATES} dye plates are used")
        if handler == "star" and not self.diluent_ok:
            self._refuse("check the el406 first. It adds the diluent to this plate too, and it has "
                         "not passed yet, or not since the last assay plate, or since it or the "
                         "reader failed, was corrected or was serviced")
        check = f"DYE-{len(self.checks) + 1:02d}"
        self.checks[check] = {"handler": handler, "verdict": "started"}
        design = dye.DESIGNS[handler]
        asked, first, second = await self._dye_plate(check, design)
        reads = self._keep(check, {"handler": handler, "first": first, "second": second,
                                   "asked": [asked[v] for v in design.volumes]})
        report = dye.score(design, first, second, asked)
        column = report["reader"]["column"] if report["failed"] == ["column_pct"] else 0
        if report["verdict"] != "repeat":
            self.untrusted.pop(handler, None)
            self.reader_for.pop(handler, None)
        elif report["failed"] == ["stock_off_pct"]:
            pass  # a solution has to be made again, and the reader had no part in that
        elif not self.untrusted:
            self.untrusted[handler] = column
        else:
            first, first_column = next(iter(self.untrusted.items()))
            report["why"] += f". The {first}'s plate before this one could not be trusted either"
            alone = column and report["reader"]["column_alone"]
            again = (column and (first, first_column) == (handler, column)
                     and self.reader_for.get(handler) == column)
            if alone or again:  # both plates led to this, so neither points to the reader now
                self.reader_for.pop(first, None)
                self.reader_for.pop(handler, None)
                report |= {"verdict": "person", "part": handler, "decision": "escalate",
                           "numbers": list(range(1, 9))}
                report["why"] += (", and a reader would move the mirrored column too" if alone
                                  else f", and the reader was already serviced for column {column}")
                report["why"] += f", so have all 8 {design.element}s serviced"
            else:
                self.reader_for[first] = first_column
                self.reader_for[handler] = column
                report |= {"verdict": "person", "part": "reader", "decision": "escalate"}
                report["why"] += ", so have the reader serviced"
        if not sensible(handler, report):
            raise ValueError(f"{check} got a verdict that makes no sense")
        report |= {"check": check, "reads": {"first": first, "second": second}}
        self.checks[check] = report
        self._note(f"{check} judged", {
            "handler": handler, "verdict": report["verdict"], "gate": report["gate"],
            "why": report["why"], "reads_sha256": reads}, report["decision"])
        self._apply(handler, check, report)
        return {**{k: v for k, v in report.items() if k not in ("reads", "correction")},
                "limits": dye.LIMITS,
                "limits_error_and_cv_pct": {f"{v:g} uL": design.limits[v]
                                            for v in design.volumes},
                "rounds": {r.plate: r.status for r in self.rounds}}

    @careful
    def apply_correction(self, check: str) -> dict[str, Any]:
        """Use the correction a check offered (rule 4). The handler then needs a new check."""
        self._allowed(f"apply the correction from {check}")
        handler = next((h for h, (c, _) in self.offers.items() if c == check), None)
        if handler is None:
            self._refuse(f"{check} offers no correction that can be used now")
        design = dye.DESIGNS[handler]
        new = dye.combined(self.corrections.get(handler), self.offers.pop(handler)[1])
        self.corrections[handler] = new
        self.to_do.pop(handler, None)
        self._changed(handler, f"{handler} was corrected")
        self._note(f"{handler} corrected", {"check": check, **new}, "corrected")
        return {"handler": handler,
                "next": "a new dye check on " + ("star" if handler == "star" and self.diluent_ok
                                                 else "el406, then star"),
                f"{design.element}s_1_to_8_now_asked_for": {
                    f"{v:g} uL": [self._ask(handler, e, v) for e in range(1, 9)]
                    for v in design.volumes}}

    @careful
    async def ask_for_service(self, part: str, number: Optional[int], why: str) -> dict[str, Any]:
        """Ask a person to service exactly 1 thing (rule 3)."""
        self._allowed(f"service {part} {number or ''}".strip())
        if part not in (*HANDLERS, "reader") or (part == "reader") != (number is None) \
                or (number is not None and not 1 <= number <= 8):
            self._refuse("service star or el406 with a number from 1 to 8, or reader without one")
        if self.services >= MAX_SERVICES:
            self._refuse(f"all {MAX_SERVICES} services are used")
        self.services += 1
        self._note("service asked for", {"part": part, "number": number,
                                            "why": plain(why, MAX_WHY)},
                   "service", Actor.AGENT)
        await self._connect()
        answer = await self._do("person", "service", part=part, number=number)
        self.to_do.get(part, set()).discard(number)
        for handler in HANDLERS if part == "reader" else (part,):
            self._changed(handler, f"the {part} was serviced")
        if part == "reader":
            self.untrusted.clear()
        else:
            left = dye.after_service(dye.DESIGNS[part], self.corrections.pop(part, None), number)
            if left:
                self.corrections[part] = left
        return {"done": answer["evidence"],
                "next": "a new dye check on " + ("star" if part == "star" and self.diluent_ok
                                                 else "el406, then star")}

    def model(self) -> dict[str, Any]:
        """What the model has learned from the rounds in use, and what it would make next."""
        results = self.results()
        model = Model(results)

        def top(value: Callable[[str], float]) -> list[dict]:
            names = sorted(sorted(results), key=lambda name: -value(name))[:5]
            return [model.estimate(name) | {"readings": results[name]} for name in names]

        return {"cores": model.cores(), "next_side_groups": model.suggest(),
                "strongest_expected": top(lambda name: model.predict(*library.parse(name))),
                "strongest_measured": top(lambda name: statistics.mean(results[name])),
                "compounds_tested": len(results)}

    @careful
    async def run_round(self, side_groups: list[int]) -> dict[str, Any]:
        """1 assay plate: 8 cores x 10 side groups, 4 wells each, plus 64 control wells."""
        self._allowed(f"round with side groups {side_groups}")
        if len(set(side_groups)) != library.PER_ROUND or len(side_groups) != library.PER_ROUND \
                or not all(1 <= s <= library.SIDE_GROUPS for s in side_groups):
            self._refuse(f"{library.PER_ROUND} different side groups from 1 to "
                         f"{library.SIDE_GROUPS}")
        self._covered("el406", assay.CELLS_UL)
        self._covered("star", assay.DOSE_UL)
        if len(self.rounds) >= MAX_ASSAY_PLATES:
            self._refuse(f"all {MAX_ASSAY_PLATES} assay plates are used")
        for certificate in self.certificates.values():
            certificate.plates_left -= 1
        this = Round(f"ASSAY-{len(self.rounds) + 1:02d}", list(side_groups),
                     {h: c.check for h, c in self.certificates.items()},
                     set_aside="not finished")
        self.rounds.append(this)
        self.diluent_ok = False
        counts = await self._assay_plate(this)
        reads = self._keep(this.plate, {"side_groups": side_groups, "counts": counts})
        result = assay.score(counts, side_groups)
        this.z_prime, this.compounds = result["z_prime"], result["compounds"]
        this.replicate_cv_pct = result["replicate_cv_pct"]
        failed = ""  # "not at least", so that a number that is not a number fails too
        if not this.z_prime >= assay.MIN_Z_PRIME:
            failed = f"Z-prime is below {assay.MIN_Z_PRIME}"
        elif not result["rows_pct"] <= assay.MAX_ROWS_PCT and self.study != "z_prime":
            failed = (f"the controls in rows {result['rows']} are {result['rows_pct']:.0f}% off "
                      "the middle row pair's")
        if failed:
            self.certificates.clear()
        self._note(f"{this.plate} scored", {
            "z_prime": round(this.z_prime, 3), "rows_pct": round(result["rows_pct"], 2),
            "why": failed, "side_groups": side_groups, "reads_sha256": reads},
                   "set aside" if failed else "open")
        this.set_aside = failed  # only now: a plate that could not be written down never counts
        best = sorted(this.compounds, key=lambda n: -this.compounds[n]["pec50"])[:5]
        return {"plate": this.plate, "status": this.status, "z_prime": round(this.z_prime, 2),
                "rows_pct": round(result["rows_pct"], 1),
                "replicate_cv_pct": round(this.replicate_cv_pct, 1),
                "strongest_pec50": {n: round(this.compounds[n]["pec50"], 2) for n in best},
                "set_aside": this.set_aside}

    @careful
    def nominate(self, compound: str, why: str) -> dict[str, Any]:
        """End the run with 1 compound (rule 7)."""
        self._allowed(f"nominate {compound}")
        if not self.study and any(r.status == "open" for r in self.rounds):
            still = [h for h in HANDLERS if any(
                r.status == "open" and h not in r.closed_by for r in self.rounds)
                     or h == "el406" and not self.diluent_ok]  # the star's check needs it
            self._refuse("a round is still open: check " + ", then ".join(still) + " once more")
        if compound not in self.results():
            self._refuse(f"{compound} was not tested in a round that counts")
        self._note("nominated", {"compound": compound, "why": plain(why, MAX_WHY)},
                   "nominate", Actor.AGENT)
        self.nominated = compound
        return {"nominated": compound, "rounds": [r.plate for r in self.rounds
                                                  if not r.set_aside]}

    def read_record(self, last: int = 20) -> dict[str, Any]:
        """The last lines of the run record, and whether the whole chain verifies."""
        if self.path and self.path.exists():
            events, ok, why = load(self.path)
        else:  # nothing has been written yet, or nothing ever is, as in the study
            events = [json.loads(e.payload()) for e in self.record.chain.events]
            ok, why = self.record.chain.verify()
            if self.path and events:
                ok, why = False, "record.jsonl is gone. These lines are from memory"
        return {"verifies": ok, "why": why, "events": len(events),
                "unanswered": unanswered(events) if ok else None,
                "last": events[-last:] if last > 0 else []}

    # -- the rules -------------------------------------------------------------------------------

    def results(self) -> dict[str, list[float]]:
        """The estimates the model may use: every round that has not been set aside."""
        out: dict[str, list[float]] = {}
        for r in self.rounds:
            if not r.set_aside:
                for name, value in r.compounds.items():
                    out.setdefault(name, []).append(value["pec50"])
        return out

    def _allowed(self, request: str) -> None:
        if self.hold:
            raise Held(self.hold)
        self._note("asked for", {"request": plain(request)}, None, Actor.AGENT)
        if self.nominated:
            self._refuse(f"the run is over: {self.nominated} was nominated")

    def _refuse(self, why: str) -> None:
        why = plain(why)
        self._note("refused", {"why": why}, "refused")
        raise Refusal(why)

    def _covered(self, handler: str, uL: float) -> None:
        """Rules 1, 2 and 3: may this handler move this volume on an assay plate?"""
        if self.study:
            return
        c = self.certificates.get(handler)
        if c is None:
            self._refuse(f"the {handler} has no certificate: run a dye check on it")
        if not c.smallest_uL <= uL <= c.largest_uL:
            self._refuse(f"the {handler} was checked from {c.smallest_uL:g} to "
                         f"{c.largest_uL:g} uL, not at {uL:g} uL")
        if c.plates_left < 1:
            self._refuse(f"the certificate of the {handler} has been used for "
                         f"{CERTIFICATE_PLATES} plates: run a new dye check on it")

    def _apply(self, handler: str, check: str, report: dict) -> None:
        verdict, design = report["verdict"], dye.DESIGNS[handler]
        self.offers.pop(handler, None)
        if verdict == "pass":
            self.diluent_ok |= handler == "el406"
            self.certificates[handler] = Certificate(check, design.volumes[0], design.volumes[-1])
            for r in self.rounds:
                if r.status == "open":
                    r.closed_by.setdefault(handler, check)
                    if r.status == "closed":
                        self._note(f"{r.plate} closed", {"opened_by": r.opened_by,
                                                         "closed_by": r.closed_by}, "closed")
        elif verdict != "repeat":  # a plate that cannot be trusted says nothing about anything
            for h in HANDLERS if report["part"] == "reader" else (handler,):
                self._changed(h, f"the {report['part']} failed {check}")
            if verdict == "correct":  # the correction, or service of every part that is off
                self.offers[handler] = (check, report["correction"])
            self.to_do[report["part"]] = set(report["numbers"] or [None])

    def _changed(self, handler: str, why: str) -> None:
        """The handler, or the reader that vouched for it, is not what its last check saw."""
        self.certificates.pop(handler, None)
        self.offers.pop(handler, None)
        if handler == "el406":  # its diluent was in the STAR's last dye plate too
            self.diluent_ok = False
            self.certificates.pop("star", None)
        for r in self.rounds:
            if r.status == "open" and handler not in r.closed_by:
                r.set_aside = why
                self._note(f"{r.plate} set aside", {"why": why}, "set aside")

    def _keep(self, plate: str, reads: dict) -> str:
        """Save the raw reads of a plate next to the record, which holds their digest."""
        if self.path:
            folder = self.path.parent / "reads"
            folder.mkdir(exist_ok=True)
            with open(folder / f"{plate}.json", "x") as fh:
                json.dump(reads, fh)
        return digest(reads)

    # -- jobs: what a request turns into ---------------------------------------------------------

    async def _dye_plate(self, plate: str, design: dye.Design
                         ) -> tuple[dict[float, list[float]], list[float], list[float]]:
        await self._connect()
        columns, stocks = dye.handler_columns(design), list(design.stocks)
        asked = {v: [self._ask(design.handler, e, v) for e in range(1, 9)]
                 for v in design.volumes}
        await self._do("person", "prepare_dye_plate", plate=plate, handler=design.handler,
                       wells=dye.hand_wells(design), stocks_nmol_per_uL=stocks)
        await self._fill_line("diluent")
        await self._move(plate, "hotel", "el406")
        await self._do("el406", "dispense", plate=plate,
                       columns={c: design.diluent_uL for c in range(1, 25)})
        if design.handler == "star":
            await self._move(plate, "el406", "star")
            source = plate.replace("DYE", "STOCKS")
            await self._do("person", "load_dye_stocks", plate=source, stocks_nmol_per_uL=stocks)
            stock_of = dict(zip(design.volumes, design.stock_of))
            await self._do("star", "transfer", source=source, plate=plate, passes=[
                {"source_column": dye.source_column(stock_of[v], half), "column": c, "half": half,
                 "uL": asked[v]} for c, v in columns.items() for half in (1, 2)])
            await self._move(plate, "star", "el406")
        else:
            await self._fill_line("dye")
            await self._do("el406", "dispense", plate=plate,
                           columns={c: asked[v][0] for c, v in columns.items()})
        await self._do("el406", "shake", plate=plate, seconds=SHAKE_S)
        await self._do("reader", "open_tray")
        await self._move(plate, "el406", "reader")
        first = await self._read(plate, "dye")
        await self._do("reader", "open_tray")
        await self._do("mover", "turn_plate", plate=plate, nest="reader")
        second = await self._read(plate, "dye")
        await self._do("reader", "open_tray")
        await self._move(plate, "reader", "waste")
        return asked, first, second

    async def _assay_plate(self, this: Round) -> list[float]:
        await self._connect()
        plate, source = this.plate, this.plate.replace("ASSAY", "COMPOUNDS")
        await self._do("person", "new_plate", plate=plate)
        await self._fill_line("cells")
        await self._move(plate, "hotel", "el406")
        uL = self._ask("el406", 1, assay.CELLS_UL)
        await self._do("el406", "dispense", plate=plate, columns={c: uL for c in range(1, 25)})
        await self._incubate(plate, "el406", assay.OVERNIGHT_H)
        await self._move(plate, "incubator", "star")
        await self._do("person", "load_compounds", plate=source, side_groups=this.side_groups)
        await self._do("star", "transfer", source=source, plate=plate,
                       passes=assay.passes(lambda channel, v: self._ask("star", channel, v)))
        await self._incubate(plate, "star", assay.ANSWER_H)
        await self._do("reader", "open_tray")
        await self._move(plate, "incubator", "reader")
        counts = await self._read(plate, "cells")
        await self._do("reader", "open_tray")
        await self._move(plate, "reader", "waste")
        return counts

    def _ask(self, handler: str, element: int, uL: float) -> float:
        """What to ask for, correction included."""
        return dye.to_ask(dye.DESIGNS[handler], self.corrections.get(handler), element, uL)

    async def _fill_line(self, liquid: str) -> None:
        await self._do("person", "connect_bottle", liquid=liquid)
        await self._do("el406", "prime", uL=PRIME_UL)

    async def _incubate(self, plate: str, source: str, hours: float) -> None:
        await self._move(plate, source, "incubator")
        await self._do("incubator", "store", plate=plate)
        await self._do("incubator", "wait", hours=hours)
        await self._do("incubator", "fetch", plate=plate)

    async def _move(self, plate: str, source: str, target: str) -> None:
        await self._do("mover", "move_plate", plate=plate, source=source, target=target)

    async def _read(self, plate: str, protocol: str) -> list[float]:
        """1 read. If it is not 384 numbers, the run goes on hold with the plate still there."""
        values = (await self._do("reader", "read_plate", plate=plate,
                                 protocol=protocol)).get("values")
        if not (isinstance(values, list) and len(values) == len(ALL_WELLS)
                and all(type(v) in (int, float) and math.isfinite(v) for v in values)):
            raise ValueError(f"the read of {plate} is not {len(ALL_WELLS)} numbers")
        return values

    async def _connect(self) -> None:
        if not self.connected:
            for instrument in INSTRUMENTS:
                await self._do(instrument, "connect")
            self.connected = True

    # -- 1 step ----------------------------------------------------------------------------------

    async def _do(self, instrument: str, tool: str, **args: Any) -> dict[str, Any]:
        """Send 1 step, exactly once, with a line before it and a line after it (rule 8)."""
        if self.hold:
            raise Held(self.hold)
        step = f"{instrument}.{tool}"
        of = self.record.add(step, instrument, Actor.MACHINE, Attestation.ASSERTED, {
            "phase": "intent", "args": {k: v for k, v in args.items() if isinstance(v, (str, int,
                                                                                       float))},
            "args_sha256": digest(args)})
        try:
            answer = await self.call(instrument, tool, args)
            outcome = answer["outcome"]
        except BaseException as e:  # the server died, timed out or the request was cancelled
            what = went_wrong(e)
            self._stop(f"{step}: no answer was read ({what}). It may have happened",
                       lambda: self._outcome(step, instrument, of, "unknown", {"evidence": what}))
            if not isinstance(e, Exception):
                raise
            raise Held(self.hold) from e
        if outcome != "completed":
            self._stop(f"{step}: {outcome}: {answer.get('evidence', '')}",
                       lambda: self._outcome(step, instrument, of, outcome, answer))
            raise Held(self.hold)
        self._outcome(step, instrument, of, outcome, answer)
        return answer

    def _outcome(self, step: str, instrument: str, of: int, outcome: str, answer: dict) -> None:
        person = instrument == "person"
        known = Attestation.WITNESSED if person else Attestation.CONFIRMED
        self.record.add(step, instrument, Actor.HUMAN if person else Actor.MACHINE,
                        Attestation.ASSERTED if outcome not in ("completed", "error") else known,
                        {"phase": "outcome", "of": of, "outcome": outcome,
                         "evidence": answer.get("evidence", ""), "sent": answer.get("sent", 0),
                         "wire": answer.get("wire", []), "simulated": True})

    @contextlib.contextmanager
    def _or_hold(self, request: str) -> Iterator[None]:
        try:
            yield
        except (Refusal, Held):
            raise
        except BaseException as e:
            if not self.hold:
                self._stop(f"{request}: {went_wrong(e)}")
            if not isinstance(e, Exception):
                raise
            raise Held(self.hold) from e

    def _stop(self, why: str, write: Callable[[], None] = lambda: None) -> None:
        """Put the run on hold, then write it down. In that order, so a record that cannot be
        written cannot undo the hold."""
        self.hold = f"on hold. {why}. A person has to look before anything else runs"
        self.certificates.clear()
        try:
            write()
            self._note("hold", {"why": why}, "hold")
        except Exception as e:
            self.hold += f". The record could not be written ({type(e).__name__})"

    def _note(self, what: str, evidence: dict, decision: Optional[str] = None,
              actor: Actor = Actor.MACHINE) -> None:
        self.record.add(what, "harness", actor, Attestation.ASSERTED, evidence, decision)


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def sensible(handler: str, report: dict) -> bool:
    """Does a verdict name what it has to name? Only a bug in the scoring can make this False."""
    verdict, part, numbers = report["verdict"], report["part"], report["numbers"]
    if not numbers:
        return (verdict, part) in (("pass", ""), ("repeat", ""), ("person", "reader"))
    return part == handler and (verdict == "person"
                                or verdict == "correct" and bool(report["correction"]))


def how_it_ended(path: Path) -> str:
    """What the record of an earlier run says about where it stopped. A full disk can cut off its
    last line. If every line before that one verifies, they still say something."""
    events, ok, why = load(path)
    cut = (not ok and why == f"line {len(events) + 1} cannot be read"
           and len(events) == len(path.read_text(errors="replace").splitlines()) - 1)
    if not ok and not cut:
        return f"Its record is broken: {why}"
    if not events:
        return "Its record is empty" if ok else f"Its record is broken: {why}"
    holds = [json.loads(e["evidence"])["why"] for e in events if e["decision"] == "hold"]
    lost = unanswered(events)
    judged = {str(e["step_op"]) for e in events}
    reads = sorted(file.stem for file in (path.parent / "reads").glob("*.json"))
    unjudged = [plate for plate in reads if not {f"{plate} judged", f"{plate} scored"} & judged]
    return ". ".join(filter(None, (
        "Its record verifies" if ok else
        f"Its record is broken: its last line (line {len(events) + 1}) cannot be read, and the "
        "lines before it verify",
        holds and f"It stopped on hold: {holds[-1]}",
        lost and f"No outcome is known for: {', '.join(lost)}",
        unjudged and f"Read, but never judged: {', '.join(unjudged)}",
        f"Its last line{'' if ok else ' that can be read'} is: "
        f"{plain(str(events[-1]['step_op']))}")))
