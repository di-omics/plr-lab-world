"""The dye check for a real plate: the layout a person follows and the reads they bring back."""
import csv
import io
import random
import re

import pytest
from pylabrobot.resources.cellvis.plates import cellvis_384_wellplate_120uL_Fb

from loop import bench, dye, score
from loop.bench import od_per_nmol
from loop.plates import ELEMENTS, column_of, row_of
from loop.test_dye import reads, scattered, uneven


def save(path, values):
    path.write_text("\n".join(",".join(f"{v:.4f}" for v in values[i:i + 24])
                              for i in range(0, 384, 24)) + "\n")
    return str(path)


def run(monkeypatch, capsys, *args):
    """(exit code, what was printed)."""
    monkeypatch.setattr("sys.argv", ["score", *args])
    try:
        score.main()
        code = 0
    except SystemExit as e:
        code = e.code
    return code, capsys.readouterr().out


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_the_layout_covers_the_plate_and_can_really_be_pipetted(name, monkeypatch, capsys):
    design = dye.DESIGNS[name]
    rows = list(csv.DictReader(io.StringIO(run(monkeypatch, capsys, name, "--layout")[1])))
    assert len({r["well"] for r in rows}) == 384
    assert sum(r["by"] == "hand" for r in rows) == 48
    for w in dye.hand_wells(design):
        if w["stock"]:  # a stock can be diluted, never concentrated
            assert w["nmol"] / w["uL"] <= design.stocks[w["stock"] - 1] + 1e-12
        assert w["nmol"] in (0, *dye.LEVELS)


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_every_line_of_the_layout_says_what_the_check_expects(name, monkeypatch, capsys):
    """A person follows it on a real plate, so each one is worked out again here."""
    design = dye.DESIGNS[name]
    by_hand = {w["well"]: w for w in dye.hand_wells(design)}
    columns, stock_of = dye.handler_columns(design), dict(zip(design.volumes, design.stock_of))
    for row in csv.DictReader(io.StringIO(run(monkeypatch, capsys, name, "--layout")[1])):
        place, what = row["well"], row["what"]
        if place in by_hand:
            w = by_hand[place]
            uM, start = 1000 * w["nmol"] / w["uL"], f"{design.hand_uL:g} uL of "
            assert row["by"] == "hand" and what.startswith(start)
            if w["stock"]:
                whole = 1000 * design.stocks[w["stock"] - 1] == pytest.approx(uM)
                assert what == f"{start}stock {w['stock']}, " + (
                    "as it is" if whole else f"diluted by hand to {uM:.3g} uM")
            else:
                assert what == start + (f"standard solution at {uM:.3g} uM" if w["nmol"] else
                                        "diluent (blank)")
        else:
            uL = columns[column_of(place)]
            assert row["by"] == f"{design.element} {(row_of(place) + 1) // 2}"
            assert what == f"{uL:g} uL of stock {stock_of[uL]}"


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_the_recipe_counts_the_hand_wells_of_each_stock(name, monkeypatch, capsys):
    design, said = dye.DESIGNS[name], run(monkeypatch, capsys, name, "--recipe")[1]
    for n in range(1, len(design.stocks) + 1):
        wells = sum(w["stock"] == n for w in dye.hand_wells(design))
        after = said.partition(f"Stock {n}: ")[2].partition("By hand: ")[2]
        assert after.startswith(f"{wells} wells of {design.hand_uL:g} uL "), after[:80]


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_stock_wells_and_handler_wells_end_up_alike(name):
    """Close in depth, so the surface and the taper hardly matter, and close in concentration."""
    design = dye.DESIGNS[name]
    by_hand = design.hand_uL + design.diluent_uL
    for uL, stock in zip(design.volumes, design.stock_of):
        by_handler = uL + design.diluent_uL
        assert 50 <= min(by_hand, by_handler) and max(by_hand, by_handler) <= 90
        assert od_per_nmol(by_handler) == pytest.approx(od_per_nmol(by_hand), rel=0.01)
        ratio = uL * design.stocks[stock - 1] / by_handler * by_hand / dye.TARGET_NMOL
        assert 0.7 < ratio < 1.4


def test_why_every_well_gets_diluent():
    """Without it, a perfect dispenser would look 3% low at 20 uL."""
    assert od_per_nmol(20) / od_per_nmol(30) < 0.975


def test_the_wells_have_the_shape_of_the_plate():
    plate = cellvis_384_wellplate_120uL_Fb(name="plate").get_well("A1")
    assert bench.OPENING_MM == plate.get_size_x() == plate.get_size_y()
    assert bench.DEPTH_MM == pytest.approx(plate.get_size_z() - plate.material_z_thickness)


@pytest.mark.parametrize("name, says", [
    ("star", ["500 uM (240 ug/mL)", "50 uM (24 ug/mL)", "12.5, 25, 37.5, 50, 75, 100 uM",
              "dilute it 1 in 10", "takes 280 uL", "2 wells per channel", "fresh tips",
              "check it first (el406), and prime it with diluent", "1 shared trough",
              "refill its source wells", "about 1 in 3 good STARlets"]),
    ("el406", ["33.3 uM (16 ug/mL)", "8.33, 16.7, 25, 33.3, 50, 66.7 uM",
               "(10.1 mL for all 8). Add up to 25% more", "what priming takes",
               "Prime the tubes with diluent first", "prime every tube until",
               "soak into some soft tubing", "dye from 1 tube at a time"])])
def test_the_recipe_says_what_to_make_and_what_to_look_out_for(name, says, monkeypatch, capsys):
    said = run(monkeypatch, capsys, name, "--recipe")[1]
    for text in says + ["50 uL of diluent", "half a turn", "do not turn the second one back",
                        "same stock tubes", "will carry cells", "by weight", "no header",
                        "path length correction and blank correction off", "every well got it",
                        "within about 1%"]:
        assert text in said, text


def test_why_path_length_correction_has_to_be_off():
    """It turns amounts into concentrations, so a perfect handler fails, because its wells end
    at different volumes."""
    star = dye.DESIGNS["star"]
    uL = {c: v + star.diluent_uL for c, v in dye.handler_columns(star).items()}
    shallow = {name: 70 / uL.get(column_of(name), 70) for name in dye.ALL_WELLS}

    def edit(od):
        od.update({name: 0.05 + (value - 0.05) * shallow[name] for name, value in od.items()})

    assert dye.score(star, *reads(star))["verdict"] == "pass"
    assert dye.score(star, *reads(star, edit=edit))["verdict"] == "person"


def files(tmp_path, first, second):
    return save(tmp_path / "first.csv", first), save(tmp_path / "second.csv", second)


def test_a_good_plate_passes_and_a_weak_channel_is_named(tmp_path, monkeypatch, capsys):
    star = dye.DESIGNS["star"]
    code, said = run(monkeypatch, capsys, "star", *files(tmp_path, *reads(star)))
    assert code == 0 and said.startswith("PASS") and "stock 1 100%, stock 2 100%" in said
    weak = files(tmp_path, *reads(star, lambda e, uL: 0.8 * uL if e == 6 else uL))
    code, said = run(monkeypatch, capsys, "star", *weak)
    assert code == 1 and said.startswith("NEEDS CORRECTION: channel 6")
    assert "channel 6: 2.50 for 2 uL, 6.25 for 5 uL, 25.00 for 20 uL" in said
    assert said.count("channel 6: ") == 2 and "channel 5: " not in said  # only what is off
    assert "say so with --asked" in said and "service: " not in said
    marked = [line.split()[0] for line in said.splitlines() if line.endswith("<- outside")]
    assert marked == ["6"]


@pytest.mark.parametrize("name, share, edit, service", [
    ("star", {3: 0.4} | {e: 0.88 for e in ELEMENTS if e != 3}, None, "channel 3"),
    ("star", {7: 0.7}, scattered(2), "channels 2 and 7"),
    ("el406", {4: 0.7} | {e: 0.9 for e in ELEMENTS if e != 4}, None, "tube 4"),
    ("el406", dict.fromkeys(range(1, 6), 0.9), None, "all 8 tubes"),
    ("el406", dict.fromkeys(ELEMENTS, 0.0), None, "all 8 tubes")])
def test_the_parts_to_service_have_a_line_of_their_own(
        name, share, edit, service, tmp_path, monkeypatch, capsys):
    plate = reads(dye.DESIGNS[name], lambda e, uL: share.get(e, 1.0) * uL,
                  **({"edit": edit} if edit else {}))
    code, said = run(monkeypatch, capsys, name, *files(tmp_path, *plate))
    assert code == 1 and said.startswith("NEEDS A PERSON: ")
    assert said.splitlines()[1] == f"service: {service}"


def test_a_reader_that_is_off_is_what_needs_service(tmp_path, monkeypatch, capsys):
    plate = reads(dye.DESIGNS["star"], reader=lambda p: 0.9 if row_of(p) in (9, 10) else 1.0)
    said = run(monkeypatch, capsys, "star", *files(tmp_path, *plate))[1]
    assert "\nservice: the reader\n" in said and "channel" not in said


def test_the_next_correction_counts_from_what_was_asked(tmp_path, monkeypatch, capsys):
    """Channel 6 was asked for 2.2, 5.5 and 22 uL, and now delivers 80% of that."""
    was = {2.0: 2.2, 5.0: 5.5, 20.0: 22.0}
    plate = files(tmp_path, *reads(
        dye.DESIGNS["star"], lambda e, uL: 0.8 * was[uL] if e == 6 else uL))
    told = run(monkeypatch, capsys, "star", *plate, "--asked", "6=2.2,5.5,22")[1]
    assert "channel 6: 2.50 for 2 uL, 6.25 for 5 uL, 25.00 for 20 uL" in told
    assert "the volumes given with --asked" in told and "say so" not in told
    untold = run(monkeypatch, capsys, "star", *plate)[1]
    assert "channel 6: 2.27 for 2 uL" in untold and "or these numbers are wrong" in untold


def test_the_el406_is_asked_for_whole_uL(tmp_path, monkeypatch, capsys):
    plate = files(tmp_path, *reads(dye.DESIGNS["el406"], lambda e, uL: 0.92 * uL))
    code, said = run(monkeypatch, capsys, "el406", *plate)
    assert code == 1 and "whole uL" in said and "1 uL cassette" in said
    assert "tube 1 to 8: 22 for 20 uL (21.74), 33 for 30 uL (32.61), 43 for 40 uL (43.48)" in said


def test_all_8_tubes_were_asked_for_something_else(tmp_path, monkeypatch, capsys):
    """They were asked for 22, 33 and 44 uL, and deliver 80% of that."""
    was = {20.0: 22.0, 30.0: 33.0, 40.0: 44.0}
    plate = files(tmp_path, *reads(dye.DESIGNS["el406"], lambda e, uL: 0.8 * was[uL]))
    said = run(monkeypatch, capsys, "el406", *plate, "--asked", "all=22,33,44")[1]
    assert "25 for 20 uL (25.00), 38 for 30 uL (37.50), 50 for 40 uL (50.00)" in said


@pytest.mark.parametrize("name, asked", [
    *(("star", text) for text in ("9=2,5,20", "6=2,5", "6", "six=2,5,20", "6=2,5,200",
                                  "all=0,5,20", "6=2,5,nan", "6=3,3,3", "6=20,5,2")),
    *(("el406", text) for text in ("all=22.5,33,44", "4=22,33,44", "all=22,22,44",
                                   "all=22,33"))])
def test_volumes_that_make_no_sense_are_refused(name, asked, tmp_path, monkeypatch, capsys):
    plate = files(tmp_path, *reads(dye.DESIGNS[name]))
    code, _ = run(monkeypatch, capsys, name, *plate, "--asked", asked)
    example = {"star": "all=2,5,20", "el406": "all=20,30,40"}[name]
    assert f"the smallest first, for example {example}" in str(code)


@pytest.mark.parametrize("name, other", [("star", "el406"), ("el406", "star")])
@pytest.mark.parametrize("share", [{}, {6: 0.8}, {6: 0.5}])
def test_a_plate_scored_with_the_wrong_layout_gets_a_hint(
        name, other, share, tmp_path, monkeypatch, capsys):
    plate = files(tmp_path, *reads(dye.DESIGNS[name], lambda e, uL: share.get(e, 1.0) * uL))
    assert f"Is this the {name} layout?" in run(monkeypatch, capsys, other, *plate)[1]
    assert "layout?" not in run(monkeypatch, capsys, name, *plate)[1]


@pytest.mark.parametrize("name", dye.DESIGNS)
@pytest.mark.parametrize("share", [0.0, 0.5, 0.7, 0.88, 1.12, 1.5])
def test_a_handler_that_is_off_everywhere_gets_no_wrong_hint(
        name, share, tmp_path, monkeypatch, capsys):
    plate = files(tmp_path, *reads(dye.DESIGNS[name], lambda e, uL: share * uL))
    said = run(monkeypatch, capsys, name, *plate)[1]
    assert "layout?" not in said and "check the files" not in said


def test_reads_of_2_plates_get_no_verdict_on_the_handler(tmp_path, monkeypatch, capsys):
    plates = [reads(dye.DESIGNS["star"], edit=uneven(seed)) for seed in (1, 2)]
    said = run(monkeypatch, capsys, "star", *files(tmp_path, plates[0][0], plates[1][1]))[1]
    assert said.startswith("REPEAT THE PLATE") and "not of the same plate" in said
    assert "check that these are 2 reads of the same plate" in said and "channel" not in said


def test_the_strength_of_every_stock_is_shown_when_1_has_to_be_made_again(
        tmp_path, monkeypatch, capsys):
    plate = reads(dye.DESIGNS["star"], strength=lambda n: {1: 0.7, 2: 0.0}.get(n, 1.0))
    said = run(monkeypatch, capsys, "star", *files(tmp_path, *plate))[1]
    assert "stock 1 70%, stock 2 0%, stock 3 100%" in said and "-0%" not in said


def test_a_file_with_a_byte_order_mark_can_be_read(tmp_path, monkeypatch, capsys):
    """As Excel writes it when asked for CSV UTF-8."""
    plate = files(tmp_path, *reads(dye.DESIGNS["star"]))
    for name in plate:
        with open(name, encoding="utf-8") as fh:
            text = fh.read()
        with open(name, "w", encoding="utf-8-sig") as fh:
            fh.write(text)
    assert run(monkeypatch, capsys, "star", *plate)[0] == 0


@pytest.mark.parametrize("name", dye.DESIGNS)
@pytest.mark.parametrize("mix_up, says", [
    (lambda a, b: (b, a), "wrong order"),
    (lambda a, b: (a, b[::-1]), "turned back, or the plate was never turned"),
    (lambda a, b: (a[::-1], b), "before the first read too"),
    (lambda a, b: (a, a), "the same read twice")])
def test_mixed_up_reads_get_a_hint_and_no_verdict_on_the_handler(
        name, mix_up, says, tmp_path, monkeypatch, capsys):
    plate = reads(dye.DESIGNS[name], lambda e, uL: 0.8 * uL if e == 6 else uL,
                  noise=random.Random(1))
    code, said = run(monkeypatch, capsys, name, *files(tmp_path, *mix_up(*plate)))
    assert code == 1 and said.startswith("REPEAT THE PLATE")
    assert says in said and "tube" not in said and "channel" not in said


def test_a_bad_plate_gets_no_wrong_hint(tmp_path, monkeypatch, capsys):
    def spoil(od):
        for w in dye.hand_wells(dye.DESIGNS["star"]):
            if w["nmol"] == 0.5:
                od[w["well"]] *= 1.3

    plate = files(tmp_path, *reads(dye.DESIGNS["star"], edit=spoil))
    said = run(monkeypatch, capsys, "star", *plate)[1]
    assert said.startswith("REPEAT THE PLATE") and "check that these are 2 reads" in said
    plate = files(tmp_path, *reads(dye.DESIGNS["star"], strength=lambda stock: 1.4))
    said = run(monkeypatch, capsys, "star", *plate)[1]
    assert "has to be made again" in said and "check the files" not in said


def test_a_file_that_is_not_there_is_1_line(tmp_path, monkeypatch, capsys):
    code, _ = run(monkeypatch, capsys, "star", str(tmp_path / "a.csv"), str(tmp_path / "b.csv"))
    assert "a.csv: cannot be read" in str(code)


@pytest.mark.parametrize("text", ["", "1,2\n3,4\n", "x," * 23 + "x\n", "\n".join(
    [",".join(["nan"] * 24)] * 16), "\n".join([",".join(["45000"] * 24)] * 16)])
def test_a_file_that_is_not_a_read_is_refused(tmp_path, monkeypatch, capsys, text):
    path = tmp_path / "bad.csv"
    path.write_text(text)
    code, _ = run(monkeypatch, capsys, "star", str(path), str(path))
    assert str(path) in str(code)


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_the_table_shows_every_number_in_its_place(name, tmp_path, monkeypatch, capsys):
    design = dye.DESIGNS[name]
    plate = reads(design, lambda e, uL: (0.5 + 0.05 * e) * uL, edit=scattered(2))
    said = run(monkeypatch, capsys, name, *files(tmp_path, *plate))[1]
    rows = {int(line[0]): re.findall(r"([+-][\d.]+)%, CV +([\d.]+)%", line)
            for line in said.splitlines() if re.match(r"\d  ", line)}
    for e in dye.score(design, *plate)["elements"]:
        assert rows[e["element"]] == [(f"{v['error_pct']:+.1f}", f"{v['cv_pct']:.1f}")
                                      for v in e["volumes"].values()]
    limits = re.findall(r"\+/- *(\d+)%, CV +(\d+)%", said.partition("\nlimits")[2])
    assert limits == [(str(error), str(cv)) for error, cv in design.limits.values()]


def test_asked_all_counts_for_every_tube(tmp_path, monkeypatch, capsys):
    was = {20.0: 25.0, 30.0: 38.0, 40.0: 50.0}
    plate = files(tmp_path, *reads(dye.DESIGNS["el406"], lambda e, uL: 0.72 * was[uL]))
    said = run(monkeypatch, capsys, "el406", *plate, "--asked", "all=25,38,50")[1]
    assert "\nservice: all 8 tubes\n" in said and "counting its earlier correction" in said


def test_a_plate_the_wrong_way_round_is_refused(tmp_path, monkeypatch, capsys):
    first, _ = reads(dye.DESIGNS["star"])
    path = tmp_path / "turned.csv"
    path.write_text("\n".join(",".join(f"{x:.4f}" for x in first[c::24]) for c in range(24)))
    assert "expected 16 rows of 24 numbers" in str(run(monkeypatch, capsys, "star", str(path),
                                                       str(path))[0])


@pytest.mark.parametrize("name", dye.DESIGNS)
def test_path_length_correction_left_on_gets_no_wrong_layout_hint(
        name, tmp_path, monkeypatch, capsys):
    """It puts all 8 outside their limits in either layout, so neither fits better."""
    design = dye.DESIGNS[name]
    hand = design.hand_uL + design.diluent_uL
    uL = {c: v + design.diluent_uL for c, v in dye.handler_columns(design).items()}
    deep = {n: hand / uL.get(column_of(n), hand) for n in dye.ALL_WELLS}

    def edit(od):
        od.update({n: 0.05 + (value - 0.05) * deep[n] for n, value in od.items()})

    said = run(monkeypatch, capsys, name, *files(tmp_path, *reads(design, edit=edit)))[1]
    assert "layout?" not in said and "path length correction was off" in said


def test_the_table_keeps_its_columns_for_a_large_cv(tmp_path, monkeypatch, capsys):
    def speck(od):
        od["E4"] += 6.0

    plate = files(tmp_path, *reads(dye.DESIGNS["star"], edit=speck))
    said = run(monkeypatch, capsys, "star", *plate)[1]
    rows = [line.removesuffix("  <- outside") for line in said.splitlines()
            if re.match(r"\d  ", line)]
    limits = next(line for line in said.splitlines() if line.startswith("limits"))
    assert len(rows) == 8 and {len(row) for row in rows} == {len(limits)}
    assert re.search(r"CV +[1-9]\d\d%", said) and "-0.0%" not in said


def test_reads_that_look_blank_corrected_get_a_hint(tmp_path, monkeypatch, capsys):
    """After half a turn, other wells sit where the reader expects the blanks."""
    first, second = reads(dye.DESIGNS["star"])
    code = run(monkeypatch, capsys, "star", *files(tmp_path, first, [x - 1.2 for x in second]))[0]
    assert "Was blank correction on? Turn it off and save the raw absorbance" in str(code)


def test_the_table_gives_no_cv_for_a_channel_that_gives_nothing(tmp_path, monkeypatch, capsys):
    plate = reads(dye.DESIGNS["star"], lambda e, uL: 0.0 if e == 3 else uL)
    said = run(monkeypatch, capsys, "star", *files(tmp_path, *plate))[1]
    row = next(line for line in said.splitlines() if line.startswith("3 "))
    assert row.count("CV    - ") == 3 and str(int(dye.OFF_SCALE)) not in said


def test_a_file_that_csv_cannot_read_is_refused(tmp_path, monkeypatch, capsys):
    path = tmp_path / "long.csv"
    path.write_text("1" * 200_000)
    assert "cannot be read" in str(run(monkeypatch, capsys, "star", str(path), str(path))[0])
