# A run with a Claude agent in charge

On 1 Dec 2026, a Claude agent (Claude Opus 5.5) ran the simulated lab once. It used the same tools
as the scripted agent and was not told what was wrong with the bench. **Everything here is
simulated.**

## What it was given

- **The gateway's tools,** through `loop.call`, and the gateway's own instructions. Its prompt,
  word for word, is in [prompt.md](prompt.md). It said that something may or may not be wrong with
  the lab, to find out only through the tools, and not to read any file.
- **A shell in its own clone of this repository,** to run that client. In the clone,
  [scenarios.py](../scenarios.py) names both faults, so the agent could have read them. By its own
  account, it opened no files except its own answer and error files, and did not look at
  processes, logs or other folders. Its transcript, which is not included, shows the same: besides
  making the clone, it ran only `loop.call` and read only its own answer and error files.
- **A fresh bench** (seed 32) with 2 faults it was not told about:
  - every EL406 tube delivers 10% too little (the pump), from the start;
  - STAR channel 2 draws only half, 3 times in 10, from the first assay plate on.

## What it did

It made 24 requests that act on the lab: 15 dye checks, 6 rounds, 1 correction, 1 service and 1
nomination. It also looked 21 times without acting: the tool list once, the status 9 times, the
model 7 times and the record 4 times.

- **It found both faults.** The first dye check found all 8 EL406 tubes about 10% low, steady
  across the plate. The agent applied the correction it offered, and the EL406 passed. After the
  first round, a dye check found STAR channel 2 scattering from well to well. The agent had that
  channel serviced, and the rules set that round (ASSAY-01) aside.
- **The rules were right to set ASSAY-01 aside.** Its controls looked good, but its core-2 wells,
  which STAR channel 2 fills, already scattered twice as much as usual: a median CV of 9.6%,
  against 4.5% on ASSAY-02.
- **From the second round on, it checked both handlers after every round,** so ASSAY-02 to
  ASSAY-06 all counted.
- **It nominated C8-S47, the strongest of all 768 compounds** on this bench (a real pEC50 of 7.77).
  It read 7.92, 7.92 and 7.85 on ASSAY-04, ASSAY-05 and ASSAY-06.
- **Its record has 846 lines, and the hash chain verifies.** Every file in `reads/` matches its
  digest in the record.

## The scripted agent on the same bench

On the same bench (seed 32, the same 2 faults), the scripted agent also finds both faults, and
nominates C8-S67, the 3rd strongest (7.74). It does so with the current code and with the code of
this run. It checks a handler only when its certificate runs out, after 3 plates, and at the end.
So it used 8 dye plates where the agent used 15, but it found channel 2 only after 3 rounds, and
lost all 3 (ASSAY-01 to ASSAY-03) where the agent lost 1.

That does not show that the agent chose better. The 3 strongest compounds (7.77, 7.76 and 7.74)
lie closer together than the noise of 1 reading (0.10), and neither run tested the 2nd, C8-S36.
The agent itself put 65% to 80% on C8-S47 being stronger than C8-S67.

## Caveats

- **It is 1 run.** It shows that an agent can do this, not how often.
- **It was blind to the faults, not to the project.** Its context included an index of the
  builder's saved notes, with a short entry on this project that named the loop folder, an MCP
  harness and a Rhodamine B dye check, and nothing about the faults. The agent says so in its own
  report. And its clone named the faults (see above). So this is not a clean blind test: for one,
  give the agent [only the gateway](../README.md#put-an-agent-in-charge).
- **It was made with an earlier version of this code,** from the morning of 1 Dec, which is not in
  this repository's history. Replaying its 24 requests on that version gives the same 846 steps
  and the same reads. Later fixes changed the dye check, its rules and the tool texts.
- **Today its order would not run.** Now the STAR is checked only after the EL406 has passed, since
  the last plate and since its last correction, because the EL406 adds the diluent to the STAR's
  dye plate too. The agent checked the STAR before that every time: at the start, the EL406 still
  needed its correction, and after each round, the agent checked the STAR first. So all 8 of its
  STAR checks would be refused, and so would its first round, which needed the STAR's first
  certificate.
- **Local folders were replaced by placeholders:** `<its own folder>` in `agent-report.json`, and
  `<a copy of this repository>` and `<its own folder>` in `prompt.md`. Nothing else was changed.

## What it found confusing, and what changed since

Its report lists 11 points (`confusing` in [agent-report.json](agent-report.json)). In the current
code:

- `read_record` answers before the first request, with an empty record that verifies.
- The reasons for a service and a nomination are kept to 1,000 characters, not 200, and the tool
  texts say so.
- `read_model` shows every reading in use of the best compounds (the 5 it expects to be strongest
  and the 5 with the highest average), each with the model's estimate.
- `run_round` says that its 5 readings come from that plate alone.
- The dose (100 nM) and the noise the model assumes for 1 reading (0.10) are stated, with a warning
  that the model's sds depend on how many results there are, and not on what they say.
- A dye check also returns the limits of its plate and reader numbers.
- A certificate's volumes carry their unit (`smallest_uL`, `largest_uL`).
- `nominate` says what to do when no dye plates are left and a round is still open.

Still as it found them:

- there is no lookup of 1 compound outside those lists;
- the next side groups are listed by number, not ranked (the tool text now says so);
- the tools do not say how a signal becomes a pEC50;
- most dye check numbers are not explained, and its handler numbers (`cv_share`, `error_share` and
  `uncorrectable`) still come without their limits;
- a dye check's `decision` is not explained next to its `verdict`;
- an answer does not say when its reason was cut.

1 point was not a problem: the rules set ASSAY-01 aside, although its plate looked good (see
above).

## Files

- [prompt.md](prompt.md): what the agent was told.
- [agent-report.json](agent-report.json): the agent's own account: a short summary of each of its
  24 requests and what came back, its reasoning, the other commands it ran, and what it found
  confusing. The raw answers, including those of its 21 read-only calls, were not kept.
- [record.jsonl](record.jsonl): the run record.
- [reads/](reads): the raw reads of every plate.
- [bench.json](bench.json): the simulated bench at the end of the run, with its hidden truth and
  both faults.

[test_blind_run.py](../test_blind_run.py) checks these files against each other, against the
current code, and against the numbers on this page.
