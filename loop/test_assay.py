"""How the made-up cell assay judges a plate by its own controls."""
import statistics

import pytest

from loop import assay, library
from loop.plates import ALL_WELLS, element_of

SIDES = list(range(1, 11))


def plate(vehicle=lambda n: 100.0, reference=lambda n: 500.0, compound=300.0,
          level=lambda core: 1.0):
    """384 counts. The controls are set well by well, with n counting their 32 wells."""
    counts = dict.fromkeys(ALL_WELLS, compound)
    for column, value in ((assay.VEHICLE, vehicle), (assay.REFERENCE, reference)):
        wells = [w for core in range(1, 9) for w in assay.block(core, column)]
        counts |= {w: value(n) for n, w in enumerate(wells)}
    return [counts[w] * level(element_of(w)) for w in ALL_WELLS]


def test_z_prime_worked_out_by_hand():
    """The vehicle scatters by 4 and the reference by 20, so both have to be in it."""
    def about(middle, by):
        return lambda n: middle + (by if n % 2 else -by)

    vehicle, reference = about(100.0, 4), about(500.0, 20)
    sd = [statistics.stdev(f(n) for n in range(32)) for f in (vehicle, reference)]
    assert sd == pytest.approx([4.064, 20.32], abs=0.001)
    found = assay.score(plate(vehicle, reference), SIDES)
    assert found["z_prime"] == pytest.approx(1 - 3 * (4.064 + 20.32) / 400, abs=1e-4)
    assert found["rows_pct"] == pytest.approx(0, abs=1e-9)
    turned = assay.score(plate(about(100.0, 20), about(500.0, 4)), SIDES)
    assert turned["z_prime"] == pytest.approx(found["z_prime"])


def test_the_bar_is_0_5_and_a_row_pair_may_be_8_percent_off():
    assert (assay.MIN_Z_PRIME, assay.MAX_ROWS_PCT) == (0.5, 8.0)


@pytest.mark.parametrize("off", [0.8, 0.93, 1.1])
def test_the_row_pair_that_is_off_is_named(off):
    found = assay.score(plate(level=lambda core: off if core == 4 else 1.0), SIDES)
    assert found["rows_pct"] == pytest.approx(100 * abs(off - 1)) and found["rows"] == "G-H"


@pytest.mark.parametrize("counts", [
    plate(vehicle=lambda n: 500.0, reference=lambda n: 100.0),
    plate(vehicle=lambda n: 300.0, reference=lambda n: 300.0),
    plate(level=lambda core: 0.0 if core == 2 else 1.0)],
    ids=["upside down", "no difference", "2 rows read nothing"])
def test_a_plate_that_cannot_be_scored_fails_both_limits(counts):
    """Upside down, its Z-prime would be well above 1 if nothing checked the direction."""
    found = assay.score(counts, SIDES)
    assert found["z_prime"] < assay.MIN_Z_PRIME and found["rows_pct"] > assay.MAX_ROWS_PCT
    assert found["compounds"] == {}


def test_half_the_full_effect_at_100_nm_is_a_pec50_of_7():
    found = assay.score(plate(), SIDES)["compounds"]
    assert len(found) == library.CORES * library.PER_ROUND
    assert all(c["pec50"] == pytest.approx(7.0) for c in found.values())
    strong = assay.score(plate(compound=100 + 400 * 10 / 11), SIDES)["compounds"]
    assert strong["C1-S01"]["pec50"] == pytest.approx(8.0)
