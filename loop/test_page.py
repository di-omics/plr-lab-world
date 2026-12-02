"""loop.html is what the builder makes from the recording and the study, and nothing else."""
import json

import pytest

from loop import dye, page, score
from loop.harness import Held, Refusal, digest
from loop.record import load


def test_the_committed_page_is_up_to_date():
    assert (page.ROOT / "loop.html").read_text() == page.build()


def test_the_page_fetches_nothing():
    text = page.build()
    for word in ("http-equiv", "<link", "<img", "@import", "fetch(", "src=", "innerHTML"):
        assert word not in text, word


PICKS = list(range(1, 11))


def shown(it, folder):
    """What the page would show of this run, request by request."""
    it.harness.record.close()
    return page.data(folder)["requests"]


def test_the_page_can_show_a_refusal_and_a_hold(lab, tmp_path):
    it = lab(folder=tmp_path)
    with pytest.raises(Refusal):
        it.do("run_round", PICKS)
    it.bend["star.transfer"] = ConnectionError("gone")
    with pytest.raises(Held):
        it.do("run_dye_check", "star")
    refused, held = shown(it, tmp_path)
    assert refused["answer"].startswith("Refused: the EL406 has no certificate")
    assert refused["no_map"] == "This request used no plate." and not refused["steps"]
    assert held["answer"].startswith("Hold: STAR.transfer: no answer was read")
    assert "never judged" in held["no_map"] and "map" not in held


def test_the_page_says_why_a_round_was_set_aside(lab, tmp_path):
    it = lab([{"part": "el406", "number": 5, "gain": -0.2, "after_plates": 1}], folder=tmp_path)
    it.qualify()
    for _ in range(2):
        it.do("run_round", PICKS)
    good, bad = shown(it, tmp_path)[-2:]
    assert good["answer"].startswith("Z-prime 0.") and "stays open" in good["answer"]
    assert bad["answer"].startswith("The round is set aside: the controls in rows I-J are ")
    assert bad["map"]["kind"] == "assay"


def test_the_page_shows_a_service_and_what_it_set_aside(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.qualify()
    it.do("run_round", PICKS)
    it.do("ask_for_service", "star", 1, "in between")
    assert shown(it, tmp_path)[-1]["answer"] == (
        "STAR channel 1 serviced. ASSAY-01 is set aside: the STAR was serviced.")


@pytest.mark.parametrize("plate", ["dye", "assay"])
def test_the_page_can_show_a_plate_that_reads_the_same_everywhere(lab, tmp_path, plate):
    it = lab(folder=tmp_path)
    it.qualify()
    it.bend["reader.read_plate"] = lambda a: a | {"values": [0.5] * 384}
    if plate == "dye":
        it.do("run_dye_check", "el406")
    else:
        it.do("run_round", PICKS)
    last = shown(it, tmp_path)[-1]
    assert last["map"] is None and last["no_map"] == "This plate says too little to draw a map."


def test_the_page_can_show_a_run_that_died_before_its_first_answer(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.bend["mover.connect"] = SystemExit()
    with pytest.raises(SystemExit):
        it.do("run_dye_check", "el406")
    it.harness.record.close()
    path = tmp_path / "record.jsonl"  # cut after the first step was announced
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:2]) + "\n")
    assert [r["answer"] for r in page.data(tmp_path)["requests"]] == ["The record ends here."]


@pytest.mark.parametrize("step", ["person.connect_bottle", "el406.prime", "mover.move_plate"])
def test_the_page_knows_a_plate_was_used_before_its_first_dispense(lab, tmp_path, step):
    it = lab(folder=tmp_path)
    it.bend[step] = ConnectionError("gone")
    with pytest.raises(Held):
        it.do("run_dye_check", "el406")
    held = shown(it, tmp_path)[-1]
    assert held["no_map"] == "There is no map, because this plate was never judged."


def test_the_page_can_show_a_run_that_died_in_the_middle_of_a_check(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.do("run_dye_check", "el406")
    it.harness.record.close()
    path = tmp_path / "record.jsonl"
    path.write_text("\n".join(path.read_text().splitlines()[:14]) + "\n")
    assert [r["answer"] for r in page.data(tmp_path)["requests"]] == ["The record ends here."]


def test_the_raw_reads_in_the_sample_match_its_record():
    events, ok, why = load(page.SAMPLE / "record.jsonl")
    assert ok, why
    said = {e["step_op"].split()[0]: json.loads(e["evidence"])["reads_sha256"]
            for e in events if "reads_sha256" in e["evidence"]}
    files = {p.stem: p for p in (page.SAMPLE / "reads").iterdir()}
    assert files.keys() == said.keys() and len(files) == 9
    for name, path in files.items():
        assert digest(json.loads(path.read_text())) == said[name], name


def test_confirmed_in_the_sample_means_that_an_answer_was_read():
    events, _, _ = load(page.SAMPLE / "record.jsonl")
    confirmed = [e for e in events if e["attestation"] == "confirmed"]
    assert confirmed and all(json.loads(e["evidence"])["sent"] > 0 for e in confirmed)


def test_the_example_files_are_the_2_reads_of_dye_03():
    reads = json.loads((page.SAMPLE / "reads" / "DYE-03.json").read_text())
    for which in ("first", "second"):
        assert score.load(page.SAMPLE / f"DYE-03-{which}.csv") == reads[which]
    report = dye.score(dye.DESIGNS["star"], reads["first"], reads["second"])
    assert (reads["handler"], report["verdict"], report["numbers"]) == ("star", "correct", [6])


def test_the_numbers_in_the_main_readme_are_the_study_s():
    from loop import study

    def misjudged(row, arm):
        return sum(int(r["misjudged"]) > 0 for r in study.campaigns(row, arm) if r["nominated"])

    assert misjudged("channel_40", "z_prime") == misjudged("channel_40", "controls") == 100
    assert misjudged("channel_40", "") == 6
    assert {misjudged("healthy", arm) for arm in study.ARMS} == {6, 7}
    assert min(misjudged("reader_cells", arm) for arm in study.ARMS) >= 96  # it does not help
    kept = next(line for line in study.best_core_table() if "channel 40% low" in line)
    assert kept.endswith("| 1 of 15 | 1 of 15 | 14 of 15 |")
    errors = [float(r["error_3"]) for r in study.campaigns("channel_40", "z_prime")]
    assert round(sum(errors) / len(errors), 2) == -0.18
    text = " ".join((page.ROOT / "README.md").read_text().split())
    for said in ("100 of 100 simulated runs", "With the check it was 6 of 100",
                 "when nothing is wrong (6 to 7)", "0.18 pEC50", "in the 15 runs where",
                 "in 1 run without the check, and in 14 with it",
                 "cannot see a reader that is wrong only when it reads cells"):
        assert said in text, said


def test_every_claim_in_the_loop_readme_that_has_a_number_is_the_study_s():
    """The numbers that are not in a generated table."""
    from loop import study

    def mean(row, arm, key):
        values = [float(r[key]) for r in study.campaigns(row, arm) if r[key]]
        return sum(values) / len(values)

    assert round(mean("channel", "controls", "error_3"), 2) == -0.08
    assert round(mean("tube", "z_prime", "error_3"), 2) == -0.23
    plates = {row: round(mean(row, "", "dye_plates")) for row in study.CAMPAIGN_ROWS}
    assert plates == {row: 5 for row in plates} | {"healthy": 4, "late_tube": 7}
    for arm in ("z_prime", "controls"):  # the controls cannot see a channel, whatever its size
        for row in ("channel", "channel_40", "short"):
            assert [r["nominated"] for r in study.campaigns(row, arm)] == [
                r["nominated"] for r in study.campaigns(row, "z_prime")]
    checks = study.read("checks.csv")
    for row, (_, _, fault, _) in study.CHECK_ROWS.items():
        mine = [r for r in checks if r["row"] == row]
        right = {k: sum(int(r[k]) for r in mine) for k in ("one_volume", "this_check")}
        if fault:  # "finds the handler's faults about as well"
            assert right["one_volume"] >= 199 and right["this_check"] >= 199, row
        elif row.split("_")[1] in ("reader", "mirror", "rows", "columns", "edge", "block"):
            assert right["this_check"] == 200, row  # "does not blame the handler for these"
    blind = study.read("blind_spots.csv")

    def said(row, handler, what):
        return sum(study.outcome(r) == what for r in blind
                   if (r["row"], r["handler"]) == (row, handler))

    assert said("blocks_10%", "star", "service") == said("blocks_10%", "el406", "service") == 199
    assert (said("rare_short", "star", "pass"), said("rare_short", "el406", "pass")) == (62, 46)
    assert 55 <= said("hand_low_2%", "star", "correction") <= 75  # "about 1 in 3"
    assert min(said("hand_low_4%", handler, "correction") for handler in dye.DESIGNS) > 150
    text = " ".join((page.HERE / "README.md").read_text().split())
    for claim in ("199 of 200 good handlers of each kind", "about 1 in 3 good STARlets",
                  "passed 62 of 200 STARlet checks and 46 of 200 EL406 checks"):
        assert claim in text, claim


def test_the_page_learns_nothing_from_a_round_that_was_set_aside(lab, tmp_path):
    it = lab([{"part": "el406", "number": 5, "gain": -0.2, "after_plates": 1}], folder=tmp_path)
    it.qualify()
    for _ in range(2):  # the second one fails its own controls
        it.do("run_round", PICKS)
    good, bad = shown(it, tmp_path)[-2:]
    assert bad["map"]["cores"] == good["map"]["cores"]


def test_the_page_learns_nothing_from_a_round_that_a_service_set_aside(lab, tmp_path):
    it = lab(folder=tmp_path)
    it.qualify()
    it.do("run_round", PICKS)
    it.do("ask_for_service", "star", 1, "in between")
    it.qualify()
    it.do("run_round", PICKS)
    last = shown(it, tmp_path)[-1]
    alone = it.do("model")["cores"]  # the harness has left the first round out too
    assert last["map"]["cores"] == [[round(c["effect"], 2), round(c["sd"], 2)] for c in alone]
