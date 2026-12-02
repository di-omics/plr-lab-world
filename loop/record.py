"""The run record: autonomous-lab's hash-chained RunRecord, written to disk line by line.

Each event says who vouches for it. Asserted is only an intention: the harness is about to send
something. Confirmed means an instrument's answer was read. Witnessed means a person says so.

Each line is on disk before the next step starts, so after a crash the last intention is there
even if its outcome is not. The chain shows edits, removals in the middle and changes of order.
It does not show lines cut from the end, and it does not show that what was written is true.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Any, Callable, Optional

from autonomous_lab.provenance import Actor, Attestation, Event, RunRecord


def utc_now() -> Optional[str]:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class Record:
    def __init__(self, path: Optional[Path] = None, run_id: str = "run",
                 clock: Callable[[], Optional[str]] = utc_now) -> None:
        """Without a path nothing is written, for the study. The file must not exist yet. It is
        made by the first event, so a server that was only started leaves the folder unused."""
        if path and path.exists():
            raise FileExistsError(path)
        self.chain, self.clock = RunRecord(run_id), clock
        self.path, self.file = path, None

    def add(self, step: str, instrument: str, actor: Actor, attestation: Attestation,
            evidence: dict[str, Any], decision: Optional[str] = None) -> int:
        """Write 1 event and return its number."""
        if self.path and self.file is None:
            self.file = open(self.path, "x")  # fails if another process was first
        event = self.chain.append(
            step, instrument, actor, attestation, decision=decision, timestamp=self.clock(),
            evidence=json.dumps(evidence, sort_keys=True))
        if self.file:
            self.file.write(json.dumps(json.loads(event.payload()) | {"digest": event.digest},
                                       sort_keys=True) + "\n")
            self.file.flush()
            os.fsync(self.file.fileno())
        return event.seq

    def close(self) -> None:
        if self.file:
            self.file.close()


def load(path: Path) -> tuple[list[dict], bool, str]:
    """(events, does the chain verify, why). A line that cannot be read breaks the chain."""
    raw: list[dict] = []
    chain = RunRecord(path.parent.name)
    for number, text in enumerate(path.read_text(errors="replace").splitlines(), 1):
        try:
            data = json.loads(text)
            chain.events.append(Event(**data | {
                "actor": Actor(data["actor"]), "attestation": Attestation(data["attestation"]),
                "consumes": tuple(data["consumes"]), "produces": tuple(data["produces"])}))
        except (ValueError, KeyError, TypeError):
            before, why = chain.verify()
            return raw, False, f"line {number} cannot be read" + ("" if before else
                                                                  f", and before it: {why}")
        raw.append(data)
    ok, why = chain.verify()
    return raw, ok, why


def unanswered(events: list[dict]) -> list[str]:
    """Instrument steps that were announced but have no outcome line. Only for a record that
    verifies: anything can be in the others."""
    open_steps: dict[int, str] = {}
    for event in events:
        evidence = json.loads(event["evidence"])
        if evidence.get("phase") == "intent":
            open_steps[event["seq"]] = event["step_op"]
        elif evidence.get("phase") == "outcome":
            open_steps.pop(evidence["of"], None)
    return list(open_steps.values())
