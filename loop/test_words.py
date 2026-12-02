"""Text for the record and for an agent: no folders, not too long, and it never fails."""
import asyncio

import pytest

from loop.words import plain, went_wrong


@pytest.mark.parametrize("error, text", [
    (FileExistsError(17, "File exists", "/Users/someone/plr-lab-world/loop/runs/a/record.jsonl"),
     "FileExistsError: [Errno 17] File exists: 'record.jsonl'"),
    (OSError(28, "No space left on device"), "OSError: [Errno 28] No space left on device"),
    (RuntimeError("at /home/some.one/lab/gateway.py:164, then /tmp/x/y"),
     "RuntimeError: at gateway.py:164, then y"),
    (ConnectionError("http://127.0.0.1:8931/mcp is gone"),
     "ConnectionError: http://127.0.0.1:8931/mcp is gone"),
    (ValueError("5 uL/min"), "ValueError: 5 uL/min"),
    (KeyError("values"), "KeyError: 'values'"), (TimeoutError(), "TimeoutError"),
    (asyncio.CancelledError("by <Task at 0x10c67cff0 in /Users/someone/x.py>"),
     "the request was cancelled, or its client went away")], ids=lambda x: type(x).__name__)
def test_an_error_is_told_without_the_folders_of_this_computer(error, text):
    assert went_wrong(error) == text


def test_an_error_that_cannot_say_anything_still_has_a_name():
    class Mute(Exception):
        def __str__(self):
            raise ValueError

    assert went_wrong(Mute()) == "Mute"


def test_long_text_is_cut_and_says_so():
    assert plain("x" * 200) == "x" * 200
    assert plain("x" * 201) == "x" * 196 + " ..."
    assert plain("\u2014 ok") == "\\u2014 ok" and len(plain("\u2014" * 500)) == 200


@pytest.mark.parametrize("make", [
    lambda: FileExistsError(17, "File exists", "loop/runs/agent/record.jsonl"),
    lambda: FileExistsError(17, "File exists", "/Users/some one/lab/loop/runs/a/record.jsonl"),
    lambda: FileExistsError(17, "File exists", "/Users/someone's lab/loop/runs/a/record.jsonl"),
    lambda: FileNotFoundError(2, "No such file or directory", "runs/a/bench.part",
                              "runs/a/bench.json")])
def test_a_relative_path_or_a_folder_with_a_space_is_left_out_too(make):
    said = went_wrong(make())
    assert "/" not in said and "runs" not in said and ("record.jsonl" in said or "bench" in said)


APOSTROPHE, AT_THE_END, AND_SPACE = ("/Users/some'one/lab/loop/runs/a/bench.json",
                                     "/Users/someones'/lab/loop/runs/a/bench.json",
                                     "/Users/someone's lab/loop/runs/a/bench.json")


@pytest.mark.parametrize("text", [
    repr(APOSTROPHE), f"'{APOSTROPHE}'", f'"{APOSTROPHE}"', APOSTROPHE,
    repr(AT_THE_END), f"'{AT_THE_END}'", f'"{AT_THE_END}"', AT_THE_END,
    repr(AND_SPACE), f"'{AND_SPACE}'", f'"{AND_SPACE}"'], ids=[
    "repr", "single quotes", "double quotes", "bare",
    "repr, at the end", "single quotes, at the end", "double quotes, at the end",
    "bare, at the end",
    "repr, with a space", "single quotes, with a space", "double quotes, with a space"])
def test_a_folder_with_an_apostrophe_is_left_out(text):
    """In quotes or not. A path with a space has to be in quotes: else it cannot be told from
    the text after it."""
    said = went_wrong(ValueError(f"cannot read {text}"))
    assert "/" not in said and "some" not in said and "bench.json" in said


def test_a_quoted_folder_with_a_space_and_a_path_after_a_colon_are_left_out():
    said = went_wrong(ValueError(
        "cannot open '/Users/some one/My Lab/x.json' or path:/Users/a/b.json"))
    assert said == "ValueError: cannot open 'x.json' or path:b.json"
    assert went_wrong(ValueError("see http://127.0.0.1:8931/mcp")) == (
        "ValueError: see http://127.0.0.1:8931/mcp")  # an address stays as it is
