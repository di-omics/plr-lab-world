"""The side that decides must not be able to see the hidden truth."""
import ast
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
DECIDES = ("harness", "dye", "assay", "model", "record", "library", "plates", "clients",
           "gateway", "agent", "words")
PHYSICAL = {"bench", "fast", "servers", "star_volume", "scenarios", "study", "run", "stations"}


def imported(path: Path) -> set[str]:
    """Every name a file imports, at any depth, split at the dots."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {part for a in node.names for part in a.name.split(".")}
        elif isinstance(node, ast.ImportFrom):
            names |= set((node.module or "").split(".")) | {a.name for a in node.names}
    return names


@pytest.mark.parametrize("module", DECIDES)
def test_the_deciding_side_never_imports_the_physical_side(module):
    assert not imported(HERE / f"{module}.py") & PHYSICAL


def test_the_wall_test_can_see_a_forbidden_import():
    assert "bench" in imported(HERE / "fast.py")


def test_nothing_on_the_deciding_side_opens_the_bench_file():
    for module in DECIDES:
        text = (HERE / f"{module}.py").read_text()
        if module == "gateway":  # passes the path on, and checks that the file is there
            assert text.count("bench.json") == 2 and "read_text" not in text
        else:
            assert "bench.json" not in text
