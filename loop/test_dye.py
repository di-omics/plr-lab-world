"""The dye check on plates made by hand here, with no bench and no noise unless a test adds it."""
import collections
import dataclasses
import random

import pytest

from loop import dye
from loop.plates import ALL_WELLS, ELEMENTS, ROWS, column_of, element_of, row_of, turned, well

STAR, EL406 = dye.DESIGNS["star"], dye.DESIGNS["el406"]


def reads(design, delivered=lambda e, uL: uL, strength=lambda stock: 1.0, reader=lambda p: 1.0,
          edit=lambda od: None, by_hand=lambda stock: 1.0, noise=None):
    """2 reads of a plate. `delivered(element, uL)`, the strength of each stock, what the hand
    really puts into its wells (stock 0 is the standard solution), and a factor for each place in
    the reader can be changed. `edit` can change the true OD before it is read. `noise` is a
    random.Random that adds the reader's own noise."""
    od = {}
    for w in dye.hand_wells(design):
        od[w["well"]] = 0.05 + 0.9 * w["nmol"] * by_hand(w["stock"]) * (
            strength(w["stock"]) if w["stock"] else 1)
    stock_of = dict(zip(design.volumes, design.stock_of))
    for column, uL in dye.handler_columns(design).items():
        for row in range(1, 17):
            name, stock = well(row, column), stock_of[uL]
            per_uL = design.stocks[stock - 1] * strength(stock)
            od[name] = 0.05 + 0.9 * per_uL * delivered(element_of(name), uL)
            od[name] *= 1 + 0.01 * (-1) ** (row + column // 3)  # wells differ a little
    edit(od)

    def read(value):
        return value * noise.gauss(1, 0.004) + noise.gauss(0, 0.002) if noise else value

    first = [read(od[p] * reader(p)) for p in ALL_WELLS]
    second = [read(od[turned(p)] * reader(p)) for p in ALL_WELLS]
    return first, second


@pytest.mark.parametrize("design", [STAR, EL406])
def test_the_layout_uses_every_well_once(design):
    hand = [w["well"] for w in dye.hand_wells(design)]
    columns = dye.handler_columns(design)
    assert len(hand) == len(set(hand)) == 48 and len(columns) == 21
    assert {column_of(w) for w in hand} == set(dye.HAND_COLUMNS)
    per = collections.Counter((element_of(well(r, c)), v) for c, v in columns.items()
                              for r in range(1, 17))
    assert set(per.values()) == {14} and len(per) == 24


def test_turning_twice_gives_the_same_well_back():
    assert turned("A1") == "P24"
    assert all(turned(turned(w)) == w for w in ALL_WELLS)
    assert [element_of(well(r, 1)) for r in (1, 2, 3, 16)] == [1, 1, 2, 8]


@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_good_handler_passes(design):
    report = dye.score(design, *reads(design))
    assert report["verdict"] == "pass" and report["part"] == "" and not report["correction"]


def test_a_steady_channel_gets_a_line_that_fixes_gain_and_offset():
    def delivered(e, uL):
        return 0.9 * uL - 0.2 if e == 3 else uL

    report = dye.score(STAR, *reads(STAR, delivered))
    assert report["verdict"] == "correct" and report["part"] == "star"
    for uL in (2.0, 5.0, 20.0):
        for e in ELEMENTS:
            asked = dye.ask_for(report["correction"], e, uL)
            assert delivered(e, asked) == pytest.approx(uL, rel=0.01)


def corrected(channel, share):
    """A STAR plate with 1 channel off, and what is asked for once that was corrected."""
    first = dye.score(STAR, *reads(STAR, lambda e, uL: share * uL if e == channel else uL))
    assert first["verdict"] == "correct"
    return {v: [dye.ask_for(first["correction"], e, v) for e in ELEMENTS] for v in STAR.volumes}


def test_a_second_correction_counts_from_what_was_asked():
    """Channel 6 is corrected, passes, and later loses another 10%. Without `asked`, its second
    correction would be worked out from 2, 5 and 20 uL and would undo the first one."""
    asked = corrected(6, 0.85)
    for now, verdict in ((0.85, "pass"), (0.765, "correct")):
        plate = reads(STAR, lambda e, uL: (now if e == 6 else 1.0) * asked[uL][e - 1])
        report = dye.score(STAR, *plate, asked)
        assert report["verdict"] == verdict
    for uL in STAR.volumes:
        assert 0.765 * dye.ask_for(report["correction"], 6, uL) == pytest.approx(uL, rel=0.01)
        wrong = dye.score(STAR, *plate)["correction"]
        assert 0.765 * dye.ask_for(wrong, 6, uL) < 0.9 * uL


def test_corrections_may_come_to_25_percent_in_all():
    """Otherwise a channel that loses 20% again and again would be corrected each time."""
    asked = corrected(6, 0.8)
    plate = reads(STAR, lambda e, uL: (0.72 if e == 6 else 1.0) * asked[uL][e - 1])
    report = dye.score(STAR, *plate, asked)
    assert (report["verdict"], report["numbers"]) == ("person", [6])
    assert "-28% at " in report["why"] and "counting its earlier correction" in report["why"]


def test_a_channel_on_target_passes_whatever_it_is_asked_for():
    asked = corrected(6, 0.751)
    assert asked[2.0][5] > 2.66
    plate = reads(STAR, lambda e, uL: (0.74 if e == 6 else 1.0) * asked[uL][e - 1])
    assert dye.score(STAR, *plate, asked)["verdict"] == "pass"


def test_channels_inside_their_limits_are_left_alone():
    """Channel 2 is 4% off, which is allowed. Only channel 6 gets a line, and a later correction
    of channel 3 keeps it."""
    share = {2: 1.04, 6: 0.8}
    report = dye.score(STAR, *reads(STAR, lambda e, uL: share.get(e, 1.0) * uL))
    assert (report["verdict"], report["numbers"]) == ("correct", [6])
    first = report["correction"]
    assert [e for e, pair in zip(ELEMENTS, first["lines"]) if pair] == [6]
    assert dye.ask_for(first, 2, 5.0) == 5.0 and dye.ask_for(None, 6, 5.0) == 5.0
    both = dye.combined(first, {"lines": [None, None, [0.0, 0.9]] + [None] * 5})
    assert dye.ask_for(both, 6, 2.0) == dye.ask_for(first, 6, 2.0) == pytest.approx(2.5, rel=0.01)
    assert dye.ask_for(both, 3, 9.0) == pytest.approx(10.0)
    again = dye.combined(both, {"lines": [None] * 5 + [[0.0, 0.5], None, None]})
    assert dye.ask_for(again, 6, 2.0) == 4.0 and dye.ask_for(again, 3, 9.0) == pytest.approx(10.0)


def test_a_channel_that_gives_too_much_gets_a_line_too():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 1.2 * uL if e == 5 else uL))
    assert report["verdict"] == "correct"
    assert dye.ask_for(report["correction"], 5, 2.0) == pytest.approx(2 / 1.2, rel=0.01)


def test_an_error_at_1_volume_is_not_called_steady():
    """5 uL is 20% low, and 2 and 20 uL are right. A line through those 3 points would leave 5 uL
    low and make 20 uL too high, and every new check would offer another line."""
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.8 * uL if e == 3 and uL == 5 else uL))
    assert (report["verdict"], report["numbers"]) == ("person", [3])
    assert "no straight line fits" in report["why"] and report["correction"] is None


def test_scatter_needs_a_person():
    def edit(od):
        for n, name in enumerate(w for w in od if element_of(w) == 2
                                 and column_of(w) not in dye.HAND_COLUMNS):
            od[name] *= 0.8 if n % 2 else 1.1

    report = dye.score(STAR, *reads(STAR, edit=edit))
    assert (report["verdict"], report["part"], report["numbers"]) == ("person", "star", [2])
    assert "scatters" in report["why"]


def test_too_far_off_needs_a_person():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.6 * uL if e == 7 else uL))
    assert (report["verdict"], report["numbers"]) == ("person", [7])


@pytest.mark.parametrize("seed", [None, 1, 2, 3])
@pytest.mark.parametrize("design", [STAR, EL406])
@pytest.mark.parametrize("dead", [{8}, {4, 5}, {1, 2, 3, 4}, set(ELEMENTS)], ids=str)
def test_parts_that_deliver_nothing_are_named_and_the_reader_is_not(design, dead, seed):
    """Noise matters here: in an empty well it is a large share of the reading, so the reader is
    asked only about wells with dye in them."""
    noise = random.Random(seed) if seed else None
    report = dye.score(design, *reads(design, lambda e, uL: 0.0 if e in dead else uL,
                                      noise=noise))
    assert (report["verdict"], report["part"]) == ("person", design.handler)
    assert set(report["numbers"]) == dead and "999" not in report["why"]
    if len(dead) < 8:
        assert "-100%" in report["why"] and "scatters" not in report["why"]
    else:  # then it may well be something else that is empty
        assert ("look at the bottle" if design is EL406 else "look at the source plate"
                ) in report["why"]


def test_a_correction_that_does_not_fit_in_the_tip_needs_a_person():
    small_tips = dataclasses.replace(STAR, can_ask=(0.5, 22.0))
    first, second = reads(STAR, lambda e, uL: 0.8 * uL if e == 1 else uL)
    assert dye.score(STAR, first, second)["verdict"] == "correct"
    report = dye.score(small_tips, first, second)
    assert (report["verdict"], report["numbers"]) == ("person", [1])
    assert "cannot be asked for" in report["why"]


@pytest.mark.parametrize("share, named", [
    (lambda e: 0.8 if e == 4 else 1.0, [4]),
    (lambda e: 1.2 if e in (2, 4, 6) else 1.0, [2, 4, 6]),
    (lambda e: 0.8 if e in (4, 5, 6, 7) else 1.0, [4, 5, 6, 7]),
    (lambda e: 0.7 if e == 4 else 0.9, [4]),  # the others can be corrected later
    (lambda e: 1.0 if e == 4 else 0.7, [1, 2, 3, 5, 6, 7, 8])])
def test_tubes_that_1_correction_cannot_fix_are_named_and_no_others(share, named):
    report = dye.score(EL406, *reads(EL406, lambda e, uL: share(e) * uL))
    assert (report["verdict"], report["numbers"]) == ("person", named)


@pytest.mark.parametrize("share", [0.8, 0.9, 1.1, 1.2])
@pytest.mark.parametrize("bad", [5, 6, 7])
def test_if_most_tubes_are_off_the_plate_cannot_say_which_are_wrong(bad, share):
    """Either these tubes are off, or the pump is and the others make up for it. Both give the
    same plate. If only the other tubes were named, the bad ones would never be serviced."""
    report = dye.score(EL406, *reads(EL406, lambda e, uL: (share if e <= bad else 1.0) * uL))
    assert (report["verdict"], report["numbers"]) == ("person", list(ELEMENTS))
    off, fine = (dye.named(EL406, some) for some in (ELEMENTS[:bad], ELEMENTS[bad:]))
    assert report["why"].startswith(f"{off} are off, most of all tube ")
    assert f"would put {fine} outside the limits instead" in report["why"]


@pytest.mark.parametrize("delivered", [
    *(lambda e, uL, k=k: k * uL for k in (0.8, 0.9, 1.1, 1.2)),
    *(lambda e, uL, k=k: uL + k for k in (-3, -2, 2, 3))])
def test_all_8_tubes_can_be_corrected_together_in_whole_uL(delivered):
    """A pump that is off by a share of the volume, or by the same volume each time. 1 factor
    would not fix the second kind."""
    report = dye.score(EL406, *reads(EL406, delivered))
    assert (report["verdict"], report["numbers"]) == ("correct", list(ELEMENTS))
    for uL in EL406.volumes:
        asked = dye.to_ask(EL406, report["correction"], 1, uL)
        assert asked == int(asked) and delivered(1, asked) == pytest.approx(uL, rel=0.03)


def test_the_whole_uL_are_part_of_whether_a_correction_is_offered():
    """The pump is 7.5% high and tube 4 is 4.5% above that. Asked for 18.6 uL, tube 4 would be
    inside its limit of 6%. But the pump can only be asked for 19, and then it is not."""
    plate = reads(EL406, lambda e, uL: 1.075 * (1.045 if e == 4 else 1.0) * uL)
    any_uL = dataclasses.replace(EL406, whole_uL=False)
    assert dye.score(any_uL, *plate)["verdict"] == "correct"
    report = dye.score(EL406, *plate)
    assert (report["verdict"], report["numbers"]) == ("person", [4])
    assert "All 8" not in report["why"] and "can be corrected after that" in report["why"]


def scattered(*elements):
    def edit(od):
        for e in elements:
            for n, name in enumerate(w for w in od if element_of(w) == e
                                     and column_of(w) not in dye.HAND_COLUMNS):
                od[name] *= 0.8 if n % 2 else 1.1
    return edit


@pytest.mark.parametrize("design, share, edit, numbers, says", [
    (EL406, {4: 0.7} | {e: 0.9 for e in (1, 2, 3, 5, 6, 7, 8)}, lambda od: None, [4],
     ["tube 4: -30% at ", "it is more than 25% off",
      "Tubes 1, 2, 3, 5, 6, 7 and 8 can be corrected after that"]),
    (STAR, {3: 0.4} | {e: 0.88 for e in (1, 2, 4, 5, 6, 7, 8)}, lambda od: None, [3],
     ["channel 3: -60% at ", "it is more than 25% off"]),
    (STAR, {6: 0.8}, scattered(2), [2],
     ["channel 2: CV ", "it scatters from well to well", "Channel 6 can be corrected after"]),
    (STAR, {7: 0.7}, scattered(2), [2, 7],
     ["(it scatters from well to well)", "channel 7: -30% at ", "(it is more than 25% off)"]),
    (EL406, {e: 0.8 for e in ELEMENTS}, lambda od: od.update(C3=od["C3"] + 0.3), [2],
     ["only because of well C3: look at it first", "can be corrected after that"])])
def test_each_part_that_needs_service_is_named_with_its_own_number_and_reason(
        design, share, edit, numbers, says):
    """And none that only needs a correction."""
    report = dye.score(design, *reads(design, lambda e, uL: share.get(e, 1.0) * uL, edit=edit))
    assert (report["verdict"], report["numbers"]) == ("person", numbers)
    for text in says:
        assert text in report["why"], report["why"]
    service = report["why"].partition(" can be corrected after that")[0].rpartition(". ")[0]
    for e in ELEMENTS:
        assert (f"{design.element} {e}: " in service) == (e in numbers), report["why"]


def test_a_number_close_to_its_limit_is_not_rounded_onto_it():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.747 * uL if e == 7 else uL))
    assert "channel 7: -25.3% at " in report["why"]


@pytest.mark.parametrize("share", [0.82, 0.88, 1.12, 1.18])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_stock_up_to_20_percent_off_is_measured_and_never_blamed_on_the_handler(design, share):
    report = dye.score(design, *reads(design, strength=lambda stock: share))
    assert report["verdict"] == "pass"
    assert report["plate"]["stock_strength"] == pytest.approx([share] * len(design.stocks))


@pytest.mark.parametrize("share", [0.1, 0.75, 1.25, 10])
@pytest.mark.parametrize("stock", [1, 2, 3])
def test_a_stock_further_off_is_named_and_hides_no_bad_channel(stock, share):
    """The reader stops at 2.5 OD here. A stock 10 times too strong fills the hand wells and the
    channel's wells up to that ceiling alike, so a channel 40% low would look perfect."""
    plate = reads(STAR, lambda e, uL: 0.6 * uL if e == 6 else uL,
                  strength=lambda n: share if n == stock else 1.0,
                  edit=lambda od: od.update({w: min(v, 2.5) for w, v in od.items()}))
    report = dye.score(STAR, *plate)
    assert report["verdict"] == "repeat" and report["failed"] == ["stock_off_pct"]
    assert f"stock {stock} has to be made again" in report["why"] and "elements" not in report


@pytest.mark.parametrize("share, says", [
    ({1: 0.7, 2: 1.3}, ["stock 1 has to be made again, because it reads as 70%",
                        "stock 2 has to be made again, because it reads as 130%"]),
    ({1: 0.7, 2: 0.75}, ["because it reads as 70%", "because it reads as 75%"]),
    ({1: 0.6, 2: 0.7, 3: 1.4}, ["stock 1 has", "stock 2 has", "stock 3 has"])])
def test_if_some_stocks_are_off_only_those_are_named(share, says):
    """The others agree with the standard solution, so that one is fine."""
    report = dye.score(STAR, *reads(STAR, strength=lambda n: share.get(n, 1.0)))
    assert report["failed"] == ["stock_off_pct"] and "standard solution" not in report["why"]
    assert report["why"].count("has to be made again") == len(share)
    for text in says:
        assert text in report["why"], report["why"]


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("design, stock", [(STAR, 1), (STAR, 2), (STAR, 3), (EL406, 1)])
def test_a_missing_stock_is_only_a_stock_to_make_again(design, stock, seed):
    """Its wells hold nothing but noise, so their CV says nothing. Two plates like this must not
    be held against the reader."""
    report = dye.score(design, *reads(design, strength=lambda n: 0.0 if n == stock else 1.0,
                                      noise=random.Random(seed)))
    assert report["verdict"] == "repeat" and report["failed"] == ["stock_off_pct"]
    assert "reads as 0% of" in report["why"] and "CV" not in report["why"]


@pytest.mark.parametrize("design, says", [(STAR, "every stock"), (EL406, "the dye")])
def test_if_every_stock_is_off_alike_the_reference_is_suspected_too(design, says):
    for changed in ({"by_hand": lambda stock: 1.0 if stock else 0.7},
                    {"strength": lambda stock: 1.4}):
        report = dye.score(design, *reads(design, **changed))
        assert report["verdict"] == "repeat"
        assert f"the standard solution, or {says}, has to be made again" in report["why"]


@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_wrong_reference_solution_changes_no_volume(design):
    """The handler's wells and the stock wells are read off the same line, so its slope cancels
    out. The only trace is that every stock seems to be off alike."""
    low = {e: (0.88 if e == 2 else 1.0) for e in ELEMENTS}
    for share in (0.85, 1.0, 1.15):
        report = dye.score(design, *reads(design, lambda e, uL: low[e] * uL,
                                          by_hand=lambda stock: 1.0 if stock else share))
        for e in report["elements"]:
            for v in e["volumes"].values():
                assert v["error_pct"] == pytest.approx(100 * (low[e["element"]] - 1), abs=0.6)
        assert report["plate"]["stock_strength"] == pytest.approx(
            [1 / share] * len(design.stocks), rel=0.001)


@pytest.mark.parametrize("design", [STAR, EL406])
def test_known_blind_spot_a_hand_pipette_that_is_off_everywhere(design):
    """It gives 7% too much in every hand well, so a perfect handler looks 7% low, and nothing
    on the plate shows it. README.md says so."""
    report = dye.score(design, *reads(design, by_hand=lambda stock: 1.07))
    assert report["verdict"] == "correct" and report["part"] == design.handler
    assert report["plate"]["stock_strength"] == pytest.approx([1.0] * len(design.stocks))
    assert all(v["error_pct"] == pytest.approx(100 / 1.07 - 100, abs=0.6)
               for e in report["elements"] for v in e["volumes"].values())


def test_known_blind_spot_a_stock_diluted_wrongly_by_hand():
    """Stock 1 is diluted 10% too strong for its hand wells: every channel looks 9% low at 2 uL."""
    report = dye.score(STAR, *reads(STAR, by_hand=lambda stock: 1.10 if stock == 1 else 1.0))
    assert report["verdict"] == "correct" and "all 8 channels" in report["why"]
    assert {v for e in report["elements"] for v, x in e["volumes"].items() if not x["ok"]} == {"2"}


@pytest.mark.parametrize("design", [STAR, EL406])
def test_wells_stay_inside_the_standards_up_to_the_limits(design):
    """A stock 20% off and a handler 25% off, in the same direction."""
    far = 1 + dye.LARGEST_CORRECTION_PCT / 100
    off = 1 + next(c.bound for c in dye.PLATE_GATE.criteria if c.name == "stock_off_pct") / 100
    for uL, stock in zip(design.volumes, design.stock_of):
        nmol = uL * design.stocks[stock - 1]
        assert nmol * (2 - far) * (2 - off) >= dye.LEVELS[0]
        assert nmol * far * off <= dye.LEVELS[-1] + 1e-9


def test_1_odd_well_is_named():
    def bubble(od):
        od["K7"] += 0.3

    report = dye.score(STAR, *reads(STAR, edit=bubble))
    assert (report["verdict"], report["numbers"]) == ("person", [6])
    assert "only because of well K7" in report["why"]


def test_several_bad_wells_are_scatter_and_no_well_is_singled_out():
    def edit(od):
        for name in ("K7", "L7", "K10"):
            od[name] *= 0.6

    report = dye.score(STAR, *reads(STAR, edit=edit))
    assert (report["verdict"], report["numbers"]) == ("person", [6])
    assert "only because" not in report["why"] and "scatters" in report["why"]


def test_the_reader_is_asked_before_the_handler():
    """Even with a really bad channel: nothing can be said about it with this reader."""
    report = dye.score(STAR, *reads(
        STAR, lambda e, uL: 0.7 * uL if e == 1 else uL,
        reader=lambda place: 0.9 if row_of(place) in (9, 10) else 1.0))
    assert (report["verdict"], report["part"]) == ("person", "reader")
    assert "elements" not in report
    assert "row G or J" in report["why"] and "row H or I" in report["why"]


@pytest.mark.parametrize("design", [STAR, EL406])
@pytest.mark.parametrize("column", range(1, 25))
def test_every_reader_column_is_seen_even_where_only_the_hand_pipetted(design, column):
    report = dye.score(design, *reads(
        design, reader=lambda place: 0.96 if column_of(place) == column else 1.0))
    assert report["part"] == "reader"
    assert f"column {min(column, 25 - column)} or {max(column, 25 - column)}" in report["why"]


@pytest.mark.parametrize("row", range(1, 17))
def test_every_single_reader_row_is_seen(row):
    report = dye.score(STAR, *reads(
        STAR, reader=lambda place: 0.96 if row_of(place) == row else 1.0))
    assert report["part"] == "reader"
    assert f"row {ROWS[min(row, 17 - row) - 1]} or {ROWS[max(row, 17 - row) - 1]}" in report["why"]


def hand(design, **what):
    """The hand-pipetted wells that fit, such as nmol=0.5 or stock=2."""
    return [w["well"] for w in dye.hand_wells(design)
            if all(w[key] == value for key, value in what.items())]


@pytest.mark.parametrize("failed, says, edit", [
    ("blank_sd_od", "the blanks differ", lambda od: od.update(
        {w: od[w] + 0.04 for w in hand(STAR, nmol=0.0)[:4]})),
    ("standard_off_pct", "a standard is ", lambda od: od.update(
        {w: 0.05 + 0.9 * (od[w] - 0.05) for w in hand(STAR, nmol=0.75, stock=0)})),
    ("standard_off_pct", "a standard is ", lambda od: od.update(
        {w: 0.05 + 1.1 * (od[w] - 0.05) for w in hand(STAR, nmol=0.75, stock=0)})),
    ("stock_cv_pct", "the wells of 1 stock", lambda od: od.update(
        {w: (1.12 if n % 2 else 0.9) * od[w] for n, w in enumerate(hand(STAR, stock=2))}))],
    ids=["blanks", "a low standard", "a high standard", "1 stock that scatters"])
def test_each_limit_of_the_plate_fails_on_its_own(failed, says, edit):
    report = dye.score(STAR, *reads(STAR, edit=edit))
    assert (report["verdict"], report["failed"]) == ("repeat", [failed])
    assert says in report["why"] and "reader" not in report


def uneven(seed, share=0.02):
    """Pipetting that differs from well to well, as on any 2 real plates."""
    chance = random.Random(seed)
    return lambda od: od.update({w: x * chance.gauss(1, share) for w, x in od.items()})


@pytest.mark.parametrize("weak", [1.0, 0.8])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_2_reads_of_2_plates_are_noticed(design, weak):
    """Such as an old file and a new one, before and after a correction."""
    def plate(seed, share=1.0):
        return reads(design, lambda e, uL: share * uL if e == 6 else uL, edit=uneven(seed),
                     noise=random.Random(seed))

    report = dye.score(design, plate(1, weak)[0], plate(2)[1])
    assert report["verdict"] == "repeat" and report["failed"][0] == "reads_apart_pct"
    assert "not of the same plate" in report["why"] and "has to be made" not in report["why"]
    assert dye.score(design, *plate(2))["plate"]["reads_apart_pct"] < 1


@pytest.mark.parametrize("share, verdict", [(0.0, "pass"), (0.005, "pass"), (0.03, "repeat")])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_noisy_reader_is_not_blamed_on_the_handler(design, share, verdict):
    chance = random.Random(5)
    first, second = ([x * chance.gauss(1, share) for x in read] for read in reads(design))
    report = dye.score(design, first, second)
    assert report["verdict"] == verdict
    if verdict == "repeat":
        assert report["failed"][0] == "reads_apart_pct" and "noisy" in report["why"]


@pytest.mark.parametrize("where", [
    lambda p: column_of(p) <= 12, lambda p: row_of(p) <= 8 and column_of(p) <= 12,
    lambda p: row_of(p) <= 4, lambda p: column_of(p) == 3,
    lambda p: row_of(p) + column_of(p) <= 10])
@pytest.mark.parametrize("low", [0.95, 0.8])
def test_a_reader_that_is_off_in_1_part_is_not_taken_for_2_plates(where, low):
    """Neighbours are compared, so a part of the plate that reads low cancels out."""
    report = dye.score(STAR, *reads(STAR, reader=lambda p: low if where(p) else 1.0))
    assert "reads_apart_pct" not in report["failed"] and report["part"] != "star"


@pytest.mark.parametrize("by", [0.8, 1.0, 1.5])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_speck_in_1_of_the_reads_is_named_and_not_blamed_on_the_reader(design, by):
    for seed in range(8):
        chance = random.Random(seed)
        first, second = reads(design, noise=chance)
        name = chance.choice([w for w in ALL_WELLS if column_of(w) not in dye.HAND_COLUMNS])
        first[ALL_WELLS.index(name)] += by
        report = dye.score(design, first, second)
        assert (report["verdict"], report["numbers"]) == ("person", [element_of(name)])
        assert f"only because of well {name}: look at it first" in report["why"]


def test_the_plate_is_asked_before_the_reader():
    def spoil(od):
        for w in dye.hand_wells(STAR):
            if w["nmol"] == 0.5:
                od[w["well"]] *= 1.3

    report = dye.score(STAR, *reads(
        STAR, edit=spoil, reader=lambda place: 0.9 if row_of(place) == 1 else 1.0))
    assert report["verdict"] == "repeat" and report["part"] == "" and "reader" not in report


@pytest.mark.parametrize("value", [0.0, 3.5])
def test_a_plate_that_reads_the_same_everywhere_is_not_a_pass(value):
    assert dye.score(STAR, [value] * 384, [value] * 384)["verdict"] == "repeat"


MIRRORED = {  # reader errors that look the same after half a turn, by how low they read
    "2 pairs of rows": lambda low: lambda p: low if row_of(p) in (1, 2, 15, 16) else 1.0,
    "2 single rows": lambda low: lambda p: low if row_of(p) in (3, 14) else 1.0,
    "all 4 edges": lambda low: lambda p: low if row_of(p) in (1, 16)
    or column_of(p) in (1, 24) else 1.0,
    "the outer 2 rings": lambda low: lambda p: low if min(
        row_of(p), 17 - row_of(p), column_of(p), 25 - column_of(p)) <= 2 else 1.0,
    "less and less towards the middle": lambda low: lambda p: 1 - (1 - low) * (
        (column_of(p) - 12.5) / 11.5) ** 2}


@pytest.mark.parametrize("low", [0.95, 0.92, 0.9, 0.85])
@pytest.mark.parametrize("kind", MIRRORED)
@pytest.mark.parametrize("design", [STAR, EL406])
def test_these_reader_errors_that_the_turn_cancels_are_not_blamed_on_the_handler(
        design, kind, low):
    """The hand-pipetted wells see them. If one is large, the standards no longer fit a line."""
    report = dye.score(design, *reads(design, reader=MIRRORED[kind](low)))
    assert report["verdict"] == "repeat" and report["part"] == ""
    assert "elements" not in report


@pytest.mark.parametrize("kind, place", [
    ("2 pairs of rows", "rows "), ("2 single rows", "rows C and N"), ("all 4 edges", "columns ")])
def test_the_hand_wells_name_the_place(kind, place):
    report = dye.score(EL406, *reads(EL406, reader=MIRRORED[kind](0.94)))
    assert set(report["failed"]) <= {"hand_rows_pct", "hand_columns_pct"}
    assert report["verdict"] == "repeat" and place in report["why"]
    assert "put no dye there, so it is the reader, the hand or the diluent" in report["why"]


def test_a_hand_pipetted_column_that_is_off_means_a_new_plate_and_no_service():
    def slip(od):
        for w in dye.hand_wells(EL406):
            if column_of(w["well"]) == 12 and w["nmol"]:
                od[w["well"]] *= 1.04

    report = dye.score(EL406, *reads(EL406, edit=slip))
    assert (report["verdict"], report["part"]) == ("repeat", "")
    assert "columns 1 and 12" in report["why"] or "columns 12 and 24" in report["why"]


@pytest.mark.parametrize("low", [0.96, 0.94, 0.9, 0.8])
@pytest.mark.parametrize("columns", [{5}, {5, 6, 7, 8}, {7, 8, 9, 10, 11}, set(range(2, 12))],
                         ids=["1 pair", "8 columns", "10 near the middle", "all but 4"])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_mirrored_columns_are_not_blamed_on_the_handler(design, columns, low):
    """They swap places when the plate turns, and may hold no hand-pipetted well. But all 8
    channels or tubes are off together there."""
    report = dye.score(design, *reads(design, reader=lambda p: low if min(
        column_of(p), 25 - column_of(p)) in columns else 1.0))
    assert report["verdict"] == "repeat" and "elements" not in report
    assert f"off for at least 6 of the 8 {design.element}s together" in report["why"]
    assert not report["reader"]["column_alone"]  # its mirrored column is off too


@pytest.mark.parametrize("column", [2, 13, 23])
def test_a_column_that_is_off_is_named(column):
    """Here it is the wells and not the reader: 1 pass of the handler went wrong."""
    def edit(od):
        for row in range(1, 17):
            od[well(row, column)] *= 0.92

    report = dye.score(STAR, *reads(STAR, edit=edit))
    assert (report["verdict"], report["failed"]) == ("repeat", ["column_pct"])
    assert f"column {column} is " in report["why"]


@pytest.mark.parametrize("fault", ["scatter", "half draws"])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_scatter_in_all_8_is_not_taken_for_a_column(design, fault):
    """Scatter moves the columns too. With half draws, the middle well of a column can be one of
    them, so a check that looked only at that well would ask for a new plate."""
    for seed in range(12):
        chance = random.Random(seed)

        def edit(od):
            for name in od:
                if column_of(name) not in dye.HAND_COLUMNS:
                    dyed = od[name] - 0.05
                    od[name] = 0.05 + dyed * (chance.gauss(1, 0.12) if fault == "scatter" else
                                              0.5 if chance.random() < 0.3 else 1.0)

        report = dye.score(design, *reads(design, edit=edit))
        assert (report["verdict"], report["part"]) == ("person", design.handler), seed
        assert "scatters from well to well" in report["why"] or "more than 25%" in report["why"]


@pytest.mark.parametrize("low", [0.92, 0.9, 0.85])
@pytest.mark.parametrize("design", [STAR, EL406])
def test_an_error_in_the_middle_of_the_plate_is_not_blamed_on_the_handler(design, low):
    """Rows G to J in columns 7 to 18. The hand-pipetted wells with dye in column 12 see it."""
    report = dye.score(design, *reads(design, reader=lambda p: low if (
        7 <= row_of(p) <= 10 and 7 <= column_of(p) <= 18) else 1.0))
    assert report["verdict"] == "repeat" and "elements" not in report


def test_known_blind_spot_a_small_error_in_the_middle_of_the_plate():
    """It looks the same after half a turn and is too small for the hand-pipetted wells, and it
    covers only a part of each column. README.md says so."""
    report = dye.score(EL406, *reads(EL406, reader=lambda p: 0.96 if (
        7 <= row_of(p) <= 10 and 7 <= column_of(p) <= 18) else 1.0))
    assert report["verdict"] == "pass"


def test_a_channel_on_target_that_scatters_is_told_so_whatever_it_was_asked_for():
    """Asked for about 1.35 times its volume, and on target: 26% below what was asked, yet inside
    its limits. Only its scatter is wrong, and it shares no pump with anything."""
    def edit(od):
        names = [w for w in od if element_of(w) == 2 and column_of(w) not in dye.HAND_COLUMNS]
        for n, name in enumerate(names):
            od[name] = 0.05 + (od[name] - 0.05) * (1 + (0.12 if n % 2 else -0.12))

    asked = {v: [v * (1.35 if e == 2 else 1) for e in ELEMENTS] for v in STAR.volumes}
    report = dye.score(STAR, *reads(STAR, edit=edit), asked)
    assert (report["verdict"], report["numbers"]) == ("person", [2])
    assert "scatters from well to well" in report["why"] and "pump" not in report["why"]


@pytest.mark.parametrize("odd", [1, 8])
def test_the_shared_line_goes_through_the_middle_tube(odd):
    """7 tubes are 10% low and 1 is 6% low. The first or the last tube does not decide."""
    share = {odd: 0.94}
    report = dye.score(EL406, *reads(EL406, lambda e, uL: share.get(e, 0.9) * uL))
    assert report["verdict"] == "correct", report["why"]
    for e in (1, 8):
        assert [dye.to_ask(EL406, report["correction"], e, uL) for uL in EL406.volumes] == [
            22, 33, 44]


def test_an_error_of_the_pump_that_no_line_fits_says_so():
    report = dye.score(EL406, *reads(EL406, lambda e, uL: 0.85 * uL if uL == 30 else uL))
    assert (report["verdict"], report["numbers"]) == ("person", list(range(1, 9)))
    assert "no straight line fits its 3 volumes" in report["why"]


def test_the_sentence_names_the_pattern_that_is_outside_its_limit():
    reader = {"hand_rows_pct": 2.9, "hand_rows": "rows A-B", "hand_columns_pct": 2.6,
              "hand_columns": "columns 1 and 12", "column_pct": 0.0, "column": 0}
    assert "columns 1 and 12" in dye._pattern_in_words(STAR, reader)


def test_an_earlier_correction_is_named_only_if_there_was_one():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.7 * uL if e == 7 else uL))
    assert "-30% at " in report["why"] and "earlier" not in report["why"]


@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_bad_part_does_not_hide_a_column_that_is_off(design):
    report = dye.score(design, *reads(design, lambda e, uL: 0.6 * uL if e == 6 else uL,
                                      reader=lambda p: 0.94 if p[1:] in ("5", "20") else 1.0))
    assert (report["verdict"], report["failed"]) == ("repeat", ["column_pct"])


@pytest.mark.parametrize("design", [STAR, EL406])
def test_a_reader_row_that_reads_0_is_the_reader_s(design):
    report = dye.score(design, *reads(design, reader=lambda p: 0.0 if p[0] in "IJ" else 1.0))
    assert (report["verdict"], report["part"]) in (("person", "reader"), ("repeat", ""))


def test_the_worst_part_is_named_if_all_8_are_off():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: (0.8 if e == 5 else 0.88) * uL))
    assert "all 8 channels are off, most of all channel 5: -20% at " in report["why"]


def test_half_of_everything_is_not_almost_nothing():
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.5 * uL))
    assert "almost nothing" not in report["why"] and "more than 25% off" in report["why"]


@pytest.mark.parametrize("design, uL, by, verdict", [
    (STAR, 20.0, 0.034, "pass"), (STAR, 20.0, 0.043, "person"),
    (EL406, 40.0, 0.044, "pass"), (EL406, 40.0, 0.053, "person")])
def test_a_cv_just_over_its_limit_fails(design, uL, by, verdict):
    from loop.plates import column_of, element_of

    def edit(od):
        columns = [c for c, v in dye.handler_columns(design).items() if v == uL]
        for n, name in enumerate(w for w in od if element_of(w) == 2 and column_of(w) in columns):
            od[name] = 0.05 + (od[name] - 0.05) * (1 + (by if n % 2 else -by))

    report = dye.score(design, *reads(design, edit=edit))
    cell = report["elements"][1]["volumes"][f"{uL:g}"]
    assert 0.8 < cell["cv_pct"] / design.limits[uL][1] < 1.2 and cell["ok"] == (verdict == "pass")
    assert report["verdict"] == verdict


def test_reads_apart_is_the_difference_between_2_reads_of_a_well():
    import random
    chance = random.Random(3)  # 1% noise in each read, so they differ by 1.41%
    first, second = ([x * chance.gauss(1, 0.01) for x in read] for read in reads(STAR))
    apart = dye.score(STAR, first, second)["plate"]["reads_apart_pct"]
    assert apart == pytest.approx(1.41, rel=0.15)


def scaled(od, chosen, factor):
    """The dye in the chosen wells, times a factor."""
    for name in od:
        if chosen(name):
            od[name] = 0.05 + (od[name] - 0.05) * factor


@pytest.mark.parametrize("design", [STAR, EL406])
@pytest.mark.parametrize("factor", [0.9, 0.8, 1.1])
def test_a_reader_that_is_off_in_1_block_is_the_reader(design, factor):
    """Rows C to H in columns 2 to 11: less than half of every row and column it touches."""
    report = dye.score(design, *reads(design, reader=lambda p: factor if (
        3 <= row_of(p) <= 8 and 2 <= column_of(p) <= 11) else 1.0))
    assert (report["verdict"], report["part"]) == ("person", "reader")


@pytest.mark.parametrize("design", [STAR, EL406])
def test_3_bad_parts_in_1_column_are_named_and_not_taken_for_all_8(design):
    report = dye.score(design, *reads(design, edit=lambda od: scaled(
        od, lambda name: column_of(name) == 14 and element_of(name) in (2, 5, 7), 0.5)))
    assert (report["verdict"], report["numbers"]) == ("person", [2, 5, 7])


@pytest.mark.parametrize("design", [STAR, EL406])
@pytest.mark.parametrize("column", [2, 23])
def test_a_column_whose_mirrored_column_is_fine_cannot_be_the_reader(design, column):
    """All 8 give 10% too little in 1 column only, as after a poor prime. Read in both places,
    a reader would have moved the mirrored column too."""
    report = dye.score(design, *reads(design, edit=lambda od: scaled(
        od, lambda name: column_of(name) == column, 0.9)))
    assert (report["verdict"], report["failed"]) == ("repeat", ["column_pct"])
    assert report["reader"]["column_alone"] and f"column {column} is" in report["why"]


@pytest.mark.parametrize("design", [STAR, EL406])
@pytest.mark.parametrize("others, alone", [
    ({}, True), ({23: 0.98}, True), ({23: 0.972}, False), ({5: 0.9}, False), ({6: 0.95}, False)],
    ids=["alone", "mirror 2% off", "mirror 2.8% off", "another column", "another column 5% off"])
def test_a_column_is_alone_only_if_nothing_else_stands_out_and_its_mirror_hardly_moves(
        design, others, alone):
    """Column 2 gives 10% too little. A reader would move its mirrored column 23 too, by as much,
    and a reader error over a part of several columns moves the middle of each volume."""
    def edit(od):
        for column, factor in {2: 0.9, **others}.items():
            scaled(od, lambda name: column_of(name) == column, factor)

    report = dye.score(design, *reads(design, edit=edit))
    assert (report["failed"], report["reader"]["column"]) == (["column_pct"], 2)
    assert report["reader"]["column_alone"] is alone


def test_tubes_that_scatter_do_not_move_the_shared_line():
    """6 tubes give half now and then. Their CVs set them apart, so the 2 good ones are left
    alone, and nothing says that 1 plate cannot tell them apart."""
    report = dye.score(EL406, *reads(EL406, edit=lambda od: scaled(
        od, lambda name: element_of(name) <= 6 and column_of(name) not in dye.HAND_COLUMNS
        and (row_of(name) + column_of(name)) % 5 == 0, 0.5)))
    assert (report["verdict"], report["numbers"]) == ("person", [1, 2, 3, 4, 5, 6])
    assert "cannot show which" not in report["why"]


def test_tubes_that_are_25_percent_off_only_with_the_pump_are_corrected_with_it():
    """The pump gives 23.5% too little. 3 tubes are beyond 25% only because of it, and the shared
    correction brings all 8 inside their limits."""
    share = {2: 0.745, 5: 0.748, 7: 0.747}
    report = dye.score(EL406, *reads(EL406, lambda e, uL: share.get(e, 0.765) * uL))
    assert report["verdict"] == "correct" and report["numbers"] == list(ELEMENTS)


def test_stocks_that_all_read_off_alike_point_to_the_standard_solution():
    """Only 1 of them is beyond 20%, but they are all off by about as much."""
    strength = {1: 1.20, 2: 1.16, 3: 1.23}
    report = dye.score(STAR, *reads(STAR, strength=lambda stock: strength[stock]))
    assert report["failed"] == ["stock_off_pct"]
    assert "the standard solution, or every stock, has to be made again" in report["why"]


def test_a_large_speck_is_named_and_not_called_too_far_off():
    def edit(od):
        od["L18"] += 3.0

    report = dye.score(EL406, *reads(EL406, edit=edit))
    assert (report["verdict"], report["numbers"]) == ("person", [6])
    assert "but only because of well L18" in report["why"] and "25%" not in report["why"]


def test_a_channel_too_far_off_is_told_so_even_with_an_odd_well():
    """Channel 3 gives 60%, and 1 of its wells half of that. Without that well it is still more
    than 25% off, so the well is not the reason."""
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.6 * uL if e == 3 else uL,
                                    edit=lambda od: scaled(od, lambda name: name == "E4", 0.5)))
    assert (report["verdict"], report["numbers"]) == ("person", [3])
    assert "more than 25% off" in report["why"] and "only because" not in report["why"]


def test_an_odd_well_is_named_if_without_it_the_pump_could_be_corrected():
    """The pump gives 76.5%, tube 3 74%, and 1 of its wells half of that. Only that well puts the
    tube beyond 25%. Without it, all 8 could share 1 correction."""
    report = dye.score(EL406, *reads(EL406, lambda e, uL: (0.74 if e == 3 else 0.765) * uL,
                                     edit=lambda od: scaled(od, lambda name: name == "E4", 0.5)))
    assert (report["verdict"], report["numbers"]) == ("person", [3])
    assert "but only because of well E4" in report["why"]


def test_an_odd_well_at_another_volume_is_named_after_a_correction():
    """Channel 3 was corrected by the check, then lost 0.1 uL per dispense: still inside its
    limits, but 27% off at 2 uL counting its correction. 1 well at 5 uL keeps 40% of its dye."""
    first = dye.score(STAR, *reads(STAR, lambda e, uL: 0.79 * uL - 0.07 if e == 3 else uL))
    assert (first["verdict"], first["numbers"]) == ("correct", [3])
    asked = {v: [dye.ask_for(first["correction"], e, v) for e in ELEMENTS] for v in STAR.volumes}

    def now(e, uL):
        return 0.79 * asked[uL][e - 1] - 0.17 if e == 3 else asked[uL][e - 1]

    assert dye.score(STAR, *reads(STAR, now), asked)["verdict"] == "pass"
    report = dye.score(STAR, *reads(STAR, now, edit=lambda od: scaled(
        od, lambda name: name == "F16", 0.4)), asked)
    assert (report["verdict"], report["numbers"]) == ("person", [3])
    assert "only because of well F16" in report["why"] and "25%" not in report["why"]


def test_an_odd_well_at_another_volume_is_named_if_the_pump_could_be_corrected():
    """The pump gives 76%, tube 5 70.8% at 40 uL. 1 of its wells at 20 uL keeps 10% of its dye.
    Without that well, all 8 could share 1 correction."""
    def pump(e, uL):
        return (0.708 if e == 5 and uL == 40 else 0.76) * uL

    assert dye.score(EL406, *reads(EL406, pump))["verdict"] == "correct"
    report = dye.score(EL406, *reads(EL406, pump, edit=lambda od: scaled(
        od, lambda name: name == "J8", 0.1)))
    assert (report["verdict"], report["numbers"]) == ("person", [5])
    assert "only because of well J8" in report["why"] and "25%" not in report["why"]


def test_every_odd_well_that_puts_a_part_too_far_off_is_named():
    """Channel 7 gives 79%, and 1 of its wells at 2 uL and 1 at 20 uL a fifth of that."""
    report = dye.score(STAR, *reads(STAR, lambda e, uL: 0.79 * uL if e == 7 else uL,
                                    edit=lambda od: scaled(od, lambda name: name in ("M2", "M4"),
                                                           0.2)))
    assert (report["verdict"], report["numbers"]) == ("person", [7])
    assert "at 2 uL and " in report["why"]
    assert "wells M2 and M4: look at them first" in report["why"]


@pytest.mark.parametrize("design, share, speck", [
    (STAR, lambda e, uL: (0.9 if e == 6 else 0.7) * uL, ("L2", 8.0)),
    (EL406, lambda e, uL: (0.894 if e == 6 else 0.745) * uL, ("L8", 7.0))], ids=["star", "el406"])
def test_all_8_are_not_named_after_the_part_that_only_has_an_odd_well(design, share, speck):
    """7 of them are more than 25% off. Part 6 would be fine for a correction but for 1 speck,
    so it is not the one that needs service most of all."""
    well, factor = speck
    report = dye.score(design, *reads(design, share, edit=lambda od: scaled(
        od, lambda name: name == well, factor)))
    assert report["numbers"] == list(ELEMENTS)
    assert f"most of all {design.element} 6" not in report["why"]
    assert "more than 25% off" in report["why"]


def test_stock_wells_that_scatter_say_nothing_about_the_stock():
    """2 of the 6 wells of stock 1 were left empty by hand. The stock may be fine."""
    empty = [w["well"] for w in dye.hand_wells(STAR) if w["stock"] == 1][:2]
    report = dye.score(STAR, *reads(STAR, edit=lambda od: od.update({w: 0.05 for w in empty})))
    assert report["verdict"] == "repeat" and "stock_cv_pct" in report["failed"]
    assert "pipetted again" in report["why"] and "made again" not in report["why"]


@pytest.mark.parametrize("plate", [
    lambda: ([0.5] * 384, [0.5] * 384), lambda: reads(STAR)[::-1]], ids=["flat", "swapped"])
def test_standards_that_do_not_rise_are_not_given_a_number(plate):
    report = dye.score(STAR, *plate())
    assert "the standards do not rise with the dye" in report["why"]
    assert str(int(dye.OFF_SCALE)) not in report["why"]
