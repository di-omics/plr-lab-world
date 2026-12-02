# In vitro lab in the loop

An agent runs a small simulated cell-assay lab over MCP (Model Context Protocol, how AI agents call
tools). A central harness holds the rules. A liquid handler touches no cells until it has passed a
Rhodamine B dye check, and the results count only if it passes again afterwards.

**Everything is simulated.** No instrument, dye or cell was used. The compounds, their strengths, the
cell assay, and every fault, limit and noise level are made up. The drivers are published PyLabRobot
code, except for 2 unverified classes written in this repository: the plate reader's, whose commands
are placeholders, and the track's. They all talk to simulated instruments.

**The agent here is a fixed script.** No language model made these results, but you can
[put Claude Code in its place](#put-an-agent-in-charge). A run with a Claude agent in charge is in
[blind_run/](blind_run/README.md), with its caveats.

**[See it run](https://di-omics.github.io/plr-lab-world/loop.html)**: 1 recorded run, step by
step, with every plate.

## What the lab does

The goal is to find the strongest of 768 made-up compounds: 8 cores, each with 96 side groups. 1
round goes like this:

1. **Pick.** A small statistical model picks 10 side groups. They are made on all 8 cores, which
   gives 80 compounds.
2. **Test.** The EL406 dispenses cells into a 384-well plate. After 16 hours in the LiCONiC
   incubator, the STARlet adds each compound to 4 wells at 1 dose, 100 nM. 1 hour later, the reader
   measures a made-up live-cell signal. Each plate also has 2 controls.
3. **Learn.** The model works out how much each core and each side group adds to a compound's
   strength.

After 3 rounds that count, the agent nominates 1 compound.

Each compound is tested at only 1 dose. Its strength is worked out from that, assuming a Hill slope
of 1 (how steeply the effect rises with the dose) and the same full effect as the reference
compound. Both are true of the made-up compounds and often not of real ones, so a real project would
follow up with dose-response curves. The compounds are assumed to be diluted in medium first, so
that their solvent has no effect.

**Words used here**

- **Core:** the part that a family of compounds shares. The **side group** is the part that changes.
- **Vehicle:** the liquid without a compound. **Reference:** a compound that gives the full effect.
  They are the 2 controls.
- **pEC50:** how strong a compound is. 1 unit more is 10 times stronger, and 0.18 more is about 1.5
  times. At its **EC50**, a compound gives half its full effect.
- **Z-prime:** how well a plate separates the full effect from none. **CV:** how much wells scatter
  around their mean. **OD**, or optical density, is absorbance: how much light a well absorbs.
- **The model:** a small Bayesian linear model ([model.py](model.py)), not a language model. Its
  **sd**, or standard deviation, says how sure it is.
- **Handler:** the STARlet (STAR in the tables) or the EL406. A **channel** is 1 of the STARlet's 8
  pipettes, and a **tube** is 1 of the EL406's 8. Each one serves 2 rows of the 384-well plate.
- **Harness:** the program between the agent and the instruments.
- **Blank:** a well with no dye. **Standard:** a well with a known amount of dye, pipetted from the
  **standard solution**.

## Without the dye check, the loop learns the pipette

Each core sits in 1 row of the source plate, the way a matrix library is laid out. So 1 pipetting
channel serves every compound on that core. Say that channel gives 40% too little:

- **The replicates agree.** All 4 come from the same channel.
- **Z-prime passes, and the controls agree from row to row.** The reference is strong enough to
  give its full effect anyway, and the vehicle has no effect at any volume.
- **The model decides that the core is weak,** and more data only makes it more certain:

<!-- confidence -->
| After round | Error of the affected core | The model's own sd | Error / sd |
|---|---|---|---|
| 1 | -0.18 | 0.029 | 6.3 |
| 2 | -0.18 | 0.021 | 8.8 |
| 3 | -0.18 | 0.017 | 10.8 |
<!-- end confidence -->

Errors are in pEC50, averaged over 100 simulated runs that were guarded only by the plate's own
controls. The model assumes a fixed noise of 0.10, so its sd depends on how many results it has, not
on what they say. A dye plate sees the weak channel before any cells are used.

### 3 ways to guard a run

- **Z-prime:** a plate counts if its Z-prime is at least 0.5.
- **Controls:** Z-prime, and no row pair's control wells may be more than 8% off the middle row
  pair's. This needs no extra plates.
- **Dye check:** all the rules below.

Each cell shows how many simulated runs misjudged at least 1 core, out of those that gave an answer.
The number in brackets is the largest error of a core, averaged over those runs. Misjudged means
more than 3 of the model's own sd from the truth. There are 100 runs per cell. "No answer" means
that every run used up its 6 assay plates.

<!-- campaigns -->
| What is wrong | Z-prime | Controls | Dye check | Plates (dye check): dye + assay |
|---|---|---|---|---|
| nothing | 6 of 100 (0.03) | 6 of 100 (0.03) | 7 of 100 (0.03) | 4.2 + 3.1 |
| 1 EL406 tube 20% low | 100 of 100 (0.23) | no answer | 8 of 100 (0.03) | 5.2 + 3.1 |
| 1 EL406 tube 10% low | 99 of 100 (0.12) | 26 of 27 (0.10) | 8 of 100 (0.03) | 5.2 + 3.1 |
| 1 STAR channel 20% low | 95 of 100 (0.08) | 95 of 100 (0.08) | 8 of 100 (0.03) | 5.1 + 3.0 |
| 1 STAR channel 40% low | 100 of 100 (0.18) | 100 of 100 (0.18) | 6 of 100 (0.03) | 5.1 + 3.0 |
| 1 STAR channel draws only half, 3 times in 10 | 90 of 100 (0.08) | 90 of 100 (0.08) | 6 of 100 (0.03) | 5.1 + 3.0 |
| reader 10% low on 2 rows, in every read | 100 of 100 (0.15) | 17 of 17 (0.14) | 7 of 100 (0.03) | 5.2 + 3.1 |
| reader 6% low on 2 rows, but only when it reads cells | 98 of 100 (0.09) | 97 of 99 (0.09) | 96 of 98 (0.09) | 5.0 + 3.5 |
| 1 EL406 tube 20% low, starting after the first assay plate | 100 of 100 (0.17) | no answer | 8 of 99 (0.03) | 7.1 + 5.0 |
<!-- end campaigns -->

- **The plate's own controls catch a dispenser tube that is 20% low,** because the controls get too
  few cells too. But the run uses up its plates without learning why. At 10% low, some runs still
  get through.
- **These 2 controls cannot catch a weak pipetting channel.** In those rows, Controls matches
  Z-prime. A third control near its EC50 in every row pair could catch a large loss, at the cost
  of 1 of the 10 compound columns. This plate does not have one.
- **With the dye check, runs misjudge a core about as often as when nothing is wrong.** That takes
  about 4 dye plates per run when nothing is wrong, 5 with a fault from the start, and 7 when a
  fault starts in the middle. Each dye plate has 48 wells to pipette by hand, so that is about 200
  to 340 wells per run.
- **The exception is a reader that is wrong only when it reads cells.** No dye plate can show that.
  If the error is too small for the controls, it gets through.
- **Even when nothing is wrong, some runs misjudge a core.** With 8 cores and 3 sd, chance alone
  gives at most about 2 in 100. The rest is mostly that healthy channels and tubes differ a little,
  and the model does not know that.
- **Size matters.** A channel that is 20% low moves its core by about 0.08, or 1.2 times. A
  dispenser tube that is 20% low moves it by about 0.23, or 1.7 times.

### The pick

<!-- nominee -->
On average, the pEC50 of the nominated compound is a little below that of the strongest of all 768: 0.08 to 0.10 below with Z-prime only, 0.08 to 0.09 with the controls, and 0.08 to 0.09 with the dye check.
<!-- end nominee -->

So on average, the pick is about as strong with the dye check or without it. But when the fault
sits on the core of the strongest compound, the pick often leaves that core without the dye check.
This table covers only those runs. It shows how many still picked from that core, out of those that
gave an answer. The first row shows the same seeds without a fault:

<!-- best core -->
| What is wrong | Z-prime | Controls | Dye check |
|---|---|---|---|
| nothing | 13 of 15 | 13 of 15 | 13 of 15 |
| 1 EL406 tube 20% low | 0 of 15 | no answer | 14 of 15 |
| 1 EL406 tube 10% low | 2 of 15 | 0 of 6 | 14 of 15 |
| 1 STAR channel 20% low | 8 of 15 | 8 of 15 | 14 of 15 |
| 1 STAR channel 40% low | 1 of 15 | 1 of 15 | 14 of 15 |
| 1 STAR channel draws only half, 3 times in 10 | 9 of 15 | 9 of 15 | 14 of 15 |
| reader 10% low on 2 rows, in every read | 1 of 15 | 0 of 2 | 13 of 15 |
| reader 6% low on 2 rows, but only when it reads cells | 4 of 15 | 4 of 15 | 4 of 15 |
| 1 EL406 tube 20% low, starting after the first assay plate | 0 of 15 | no answer | 13 of 15 |
<!-- end best core -->

With one of these faults and no dye check, what the lab believes about its chemistry is usually
wrong, even when the pick is good. So is everything it builds on that.

## The dye check

A well that gets less dye absorbs less light. Each check takes 1 plate with 384 wells per handler:

- **By hand:** columns 1, 12 and 24. They hold blanks, standards, and each dye stock diluted to the
  same amount of dye. The stock wells set the scale, because they hold the same dye that the handler
  moves.
- **By the handler:** the other 21 columns, 14 wells for each channel or tube at each of 3 volumes.
- **Diluent:** every well gets 50 uL, so all of them end at 52 to 90 uL. Without it, the curved
  surface of the liquid and the tapered wells would make a perfect dispenser read about 3% low at 20
  uL. The simulation includes both effects, but the size of the curve is made up.
- **The EL406 adds the diluent, to the STARlet's plate too,** so the EL406 has to pass first. If a
  tube is nearly blocked, its rows get hardly any diluent and read low. A good STARlet channel would
  then get the blame: it is "corrected" and delivers too much, or it is serviced.

The reader reads the plate, then reads it again after half a turn. The check then asks 3 questions
in order, and stops at the first that fails:

1. **Can this plate be read at all?** The 2 reads have to agree, and so do the blanks, the
   standards and the stock wells.
2. **Is it the reader?** A handler's error turns with the plate, and a reader's stays where it is.
   Some reader errors look the same after half a turn. So the check also looks for 2 patterns that
   the dye from 1 bad channel or tube cannot make: 1 across the hand-pipetted wells, where the
   handler put no dye, and a column where at least 6 of the 8 are off together. Then the plate is
   made again.
3. **Is it the handler?** The check looks at every channel or tube, at every volume.

**The order is the point.** In another order, a reader fault can look like a bad channel, and
"correcting" that channel creates the very error the check was looking for. The order avoids most
of these mistakes, but [not all of them](#what-it-cannot-see).

Every limit is made up and set in [dye.py](dye.py). They are written as gates from
[autonomous-lab](https://github.com/di-omics/autonomous-lab), all marked `intuition`, the lowest of
its 4 levels of evidence. None of them has been earned with real plates yet.

<!-- limits -->
| Question | What is measured | Most allowed |
|---|---|---|
| 1. The plate | How much the 2 reads differ from well to well | 2% |
|  | Standard deviation of the blanks | 0.01 OD |
|  | How far a standard is off the line | 5% |
|  | CV of the stock wells, for each stock | 6% |
|  | How far a stock is off | 20% |
| 2. The reader | Difference between the 2 reads in a row or column | 2% |
|  | How far the hand-pipetted wells in 2 rows are off the others | 3% |
|  | Difference between 2 hand-pipetted columns | 2.5% |
|  | How far a column is off, for at least 6 of the 8 channels or tubes together and by more than 5 standard errors | 3% |
| 3. The handler | STAR, each channel at 2, 5, 20 uL: error | 8%, 6%, 5% |
|  | STAR, each channel at 2, 5, 20 uL: CV | 8%, 6%, 4% |
|  | EL406, each tube at 20, 30, 40 uL: error | 6%, 5%, 5% |
|  | EL406, each tube at 20, 30, 40 uL: CV | 6%, 5%, 5% |
| | An error that can be corrected, counting earlier corrections | 25% |
<!-- end limits -->

| Verdict | What it means | What happens next |
|---|---|---|
| pass | Every channel or tube is inside its limits | The handler gets a certificate for the volumes between the smallest and the largest one checked |
| correct | It needs a correction: the error is steady and at most 25% of what was asked for, so corrections add up. For the EL406, that is the error of its pump, which all 8 tubes share. A correction would bring it back inside its limits | Each STARlet channel that is off gets its own line (delivered = a + b x asked), because 1 factor cannot fix both 2 uL and 20 uL. The others are left alone. The EL406 gets 1 line for all 8 tubes, because 1 pump drives them. Then it needs a new check |
| person | There is scatter, a larger error, an error no straight line fits, bad tubes, or a fault in the reader | Service of exactly the parts it names. Then it needs a new check |
| repeat | The plate cannot be trusted | A new plate. If another plate of either handler cannot be trusted, before the first handler has had one that can, the reader needs service. If that plate is off only in 1 column, and not in its mirrored column, all 8 channels or tubes of its handler need service instead: read in both places, a reader would have moved both. So do they if both plates are that handler's and off only in the same column, the last service its plates led to was the reader's, for that column, and it has had no plate since that can be trusted. If a dye stock more than 20% off, with wells that agree, is the plate's only fault, it has to be made again, and the reader is not blamed |

A dye stock that is up to 20% off is not a reason to stop. The stock wells show what each stock
really holds, and the volumes are worked out from that. Further off, some wells could fall outside
the standards.

### Which check blames the right thing

The call is right when the handler is blamed if it is at fault, and not blamed if it is not. **Where
the handler is fine, a right call does not mean that the fault was found.** The last column shows
what this check said. Each number is out of 200 simulated plates.

All 3 checks use the same limits. The first 2 use only the first read, and only the volume the assay
uses: 2 uL for the STAR and 30 uL for the EL406.

- **CV and median:** the CV of all wells, and each channel or tube against the middle one. These are
  the 2 limits of `read_check.py` in the
  [Agentic Lab Guide](https://github.com/di-omics/agentic-lab-guide), used together.
- **1 volume:** each channel or tube against hand-pipetted wells of the same dye, and its CV. This
  is the idea of `la05` in
  [lab-automation-evals](https://github.com/di-omics/lab-automation-evals).
- **This check:** all 3 questions.

Both published checks have their own plates, volumes and limits, so this compares ideas, not those
tools.

<!-- checks -->
| Handler | What is wrong | CV and median | 1 volume | This check | What this check said |
|---|---|---|---|---|---|
| STAR | nothing | 200 | 196 | 195 | pass 194, correction 5, new plate 1 |
| STAR | 1 channel 20% low | 200 | 200 | 199 | correction 199, new plate 1 |
| STAR | 1 channel 15% high | 200 | 200 | 199 | correction 199, new plate 1 |
| STAR | all 8 channels 12% low | 1 | 200 | 199 | correction 199, new plate 1 |
| STAR | all 8 channels 0.4 uL short at every volume | 2 | 200 | 199 | correction 198, service 1, new plate 1 |
| STAR | 1 channel draws only half, 3 times in 10 | 183 | 199 | 199 | service 199, new plate 1 |
| STAR | all 8 channels deliver nothing | 200 | 200 | 199 | service 199, new plate 1 |
| STAR | every dye stock 12% weak, STAR fine | 200 | 196 | 195 | pass 194, correction 5, new plate 1 |
| STAR | reader 10% low on 1 row pair, STAR fine | 25 | 95 | 200 | service the reader 200 |
| STAR | reader 10% low on 2 mirrored row pairs, STAR fine | 7 | 79 | 200 | new plate 200 |
| STAR | reader 6% low on 2 mirrored rows, STAR fine | 200 | 181 | 200 | new plate 200 |
| STAR | reader 6% low on 2 mirrored columns, STAR fine | 200 | 196 | 200 | new plate 200 |
| STAR | reader 4% low in its outermost wells, STAR fine | 200 | 109 | 200 | new plate 200 |
| STAR | reader 10% low in 1 block (rows C to H, columns 2 to 11), STAR fine | 171 | 178 | 200 | service the reader 200 |
| EL406 | nothing | 200 | 200 | 200 | pass 199, new plate 1 |
| EL406 | 1 tube 20% low | 200 | 200 | 199 | service 199, new plate 1 |
| EL406 | all 8 tubes 10% low | 0 | 200 | 199 | correction 199, new plate 1 |
| EL406 | 1 tube with a CV of about 14% | 129 | 200 | 199 | service 199, new plate 1 |
| EL406 | all 8 tubes deliver nothing, as if the pump did not turn | 200 | 200 | 199 | service 199, new plate 1 |
| EL406 | dye bottle 12% weak, EL406 fine | 200 | 200 | 200 | pass 199, new plate 1 |
| EL406 | reader 10% low on 1 row pair, EL406 fine | 0 | 0 | 200 | service the reader 200 |
| EL406 | reader 10% low on 2 mirrored row pairs, EL406 fine | 0 | 0 | 200 | new plate 200 |
| EL406 | reader 6% low on 2 mirrored rows, EL406 fine | 192 | 181 | 200 | new plate 200 |
| EL406 | reader 6% low on 2 mirrored columns, EL406 fine | 200 | 196 | 200 | new plate 200 |
| EL406 | reader 4% low in its outermost wells, EL406 fine | 200 | 170 | 200 | new plate 200 |
| EL406 | reader 10% low in 1 block (rows C to H, columns 2 to 11), EL406 fine | 138 | 0 | 200 | service the reader 200 |
<!-- end checks -->

- **The 1-volume check finds the handler's faults about as well.** This check adds 2 things: it does
  not blame the handler for these reader faults, and its 3 volumes show which volumes to ask for
  instead.
- **When nothing is wrong with the STARlet, this check still offers a correction now and then**
  (first row). Part of the reason is that 2 uL really goes out as 2.04 uL
  ([why](#what-the-wire-can-and-cannot-carry)). The agent can apply the correction, but the harness
  gives no certificate until a new check passes.
- **On 1 of the 200 benches, the hand-pipetted wells make a pattern by chance.** That is the 1 new
  plate in so many rows.

### What it cannot see

- **A reader that is wrong only when it reads cells.** Most reader faults here are in every read. A
  real reader can use different optics for dye and for cells. The PHERAstar FSX has a spectrometer
  for absorbance, and optic modules and photomultipliers for fluorescence and luminescence. Then a
  good dye plate says nothing about the cell read. The [table above](#3-ways-to-guard-a-run) has
  such a fault: **the dye check does not help there.**
- **A hand pipette or a hand dilution that is off.** The hand-pipetted stock wells set the scale. If
  the pipette gives 5% too little everywhere, a perfect handler looks 5% high. If it gets
  "corrected", it really is about 5% too low. [From 2% too little](#how-large-some-of-them-are),
  that already happens to about 1 in 3 good STARlets, and at 4% either way to most good handlers.
  **It also hides a bad handler:** one that is off by about as much as the pipette can pass. If a
  stock is diluted wrongly for its hand wells, the volumes that use it look wrong.
  - Keep the pipette and the dilutions within about 1%: check the pipette by weight, and make the
    dilutions by weight. Keep the CV by hand at 2% or less. At 3 to 4%, many good plates have to be
    made again, and then the good reader can be blamed.
  - A wrong standard solution changes no volume. It only makes every stock look off alike, up to the
    20% limit. But if it holds hardly any dye, the standards are not on a line, and a second plate
    like that blames the reader.
- **A source plate that does not hold the same dye as the hand wells:** another tube, an old one,
  swapped columns, or wells that dried up a little. Good channels look wrong, and some can be
  "corrected". Each channel draws only from its own source wells, so 1 wrong well looks just like 1
  bad channel.
- **Some reader errors that look the same after half a turn.** Around the edge (up to 3 wells
  deep), in 2 mirrored columns or in a wide band of columns, nearly all are caught from about 4%. In
  2 mirrored rows, it takes about 5%. **In the middle of the plate, it takes about 8%,** because few
  hand-pipetted wells are there, and it is only a part of each column.
  [Smaller errors](#how-large-some-of-them-are) there can be missed, or blamed on a good handler.
  **Between the hand-pipetted columns, an error that covers only a part of each column is not
  caught, however large.** With 2 mirrored blocks there 10% low, 199 of 200 good handlers of each
  kind were sent for service.
- **What causes a pattern.** Across the hand-pipetted wells, it can be the reader, the hand, or an
  EL406 tube that gives hardly any diluent or far too much. In a column, it can be the reader, or 1
  pass that went wrong for at least 6 of the 8. A new plate comes first. If it cannot be trusted
  either, the reader is serviced, even when the cause was the hand or the diluent. A column is put
  down to the handler only if its mirrored column is fine, or if it is still off on the handler's
  next 2 plates after the reader was serviced for it (a plate that only shows a wrong dye stock
  does not count). So a small column fault can cost a reader service first, and one in column 13
  always does, because its mirrored column is pipetted by hand.
- **Which tubes are wrong, if most of them are off.** 1 pump drives all 8 tubes. If a correction
  would help some of them and spoil the others, either side can be the one that is wrong, so all 8
  are serviced, as with a new cassette. Tubes that scatter are left out of that choice, because they
  need service anyway. Half of them is harder still: if 4 tubes are about 10% off, noise decides
  whether those 4 or all 8 are named. And if the pump is 20% off and 4 or more tubes about make up
  for it, the others are often named at every check, and the EL406 may never get a certificate.
- **1 bubble, speck or scratch.** It is enough to send a good channel for service, even if it is
  there in only 1 of the reads. If 1 well makes the whole difference, the check names it, so look
  there first.
- **How long a small shared error takes.** Only the channels outside their limits are corrected. If
  all 8 are off by about as much as their limits allow, that can take 3 or more plates.
- **A rare random fault.** Each check sees 42 wells of each channel or tube. 1 that gives only half
  in 3 of every 100 wells passed 62 of 200 STARlet checks and 46 of 200 EL406 checks
  ([table](#how-large-some-of-them-are)), although its real CV, about 9%, is over its limit at
  every volume.
- **A fault that starts between 2 checks,** such as an EL406 tube that clogs after it has passed
  and then adds too little diluent to the STARlet's plate. A good channel can then be "corrected",
  or a bad one can pass. If the EL406's next check finds the clog, the STARlet has to be checked
  again, but a round that the STARlet's check closed in between still counts. If the tube is clear
  again by then, nothing shows it.
- **Other liquids.** Dye in a watery diluent says nothing about DMSO, the usual solvent for
  compounds, or about a cell suspension that settles.
- **Dye left in the lines.** The loop runs dye through the same EL406 lines as the cells, with only
  a prime in between, and the simulation leaves out what stays behind. In a real lab, do not do
  that unless you know that the dye washes out. A separate cassette for the dye would leave the one
  for the cells unchecked.
- **What else the simulation leaves out:** evaporation, carryover, bubbles, differences between
  tips, bleaching, and dye molecules that pair up. Dye can also stick to plastic or soak into soft
  tubing, and then a good dispenser looks low. Its own fluorescence can act as stray light in some
  readers. Mixing is either done or not done. The simulated person cannot make a dye solution again,
  so a run with one more than 20% off ends without an answer.

#### How large some of them are

What the check said about the first plate, out of 200 simulated plates for each handler. Where the
handler is fine, "correction" and "service" are wrong. Where it is 12% low or draws half now and
then, "pass" is wrong. The hand is normally about right on average, with a CV of 1.5%.

<!-- blind spots -->
| What is wrong | STAR | EL406 |
|---|---|---|
| hand pipette 1% low, handler fine | pass 179, correction 20, new plate 1 | pass 199, new plate 1 |
| hand pipette 2% low, handler fine | pass 134, correction 65, new plate 1 | pass 199, new plate 1 |
| hand pipette 3% low, handler fine | correction 151, pass 48, new plate 1 | pass 149, correction 50, new plate 1 |
| hand pipette 4% low, handler fine | correction 191, pass 8, new plate 1 | correction 159, pass 40, new plate 1 |
| hand pipette 4% high, handler fine | correction 124, pass 75, new plate 1 | correction 173, pass 27 |
| hand pipette 10% low, handler 12% low | pass 178, correction 21, new plate 1 | pass 166, correction 33, new plate 1 |
| CV by hand 2%, handler fine | pass 186, correction 8, new plate 6 | pass 194, new plate 6 |
| CV by hand 3%, handler fine | pass 115, new plate 74, correction 11 | pass 128, new plate 72 |
| CV by hand 4%, handler fine | new plate 160, pass 31, correction 9 | new plate 151, pass 48, correction 1 |
| reader 4% low in the middle (rows G to J, columns 7 to 18), handler fine | pass 144, new plate 32, correction 24 | pass 172, new plate 28 |
| reader 6% low in the middle (rows G to J, columns 7 to 18), handler fine | new plate 146, pass 31, correction 12, service 11 | new plate 140, pass 53, service 7 |
| reader 8% low in the middle (rows G to J, columns 7 to 18), handler fine | new plate 199, service 1 | new plate 199, pass 1 |
| reader 4% low on 2 mirrored rows (C and N), handler fine | new plate 145, pass 46, correction 9 | new plate 175, pass 24, correction 1 |
| reader 10% low in 2 mirrored blocks between the hand-pipetted columns (rows C to F in columns 4 to 9, rows K to N in columns 16 to 21), handler fine | service 199, new plate 1 | service 199, new plate 1 |
| 1 channel or tube draws only half, 3 times in 100 | service 135, pass 62, correction 2, new plate 1 | service 153, pass 46, new plate 1 |
<!-- end blind spots -->

## What the wire can and cannot carry

The first 2 come from reading the bytes that the real drivers write (`test_wire.py`):

- **PyLabRobot sends the EL406 whole uL.** Its driver writes `int(volume)`, so 26.9 uL goes out as
  26. The EL406 server here refuses fractions, and the harness rounds a correction to a whole uL. On
  a real EL406 it also depends on the cassette. Agilent lists cassettes that take steps of 1 uL (up
  to 50 uL), [5 uL](https://www.agilent.com/store/en_US/Prod-7170024/7170024) or 10 uL, and the loop
  does not choose one. If yours cannot deliver a suggested volume, calibrate it again instead.
- **The STAR takes tenths of a uL of piston travel.** Near 2 uL, the next step is 4% away. A request
  for 2 uL needs 1.95 uL of travel. It goes out as 2.0, which the driver's own liquid class counts
  as 2.04 uL.
- **Neither one names the liquid.** What comes out is whatever is in the EL406's lines or the
  STARlet's source plate. Only the person who put it there can vouch for it, so the record marks
  that step as witnessed, not confirmed.

## How it is wired

```
agent               the scripted agent, Claude Code, or any MCP client
  |                 MCP, 8 tools                              gateway.py
harness             the rules, the run record, the holds      harness.py
  |                 MCP, 1 server per instrument              clients.py
mover  EL406  LiCONiC  STARlet  reader  person                servers/
  |                 drivers
simulated instruments, which check what the drivers send      ../stations, servers/
  |
1 simulated bench   what is really in each well               bench.py
```

| Server | Instrument | How it is driven |
|---|---|---|
| `el406` | Agilent BioTek EL406 (dispenser and shaker) | PyLabRobot's `EL406` driver, on a simulated FTDI link |
| `star` | Hamilton STARlet, 8 channels | PyLabRobot's `STARDriver`, on a simulated USB link. The deck is made up from PyLabRobot's public labware |
| `incubator` | LiCONiC STX44 | PyLabRobot's legacy `ExperimentalLiconicBackend`, on a simulated serial link. Upstream marks some of its methods as untested (shaker, gas, swap station and sensors), and the loop uses none of those |
| `mover` | UFACTORY xArm 6 on a linear track | PyLabRobot's `XArm6` driver and this repository's unverified track class. Both use a simulated stand-in for the maker's SDK. The arm always uses the same position, and the track moves it to each instrument |
| `reader` | A stand-in for a BMG LABTECH PHERAstar FSX | **Not decoded.** An unverified draft class on a synthetic reader. Every command is a placeholder, written `TODO_n`. [How the real ones would be recovered](../stations/reader/drive.py) |
| `person` | A simulated person | Does exactly what is asked. Asked to service the wrong channel, they service the wrong channel |

**The harness cannot see the hidden truth.** The bench holds it, and only the simulated instruments,
the simulated person and the scoring of a finished run open the bench. `test_walls.py` checks the
imports.

## The rules

The harness enforces these whatever the agent asks for. They are written out in full in
[harness.py](harness.py), and each one has tests.

1. No cells and no compounds without a certificate for both handlers. The EL406 is always checked
   first, because it adds the diluent to the STARlet's dye plate too. The STARlet is checked only if
   the EL406 has passed since the last assay plate, and since the EL406 or the reader last failed,
   was corrected or was serviced.
2. A certificate covers only volumes between the smallest and the largest one checked.
3. It lasts for 3 assay plates. It ends early after a correction, a service, a failed check or a
   reader fault, or when an assay plate fails its own controls. The STARlet's also ends when any
   of that happens to the EL406, whose diluent was on the STARlet's dye plate.
4. A correction comes only from the latest check, and the handler then needs a new check. The
   errors that corrections make up for add up, to at most 25% of what was asked for.
5. **No testing until it passes.** After a failed check, the handler is not checked again until its
   correction is applied, or every part the check named is serviced. Servicing anything else does
   not count.
6. A round counts only if both handlers pass again after it. If one of them fails, is corrected or
   is serviced before it has passed, the round is set aside. So is every open round when the reader
   fails or is serviced, and a round whose plate fails its own controls. The first dye plate that
   cannot be trusted changes nothing. The next one that counts against the reader is treated as a
   reader that failed (see `repeat` above).
7. A nomination rests only on rounds that count, and waits until no round is open.
8. After an error, an answer that never came, or anything unexpected inside the harness, the run is
   on hold, even if that cannot be written down. The harness sends nothing more. The driver of the
   failed step may still clean up: the EL406's homes its motors and ends its batch, and the
   STARlet's raises its channels. No tool clears a hold. A person looks, and the work goes on in a
   new run.
9. Plates and services are limited.

**An agent can still drop a round it does not like.** It sees a round's results before the round
counts, and can ask for a service that sets the round aside. The record shows it.

Each instrument step is written to the run record before it is sent and again when it is answered.
The record is autonomous-lab's hash-chained `RunRecord`. The chain shows edits and reordering. It
does not show lines cut from the end, or a record rewritten from scratch.

<!-- sample -->
In the recorded run ([sample/](sample)), 12 requests from the agent became 175 instrument steps and 37,916 messages to the STARlet. Its record has 377 lines, and the hash chain verifies. Looking at the status or the model changes nothing, so it is not recorded.
<!-- end sample -->

## Run it

You need [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/) on macOS or Linux, or on
Windows with WSL. Get the files, then run the other commands from the same folder:

```bash
git clone https://github.com/di-omics/plr-lab-world && cd plr-lab-world
uv run python -m loop.run                       # 2 faults, through every layer (about 2 min)
uv run python -m loop.run --help                # the other scenarios
uv run python -m loop.run --lose star           # lose an answer: the run goes on hold
uv run python -m loop.run --fast                # the same rules without the drivers (about 1 s)
uv run python -m loop.run --fast --without-dye-check --scenario weak_channel  # a weak channel's cost
uv run python -m loop.study                     # the numbers above, again (a few minutes)
uv run pytest loop                              # the tests
```

`--fast` and the study leave out the drivers, so thousands of plates take minutes. `test_fast.py`
runs a failed check, its correction, 2 passes and 1 round with the real drivers and without them.
Every well and every answer has to match.

### Put an agent in charge

```bash
uv run python -m loop.run --new loop/runs/agent --scenario short_draws --seed 12
```

Then open the repository in Claude Code and approve the `in-vitro-loop` server from
[.mcp.json](../.mcp.json). Ask it to find the strongest compound. Another MCP client can start the
same server with `LOOP_RUN` set to the folder's full path:

```bash
LOOP_RUN=/path/to/plr-lab-world/loop/runs/agent uv --directory /path/to/plr-lab-world run python -m loop.gateway
```

- **1 folder holds 1 run.** Once the agent has made a request, closing the client ends the run. For
  the next one, make a folder such as `loop/runs/agent-2`, and start Claude Code with
  `LOOP_RUN=loop/runs/agent-2 claude`.
- **Give the client a long tool timeout,** at least 15 minutes. A request usually takes about 20
  seconds. If one is cancelled or times out during a step, the run goes on hold.
- **Give the agent the gateway, never an instrument server.** The rules live in the harness, and a
  client that starts an instrument server on its own goes around them.
- **For a fair test, give the agent only the gateway.** An agent that can read files can open the
  bench file and see the hidden faults. `scenarios.py`, the tests and the page give away the
  scenarios too. Let someone else make the folder, because a scenario's name can be a hint.
- **There is no switch to real hardware** in these servers.

You can also use the tools from a shell (`uv run python -m loop.call --help`). The scripted agent
([agent.py](agent.py)) just follows each verdict. It shows what the harness does, not how well a
language model would decide. [blind_run/](blind_run/README.md) holds a run with a Claude agent in
charge, made with an earlier version of this code: what it did, what it found, and what it found
confusing.

### Check a real liquid handler

The check itself needs no robot driver. It fits a handler with 8 channels that moves 2, 5 and 20 uL,
or an 8-tube dispenser that moves 20, 30 and 40 uL. For the dispenser, write `el406` instead of
`star`:

```bash
uv run python -m loop.score star --recipe              # the dye, the amounts, the order of the steps
uv run python -m loop.score star --layout > plate.csv  # what goes into each well
uv run python -m loop.score star first.csv second.csv  # your 2 reads: the verdict, channel by channel
```

To try it without a plate, score a plate from the recorded run, where channel 6 gives too little:

```bash
uv run python -m loop.score star loop/sample/DYE-03-first.csv loop/sample/DYE-03-second.csv
```

**No real plate has been judged with it yet.** Try it first on a handler you trust, and set your own
limits in [dye.py](dye.py).

- **Each read is a CSV of 16 rows with 24 numbers,** row A at the top, with no header and no row
  letters. The numbers are **raw absorbance** near 554 nm, with path length correction and blank
  correction off. Path length correction turns amounts into concentrations, and a perfect handler
  would fail. Blank correction subtracts the wells where the reader expects the blanks, but after
  half a turn, other wells sit there.
- **Turn the plate for the second read, but do not turn its numbers back.** Save them just as the
  reader reports them. If the files look mixed up, come from 2 plates or belong to the other layout,
  the command says so.
- **Which tube fills which rows is inferred from PyLabRobot, not checked.** Before you service a
  tube, dispense dye from 1 tube at a time into an empty plate, and look which rows it fills.
- **If it suggests other volumes, check them with a new plate.** Tell the command what you asked
  for, or its next suggestion will be wrong. For example, `--asked 6=2.5,6.25,25` is for channel 6
  and `--asked all=22,33,44` is for all 8 tubes.

## Sources

- PyLabRobot at commit
  [182f92e](https://github.com/PyLabRobot/pylabrobot/tree/182f92eab9f81b1f50c43b833420642bf8b0fb02):
  the drivers, the liquid class and the labware sizes.
- The simulated dye's absorbance is the starting value in the
  [Agentic Lab Guide](https://github.com/di-omics/agentic-lab-guide/blob/main/code/dye_design.py).
  The check does not rely on it.
- Rhodamine B absorbs near 553 nm, and concentrated solutions have a second, stronger band near 515
  nm: [arXiv:2111.12671](https://arxiv.org/abs/2111.12671). The paper gives no concentration for its
  absorption spectra (its 0.5 to 2 g/L solutions in water were for fluorescence), so it does not say
  whether this matters below 30 uM, where these plates stay. On target, the stock wells and the
  handler's wells end at similar concentrations (10 to 19 uM). The standards span 3 to 29 uM, so
  check that your reader and dye give a straight line over that range.
- Rhodamine B can go into silicone: [Micromachines 13:713
  (2022)](https://www.mdpi.com/2072-666X/13/5/713). A silicone channel 35 cm long took up about 10%
  of it at 20 uM, and about 90% at 1 uM, at 400 uL per hour. That is a much longer contact than in
  a dispenser, so it shows that this can happen, not how much a dispenser would lose.
- [ISO 23783-2:2022](https://www.iso.org/standard/76958.html) lists a single-dye photometric method.
  This check is of that kind and **does not claim to conform to it**. Only the [public
  preview](https://cdn.standards.iteh.ai/samples/76958/8cdddca8062a485ebd69c376f77bb606/ISO-23783-2-2022.pdf)
  was read. There, that method asks for a reader that measures at 492 and 620 nm, and covers 0.25 to
  20 uL in 384-well plates. This check reads Rhodamine B near 554 nm only, with no second
  wavelength, and the EL406's 30 and 40 uL are outside that range.
- Z-prime: Zhang, Chung and Oldenburg, *J Biomol Screen* 4:67-73 (1999).
- The PHERAstar FSX reads absorbance from 220 to 1000 nm with a spectrometer. For fluorescence and
  luminescence, it uses optic modules and photomultipliers:
  [BMG LABTECH](https://www.bmglabtech.com/en/pherastar-fsx/).
