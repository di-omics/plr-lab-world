"""The committed results are what the code gives, and README.md shows those tables."""
from pathlib import Path

import pytest

from loop import study
from loop.agent import ROUNDS


def same(new, old):
    assert new.keys() == old.keys()
    for key, value in new.items():
        if isinstance(value, float):
            assert float(old[key]) == pytest.approx(value, abs=0.002), key
        else:
            assert old[key] == str(value), key


@pytest.mark.parametrize("row", study.CHECK_ROWS)
def test_committed_checks_can_be_made_again(row):
    old = [r for r in study.read("checks.csv") if r["row"] == row]
    assert [int(r["seed"]) for r in old] == list(range(study.CHECKS))
    for seed in (0, 5, 150):
        same(study.check_once((row, seed)), old[seed])


@pytest.mark.parametrize("handler", ["star", "el406"])
@pytest.mark.parametrize("row", study.BLIND_ROWS)
def test_committed_blind_spots_can_be_made_again(row, handler):
    old = [r for r in study.read("blind_spots.csv") if (r["row"], r["handler"]) == (row, handler)]
    assert [int(r["seed"]) for r in old] == list(range(study.CHECKS))
    for seed in (0, 5, 150):
        same(study.blind_once((row, handler, seed)), old[seed])


@pytest.mark.parametrize("row", study.CAMPAIGN_ROWS)
def test_committed_campaigns_can_be_made_again(row):
    for arm in study.ARMS:
        old = study.campaigns(row, arm)
        assert [int(r["seed"]) for r in old] == list(range(study.CAMPAIGNS))
        same(study.campaign_once((row, 3, arm)), old[3])


def test_the_readme_shows_the_tables():
    text = (Path(study.__file__).parent / "README.md").read_text()
    for table in study.TABLES.values():
        assert "\n".join(table()) in text


def test_the_simpler_checks_see_what_they_should():
    """Each one is right where it should be, so neither is a straw man, and wrong somewhere."""
    rows = study.read("checks.csv")

    def right(check, *names):
        return [sum(int(r[check]) for r in rows if r["row"] == name) for name in names]

    handler_faults = [n for n, (_, _, fault, _) in study.CHECK_ROWS.items() if fault]
    nothing_or_dye = ["star_healthy", "star_dye", "el406_healthy", "el406_dye"]
    assert min(right("one_volume", *handler_faults)) >= 199
    assert min(right("one_volume", *nothing_or_dye)) >= 190  # a weak dye does not fool it
    assert min(right("relative", "star_low", "star_high", "star_empty", "el406_low",
                     "el406_empty", *nothing_or_dye)) == 200
    assert max(right("relative", "star_head_low", "el406_pump")) <= 2  # all 8 off alike
    assert max(right("one_volume", "el406_reader", "el406_mirror")) == 0
    assert min(right("this_check", *handler_faults)) >= 199
    assert min(right("this_check", *study.CHECK_ROWS)) >= 190
    assert min(right("this_check", *(name for name, (_, what, *_) in study.CHECK_ROWS.items()
                                     if what.startswith("reader")))) == 200
    assert ROUNDS == 3
