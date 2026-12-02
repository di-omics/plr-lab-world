"""The run record on disk."""
import json

import pytest
from autonomous_lab.provenance import Actor, Attestation

from loop.record import Record, load, unanswered


def write(path, steps=3):
    record = Record(path, "test")
    for n in range(steps):
        of = record.add(f"star.step{n}", "star", Actor.MACHINE, Attestation.ASSERTED,
                        {"phase": "intent"})
        record.add(f"star.step{n}", "star", Actor.MACHINE, Attestation.CONFIRMED,
                   {"phase": "outcome", "of": of, "outcome": "completed"})
    return record


def test_a_record_verifies_and_every_step_has_an_outcome(tmp_path):
    write(tmp_path / "record.jsonl").close()
    events, ok, why = load(tmp_path / "record.jsonl")
    assert ok and len(events) == 6 and unanswered(events) == []


def test_a_record_is_never_overwritten(tmp_path):
    write(tmp_path / "record.jsonl").close()
    with pytest.raises(FileExistsError):
        Record(tmp_path / "record.jsonl")


def test_the_file_is_made_by_the_first_event_and_only_by_1_of_2_records(tmp_path):
    path = tmp_path / "record.jsonl"
    first, second = Record(path, "test"), Record(path, "test")
    assert not path.exists()
    line = ("step", "star", Actor.MACHINE, Attestation.ASSERTED, {})
    first.add(*line)
    with pytest.raises(FileExistsError):
        second.add(*line)
    first.close()
    assert load(path)[1] and len(path.read_text().splitlines()) == 1


def test_a_byte_that_is_not_text_breaks_the_chain_and_nothing_else(tmp_path):
    path = tmp_path / "record.jsonl"
    write(path).close()
    path.write_bytes(path.read_bytes().replace(b"step1", b"st\xffp1", 1))
    _, ok, why = load(path)
    assert not ok and why


@pytest.mark.parametrize("line", ["{}", "[]", "3", "null", '"x"', '{"seq": 0}'])
def test_a_line_that_is_json_but_no_event_breaks_the_chain(tmp_path, line):
    path = tmp_path / "record.jsonl"
    write(path).close()
    path.write_text(path.read_text() + line + "\n")
    events, ok, why = load(path)
    assert not ok and why == "line 7 cannot be read" and len(events) == 6


@pytest.mark.parametrize("change", ["edit", "remove", "swap"])
def test_edits_removals_and_swaps_break_the_chain(tmp_path, change):
    path = tmp_path / "record.jsonl"
    write(path).close()
    lines = path.read_text().splitlines()
    if change == "edit":
        data = json.loads(lines[3])
        data["evidence"] = data["evidence"].replace("completed", "unknown")
        lines[3] = json.dumps(data, sort_keys=True)
    elif change == "remove":
        del lines[2]
    else:
        lines[1], lines[2] = lines[2], lines[1]
    path.write_text("\n".join(lines) + "\n")
    assert not load(path)[1]


def test_a_line_that_cannot_be_read_also_says_what_broke_before_it(tmp_path):
    path = tmp_path / "record.jsonl"
    write(path).close()
    lines = path.read_text().splitlines()
    data = json.loads(lines[3])
    lines[3] = json.dumps(data | {"evidence": data["evidence"].replace("completed", "unknown")},
                          sort_keys=True)
    path.write_text("\n".join(lines) + '\n{"actor": "machine", "cons')
    events, ok, why = load(path)
    assert not ok and len(events) == 6
    assert why.startswith("line 7 cannot be read, and before it: ")


def test_a_line_cut_short_by_a_crash_breaks_the_chain(tmp_path):
    path = tmp_path / "record.jsonl"
    write(path).close()
    path.write_text(path.read_text()[:-40])
    _, ok, why = load(path)
    assert not ok and "cannot be read" in why


def test_known_limit_whole_lines_cut_from_the_end_are_not_noticed(tmp_path):
    path = tmp_path / "record.jsonl"
    write(path).close()
    path.write_text("\n".join(path.read_text().splitlines()[:-1]) + "\n")
    events, ok, _ = load(path)
    assert ok and unanswered(events) == ["star.step2"]
