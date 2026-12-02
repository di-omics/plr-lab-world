"""The exit codes of loop.run and loop.call, which CI and scripts rely on."""
import asyncio

import pytest
from mcp import Client

from loop import call, run
from loop.gateway import build


def code(monkeypatch, capsys, *args):
    monkeypatch.setattr("sys.argv", ["run", *args])
    with pytest.raises(SystemExit) as end:
        run.main()
    return end.value.code


@pytest.mark.parametrize("args, done, expected", [
    ([], True, 0), ([], False, 1), (["--lose", "star"], False, 0)])
def test_a_run_that_does_not_end_as_it_should_fails(
        monkeypatch, capsys, tmp_path, args, done, expected):
    async def through_every_layer(folder, scenario, lose):
        return done

    monkeypatch.setattr(run, "RUNS", tmp_path)
    monkeypatch.setattr(run, "through_every_layer", through_every_layer)
    assert code(monkeypatch, capsys, *args) == expected


@pytest.mark.parametrize("nominated, broken, done", [
    ("C1-S01", False, True), ("", False, False), ("C1-S01", True, False)])
def test_a_run_is_done_if_it_nominated_and_its_record_verifies(
        monkeypatch, capsys, tmp_path, nominated, broken, done):
    """The gateway really runs here, and the agent only asks for something that is refused."""
    async def drive(client):
        await client.call_tool("nominate", {"compound": "C1-S01", "why": "not tested"})
        if broken:
            record = folder / "record.jsonl"
            record.write_text(record.read_text().replace("not tested", "well tested"))
            record.write_text(record.read_text().replace("C1-S01", "C2-S02"))
        return nominated

    folder = run.new_folder(tmp_path / "run", "healthy", 1)
    monkeypatch.setattr(run, "drive", drive)
    assert asyncio.run(run.through_every_layer(folder, "healthy", "")) == done
    assert ("BROKEN" in capsys.readouterr().out) == broken


@pytest.mark.parametrize("args", [["--fast", "--lose", "star"], ["--without-dye-check"],
                                  ["--new", "somewhere", "--lose", "star"]])
def test_options_that_do_not_go_together_are_refused(monkeypatch, capsys, args):
    assert code(monkeypatch, capsys, *args) == 2


@pytest.mark.parametrize("failed", [False, True])
def test_call_fails_if_the_tool_does(monkeypatch, capsys, failed):
    async def answer(port, tool, args):
        return "what it says", failed

    class Open:
        def close(self):
            pass

    monkeypatch.setattr(call, "call", answer)
    monkeypatch.setattr(call.socket, "create_connection", lambda *args: Open())
    monkeypatch.setattr("sys.argv", ["call", "--port", "1", "lab_status"])
    with pytest.raises(SystemExit) as end:
        call.main()
    assert end.value.code == int(failed) and "what it says" in capsys.readouterr().out


@pytest.mark.parametrize("tool, args, failed, says", [
    ("lab_status", {}, False, '"ok": true'),
    ("run_dye_check", {"handler": "mover"}, True, "the tool failed: "),
    ("no_such_tool", {}, True, "the tool failed: "),
    ("nominate", {"compound": "C1-S01", "why": ""}, False, '"refused"'),
    ("", {}, False, "run_dye_check (takes: handler)")])
def test_a_refusal_is_an_answer_and_a_tool_that_fails_is_not(lab, monkeypatch, tool, args,
                                                              failed, says):
    monkeypatch.setattr(call, "Client", lambda url, **kwargs: Client(build(lab().harness)))
    text, did = asyncio.run(call.call(1, tool, args))
    assert did == failed and says in text


@pytest.mark.parametrize("given", ["[1]", "5", "null", '"star"', "{nope"])
def test_call_wants_1_json_object(monkeypatch, capsys, given):
    monkeypatch.setattr("sys.argv", ["call", "--port", "1", "lab_status", given])
    with pytest.raises(SystemExit) as end:
        call.main()
    assert "the arguments have to be 1 JSON object" in str(end.value.code)
