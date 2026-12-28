# plr-lab-world

How software reaches each instrument of a simulated in vitro automation hall, shown with
PyLabRobot. 9 stations, 1 example each, simulation only.

Open the pages: [how each station is reached](https://di-omics.github.io/plr-lab-world/), [the replay](https://di-omics.github.io/plr-lab-world/replay.html) and [the lab in the loop](https://di-omics.github.io/plr-lab-world/loop.html).

[Explore the 3D peptide screening hall](https://di-omics.github.io/plr-lab-world/peptide-hall/). The browser simulation shows three parallel workcells for IP-1, cAMP, and &beta;-arrestin.

[Explore the peptide gigafactory draft](https://di-omics.github.io/plr-lab-world/peptide-gigafactory/). This separate simulation shows the 24-workcell hall, plate handoffs, and the caught-error run record. [Asset credits](peptide-gigafactory/credits.txt).

## In vitro lab in the loop

**[loop/](loop/README.md) closes the loop:** an agent runs a small simulated cell-assay lab over
MCP (Model Context Protocol, how AI agents call tools) to find the strongest of 768 made-up
compounds. Each instrument is its own MCP server, and 1 central harness,
[loop/harness.py](loop/harness.py), holds the rules. Each liquid handler has to pass a Rhodamine B
dye check before it touches cells, and again before the results count.

The agent here is a fixed script, and no language model made these results. The loop reuses the
simulators of 6 of the 9 stations below. A run with a Claude agent in charge is in
[loop/blind_run/](loop/blind_run/README.md), with its caveats.

- **Why it matters:** without the dye check, the loop can learn the pipette instead of the
  chemistry. When 1 channel gives 40% too little, the replicates, Z-prime and the plate's other
  controls all look fine. But the model, a small statistical one and not a language model, misjudged
  at least 1 family of compounds in 100 of 100 simulated runs, and more rounds only made it more
  certain. With the check it was 6 of 100, about the same as when nothing is wrong (6 to 7).
- **How much it changes:** that channel makes its family look about 1.5 times too weak (0.18 pEC50).
  On average, the final pick is about as strong either way. But in the 15 runs where the channel
  serves the family of the strongest compound, the pick stayed in that family in 1 run without the
  check, and in 14 with it.
- **What the check does:** it looks at the plate, then the reader, then the handler, and stops at
  the first one that fails. That order avoids most cases where a reader fault gets a good channel
  "corrected", but [not all of them](loop/README.md#what-it-cannot-see). It only reads dye, so it
  cannot see a reader that is wrong only when it reads cells.
- **Try it:** `uv run python -m loop.run` runs the whole loop, with 2 faults to find. You can also
  put Claude Code in charge, or use the dye check on a real plate (none has been judged yet).

## The stations

For every station the question is the same: is the instrument already decoded?

- Yes, in PyLabRobot: the example runs the real upstream driver against a simulated instrument
  that decodes the frames the driver sends.
- The maker publishes an SDK: nothing to decode. The example wraps the SDK.
- No: the example shows the method (capture, decode, replay behind guards) on a synthetic
  instrument whose payloads are placeholders, written `TODO_1` to `TODO_4`.

## Run it

You need [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/) on macOS or Linux, or on
Windows with WSL.

    git clone https://github.com/di-omics/plr-lab-world && cd plr-lab-world
    uv run pytest                          # every test
    uv run python -m stations.star.drive   # 1 station, with its wire traffic
    uv run python -m harness.walk          # 1 plate through all 9, then a lost reply at the reader
    uv run python build_page.py            # rebuild index.html from the code and its real output

## Watch it

`replay.html` plays each station's recorded simulation step by step: the lines on the wire on
the left, the simulated instrument's state drawn on the right. Pick a station or "All 9", then a
clean run, a lost reply or an instrument error. It opens offline.

    uv run python -m harness.trace             # record all 27 runs again into traces/
    uv run python build_replay.py              # rebuild replay.html from traces/
    uv run python build_replay.py --fixtures   # build from the hand-written replay_src/fixtures/

Each trace is 1 JSON file: every line of the run with the simulated instrument's state after
it. The format is in `traces/README.md`, so another viewer can play the same runs.

## Layout

    stations/<key>/drive.py      the example: run(fault=None) -> completed, hold or error
    stations/<key>/sim.py        the simulated instrument
    stations/<key>/station.json  the facts the page shows, with sources
    harness/walk.py              the same call at every station, 1 run record
    harness/trace.py             records each run step by step, with the simulated state
    traces/<key>.<case>.json     the recordings: 9 stations x 3 cases
    loop/                        the lab in the loop: servers, harness, dye check, study
    loop.html                    1 recorded run of the loop, step by step (opens offline)
    build_page.py                cuts the code, runs it, counts the tests, writes the page
    build_replay.py              puts the recordings and replay_src/ into 1 page
    index.html                   how each station is reached (opens offline)
    replay.html                  each station running in simulation (opens offline)

Station keys, in walk order: culture, seed, star, inc, rail, xarm, hotel, reader, lcms.

## Limits

- Nothing here ran on a physical instrument.
- A simulated instrument answers only the commands its example sends.
- Every volume, position, temperature and timing is a made-up round number.
- `TODO_n` is a placeholder used on purpose: a payload not yet decoded, or a fact about the real
  instrument not yet known.
- A replay is a recording of a simulation, not a video of a machine.
- The loop's faults, noise, limits and biology are made up too. [Its README](loop/README.md) lists
  what its dye check cannot see.
- Pinned to PyLabRobot commit 182f92e (23 Nov 2026), plr-reverse-engineer 264ca78 and
  autonomous-lab 6d29d6d. The MCP SDK is version 2.3 or a later 2.x.
