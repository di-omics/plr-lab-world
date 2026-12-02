"""Text that may come from a client or an exception, made fit for the record and for an agent."""
from __future__ import annotations

import asyncio
import os
import re

# What comes before a file's name: in quotes, where a folder's name may have a space in it, and
# elsewhere. A folder's name may also have an apostrophe in it, or end in one.
FOLDERS = re.compile(r"(?<=\")/(?:[^/\"]+/)+|(?<=')/(?:(?:[^/']|'(?=[\w/]))+/)+"
                     r"|(?<![\w/])/(?:[^\s/\"<>]+/)+")


def plain(text: str, most: int = 200) -> str:
    """ASCII, not too long, and with a mark where it was cut."""
    short = text[:most + 1].encode("ascii", "backslashreplace").decode()
    return short if len(short) <= most else short[:most - 4] + " ..."


def went_wrong(e: BaseException) -> str:
    """What an exception says, without the folders of this computer. They can hold a person's
    name, and the run's folder is where the hidden truth is. The file names an operating system
    error carries are cut to their last part, even if they are relative. So are other absolute
    paths, if they are in quotes or have no space in them. Not cut: a file:// address, and in
    single quotes, a folder whose name has an apostrophe with a space after it. This never fails
    itself: a hold has to say something even when the exception cannot."""
    if isinstance(e, asyncio.CancelledError):
        return "the request was cancelled, or its client went away"
    try:
        text = f"{type(e).__name__}: {e}".removesuffix(": ")
        for name in (getattr(e, "filename", None), getattr(e, "filename2", None)):
            if isinstance(name, (str, bytes)):  # also a relative one, or a folder with a space
                text = text.replace(repr(name), repr(os.path.basename(name)))
        return plain(FOLDERS.sub("", text))
    except Exception:
        return plain(type(e).__name__)
