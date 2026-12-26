# Tune sanity check (list item 3), 50GPHJ, 26 Nov 2026

    python car\tunecheck.py TUNED.bin [more.bin ...] [--stock STOCK.bin] [--turbo 1.4] [--out report.txt]

It runs the virtual-car WOT pull (`VIRTUAL_CAR_50GPHJ.md`: 3rd gear, from 2000 rpm, pedal flat,
to 6500 rpm) on the stock file and on each tune. The report is a list of findings plus a
stock-vs-tune table every 500 rpm: rlsol, rl, plsol, boost, lambda target, ignition,
injector duty, wastegate duty. About 25 s per file.

## Checks
| Check | Level |
|---|---|
| Level-2 monitoring checksums (static; regions from the table at 0x17C7C: 0x34000-0x36CAF, 0x17C8C-0x17C9B, 0x17800-0x17CAB) | FAIL |
| ECU resets during the run, with the reset site and what trips it | FAIL (0xDD60C: WARN) |
| pressure-unit calibrations (PVDE, DSUGRAD) scaled together (static) | WARN |
| pull does not reach 6500 rpm | FAIL |
| load request cut with the pedal flat, with the active limiter (B_NMAX, vmax, B_SA fuel cut, B_KRDWS knock safety) | FAIL |
| actual load far below the request (boost not delivered, wastegate stuck) | WARN |
| boost request beyond the boost sensor's range (from cal 0x171A2 / 0x171A4) | WARN |
| injector duty > 85 % / > 100 % | WARN / FAIL |
| lambda target leaner than stock at the same rpm and higher load | WARN |
| boost over the request by more than stock overshoots | WARN |
| fault paths set in the tune's run but not in stock's | WARN |
| request above what the model turbo makes | INFO |

## Limits of the bench
- MAF: the model servos the MAF input until the ECU reads the model airflow, so a MAF
  scaling change is absorbed, not checked.
- Turbo: a simple K24-like model, max 1.4 bar at 100 % wastegate duty, fading above 4500 rpm
  (`--turbo` to change it). Bigger-turbo tunes read as "request above what the turbo makes".
- Hardware: stock MAF and ambient sensor; the boost sensor follows the tune's pressure unit
  (5120-type tunes get a 3-bar-type sensor, `Car.pscale` from PVDE). A tune whose own
  calibrations disagree on the unit is reported (`pressure_unit_check`).
- Knock: no knock is modelled; ignition is reported, not judged.
- The monitoring ASIC is a stand-in that follows the ECU's own question check; its answers
  are not verified. A 0xDD60C reset is still reported (WARN) if it ever shows.

## First run: 10 files from the archive (`car/tunecheck_results_2026-11-26.txt`)
Rerun the same evening on the fault-free virtual car (throttle test, cams, lambda; see
VIRTUAL_CAR_50GPHJ.md): the same findings, and **no 0xDD60C reset on any file**. That reset
was the bench: the stand-in monitoring ASIC stepped its question every 4 frames, but at
5000+ rpm the ECU's 10 ms frames stretch to ~11.9 ms against a ~46.5 ms check, so the
question slipped every few seconds (+3 on counter 0x30335D, reset at 13). The ASIC now steps
on the ECU's own check (`UMAsic.sync`, 0x300E6B), as the real module does on the answer. Throttle top raised to raw 945 for it: tunes that ask for the
throttle fully open (F446 4092) otherwise set SFPDVER and go to limp mode on the bench.
| File | Result |
|---|---|
| HiltonStage1-Man50GPHJ | nothing found |
| Volvo_S60 R_Man_2005+_Stage_1 | lambda target 0.83 at 6250 rpm vs stock 0.79, at higher load |
| S60R_AWD_STAGE_2_v3 | load 150-155 % vs request 200 % (boost request 2.56 bar above the model turbo) |
| 05S2, 05+M66-S2maxCC | injector duty 93-96 % at 6500 rpm; boost request 2.56 bar |
| 05+ M66 S1, 15-16psi | nothing found (the earlier 0xDD60C resets were the bench) |
| **05M66STOCK (EU)** | **monitoring checksum wrong for 0x17800-0x17CAB** -> resets from key-on (0x3685E) |
| **05RStage4** | **incomplete 5120 conversion**: PVDE halved but DSUGRAD (0x27286, ambient sensor gradient) left at stock -> ambient reads 2x -> SFPDSU / SFPPUR / SFPDSL / SFPPVDR from key-on, boost control in its fallback (wastegate fixed 30 %), load 130 % vs 240 % requested |
| 5120-v1.12 | nothing found: a consistent 5120 tune (pressure unit 2x, bigger injectors: duty ~2/3 of stock) |

**5120 tunes (pressure unit x2).** The tune doubles the ECU's pressure unit and halves the
boost-sensor gain for a 3-bar sensor. The bench now takes the unit from the file (PVDE
0x171A0 = 1013 mbar in the tune's unit; stock 12967) and scales its boost sensor to match
(`Car.pscale`); the report converts plsol back to mbar. Before that the bench fed a stock
sensor signal, the ECU read 2 bar at idle, and 5120-v1.12 failed with SFPLDO and a load cut
that a car with the right sensor would not have. `pressure_unit_check` compares PVDE and
DSUGRAD: both must move together.

The checksum finding was confirmed by summing the region by hand: the stored sum at 0x17CA4
does not match the data in that file; every other file is correct.
- Since 26 Nov (evening) the virtual car's VVT works (see VIRTUAL_CAR_50GPHJ.md), so the ECU's
  load model tracks its request more closely. Numbers differ from
  `car/tunecheck_results_2026-11-26.txt`, which was made with the cams parked.
