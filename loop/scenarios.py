"""What can be wrong with the simulated bench. Every size is made up.

`after_plates` is how many assay plates have had their compounds when the fault appears.
"""
from __future__ import annotations

SCENARIOS: dict[str, tuple[str, list[dict]]] = {
    "healthy": ("nothing is wrong", []),
    "first_day": ("EL406 tube 4 and STAR channel 6 each deliver 20% too little",
                  [{"part": "el406", "number": 4, "gain": -0.20},
                   {"part": "star", "number": 6, "gain": -0.20}]),
    "weak_channel": ("STAR channel 6 delivers 20% too little",
                     [{"part": "star", "number": 6, "gain": -0.20}]),
    "low_volume": ("every STAR channel delivers 0.4 uL too little, at every volume",
                   [{"part": "star", "number": "all", "offset": -0.4}]),
    "short_draws": ("STAR channel 2 draws only half, 3 times in 10",
                    [{"part": "star", "number": 2, "short": 0.3}]),
    "late_channel": ("STAR channel 3 becomes 20% weak after the first assay plate",
                     [{"part": "star", "number": 3, "gain": -0.20, "after_plates": 1}]),
    "weak_tube": ("EL406 tube 4 delivers 20% too little",
                  [{"part": "el406", "number": 4, "gain": -0.20}]),
    "slow_pump": ("every EL406 tube delivers 10% too little",
                  [{"part": "el406", "number": "all", "gain": -0.10}]),
    "weak_stock": ("the dye stock for 2 uL is 12% weak; the handlers are fine",
                   [{"part": "dye", "handler": "star", "number": 1, "gain": -0.12}]),
    "reader_rows": ("the reader reads rows I and J 10% low; the handlers are fine",
                    [{"part": "reader", "rows": [9, 10], "gain": -0.10}]),
}
