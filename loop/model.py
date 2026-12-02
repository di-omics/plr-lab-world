"""The learner in the loop: which core is best, and which side groups to make next.

A Bayesian linear model in the Free-Wilson style: each core adds its own amount to the pEC50,
and the side group adds a smooth curve over its 2 descriptors. It picks side groups by what it
expects plus what it does not know yet. Plain Python, 14 unknowns.

The model trusts its data. If 1 channel is weak, every compound on 1 core looks weaker, and the
model has no way to tell that from chemistry. More rounds only make it more certain: the noise is
fixed, so its sd depends on how many results there are and not on what they say. It also
leaves out that healthy channels and tubes differ a little, so it is a bit too certain even when
nothing is wrong.
"""
from __future__ import annotations

import math

from . import library

NOISE_SD = 0.10  # made up: how far 1 compound's estimate may sit from the model
PRIOR = [(7.0, 1.0)] + [(0.0, 0.3)] * library.CORES + [(0.0, 1.5)] * 5  # (mean, sd) per unknown
SIZE = len(PRIOR)


def features(core: int, side: int) -> list[float]:
    x, y = (d - 0.5 for d in library.DESCRIPTORS[side - 1])
    return [1.0] + [float(c == core) for c in range(1, library.CORES + 1)] + [
        x, y, x * x, y * y, x * y]


class Model:
    """The posterior after some results: a mean and a covariance for the 14 unknowns."""

    def __init__(self, results: dict[str, list[float]]) -> None:
        """`results` is {compound: [estimated pEC50, 1 per round it was in]}."""
        self.tested = {library.parse(name) for name in results}
        precision = [[(1 / sd ** 2 if i == j else 0.0) for j in range(SIZE)]
                     for i, (_, sd) in enumerate(PRIOR)]
        target = [mean / sd ** 2 for mean, sd in PRIOR]
        for name, values in sorted(results.items()):
            f = features(*library.parse(name))
            for value in values:
                for i in range(SIZE):
                    if f[i]:
                        target[i] += f[i] * value / NOISE_SD ** 2
                        for j in range(SIZE):
                            precision[i][j] += f[i] * f[j] / NOISE_SD ** 2
        self.cov = inverse(precision)
        self.mean = [dot(row, target) for row in self.cov]

    def predict(self, core: int, side: int) -> float:
        return dot(features(core, side), self.mean)

    def cores(self) -> list[dict]:
        """How much better or worse than the average core each core is, and how sure that is."""
        out = []
        for core in range(1, library.CORES + 1):
            f = [0.0] + [float(c == core) - 1 / library.CORES
                         for c in range(1, library.CORES + 1)] + [0.0] * 5
            out.append({"core": core, "effect": dot(f, self.mean), "sd": self._sd(f)})
        return out

    def _sd(self, f: list[float]) -> float:
        return math.sqrt(dot(f, [dot(row, f) for row in self.cov]))

    def suggest(self, count: int = library.PER_ROUND) -> list[int]:
        """The side groups to make next: expected value plus 1 standard deviation.

        Picked 1 at a time. After each pick the uncertainty shrinks as if it had been tested on
        all 8 cores, so the next pick looks elsewhere.
        """
        cov = [row[:] for row in self.cov]
        left = [s for s in range(1, library.SIDE_GROUPS + 1)
                if all(side != s for _, side in self.tested)]
        picked: list[int] = []
        while left and len(picked) < count:
            def worth(side: int) -> float:
                f = [0.0] * (1 + library.CORES) + features(1, side)[1 + library.CORES:]
                return dot(f, self.mean) + math.sqrt(
                    max(0.0, dot(f, [dot(row, f) for row in cov])))

            best = max(left, key=worth)
            left.remove(best)
            picked.append(best)
            for core in range(1, library.CORES + 1):  # the covariance after 1 more result
                f = features(core, best)
                cf = [dot(row, f) for row in cov]
                scale = NOISE_SD ** 2 + dot(f, cf)
                cov = [[cov[i][j] - cf[i] * cf[j] / scale for j in range(SIZE)]
                       for i in range(SIZE)]
        return sorted(picked)

    def estimate(self, name: str) -> dict:
        """What the model expects of a compound, and how sure it is."""
        pair = library.parse(name)
        return {"compound": name, "pec50": self.predict(*pair), "sd": self._sd(features(*pair))}


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def inverse(matrix: list[list[float]]) -> list[list[float]]:
    """Gauss-Jordan with row swaps."""
    n = len(matrix)
    rows = [row[:] + [float(i == j) for j in range(n)] for i, row in enumerate(matrix)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(rows[r][i]))
        rows[i], rows[pivot] = rows[pivot], rows[i]
        scale = rows[i][i]
        rows[i] = [x / scale for x in rows[i]]
        for r in range(n):
            if r != i and rows[r][i]:
                k = rows[r][i]
                rows[r] = [x - k * y for x, y in zip(rows[r], rows[i])]
    return [row[n:] for row in rows]
