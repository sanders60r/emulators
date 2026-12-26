# Log replay (list item 5), 26 Nov 2026

    python car\replay.py LOG.csv [--bin BIN] [--out side_by_side.csv] [--report report.txt]
    python car\replay.py LOG.csv --bin STOCK.bin --vs TUNE.bin [--report report.txt]
    python car\replay.py --make-log synthetic.csv [--bin BIN]

The virtual 50GPHJ car is driven by a logged drive instead of the engine model:
- **rpm** (`nmot_w`) -> crank signal
- **pedal** (`wped_w` %) -> pedal duty, through the bin's own pedal characteristic, measured
  at start (13 points)
- **airflow** (`mshfm_w`) -> MAF input servoed until the ECU reads the logged kg/h; without it the
  engine model supplies the airflow at the logged boost
- **boost** (`pvdkds_w`) -> boost sensor
- **speed** (`vfzg_w`) -> ABS speed frame on CAN
- **coolant** (`tmotlin`) -> coolant sensor

Then, at every log row, the emulated ECU's own outputs are read: rl, rlsol, plsol, ldtvm, zwout,
lamsbg, te, wdkba, rlmax.

Two uses:
1. **Check against the car**: same bin as the car. Mean difference, mean |difference|,
   correlation per channel, and the row where they part most. This shows where the bench and the
   real ECU disagree (bench models, or the car doing something the log does not show).
2. **What would this tune have done on this drive** (`--vs`): the same log on two bins, per 500 rpm
   band. The inputs are held to the log, so this is the ECU's decisions under identical
   conditions (load and boost request, wastegate duty, ignition, lambda target, injection), not a
   prediction of the boost the new tune would make.

The time column may be in seconds or ms. The delimiter is detected, and names are matched with or
without `_w`.

## Checked so far: only on a synthetic log
`car/replay_out/synthetic_pull_50GPHJ.csv` is a virtual 3rd-gear pull: 164 rows at 10 Hz, in
Antler columns. Replayed on the same bin (`replay_selfcheck.txt`):

| channel | mean abs difference | correlation |
|---|---|---|
| rl | 1.2 % | 0.998 |
| rlsol | 1.3 % | 0.985 |
| plsol | 15 mbar | 0.969 |
| ldtvm | 0.8 % | 0.977 |
| zwout | 0.3 deg | 0.975 |
| lamsbg | 0.00 | 0.990 |
| te | 0.12 ms | 0.998 |

The largest differences are single rows at the tip-in (one 100 ms sample of lag).
`vs_HiltonStage1.txt` is the same log on HiltonStage1-Man50GPHJ. That tune asks for up to
~250 mbar more boost from 2500 to 4500 rpm and +17 % load. It runs lambda 0.84 from 2000 rpm
(stock: 1.00 until ~3000), retards ignition 2-5 deg in the midrange, and adds 10-20 % injection
time.

## Needed next
Real car logs. Antler writes them to `Logs` next to Antler.exe, which is outside D:\Foundation;
the bench cannot reach that folder from here. Copying a few (a full-channel pull and a Fueling
or Boost profile log of the 50GPHJ car) into `D:\Foundation\emulators\me7\logs\` is enough.
