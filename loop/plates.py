"""Well names on a 384-well plate, and which channel or tube serves which rows."""
from __future__ import annotations

ROWS = "ABCDEFGHIJKLMNOP"
COLUMNS = range(1, 25)
ELEMENTS = range(1, 9)  # 8 pipetting channels, or 8 dispenser tubes


def well(row: int, column: int) -> str:
    """Rows and columns count from 1: well(2, 3) is B3."""
    return f"{ROWS[row - 1]}{column}"


def row_of(name: str) -> int:
    return ROWS.index(name[0]) + 1


def column_of(name: str) -> int:
    return int(name[1:])


def element_of(name: str) -> int:
    """The channel or tube, 1 to 8, that serves a well.

    8 channels 9 mm apart reach every second row of a 384-well plate, so element n fills rows
    2n-1 and 2n in 2 passes. The same holds for the dispenser's 8 tubes: upstream gives a
    384-well plate 2 row groups (pylabrobot/agilent/biotek/el406/peristaltic_dispenser.py,
    `rows`). That each tube keeps its own row pair is inferred from that, not checked.
    """
    return (row_of(name) + 1) // 2


def turned(name: str) -> str:
    """Where a well sits after the plate is turned by half a turn: A1 goes to P24."""
    return well(17 - row_of(name), 25 - column_of(name))


ALL_WELLS = [well(r, c) for r in range(1, 17) for c in COLUMNS]  # row by row, as a reader reports
