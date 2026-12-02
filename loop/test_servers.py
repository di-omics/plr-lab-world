"""The instrument servers with their real drivers: refusals, lost answers and device errors."""
import asyncio

import pytest

from loop import dye
from loop.bench import INSIDE, BenchMemory
from loop.servers.el406 import El406
from loop.servers.incubator import Incubator
from loop.servers.mover import Mover
from loop.servers.person import Person
from loop.servers.reader import Reader
from loop.servers.star import Pass, Star


def make(kind, fault="", at=None, seed=1):
    """(instrument, bench), connected, with a plate P on a nest if `at` is given."""
    where = BenchMemory(seed)
    if at:
        where.bench.add_plate("P", "384", at)
    instrument = kind(where, fault)
    assert asyncio.run(instrument.connect())["outcome"] == "completed"
    return instrument, where.bench


def go(step):
    return asyncio.run(step)


def one_pass(uL=2.0):
    return [Pass(source_column=1, column=1, half=1, uL=[uL] * 8)]


def source(bench):
    bench.add_plate("S", "96", "star source")
    for row in "ABCDEFGH":
        bench.contents("S", f"{row}1").update(uL=300.0, dye=150.0)


def test_nothing_acts_before_it_is_connected():
    for kind, step in ((Star, lambda d: d.transfer("S", "P", one_pass())),
                       (El406, lambda d: d.prime(500)),
                       (Mover, lambda d: d.turn_plate("P", "star")),
                       (Reader, lambda d: d.open_tray()), (Incubator, lambda d: d.store("P")),
                       (Person, lambda d: d.new_plate("P"))):
        device = kind(BenchMemory(1))
        answer = go(step(device))
        assert answer["outcome"] == "refused" and answer["sent"] == device.sent() == 0


def test_a_wrong_or_missing_plate_is_refused_and_nothing_is_sent():
    for kind, at, step in (
            (El406, "hotel", lambda d: d.dispense("P", {1: 30})),
            (El406, "el406", lambda d: d.shake("Q", 10)),
            (Incubator, "hotel", lambda d: d.store("P")),
            (Reader, "hotel", lambda d: d.read_plate("P", "dye")),
            (Mover, "star", lambda d: d.move_plate("P", "el406", "star"))):
        device, _ = make(kind, at=at)
        answer = go(step(device))
        assert (answer["outcome"], answer["sent"]) == ("refused", 0), answer


def test_the_mover_respects_full_nests_and_a_closed_tray():
    device, bench = make(Mover, at="star")
    bench.add_plate("Q", "384", "el406")
    assert "is on the el406 nest" in go(device.move_plate("P", "star", "el406"))["evidence"]
    assert "tray is in" in go(device.move_plate("P", "star", "reader"))["evidence"]
    bench.state["tray_out"] = True
    assert go(device.move_plate("P", "star", "reader"))["outcome"] == "completed"
    assert go(device.turn_plate("P", "reader"))["outcome"] == "completed"
    assert bench.state["plates"]["P"]["at"] == "reader" and bench.state["plates"]["P"]["turned"]


@pytest.mark.parametrize("columns", [{1: 30.5}, {0: 30}, {25: 30}, {1: 0}, {1: 101}])
def test_the_el406_refuses_what_the_wire_cannot_carry(columns):
    device, _ = make(El406, at="el406")
    answer = go(device.dispense("P", columns))
    assert (answer["outcome"], answer["sent"]) == ("refused", 0)


def test_the_line_keeps_its_old_liquid_until_it_is_primed():
    device, bench = make(El406, at="el406")
    bench.state["bottle"] = "cells"
    go(device.dispense("P", {1: 30}))
    assert bench.contents("P", "A1")["cells"] == 0  # diluent, whatever the bottle says
    go(device.prime(100))  # too short
    go(device.dispense("P", {2: 30}))
    assert bench.contents("P", "A2")["cells"] == 0
    go(device.prime(500))
    go(device.dispense("P", {3: 30}))
    assert bench.contents("P", "A3")["cells"] > 8000


def test_dye_that_was_never_shaken_reads_worse():
    import statistics

    def spread(shake):
        device, bench = make(El406, at="el406")
        for n in range(1, 17):
            bench.add("P", f"{'ABCDEFGHIJKLMNOP'[n - 1]}1", {
                "uL": 52.0, "dye": 1.0, "cells": 0.0, "pmol": 0.0, "compound": ""})
        bench.state["plates"]["P"]["mixed"] = False
        if shake:
            assert go(device.shake("P", 60))["outcome"] == "completed"
        values = bench.read("P", "dye")[::24]
        return statistics.stdev(values) / statistics.mean(values)

    assert spread(False) > 0.05 > 0.02 > spread(True)


def test_a_plate_in_the_incubator_is_really_inside_and_time_counts_there():
    device, bench = make(Incubator, at="incubator")
    assert go(device.wait(1))["outcome"] == "refused"
    assert go(device.store("P"))["wire"] == ["ST 1904"]
    assert bench.state["plates"]["P"]["at"] == INSIDE
    assert go(device.wait(16))["celsius"] == 37.0
    assert go(device.fetch("P"))["wire"] == ["ST 1905"]
    assert bench.state["plates"]["P"]["at"] == "incubator"
    assert bench.state["plates"]["P"]["hours_before_dose"] == 16
    assert go(device.store("P"))["outcome"] == "completed"  # and a second time


STEPS = {
    "star": (Star, "star", lambda d: d.transfer("S", "P", one_pass())),
    "el406": (El406, "el406", lambda d: d.dispense("P", {1: 30})),
    "incubator": (Incubator, "incubator", lambda d: d.store("P")),
    "reader": (Reader, "reader", lambda d: d.read_plate("P", "dye")),
    "mover": (Mover, "star", lambda d: d.move_plate("P", "star", "el406")),
}


@pytest.mark.parametrize("fault, outcome", [("lost_reply:1", "unknown"),
                                            ("device_error:1", "error")])
@pytest.mark.parametrize("name", STEPS)
def test_a_lost_answer_or_an_error_stops_the_instrument(name, fault, outcome):
    kind, at, step = STEPS[name]
    device, bench = make(kind, fault, at)
    if name == "star":
        source(bench)
    answer = go(step(device))
    assert answer["outcome"] == outcome and answer["sent"] > 0, answer
    sent = device.sent()
    again = go(step(device))
    assert again["outcome"] == "refused" and "stopped" in again["evidence"]
    assert device.sent() == sent  # never sent a second time
    assert go(device.status())["stopped"]


def test_after_a_lost_answer_the_bench_shows_what_really_happened():
    """The draw happened and the answer was lost: the liquid has left the source plate."""
    device, bench = make(Star, "lost_reply:1", "star")
    source(bench)
    answer = go(device.transfer("S", "P", one_pass()))
    assert "no answer to C0AS" in answer["evidence"]
    assert bench.contents("S", "A1")["uL"] < 299 and bench.contents("P", "A1")["uL"] == 0


def test_a_star_that_reports_an_error_has_moved_nothing():
    device, bench = make(Star, "device_error:1", "star")
    source(bench)
    assert go(device.transfer("S", "P", one_pass()))["outcome"] == "error"
    assert bench.contents("S", "A1")["uL"] == 300 and bench.contents("P", "A1")["uL"] == 0


@pytest.mark.parametrize("fault, dispensed", [("lost_reply:1", True), ("device_error:1", False)])
def test_the_el406_has_dispensed_before_a_lost_answer_but_not_before_an_error(fault, dispensed):
    device, bench = make(El406, fault, "el406")
    go(device.dispense("P", {1: 30}))
    assert (bench.contents("P", "A1")["uL"] > 25) == dispensed


@pytest.mark.parametrize("kind, at, step, fault, where", [
    (Mover, "star", lambda d: d.move_plate("P", "star", "el406"), "lost_reply:1", "star"),
    (Mover, "star", lambda d: d.move_plate("P", "star", "el406"), "device_error:1", "star"),
    (Incubator, "incubator", lambda d: d.store("P"), "lost_reply:1", INSIDE),
    (Incubator, "incubator", lambda d: d.store("P"), "device_error:1",
     "the incubator's shovel")])
def test_after_a_fault_the_plate_is_where_the_simulator_left_it(kind, at, step, fault, where):
    device, bench = make(kind, fault, at)
    go(step(device))
    assert bench.state["plates"]["P"]["at"] == where


def test_an_error_nobody_planned_for_stops_the_instrument_too(monkeypatch):
    """The EL406 carries out a dispense and then answers with something its driver turns into a
    plain RuntimeError. A second dispense would fill the wells twice."""
    device, bench = make(El406, at="el406")
    drive = El406._drive

    async def answers_nak(self, *args):
        await drive(self, *args)
        raise RuntimeError("device sent NAK")

    monkeypatch.setattr(El406, "_drive", answers_nak)
    answer = go(device.dispense("P", {1: 30}))
    assert answer["outcome"] == "unknown" and "device sent NAK" in answer["evidence"]
    filled = bench.contents("P", "A1")["uL"]
    again = go(device.dispense("P", {1: 30}))
    assert again["outcome"] == "refused" and "NAK" in again["evidence"]
    assert bench.contents("P", "A1")["uL"] == filled > 25


@pytest.mark.parametrize("name, frames", [
    ("el406", 1), ("el406", 9), ("el406", 10), ("el406", 12), ("star", 1), ("star", 3)])
def test_a_step_that_is_cancelled_after_some_frames_stops_the_instrument(name, frames):
    """Upstream's EL406 driver cleans up after itself. That can hide the cancellation behind an
    answer that does not fit, but the instrument has stopped either way."""
    kind, at, step = STEPS[name]
    device, bench = make(kind, at=at)
    source(bench)

    async def cut_short():
        before = device.sent()
        task = asyncio.create_task(step(device))
        while device.sent() < before + frames:
            await asyncio.sleep(0)
        assert task.cancel()
        try:
            return (await task)["outcome"]
        except asyncio.CancelledError:
            return "cancelled"
        finally:
            await asyncio.sleep(0.05)  # for the answer that is still on its way

    assert go(cut_short()) in ("cancelled", "unknown")
    sent, filled = device.sent(), bench.contents("P", "A1")["uL"]
    again = go(step(device))
    assert again["outcome"] == "refused" and "stopped" in again["evidence"]
    assert device.sent() == sent and bench.contents("P", "A1")["uL"] == filled


@pytest.mark.parametrize("plate, passes, says", [
    ("Q", one_pass(), "not on the star nest"), ("P", [], "1 to 60 passes"),
    ("P", one_pass() * 61, "1 to 60 passes"), ("P", one_pass(0.4), "0.5 to 50 uL"),
    ("P", one_pass(50.1), "0.5 to 50 uL")])
def test_the_star_refuses_what_it_cannot_do(plate, passes, says):
    device, bench = make(Star, at="star")
    source(bench)
    sent = device.sent()
    answer = go(device.transfer("S", plate, passes))
    assert answer["outcome"] == "refused" and says in answer["evidence"]
    assert "not on the star source nest" in go(device.transfer("X", "P", one_pass()))["evidence"]
    assert device.sent() == sent


def test_the_incubator_takes_1_plate_at_a_time():
    device, bench = make(Incubator, at="incubator")
    go(device.store("P"))
    bench.add_plate("Q", "384", "incubator")
    sent = device.sent()
    assert "P is already inside" in go(device.store("Q"))["evidence"]
    assert "Q is on the transfer station" in go(device.fetch("P"))["evidence"]
    assert device.sent() == sent


def test_a_source_well_holds_enough_for_a_channel_that_gives_25_percent_too_much():
    """Each dye stock fills 2 columns, so a well gives 7 draws. All 14 would need 350 uL."""
    device, bench = make(Person)
    stocks = dye.DESIGNS["star"].stocks
    go(device.load_dye_stocks("S", list(stocks)))
    columns = [dye.source_column(stock, half) for stock in (1, 2, 3) for half in (1, 2)]
    assert columns == [1, 2, 3, 4, 5, 6]
    draws = 7 * 1.25 * max(dye.DESIGNS["star"].volumes)
    for stock, per_uL in enumerate(stocks, 1):
        for half in (1, 2):
            well = bench.contents("S", f"H{dye.source_column(stock, half)}")
            assert well["uL"] > draws and well["dye"] / well["uL"] == pytest.approx(per_uL)


def test_a_slow_or_sleeping_computer_does_not_lose_the_star_s_answers(monkeypatch):
    """The real clock jumps ahead by an hour at every look, as if the computer had slept. Only a
    lost answer in the simulator may time out."""
    from pylabrobot.hamilton.protocol.text import router
    hours = iter(range(10 ** 9))
    monkeypatch.setattr(router.time, "time", lambda: 3600.0 * next(hours))
    device, bench = make(Star, at="star")
    source(bench)
    assert go(device.transfer("S", "P", one_pass()))["outcome"] == "completed"
    device, bench = make(Star, "lost_reply:1", "star")
    source(bench)
    assert go(device.transfer("S", "P", one_pass()))["outcome"] == "unknown"


def test_a_stalled_computer_does_not_turn_an_error_of_the_mover_into_a_lost_answer(monkeypatch):
    from loop.servers import mover

    monkeypatch.setattr(mover, "PATIENCE_IF_LOST_S", 0.01)
    device, _ = make(Mover, "device_error:1", at="star")
    step = device._arm

    async def slow(move):
        async def stalled():
            await asyncio.sleep(0.05)
            return await move
        await step(stalled())

    monkeypatch.setattr(device, "_arm", slow)
    assert go(device.move_plate("P", "star", "el406"))["outcome"] == "error"


def test_the_reader_s_connect_reads_an_answer():
    """So that "confirmed" in the record is true: opening the link alone reads nothing."""
    device = Reader(BenchMemory(1))
    answer = go(device.connect())
    assert (answer["outcome"], answer["sent"]) == ("completed", 1)
    assert answer["evidence"].startswith("tray in. This is an unverified draft")


def test_a_read_that_the_reader_itself_refuses_is_an_error_and_stops_it(monkeypatch):
    """Frames were sent and answered, so this is not a step that sent nothing."""
    device, bench = make(Reader, at="reader")
    read = device.draft.read_stored

    async def empty(number):  # the plate is taken away at the last moment
        bench.state["plates"]["P"]["at"] = "waste"
        return await read(number)

    monkeypatch.setattr(device.draft, "read_stored", empty)
    answer = go(device.read_plate("P", "dye"))
    assert answer["outcome"] == "error" and answer["sent"] > 0 and "refused" in answer["evidence"]
    assert go(device.open_tray())["outcome"] == "refused" and device.stopped


def test_an_error_is_told_without_the_folders_of_this_computer(tmp_path):
    from loop.bench import BenchFile

    device = Star(BenchFile(tmp_path / "no such folder" / "bench.json"))
    answer = go(device.connect())
    assert answer["outcome"] == "unknown" and "FileNotFoundError" in answer["evidence"]
    assert tmp_path.name not in answer["evidence"] + device.stopped
    assert "/" not in answer["evidence"] + device.stopped


def test_the_reader_says_it_is_a_draft_with_placeholders():
    device, _ = make(Reader, at="reader")
    assert "TODO_n" in go(Reader(BenchMemory(1)).connect())["evidence"]
    wire = go(device.read_plate("P", "cells"))["wire"][0]
    assert b"TODO_3" in bytes.fromhex(wire)


def test_every_reply_says_it_is_simulated():
    device, _ = make(El406, at="el406")
    for answer in (go(device.status()), go(device.prime(500)), go(device.dispense("Q", {1: 1}))):
        assert answer["simulated"] is True
