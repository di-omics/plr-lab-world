"""1 group of tests per rule in harness.py."""
import asyncio
import json

import pytest

from loop import assay, harness as h
from loop.harness import Held, Refusal
from loop.plates import ALL_WELLS, column_of

PICKS, MORE = list(range(1, 11)), list(range(11, 21))
WEAK = {"part": "star", "number": 6, "gain": -0.2}
BLOCKED = {"part": "el406", "number": 6, "gain": -0.85}  # 1 tube that gives hardly anything
READER = {"part": "reader", "rows": [9, 10], "gain": -0.1}
UNUSABLE = {"values": [0.5] * 384}  # a dye plate that reads the same everywhere


def record(it, what):
    """The evidence of every line of the record with this name."""
    return [json.loads(e["evidence"]) for e in it.do("read_record", 10_000)["last"]
            if e["step_op"] == what]


def noisy(answer):
    """A read whose wells differ so much that Z-prime falls below 0.5."""
    return answer | {"values": [v * (1 + 0.35 * (-1) ** n) for n, v in
                                enumerate(answer["values"])]}


# -- rules 1 to 3: certificates ------------------------------------------------------------------


def test_1_nothing_moves_without_both_certificates(lab):
    it = lab()
    with pytest.raises(Refusal, match="el406 has no certificate"):
        it.do("run_round", PICKS)
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    before = len(it.steps)
    with pytest.raises(Refusal, match="star has no certificate"):
        it.do("run_round", PICKS)
    assert len(it.steps) == before and it.harness.rounds == []
    assert it.do("run_dye_check", "star")["verdict"] == "pass"
    assert it.do("run_round", PICKS)["status"] == "open"


def test_1_the_star_is_checked_only_after_the_el406_has_passed(lab):
    """The EL406 adds the diluent to the STAR's dye plate too."""
    it = lab(diluent_ok=False)

    def refused():
        before = len(it.steps), len(it.harness.checks)
        with pytest.raises(Refusal, match="check the el406 first"):
            it.do("run_dye_check", "star")
        return (len(it.steps), len(it.harness.checks)) == before

    assert refused()
    it.qualify()
    assert it.do("run_dye_check", "star")["verdict"] == "pass"  # nothing has changed since
    it.do("ask_for_service", "star", 1, "this changes nothing about the diluent")
    assert it.do("run_dye_check", "star")["verdict"] == "pass"
    it.do("run_round", PICKS)
    assert refused()
    it.qualify()
    for part, number in (("el406", 3), ("reader", None)):
        it.do("ask_for_service", part, number, "to see what happens")
        assert refused()
        it.qualify()


@pytest.mark.parametrize("fault, after_round", [
    ({"part": "el406", "number": "all", "gain": -0.1}, False),  # a correction
    (BLOCKED, False), (BLOCKED | {"after_plates": 1}, True)])
def test_1_a_failed_or_corrected_el406_has_to_pass_before_the_star_is_checked(
        lab, fault, after_round):
    it = lab([fault], diluent_ok=False)
    if after_round:
        it.qualify()
        it.do("run_round", PICKS)
    report = it.do("run_dye_check", "el406")
    with pytest.raises(Refusal, match="check the el406 first"):
        it.do("run_dye_check", "star")
    if report["verdict"] == "correct":
        it.do("apply_correction", report["check"])
    else:
        assert (report["verdict"], report["numbers"]) == ("person", [6])
        it.do("ask_for_service", "el406", 6, report["why"])
    with pytest.raises(Refusal, match="check the el406 first"):
        it.do("run_dye_check", "star")
    it.qualify()


@pytest.mark.parametrize("seed", range(4))
def test_1_why_a_blocked_tube_makes_a_good_channel_look_bad(lab, seed):
    """What the rule prevents: the 2 rows of tube 6 get hardly any diluent, so they read low,
    and the good channel of those rows gets a correction that makes it deliver too much."""
    it = lab([BLOCKED], seed=seed)  # as if the EL406 had passed
    report = it.do("run_dye_check", "star")
    assert (report["verdict"], report["numbers"]) == ("correct", [6])
    it.do("apply_correction", report["check"])
    assert it.do("run_dye_check", "star")["verdict"] == "pass"
    it.do("ask_for_service", "el406", 6, "the tube that was blocked")
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    worst = it.do("run_dye_check", "star")["elements"][5]["volumes"]["2"]["error_pct"]
    assert worst > 8  # more than its limit, and only because of its correction


def test_2_a_certificate_covers_what_was_checked(lab):
    it = lab()
    it.qualify()
    assert {name: (c.smallest_uL, c.largest_uL) for name, c in
            it.harness.certificates.items()} == {"star": (2, 20), "el406": (20, 40)}


@pytest.mark.parametrize("handler, smallest, largest, says", [
    ("star", 5, 20, "from 5 to 20 uL, not at 2 uL"),
    ("star", 1, 1.5, "from 1 to 1.5 uL, not at 2 uL"),
    ("el406", 35, 40, "from 35 to 40 uL, not at 30 uL"),
    ("el406", 20, 25, "from 20 to 25 uL, not at 30 uL")])
def test_2_a_volume_outside_the_checked_range_is_refused(lab, handler, smallest, largest, says):
    it = lab()
    it.qualify()
    it.harness.certificates[handler].smallest_uL = smallest  # as if only this was checked
    it.harness.certificates[handler].largest_uL = largest
    before = len(it.steps)
    with pytest.raises(Refusal, match=says):
        it.do("run_round", PICKS)
    assert len(it.steps) == before


def test_3_a_certificate_lasts_for_3_assay_plates(lab):
    it = lab()
    it.qualify()
    for n in range(3):
        assert it.do("status")["certificates"]["star"]["plates_left"] == 3 - n
        it.do("run_round", [10 * n + k for k in range(1, 11)])
    with pytest.raises(Refusal, match="of the el406 has been used for 3 plates"):
        it.do("run_round", list(range(31, 41)))
    for renewed, left in (("el406", "star"), ("star", "el406")):
        it.harness.certificates[renewed].plates_left = 3
        it.harness.certificates[left].plates_left = 0
        with pytest.raises(Refusal, match=f"of the {left} has been used for 3 plates"):
            it.do("run_round", list(range(31, 41)))


@pytest.mark.parametrize("part, number, left", [
    ("star", 1, {"el406"}), ("el406", 1, set()), ("reader", None, set())])
def test_3_service_ends_certificates(lab, part, number, left):
    it = lab()
    it.qualify()
    it.do("ask_for_service", part, number, "to see what happens")
    assert set(it.harness.certificates) == left


def test_3_a_plate_that_fails_its_own_controls_ends_both_certificates(lab):
    it = lab([{"part": "el406", "number": 4, "gain": -0.2, "after_plates": 1}])
    it.qualify()
    assert it.do("run_round", PICKS)["status"] == "open"
    bad = it.do("run_round", list(range(11, 21)))
    assert bad["status"] == "set aside" and "rows G-H" in bad["set_aside"]
    assert bad["z_prime"] >= 0.5  # Z-prime alone would have let it through
    assert it.harness.certificates == {}
    with pytest.raises(Refusal, match="no certificate"):
        it.do("run_round", list(range(21, 31)))


def test_3_a_low_z_prime_ends_both_certificates(lab):
    it = lab()
    it.qualify()
    it.bend["reader.read_plate"] = noisy
    bad = it.do("run_round", PICKS)
    assert bad["status"] == "set aside" and bad["z_prime"] < 0.5 and "Z-prime" in bad["set_aside"]
    assert it.harness.certificates == {} and it.harness.results() == {}


@pytest.mark.parametrize("result, status", [
    ({"z_prime": 0.5, "rows_pct": 8.0}, "open"), ({"z_prime": 0.499}, "set aside"),
    ({"rows_pct": 8.01}, "set aside"), ({"z_prime": float("nan")}, "set aside"),
    ({"rows_pct": float("nan")}, "set aside")], ids=str)
def test_3_the_limits_of_a_plate_s_own_controls(lab, monkeypatch, result, status):
    it, score = lab(), assay.score
    it.qualify()
    monkeypatch.setattr(assay, "score", lambda *args: score(*args) | result)
    assert it.do("run_round", PICKS)["status"] == status
    assert len(it.harness.certificates) == (2 if status == "open" else 0)
    assert bool(record(it, "ASSAY-01 scored")[0]["why"]) == (status != "open")


def test_3_a_plate_with_wells_that_read_nothing_is_set_aside_too(lab):
    """2 dead rows in the reader: 4 wells of each compound on 1 core read 0."""
    it = lab([{"part": "reader", "rows": [9, 10], "gain": -1.0, "after_plates": 1}])
    it.qualify()
    bad = it.do("run_round", PICKS)
    assert bad["status"] == "set aside" and it.harness.certificates == {}
    assert record(it, "ASSAY-01 scored") and not it.harness.hold
    with pytest.raises(Refusal, match="no certificate"):
        it.do("run_round", MORE)


def test_3_a_reader_that_fails_ends_both_certificates_and_opens_nothing(lab):
    it = lab([READER | {"after_plates": 1, "gain": -0.06}])
    it.qualify()
    assert it.do("run_round", PICKS)["status"] == "open"
    report = it.do("run_dye_check", "el406")
    assert report["part"] == "reader"
    assert it.harness.certificates == {} and it.harness.rounds[0].status == "set aside"


# -- rules 4 and 5: corrections, and no testing into compliance ----------------------------------


def test_4_a_correction_gives_no_certificate_until_a_new_check_passes(lab):
    it = lab([WEAK])
    it.do("run_dye_check", "el406")
    report = it.do("run_dye_check", "star")
    assert report["verdict"] == "correct" and "channel 6" in report["why"]
    it.do("apply_correction", report["check"])
    assert "star" not in it.harness.certificates
    with pytest.raises(Refusal, match="star has no certificate"):
        it.do("run_round", PICKS)
    assert it.do("run_dye_check", "star")["verdict"] == "pass"
    assert it.do("run_round", PICKS)["status"] == "open"


@pytest.mark.parametrize("check", ["DYE-01", "DYE-99", ""])
def test_4_only_a_check_that_said_correct_can_correct(lab, check):
    it = lab()
    it.do("run_dye_check", "star")  # DYE-01 passes
    with pytest.raises(Refusal, match="offers no correction"):
        it.do("apply_correction", check)


def test_4_a_correction_can_be_used_once_and_not_after_service(lab):
    it = lab([WEAK])
    check = it.do("run_dye_check", "star")["check"]
    it.do("apply_correction", check)
    with pytest.raises(Refusal):
        it.do("apply_correction", check)
    it = lab([WEAK])
    check = it.do("run_dye_check", "star")["check"]
    it.do("ask_for_service", "star", 6, "rather a service")
    with pytest.raises(Refusal):
        it.do("apply_correction", check)


def test_5_a_failed_handler_is_not_checked_again_until_something_was_done(lab):
    it = lab([WEAK])
    report = it.do("run_dye_check", "star")
    before = len(it.steps)
    with pytest.raises(Refusal, match="testing until it passes"):
        it.do("run_dye_check", "star")
    assert len(it.steps) == before
    it.do("run_dye_check", "el406")  # the other handler may still be checked
    it.do("apply_correction", report["check"])
    assert it.do("run_dye_check", "star")["verdict"] == "pass"


@pytest.mark.parametrize("part, number", [("star", 1), ("reader", None), ("el406", 6)])
def test_5_after_correct_a_service_of_something_else_does_not_count(lab, part, number):
    """Otherwise an agent could have anything serviced, and check until the channel passes."""
    it = lab([WEAK])
    report = it.do("run_dye_check", "star")
    assert report["verdict"] == "correct"
    it.do("ask_for_service", part, number, "anything but channel 6")
    if part != "star":
        assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    before = len(it.steps)
    with pytest.raises(Refusal, match="testing until it passes"):
        it.do("run_dye_check", "star")
    assert len(it.steps) == before
    if part == "el406":  # nothing about the STAR has changed, so its correction still holds
        it.do("apply_correction", report["check"])
    else:
        with pytest.raises(Refusal, match="offers no correction"):
            it.do("apply_correction", report["check"])
        it.do("ask_for_service", "star", 6, report["why"])
    assert it.do("run_dye_check", "star")["verdict"] == "pass"


def test_5_after_correct_every_part_that_was_off_has_to_be_serviced(lab):
    it = lab([WEAK, WEAK | {"number": 2}])
    report = it.do("run_dye_check", "star")
    assert report["verdict"] == "correct"
    it.do("ask_for_service", "star", 6, report["why"])
    with pytest.raises(Refusal, match="service of the star, 2 first"):
        it.do("run_dye_check", "star")
    it.do("ask_for_service", "star", 2, report["why"])
    assert it.do("run_dye_check", "star")["verdict"] == "pass"


def test_5_service_has_to_cover_every_part_that_was_named(lab):
    it = lab([{"part": "star", "number": n, "gain": -0.4} for n in (2, 7)])
    report = it.do("run_dye_check", "star")
    assert (report["verdict"], report["numbers"]) == ("person", [2, 7])
    for number in (1, 2):  # the wrong one, then only 1 of the 2
        it.do("ask_for_service", "star", number, "a guess")
        with pytest.raises(Refusal, match="testing until it passes"):
            it.do("run_dye_check", "star")
    it.do("ask_for_service", "star", 7, "the other one")
    assert it.do("run_dye_check", "star")["verdict"] == "pass"


def test_5_a_failed_reader_blocks_checks_of_both_handlers(lab):
    it = lab([{"part": "reader", "rows": [9, 10], "gain": -0.1}])
    report = it.do("run_dye_check", "star")
    assert (report["verdict"], report["part"]) == ("person", "reader")
    for handler in ("star", "el406"):
        with pytest.raises(Refusal, match="the reader failed"):
            it.do("run_dye_check", handler)
    it.do("ask_for_service", "reader", None, report["why"])
    it.qualify()


@pytest.mark.parametrize("order", [["star", "star"], ["star", "el406"], ["el406", "star"]])
def test_5_a_second_plate_that_cannot_be_trusted_needs_the_reader_serviced(lab, order):
    it = lab()
    it.bend["reader.read_plate"] = lambda answer: answer | UNUSABLE
    assert it.do("run_dye_check", order[0])["verdict"] == "repeat"
    second = it.do("run_dye_check", order[1])
    assert (second["verdict"], second["part"]) == ("person", "reader")
    for handler in ("star", "el406"):
        with pytest.raises(Refusal, match="the reader failed"):
            it.do("run_dye_check", handler)
    it.do("ask_for_service", "reader", None, second["why"])
    assert it.do("run_dye_check", "el406")["verdict"] == "repeat"  # it starts again


@pytest.mark.parametrize("last", ["star", "el406"])
@pytest.mark.parametrize("between", [1, 3])
def test_5_a_good_plate_of_the_other_handler_does_not_start_it_again(lab, between, last):
    """STAR unusable, then good EL406 plates, then an unusable plate of either handler."""
    it = lab()
    for handler, usable, verdict in (("star", False, "repeat"), *[("el406", True, "pass")] *
                                     between, (last, False, "person")):
        it.bend["reader.read_plate"] = lambda answer: answer | ({} if usable else UNUSABLE)
        report = it.do("run_dye_check", handler)
        assert report["verdict"] == verdict
    assert report["part"] == "reader" and it.harness.certificates == {}


@pytest.mark.parametrize("gain", [0.5, -0.5, -1.0])
@pytest.mark.parametrize("handler, number", [("star", 1), ("star", 2), ("star", 3),
                                             ("el406", 1)])
def test_5_a_wrong_dye_stock_is_not_held_against_the_reader(lab, handler, number, gain):
    it = lab([{"part": "dye", "handler": handler, "number": number, "gain": gain}])
    for _ in range(3):
        report = it.do("run_dye_check", handler)
        assert report["verdict"] == "repeat" and "has to be made again" in report["why"]
    assert it.harness.to_do == {} and not it.harness.untrusted


def test_5_a_good_plate_of_the_same_handler_does(lab):
    it = lab()
    for usable in (False, True, False, True):
        it.bend["reader.read_plate"] = lambda answer: answer | ({} if usable else UNUSABLE)
        assert it.do("run_dye_check", "star")["verdict"] == ("pass" if usable else "repeat")


@pytest.mark.parametrize("handler", ["el406", "star"])
def test_5_a_column_that_only_the_handler_can_have_made_is_not_held_against_the_reader(
        lab, handler):
    """All 8 give 10% too little in column 2, plate after plate, and column 23 is fine. Read in
    both places, a reader would have moved both, so all 8 of the handler are serviced."""
    it, reads = lab(), []

    def low_in_column_2(answer):
        reads.append(1)
        column = 2 if len(reads) % 2 else 23  # where column 2 sits in the reader after the turn
        return answer | {"values": [0.05 + (x - 0.05) * 0.9 if column_of(name) == column else x
                                    for name, x in zip(ALL_WELLS, answer["values"])]}

    it.bend["reader.read_plate"] = low_in_column_2
    first = it.do("run_dye_check", handler)
    assert (first["verdict"], first["failed"]) == ("repeat", ["column_pct"])
    second = it.do("run_dye_check", handler)
    assert (second["verdict"], second["part"], second["numbers"]) == (
        "person", handler, list(range(1, 9)))
    assert "a reader would move the mirrored column too" in second["why"]
    assert f"The {handler}'s plate before this one could not be trusted either" in second["why"]
    assert it.harness.to_do == {handler: set(range(1, 9))}


def column_13_low(it, low=13):
    """All 8 give 10% too little in 1 column, 13 unless another is given, while mode["now"] is
    "low". "flat" makes a plate that cannot be read, and "off" a good one. Column 13's mirrored
    column 12 is pipetted by hand."""
    reads, mode = [], {"now": "low"}

    def bend(answer):
        reads.append(1)
        column = low if len(reads) % 2 else 25 - low  # where it sits in the reader after the turn
        if mode["now"] == "flat":
            return answer | UNUSABLE
        return answer | {"values": [
            0.05 + (x - 0.05) * 0.9 if mode["now"] == "low" and column_of(name) == column else x
            for name, x in zip(ALL_WELLS, answer["values"])]}

    it.bend["reader.read_plate"] = bend
    return mode


def to_the_reader_for_column_13(it, mode, handler):
    """2 plates off only in column 13, so the reader is serviced. Before the star is checked
    again, the el406 passes."""
    first, second = (it.do("run_dye_check", handler) for _ in range(2))
    assert (first["failed"], first["reader"]["column"]) == (["column_pct"], 13)
    assert not first["reader"]["column_alone"]
    assert (second["verdict"], second["part"]) == ("person", "reader")
    it.do("ask_for_service", "reader", None, "column 13")
    if handler == "star":
        mode["now"] = "off"
        assert it.do("run_dye_check", "el406")["verdict"] == "pass"


@pytest.mark.parametrize("handler", ["el406", "star"])
def test_5_column_13_goes_to_the_reader_first_and_then_to_the_handler(lab, handler):
    """1 plate cannot show that a reader would have moved its mirrored column too. Once the
    reader was serviced for it, the same column on the handler's next 2 plates means all 8."""
    it = lab()
    mode = column_13_low(it)
    to_the_reader_for_column_13(it, mode, handler)
    mode["now"] = "low"
    third, fourth = (it.do("run_dye_check", handler) for _ in range(2))
    assert third["verdict"] == "repeat"
    assert (fourth["verdict"], fourth["part"], fourth["numbers"]) == (
        "person", handler, list(range(1, 9)))
    assert "the reader was already serviced for column 13" in fourth["why"]


@pytest.mark.parametrize("between", [
    "el406 low, then star low", "star low, then el406 low", "star unreadable, then star low",
    "a star pass, then star low twice", "all 8 serviced, then star low"])
def test_5_column_13_goes_to_the_reader_again_unless_the_rule_holds(lab, between):
    """Both plates have to be the star's and off only in column 13, with no plate of the star
    that could be trusted since the reader's service, and no verdict that sent its 8 for service."""
    it = lab()
    mode = column_13_low(it)
    to_the_reader_for_column_13(it, mode, "star")
    first, then = between.split(", then ")
    if first == "a star pass":
        assert it.do("run_dye_check", "star")["verdict"] == "pass"
    elif first == "all 8 serviced":
        mode["now"] = "low"
        it.do("run_dye_check", "star")
        assert it.do("run_dye_check", "star")["numbers"] == list(range(1, 9))
        for number in range(1, 9):
            it.do("ask_for_service", "star", number, "column 13")
    else:
        handler, how = first.split()
        mode["now"] = "flat" if how == "unreadable" else "low"
        assert it.do("run_dye_check", handler)["verdict"] == "repeat"
    mode["now"] = "low"
    handler = then.split()[0]
    if then.endswith("twice"):
        assert it.do("run_dye_check", handler)["verdict"] == "repeat"
    last = it.do("run_dye_check", handler)
    assert (last["verdict"], last["part"]) == ("person", "reader"), last["why"]


@pytest.mark.parametrize("order", [("star", "el406"), ("el406", "star")], ids="-".join)
def test_5_both_plates_of_a_pair_count_whatever_the_order(lab, order):
    """Column 13 is off on a star plate and on an el406 plate, so the reader is serviced. The
    star's next 2 plates off only there are put down to the star, in either order."""
    it = lab()
    mode = column_13_low(it)
    first, second = (it.do("run_dye_check", handler) for handler in order)
    assert (first["verdict"], second["part"]) == ("repeat", "reader")
    it.do("ask_for_service", "reader", None, "column 13")
    mode["now"] = "off"
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    mode["now"] = "low"
    assert it.do("run_dye_check", "star")["verdict"] == "repeat"
    last = it.do("run_dye_check", "star")
    assert (last["part"], last["numbers"]) == ("star", list(range(1, 9)))


def test_5_a_service_of_all_8_of_the_other_handler_ends_the_column_memory_too(lab):
    """After the reader was serviced for the star's column 13, a star plate there and then an
    el406 plate off only in column 2 send the el406's 8 tubes for service. Both plates led to
    that, so the star's next plate in column 13 goes to the reader again."""
    it = lab()
    mode = column_13_low(it)
    to_the_reader_for_column_13(it, mode, "star")
    mode["now"] = "low"
    assert it.do("run_dye_check", "star")["verdict"] == "repeat"
    column_13_low(it, low=2)
    report = it.do("run_dye_check", "el406")
    assert (report["part"], report["numbers"]) == ("el406", list(range(1, 9)))
    for number in range(1, 9):
        it.do("ask_for_service", "el406", number, "column 2")
    mode = column_13_low(it)
    mode["now"] = "off"
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    mode["now"] = "low"
    last = it.do("run_dye_check", "star")
    assert (last["verdict"], last["part"]) == ("person", "reader")


@pytest.mark.parametrize("el406_serviced", [False, True])
def test_4_a_star_correction_names_the_el406_first_only_if_it_has_to_pass_again(
        lab, el406_serviced):
    it = lab([WEAK])
    report = it.do("run_dye_check", "star")
    assert report["verdict"] == "correct"
    if el406_serviced:
        it.do("ask_for_service", "el406", 3, "a test")
    assert it.do("apply_correction", report["check"])["next"] == (
        "a new dye check on el406, then star" if el406_serviced else "a new dye check on star")


def mirrored_blocks(rows, columns, gain):
    """A reader error in 2 blocks that swap places when the plate turns."""
    (r0, r1), (c0, c1) = rows, columns
    return [{"part": "reader", "rows": [r0, r1], "columns": [c0, c1], "gain": gain},
            {"part": "reader", "rows": [17 - r1, 17 - r0], "columns": [25 - c1, 25 - c0],
             "gain": gain}]


@pytest.mark.parametrize("handler, seed, last_row", [
    ("el406", 33, 12), ("el406", 51, 14), ("star", 52, 12), ("star", 24, 14)])
def test_5_a_reader_error_over_several_columns_is_not_put_down_to_the_handler(
        lab, handler, seed, last_row):
    """Rows C to L or C to N of columns 4 to 9, and the mirrored block, 6% low. That moves the
    middle of each volume, so several columns stand out, and on these benches 1 of them can look
    as if it were alone."""
    it = lab(mirrored_blocks((3, last_row), (4, 9), -0.06), seed=seed)
    assert it.do("run_dye_check", handler)["verdict"] == "repeat"
    second = it.do("run_dye_check", handler)
    assert (second["verdict"], second["part"]) == ("person", "reader")


def test_1_with_no_dye_plates_left_a_check_of_the_star_says_so(lab, monkeypatch):
    monkeypatch.setattr(h, "MAX_DYE_PLATES", 0)
    with pytest.raises(Refusal, match="dye plates are used"):
        lab(diluent_ok=False).do("run_dye_check", "star")


def test_1_a_new_run_is_told_to_check_the_el406_first(lab):
    with pytest.raises(Refusal, match="check the el406 first.* it has not passed yet"):
        lab(diluent_ok=False).do("run_dye_check", "star")


def test_answers_name_the_el406_before_the_star(lab):
    """In the order rule 1 allows."""
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    with pytest.raises(Refusal, match="check el406, then star once more"):
        it.do("nominate", "C1-S01", "")
    for part, number in (("star", 1), ("el406", 1), ("reader", None)):
        assert it.do("ask_for_service", part, number, "a test")["next"] == \
            "a new dye check on el406, then star"
    it.qualify()
    assert it.do("ask_for_service", "star", 2, "a test")["next"] == "a new dye check on star"


def test_an_el406_correction_names_the_star_next_too(lab):
    it = lab([{"part": "el406", "number": n, "gain": -0.1} for n in range(1, 9)])
    report = it.do("run_dye_check", "el406")
    assert (report["verdict"], report["numbers"]) == ("correct", list(range(1, 9)))
    assert it.do("apply_correction", report["check"])["next"] == (
        "a new dye check on el406, then star")


def test_a_nomination_after_an_el406_service_names_the_el406_first(lab):
    """The el406 has closed its side of the round, but the star cannot be checked until the
    el406 has passed again."""
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    it.do("ask_for_service", "el406", 3, "a test")
    with pytest.raises(Refusal, match="check el406, then star once more"):
        it.do("nominate", "C1-S01", "")


def test_the_person_services_exactly_what_is_named(lab):
    it = lab([{"part": "star", "number": 2, "gain": -0.4}])
    it.do("ask_for_service", "star", 3, "a wrong guess")
    assert it.do("run_dye_check", "star")["numbers"] == [2]


def test_a_service_removes_only_the_line_of_the_channel_it_was_for(lab):
    it = lab([WEAK, WEAK | {"number": 2}])
    it.do("apply_correction", it.do("run_dye_check", "star")["check"])
    asked = [it.harness._ask("star", e, 20.0) for e in range(1, 9)]
    assert asked[1] > 24 and asked[5] > 24
    for part, number in (("reader", None), ("el406", 6), ("star", 1)):
        it.do("ask_for_service", part, number, "to see what happens")
        assert [it.harness._ask("star", e, 20.0) for e in range(1, 9)] == asked
    it.do("ask_for_service", "star", 6, "to see what happens")
    assert it.harness._ask("star", 6, 20.0) == 20.0
    assert it.harness._ask("star", 2, 20.0) == asked[1]
    it.do("ask_for_service", "star", 2, "to see what happens")
    assert it.harness.corrections == {}
    assert len(record(it, "star corrected")) == 1 and len(record(it, "service asked for")) == 5


def test_a_tube_service_keeps_the_factor_of_the_pump(lab):
    it = lab([{"part": "el406", "number": "all", "gain": -0.1}])
    it.do("apply_correction", it.do("run_dye_check", "el406")["check"])
    asked = it.harness._ask("el406", 1, 30.0)
    it.do("ask_for_service", "el406", 4, "to see what happens")
    assert it.harness._ask("el406", 1, 30.0) == it.harness._ask("el406", 4, 30.0) == asked > 30
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"


@pytest.mark.parametrize("seed", range(6))
def test_5_servicing_a_healthy_channel_does_not_undo_a_correction(lab, seed):
    """Channel 6 is 6% low, close to its limits. Without its correction, it would pass now and
    then by luck, so undoing the correction and checking again would be testing until it
    passes."""
    it = lab([{"part": "star", "number": 6, "gain": -0.06}], seed=seed)
    report = it.do("run_dye_check", "star")
    if report["numbers"] != [6]:
        return  # it was inside its limits, or another channel was outside too
    for _ in range(3):
        it.do("apply_correction", report["check"])
        it.do("ask_for_service", "star", 1, "nothing is wrong with it")
        report = it.do("run_dye_check", "star")
        assert it.harness._ask("star", 6, 20.0) > 20.5  # corrected, whatever the verdict
        if report["verdict"] != "correct":
            break


def test_a_correction_is_used_on_the_assay_plate(lab):
    it = lab([{"part": "el406", "number": "all", "gain": -0.1}, WEAK])
    asked = {}

    async def call(instrument, tool, args, real=it.harness.call):
        if args.get("plate") == "ASSAY-01":
            asked.setdefault(f"{instrument}.{tool}", args)
        return await real(instrument, tool, args)

    it.harness.call = call
    for handler in ("el406", "star"):
        it.do("apply_correction", it.do("run_dye_check", handler)["check"])
        assert it.do("run_dye_check", handler)["verdict"] == "pass"
    it.do("run_round", PICKS)
    cells = set(asked["el406.dispense"]["columns"].values())
    assert cells in ({33.0}, {34.0})  # about 30 / 0.9, in whole uL
    uL = asked["star.transfer"]["passes"][0]["uL"]
    assert uL[5] == pytest.approx(2.5, rel=0.06) and uL[0] == pytest.approx(2.0, rel=0.1)


def test_a_channel_that_gets_worse_is_corrected_a_second_time(lab):
    """Channel 6 is 20% low, and loses more after the first assay plate. The second correction
    has to count from what was asked after the first one."""
    it = lab([WEAK | {"gain": -0.12}, WEAK | {"gain": -0.1, "after_plates": 1}])
    for delivers in (0.88, 0.78):
        assert it.do("run_dye_check", "el406")["verdict"] == "pass"
        report = it.do("run_dye_check", "star")
        assert (report["verdict"], report["numbers"]) == ("correct", [6])
        answer = it.do("apply_correction", report["check"])["channels_1_to_8_now_asked_for"]
        assert answer["2 uL"][5] == pytest.approx(2 / delivers, rel=0.06)
        assert answer["20 uL"][5] == pytest.approx(20 / delivers, rel=0.04)
        assert answer["5 uL"][:5] + answer["5 uL"][6:] == [5.0] * 7  # the others are left alone
        assert it.do("run_dye_check", "star")["verdict"] == "pass"
        if delivers == 0.88:
            assert it.do("run_round", PICKS)["status"] == "open"
    assert it.harness.rounds[0].status == "set aside"


def test_4_a_channel_that_keeps_getting_worse_needs_a_person(lab):
    """It loses 20% again and again, and passes after each correction. In all that is more than
    25% the second time, so it is not corrected again."""
    it = lab([WEAK | {"after_plates": n} for n in range(2)])
    it.do("apply_correction", it.do("run_dye_check", "star")["check"])
    it.qualify()
    it.do("run_round", PICKS)
    it.do("run_dye_check", "el406")
    report = it.do("run_dye_check", "star")
    assert (report["verdict"], report["numbers"]) == ("person", [6])
    assert "counting its earlier correction" in report["why"]


def test_4_a_second_correction_keeps_the_first_one_of_another_channel(lab):
    it = lab([WEAK, WEAK | {"number": 3, "after_plates": 1}])
    for channel in (6, 3):
        assert it.do("run_dye_check", "el406")["verdict"] == "pass"
        report = it.do("run_dye_check", "star")
        assert (report["verdict"], report["numbers"]) == ("correct", [channel])
        it.do("apply_correction", report["check"])
        assert it.do("run_dye_check", "star")["verdict"] == "pass"
        if channel == 6:
            it.do("run_round", PICKS)
    assert it.harness._ask("star", 3, 20.0) > 24 and it.harness._ask("star", 6, 20.0) > 24


def test_4_a_second_correction_of_the_el406_counts_from_what_was_asked(lab):
    pump = {"part": "el406", "number": "all"}
    it = lab([pump | {"gain": -0.1}, pump | {"gain": -0.08, "after_plates": 1}])
    for delivers in (0.9, 0.82):
        report = it.do("run_dye_check", "el406")
        assert report["verdict"] == "correct"
        answer = it.do("apply_correction", report["check"])["tubes_1_to_8_now_asked_for"]
        assert answer["30 uL"] == [pytest.approx(30 / delivers, abs=1)] * 8
        it.qualify()
        if delivers == 0.9:
            it.do("run_round", PICKS)


@pytest.mark.parametrize("part, number", [
    ("star", None), ("el406", 9), ("star", 0), ("reader", 1), ("mover", None)])
def test_a_service_that_makes_no_sense_is_refused(lab, part, number):
    it = lab()
    with pytest.raises(Refusal):
        it.do("ask_for_service", part, number, "?")
    assert it.steps == []


# -- rules 6 and 7: rounds and nominations -------------------------------------------------------


def test_6_a_round_stays_open_until_both_handlers_pass_again(lab):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    assert it.harness.rounds[0].status == "open"
    it.do("run_dye_check", "el406")
    assert it.harness.rounds[0].status == "open" and not record(it, "ASSAY-01 closed")
    it.do("run_dye_check", "star")
    assert it.harness.rounds[0].status == "closed"
    assert record(it, "ASSAY-01 closed") == [{
        "opened_by": {"el406": "DYE-01", "star": "DYE-02"},
        "closed_by": {"el406": "DYE-03", "star": "DYE-04"}}]


def test_6_a_failed_closing_check_sets_every_open_round_aside(lab):
    it = lab([WEAK | {"after_plates": 1}])
    it.qualify()
    for n in range(2):
        assert it.do("run_round", [10 * n + k for k in range(1, 11)])["status"] == "open"
    it.do("run_dye_check", "el406")
    report = it.do("run_dye_check", "star")
    assert report["verdict"] == "correct"
    assert [r.status for r in it.harness.rounds] == ["set aside"] * 2
    assert it.harness.results() == {} and "star" not in it.harness.certificates
    for plate in ("ASSAY-01", "ASSAY-02"):
        assert record(it, f"{plate} set aside") == [{"why": "the star failed DYE-04"}]


@pytest.mark.parametrize("part, number", [("star", 1), ("el406", 1), ("reader", None)])
def test_6_service_before_the_closing_check_sets_the_round_aside(lab, part, number):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.do("ask_for_service", part, number, "in between")
    assert it.harness.rounds[0].status == "set aside"


def test_6_a_closed_round_stays_closed_whatever_happens_later(lab):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.qualify()
    it.do("ask_for_service", "star", 1, "later")
    assert it.harness.rounds[0].status == "closed"


def test_6_a_side_that_has_closed_stays_closed(lab):
    """The EL406 has passed after the round, so a later service of it changes nothing for it."""
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    it.do("ask_for_service", "el406", 1, "later")
    assert it.harness.rounds[0].status == "open"
    it.qualify()
    assert it.harness.rounds[0].status == "closed"


@pytest.mark.parametrize("closed, status", [
    ([], "set aside"), (["el406"], "set aside"), (["el406", "star"], "closed")])
def test_6_the_reader_s_service_sets_every_open_round_aside(lab, closed, status):
    """It vouched for both handlers, so a side that has closed does not save the round."""
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    for handler in closed:
        assert it.do("run_dye_check", handler)["verdict"] == "pass"
    it.do("ask_for_service", "reader", None, "in between")
    assert it.harness.rounds[0].status == status


def test_6_only_the_first_plate_that_cannot_be_trusted_changes_nothing(lab):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.bend["reader.read_plate"] = lambda answer: answer | UNUSABLE
    assert it.do("run_dye_check", "el406")["verdict"] == "repeat"
    assert it.harness.rounds[0].status == "open" and len(it.harness.certificates) == 2
    assert it.do("run_dye_check", "el406")["part"] == "reader"
    assert it.harness.rounds[0].status == "set aside" and it.harness.certificates == {}


def test_7_a_nomination_waits_for_open_rounds_and_rests_on_closed_ones(lab):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    with pytest.raises(Refusal, match="still open"):
        it.do("nominate", "C1-S01", "too early")
    it.do("run_dye_check", "el406")
    with pytest.raises(Refusal, match="check star once more"):
        it.do("nominate", "C1-S01", "half closed")
    it.do("run_dye_check", "star")
    with pytest.raises(Refusal, match="was not tested"):
        it.do("nominate", "C1-S50", "never made")
    assert it.do("nominate", "C1-S01", "tested and closed")["rounds"] == ["ASSAY-01"]
    with pytest.raises(Refusal, match="the run is over"):
        it.do("run_dye_check", "star")


def test_7_a_round_that_was_set_aside_cannot_support_a_nomination(lab):
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.do("ask_for_service", "star", 1, "in between")
    with pytest.raises(Refusal, match="was not tested in a round that counts"):
        it.do("nominate", "C1-S01", "from a round that does not count")


# -- rule 8: holds -------------------------------------------------------------------------------

BENDS = {
    "an unknown outcome": lambda a: a | {"outcome": "unknown"},
    "an error": lambda a: a | {"outcome": "error"},
    "a refusal in the middle of a job": lambda a: a | {"outcome": "refused"},
    "an outcome nobody knows": lambda a: a | {"outcome": "fine"},
    "an answer without an outcome": lambda a: {},
    "no answer at all": lambda a: None,
    "a dead server": ConnectionError("gone"),
    "a timeout": TimeoutError("too long"),
}


@pytest.mark.parametrize("bend", BENDS.values(), ids=BENDS.keys())
def test_8_anything_but_completed_is_a_hold_and_nothing_more_is_sent(lab, bend):
    it = lab()
    it.bend["star.transfer"] = bend
    with pytest.raises(Held, match="star.transfer"):
        it.do("run_dye_check", "star")
    assert it.steps[-1] == "star.transfer" and it.steps.count("star.transfer") == 1
    sent = len(it.steps)
    for request, *args in (("run_dye_check", "el406"), ("run_round", PICKS),
                           ("apply_correction", "DYE-01"), ("nominate", "C1-S01", ""),
                           ("ask_for_service", "reader", None, "")):
        with pytest.raises(Held):
            it.do(request, *args)
    assert len(it.steps) == sent
    assert it.do("status")["hold"] and it.do("read_record")["verifies"]
    assert it.do("read_record")["unanswered"] == []  # there is an outcome line, whatever came
    last = [e for e in it.do("read_record")["last"] if e["step_op"] == "star.transfer"][-1]
    assert (last["attestation"] == "confirmed") == ('"outcome": "error"' in last["evidence"])


def test_8_a_cancelled_request_is_a_hold_too(lab):
    it = lab()
    it.bend["star.transfer"] = asyncio.CancelledError(
        "Cancelled by <Task at 0x10c67cff0 running at /Users/someone/plr-lab-world/loop/x.py:1>")
    with pytest.raises(asyncio.CancelledError):
        it.do("run_dye_check", "star")
    with pytest.raises(Held, match="no answer was read .the request was cancelled, or its "
                                   "client went away"):
        it.do("run_dye_check", "el406")
    found = it.do("read_record", 1000)
    assert found["verifies"] and found["unanswered"] == []
    assert "someone" not in json.dumps(found) and "0x10c" not in json.dumps(found)
    last = [e for e in found["last"] if e["step_op"] == "star.transfer"][-1]
    assert json.loads(last["evidence"])["outcome"] == "unknown"


BAD_READS = {
    "no values": lambda a: {k: v for k, v in a.items() if k != "values"},
    "nothing": lambda a: a | {"values": None}, "none of them": lambda a: a | {"values": []},
    "1 too many": lambda a: a | {"values": a["values"] + [1.0]},
    "twice as many": lambda a: a | {"values": a["values"] * 2},
    "a value that is missing": lambda a: a | {"values": [None] + a["values"][1:]},
    "not a number": lambda a: a | {"values": [float("nan")] + a["values"][1:]},
    "infinite": lambda a: a | {"values": a["values"][1:] + [float("inf")]},
    "text": lambda a: a | {"values": ["0.5"] + a["values"][1:]},
    "true or false": lambda a: a | {"values": [True] * 384}}


@pytest.mark.parametrize("request_, args", [("run_dye_check", ["star"]), ("run_round", [PICKS])])
@pytest.mark.parametrize("bend", BAD_READS.values(), ids=BAD_READS.keys())
def test_8_a_read_that_is_not_384_numbers_is_a_hold_with_the_plate_still_there(
        lab, bend, request_, args):
    it = lab()
    it.qualify()
    it.bend["reader.read_plate"] = bend
    with pytest.raises(Held, match="is not 384 numbers"):
        it.do(request_, *args)
    assert it.steps[-1] == "reader.read_plate"
    plate = {"run_dye_check": "DYE-03", "run_round": "ASSAY-01"}[request_]
    assert it.bench.plate_at("reader") == plate and it.harness.results() == {}


class Unspeakable(Exception):
    def __str__(self):
        raise RuntimeError("not even this")


@pytest.mark.parametrize("where", ["a step", "the scoring"])
def test_8_an_error_whose_text_cannot_be_made_is_a_hold_too(lab, monkeypatch, where):
    it = lab()
    it.qualify()
    if where == "a step":
        it.bend["star.transfer"] = Unspeakable()
    else:
        def fail(*args, **kwargs):
            raise Unspeakable()
        monkeypatch.setattr(h.dye, "score", fail)
    with pytest.raises(Held, match="Unspeakable"):
        it.do("run_dye_check", "star")
    with pytest.raises(Held):
        it.do("run_round", PICKS)
    assert len(record(it, "hold")) == 1 and it.do("read_record")["unanswered"] == []


@pytest.mark.parametrize("strange", [
    {"verdict": ""}, {"verdict": "PASS"}, {"verdict": None}, {"part": "star"}, {"numbers": [1]},
    {"verdict": "person"}, {"verdict": "person", "part": "star"},
    {"verdict": "person", "part": "el406", "numbers": [2]},
    {"verdict": "person", "part": "reader", "numbers": [2]},
    {"verdict": "correct", "part": "star", "numbers": [2]},
    {"verdict": "correct", "correction": {"lines": [None] * 8}}], ids=str)
def test_8_a_verdict_that_makes_no_sense_is_a_hold(lab, monkeypatch, strange):
    """Otherwise a bug in the scoring could let a failed handler be checked again at once."""
    it, score = lab(), h.dye.score
    monkeypatch.setattr(h.dye, "score", lambda *args: score(*args) | strange)
    with pytest.raises(Held, match="DYE-01 got a verdict that makes no sense"):
        it.do("run_dye_check", "star")
    assert it.harness.certificates == {} and not record(it, "DYE-01 judged")


def test_8_a_held_run_shows_no_certificates(lab):
    it = lab()
    it.qualify()
    it.bend["star.transfer"] = ConnectionError("gone")
    with pytest.raises(Held):
        it.do("run_round", PICKS)
    assert it.do("status")["certificates"] == {}


def test_8_a_round_that_was_cut_short_counts_for_nothing(lab):
    it = lab()
    it.qualify()
    it.bend["reader.read_plate"] = lambda a: a | {"outcome": "unknown"}
    with pytest.raises(Held):
        it.do("run_round", PICKS)
    assert it.harness.rounds[0].status == "set aside" and it.harness.results() == {}


def fail_to_write(it, when, error=OSError(28, "No space left on device")):
    """From the first line that `when(step, evidence)` picks, nothing can be written."""
    add, full = it.harness.record.add, []

    def new(step, instrument, actor, attestation, evidence, decision=None):
        if full or when(step, evidence):
            full.append(step)
            raise error
        return add(step, instrument, actor, attestation, evidence, decision)

    it.harness.record.add = new


LINES = {
    "a request": lambda step, evidence: step == "asked for",
    "a step, before it is sent": lambda step, evidence:
        step == "star.transfer" and evidence["phase"] == "intent",
    "an answer": lambda step, evidence:
        step == "star.transfer" and evidence["phase"] == "outcome",
    "a verdict": lambda step, evidence: step.endswith("judged"),
}


@pytest.mark.parametrize("when", LINES.values(), ids=LINES.keys())
def test_8_a_line_that_cannot_be_written_is_a_hold(lab, when):
    it = lab()
    fail_to_write(it, when)
    with pytest.raises(Held, match="No space left"):
        it.do("run_dye_check", "star")
    sent = len(it.steps)
    for request, *args in (("run_dye_check", "el406"), ("run_round", PICKS),
                           ("ask_for_service", "reader", None, "")):
        with pytest.raises(Held):
            it.do(request, *args)
    assert len(it.steps) == sent and it.harness.certificates == {}


def test_8_so_is_a_correction_or_a_nomination_that_cannot_be_written(lab):
    it = lab([WEAK])
    check = it.do("run_dye_check", "star")["check"]
    fail_to_write(it, lambda step, evidence: step == "star corrected")
    with pytest.raises(Held, match="No space left"):
        it.do("apply_correction", check)
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.qualify()
    fail_to_write(it, lambda step, evidence: step == "nominated")
    with pytest.raises(Held, match="No space left"):
        it.do("nominate", "C1-S01", "")
    assert it.do("status")["nominated"] == ""


def test_8_so_are_a_service_and_a_round_s_score_that_cannot_be_written(lab):
    it = lab()
    fail_to_write(it, lambda step, evidence: step == "service asked for")
    with pytest.raises(Held, match="No space left"):
        it.do("ask_for_service", "star", 1, "")
    it = lab()
    it.qualify()
    fail_to_write(it, lambda step, evidence: step == "ASSAY-01 scored")
    with pytest.raises(Held, match="No space left"):
        it.do("run_round", PICKS)
    assert it.harness.rounds[0].status == "set aside" and it.harness.results() == {}


@pytest.mark.parametrize("plate, request_, args", [
    ("DYE-03", "run_dye_check", ["star"]), ("ASSAY-01", "run_round", [PICKS])])
def test_8_the_reads_are_kept_even_if_they_cannot_be_judged(
        lab, monkeypatch, tmp_path, plate, request_, args):
    """And the next harness on this folder says which plate that was."""
    it = lab(folder=tmp_path)
    it.qualify()
    monkeypatch.setattr(h.dye, "score", lambda *a: 1 / 0)
    monkeypatch.setattr(assay, "score", lambda *a: 1 / 0)
    with pytest.raises(Held, match="ZeroDivisionError"):
        it.do(request_, *args)
    assert len(json.loads((tmp_path / "reads" / f"{plate}.json").read_text())) >= 2
    hold = lab(folder=tmp_path).harness.hold
    assert f"Read, but never judged: {plate}" in hold and "Its last line is: hold" in hold


def test_8_a_disk_that_stays_full_still_leaves_a_trace_of_the_verdict(lab, tmp_path):
    """Neither the verdict nor the hold can be written down. The reads were saved before."""
    it = lab([WEAK], folder=tmp_path)
    fail_to_write(it, LINES["a verdict"])
    with pytest.raises(Held, match="No space left"):
        it.do("run_dye_check", "star")
    hold = lab(folder=tmp_path).harness.hold
    assert "Its record verifies. Read, but never judged: DYE-01" in hold
    assert "Its last line is: mover.move_plate" in hold


def test_8_the_folders_of_this_computer_are_not_in_any_answer_or_record(lab, tmp_path):
    (tmp_path / "reads").mkdir()
    (tmp_path / "reads" / "DYE-01.json").write_text("in the way")
    it = lab(folder=tmp_path)
    with pytest.raises(Held, match="FileExistsError.*DYE-01.json") as held:
        it.do("run_dye_check", "star")
    for text in (str(held.value), (tmp_path / "record.jsonl").read_text(),
                 json.dumps(it.do("status"))):
        assert tmp_path.name not in text and "/" not in text.replace("'reads/", "")


def test_8_a_lost_answer_is_a_hold_even_if_it_cannot_be_written(lab):
    it = lab()
    it.bend["star.transfer"] = ConnectionError("gone")
    fail_to_write(it, lambda step, evidence:
                  step == "star.transfer" and evidence["phase"] == "outcome")
    with pytest.raises(Held, match="star.transfer: no answer.*could not be written"):
        it.do("run_dye_check", "star")
    with pytest.raises(Held):
        it.do("run_dye_check", "el406")


def test_8_raw_reads_that_cannot_be_saved_are_a_hold_and_rescue_no_bad_channel(lab, tmp_path):
    """The STAR gets worse after round 1. Its closing check fails, but the reads cannot be
    saved, so the verdict never reaches the record."""
    it = lab([WEAK | {"after_plates": 1}], folder=tmp_path)
    it.qualify()
    it.do("run_round", PICKS)
    it.do("run_dye_check", "el406")
    (tmp_path / "reads" / "DYE-04.json").write_text("in the way")
    with pytest.raises(Held, match="FileExistsError"):
        it.do("run_dye_check", "star")
    with pytest.raises(Held):
        it.do("run_round", MORE)


def test_8_a_round_whose_reads_cannot_be_saved_never_counts(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.qualify()
    (tmp_path / "reads" / "ASSAY-01.json").write_text("in the way")
    with pytest.raises(Held, match="FileExistsError"):
        it.do("run_round", PICKS)
    assert it.harness.rounds[0].status == "set aside" and it.harness.results() == {}


@pytest.mark.parametrize("request_, args", [("run_dye_check", ["star"]), ("run_round", [PICKS])])
def test_8_a_bug_in_the_scoring_is_a_hold(lab, monkeypatch, request_, args):
    it = lab()
    it.qualify()
    monkeypatch.setattr(h.dye, "score", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(assay, "score", lambda *a, **k: 1 / 0)
    with pytest.raises(Held, match=f"{request_}: ZeroDivisionError"):
        it.do(request_, *args)
    with pytest.raises(Held):
        it.do("nominate", "C1-S01", "")
    assert record(it, "hold")


def test_8_every_step_is_written_down_before_it_is_sent(lab, tmp_path):
    it = lab(folder=tmp_path)

    def look(answer):
        lines = (tmp_path / "record.jsonl").read_text().splitlines()
        last = json.loads(lines[-1])
        assert last["step_op"] == "star.transfer" and last["attestation"] == "asserted"
        assert json.loads(last["evidence"])["phase"] == "intent"
        it.seen = True
        return answer

    it.bend["star.transfer"] = look
    it.do("run_dye_check", "star")
    assert it.seen


def test_8_a_new_harness_on_an_old_folder_is_on_hold_and_names_what_is_unknown(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.bend["star.transfer"] = SystemExit()  # as if the process had died in the middle
    with pytest.raises(SystemExit):
        it.do("run_dye_check", "star")
    it.harness.record.close()
    path = tmp_path / "record.jsonl"  # and before it could write the outcome
    lines = path.read_text().splitlines()
    last = max(n for n, text in enumerate(lines) if '\\"intent\\"' in text)
    path.write_text("\n".join(lines[:last + 1]) + "\n")
    again = lab(folder=tmp_path)
    assert "new folder" in again.harness.hold and "star.transfer" in again.harness.hold
    with pytest.raises(Held):
        again.do("run_dye_check", "el406")
    assert again.steps == [] and again.do("read_record")["unanswered"] == ["star.transfer"]
    assert len(path.read_text().splitlines()) == last + 1  # the old record is left as it was


def test_8_a_new_harness_says_why_the_old_run_stopped(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.bend["star.transfer"] = ConnectionError("the server is gone")
    with pytest.raises(Held):
        it.do("run_dye_check", "star")
    hold = lab(folder=tmp_path).harness.hold
    assert "It stopped on hold: star.transfer: no answer" in hold and "server is gone" in hold


def test_8_a_damaged_record_is_reported_and_stops_the_new_harness(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "star")
    path = tmp_path / "record.jsonl"
    path.write_bytes(path.read_bytes().replace(b"person", b"per\xffon", 1))
    again = lab(folder=tmp_path)
    assert "is broken" in again.harness.hold
    for one in (it, again):
        found = one.do("read_record")
        assert not found["verifies"] and found["unanswered"] is None


def test_a_record_that_was_deleted_does_not_verify(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "star")
    (tmp_path / "record.jsonl").unlink()
    found = it.do("read_record")
    assert not found["verifies"] and "is gone" in found["why"] and found["events"] > 20
    assert found["unanswered"] is None


def test_a_harness_that_was_only_started_leaves_its_folder_unused(lab, tmp_path):
    first, second = lab(folder=tmp_path), lab(folder=tmp_path)
    for it in (first, second, lab()):
        empty = it.do("read_record")
        assert empty["verifies"] and empty["events"] == 0 and empty["unanswered"] == []
    assert not (tmp_path / "record.jsonl").exists()
    assert first.do("run_dye_check", "star")["verdict"] == "pass"
    with pytest.raises(Held, match="FileExistsError"):  # only 1 of them can have the folder
        second.do("run_dye_check", "star")
    assert second.steps == [] and second.harness.hold
    assert first.do("read_record")["verifies"]


# -- rule 9, requests, and the study's arms ------------------------------------------------------


def test_9_dye_plates_and_assay_plates_run_out(lab, monkeypatch):
    monkeypatch.setattr(h, "MAX_DYE_PLATES", 2)
    monkeypatch.setattr(h, "MAX_ASSAY_PLATES", 1)
    it = lab()
    it.qualify()
    with pytest.raises(Refusal, match="all 2 dye plates"):
        it.do("run_dye_check", "star")
    it.do("run_round", PICKS)
    with pytest.raises(Refusal, match="all 1 assay plates"):
        it.do("run_round", list(range(11, 21)))


def test_9_services_run_out(lab, monkeypatch):
    monkeypatch.setattr(h, "MAX_SERVICES", 2)
    it = lab()
    for number in (1, 2):
        it.do("ask_for_service", "star", number, "why not")
    assert it.do("status")["services_left"] == 0
    before = len(it.steps)
    with pytest.raises(Refusal, match="all 2 services are used"):
        it.do("ask_for_service", "star", 3, "why not")
    assert len(it.steps) == before


@pytest.mark.parametrize("text", ["x" * 100_000, "\ud800" * 1000, "\u2014 \n"])
def test_text_from_an_agent_is_kept_short_and_plain(lab, text):
    it = lab()
    for request, *args in (("nominate", text, text), ("apply_correction", text),
                           ("run_dye_check", text), ("ask_for_service", text, 1, text),
                           ("run_round", [1] * 10_000)):
        with pytest.raises(Refusal) as refusal:
            it.do(request, *args)
        assert str(refusal.value).isascii() and len(str(refusal.value)) <= 200
    it.do("ask_for_service", "star", 1, text)
    kept = json.dumps(it.do("read_record", 1000)["last"])
    assert kept.isascii() and len(kept) < 30_000


def test_a_reason_is_kept_up_to_1000_characters_and_a_cut_is_marked(lab):
    it = lab()
    reason = "The lead is small and the dose was only 100 nM. " * 20  # 960 characters
    it.do("ask_for_service", "star", 1, reason)
    it.do("ask_for_service", "star", 2, reason * 2)
    whole, cut = [e["why"] for e in record(it, "service asked for")]
    assert whole == reason and len(cut) == 1000
    assert cut.endswith(" ...") and cut[:996] == (reason * 2)[:996]


def test_the_answers_show_every_reading_behind_the_best_compounds(lab):
    """Side group 1 is made twice, and C1-S01 reads far too high the first time. The model
    averages that away, so the list by readings has to show it."""
    it = lab()
    it.qualify()
    it.do("run_round", PICKS)
    it.harness.rounds[0].compounds["C1-S01"]["pec50"] = 8.5
    it.do("run_round", [1] + MORE[:9])
    model = it.do("model")
    high = model["strongest_measured"][0]
    assert high["compound"] == "C1-S01" and high["readings"] == [
        8.5, it.harness.rounds[1].compounds["C1-S01"]["pec50"]]
    assert high["pec50"] < 8 and 0 < high["sd"] < 0.2
    for entry in model["strongest_expected"] + model["strongest_measured"]:
        assert entry["readings"] == it.harness.results()[entry["compound"]]
    expected = [entry["pec50"] for entry in model["strongest_expected"]]
    assert expected == sorted(expected, reverse=True) and len(expected) == 5


@pytest.mark.parametrize("picks", [[], PICKS[:9], PICKS + [11], [1] * 10, PICKS[:9] + [97],
                                   PICKS[:9] + [0]])
def test_side_groups_have_to_make_sense(lab, picks):
    it = lab()
    it.qualify()
    before = len(it.steps)
    with pytest.raises(Refusal, match="10 different side groups"):
        it.do("run_round", picks)
    assert len(it.steps) == before


def test_requests_refusals_and_verdicts_are_in_the_record(lab):
    it = lab()
    with pytest.raises(Refusal):
        it.do("run_round", PICKS)
    it.do("run_dye_check", "star")
    record = it.do("read_record", 1000)
    assert record["verifies"] and record["unanswered"] == []
    what = [(e["step_op"], e["actor"], e["decision"]) for e in record["last"]]
    assert ("asked for", "agent", None) in what and ("refused", "machine", "refused") in what
    assert ("DYE-01 judged", "machine", "continue") in what
    for who, actor, known in (("person", "human", "witnessed"), ("reader", "machine",
                                                                 "confirmed")):
        done = [e for e in record["last"] if e["instrument"] == who and
                json.loads(e["evidence"])["phase"] == "outcome"]
        assert done and {(e["actor"], e["attestation"]) for e in done} == {(actor, known)}


def test_the_raw_reads_are_kept_and_match_the_record(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.qualify()
    it.do("run_round", PICKS)
    said = {e["step_op"].split()[0]: json.loads(e["evidence"])["reads_sha256"]
            for e in it.do("read_record", 1000)["last"] if "reads_sha256" in e["evidence"]}
    files = {p.stem: json.loads(p.read_text()) for p in (tmp_path / "reads").iterdir()}
    assert files.keys() == said.keys() == {"DYE-01", "DYE-02", "ASSAY-01"}
    assert all(h.digest(files[name]) == sha for name, sha in said.items())
    assert len(files["ASSAY-01"]["counts"]) == len(files["DYE-01"]["second"]) == 384


def test_a_study_arm_is_written_down_and_cannot_be_anything_else(lab):
    it = lab(study="z_prime")
    assert it.do("read_record", 1)["last"][0]["decision"] == "rules off"
    assert it.do("run_round", PICKS)["status"] == "open"  # no certificate asked for
    with pytest.raises(ValueError):
        lab(study="anything")


# -- the EL406's diluent was on the STAR's last dye plate, and a record that was cut off ----------


@pytest.mark.parametrize("guess", [False, True])
def test_1_an_el406_that_fails_after_the_star_was_checked_ends_the_star_s_certificate(lab, guess):
    """Tube 6 clogs after the EL406 has passed, and the STAR's check gets too little diluent in
    rows K and L: channel 6 is "corrected" and passes. The EL406's next check finds the clog, or
    the tube is serviced on a guess. Either way the STAR's pass rested on that diluent."""
    it = lab(diluent_ok=False)
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    it.bench.state["faults"].append(BLOCKED | {"fixed": False, "after_plates": 0})
    report = it.do("run_dye_check", "star")
    assert (report["verdict"], report["numbers"]) == ("correct", [6])
    it.do("apply_correction", report["check"])
    assert it.do("run_dye_check", "star")["verdict"] == "pass"
    if not guess:
        report = it.do("run_dye_check", "el406")
        assert (report["verdict"], report["numbers"]) == ("person", [6])
    it.do("ask_for_service", "el406", 6, "the tube")
    assert "star" not in it.harness.certificates
    assert it.do("run_dye_check", "el406")["verdict"] == "pass"
    with pytest.raises(Refusal, match="star has no certificate"):
        it.do("run_round", PICKS)


def test_8_a_line_cut_off_by_a_full_disk_still_leaves_a_trace_of_the_verdict(lab, tmp_path):
    it = lab([WEAK], folder=tmp_path)
    fail_to_write(it, LINES["a verdict"])
    with pytest.raises(Held, match="No space left"):
        it.do("run_dye_check", "star")
    with open(tmp_path / "record.jsonl", "a") as fh:
        fh.write('{"actor": "machine", "attestation": "asserted", "cons')  # what got out
    hold = lab(folder=tmp_path).harness.hold
    assert "Its record is broken: its last line" in hold
    assert "Read, but never judged: DYE-01" in hold and "can be read is: mover.move_plate" in hold


def test_8_a_cut_last_line_after_an_edit_is_not_taken_for_a_full_disk(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "star")
    it.harness.record.close()
    path = tmp_path / "record.jsonl"
    lines = path.read_text().splitlines()
    data = json.loads(lines[4])
    lines[4] = json.dumps(data | {"evidence": data["evidence"] + " "}, sort_keys=True)
    path.write_text("\n".join(lines) + '\n{"actor": "machine", "cons')
    hold = lab(folder=tmp_path).harness.hold
    assert f"line {len(lines) + 1} cannot be read, and before it: " in hold
    assert "the lines before it verify" not in hold


def test_8_an_empty_record_is_said_to_be_empty(lab, tmp_path):
    (tmp_path / "record.jsonl").write_text("")
    assert lab(folder=tmp_path).harness.hold.endswith(". Its record is empty")


def test_8_a_line_damaged_in_the_middle_says_nothing_about_later_verdicts(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "star")
    path = tmp_path / "record.jsonl"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:9] + ["damaged\n"] + lines[10:]))
    hold = lab(folder=tmp_path).harness.hold
    assert "line 10 cannot be read" in hold and "never judged" not in hold


@pytest.mark.parametrize("bend", BAD_READS.values(), ids=BAD_READS.keys())
def test_8_the_second_read_is_looked_at_too(lab, bend):
    it, reads = lab(), []

    def second_only(answer):
        reads.append(1)
        return bend(answer) if len(reads) == 2 else answer

    it.bend["reader.read_plate"] = second_only
    with pytest.raises(Held, match="is not 384 numbers"):
        it.do("run_dye_check", "star")
    assert it.steps[-1] == "reader.read_plate" and len(reads) == 2


def test_8_a_plate_that_was_judged_or_scored_is_not_called_unjudged(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.qualify()
    it.do("run_round", list(range(1, 11)))
    hold = lab(folder=tmp_path).harness.hold
    assert "Its record verifies. Its last line is: ASSAY-01 scored" in hold


def test_8_a_step_without_an_outcome_is_named_as_that(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "star")
    it.harness.record.close()
    path = tmp_path / "record.jsonl"
    lines = path.read_text().splitlines()
    last = max(n for n, text in enumerate(lines)
               if '\\"intent\\"' in text and "star.transfer" in text)
    path.write_text("\n".join(lines[:last + 1]) + "\n")
    (tmp_path / "reads" / "DYE-01.json").unlink()
    assert "No outcome is known for: star.transfer. Its last line is: star.transfer" in lab(
        folder=tmp_path).harness.hold


def test_the_reason_for_a_nomination_is_kept_too(lab):
    it = lab()
    it.qualify()
    it.do("run_round", list(range(1, 11)))
    it.qualify()
    reason = "The lead is small and the dose was only 100 nM. " * 20  # 960 characters
    it.do("nominate", "C1-S01", reason)
    assert record(it, "nominated") == [{"compound": "C1-S01", "why": reason}]
