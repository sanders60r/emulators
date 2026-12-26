# Emulators

Cycle-accurate virtual machines for stock engine-control units. Each one boots the
real, unmodified ECU firmware, runs an engine/plant model around it, and answers a
real diagnostic tool (Antler) over a virtual J2534 or K-line cable — so flashing,
logging and tuning can be developed and regression-tested against a software ECU
instead of a car on a bench.

## Platforms

Four platforms sit side by side as peers (this is why the workspace is `emulators`,
not `ME7_Emulator` — it is not only ME7):

| Dir | ECU | Core | Vehicles |
| --- | --- | --- | --- |
| `me7/` | Bosch ME7.0 / ME7.0.1 | Infineon C167 | Volvo P1/P2 20/40/50/60-series + 20FWHJ |
| `me9/` | Bosch ME9 | PowerPC MPC56x | Volvo P1 (8 programs), P2 V70, Ford Focus |
| `denso/` | Denso | Renesas SH-2 / SH-2A | Volvo P3 (6 builds) |
| `vag/` | Bosch ME7.5 | Infineon C167 | VAG / Audi 1.8T R4, 2.7T V6, 4.2 V8 (multi-variant) |

### Status (as of 25 Dec 2026)

- **me7** — finished for the in-scope families: every build boots, idles closed-loop,
  pulls to the limiter, runs a full cold-OBD cycle with zero resets, and Antler
  reads/flashes/logs it over the virtual cable.
- **me9** — finished for the 8 Volvo P1 programs (closed-loop, CAN logging byte-exact,
  cross-checked against a real C30 log). P2 and Ford boot and log but stop at the
  immobiliser/PATS line.
- **denso** — all 6 builds boot, run a closed engine model (2 MB crank/cam included)
  and log byte-exact, up to the immobiliser fuel-cut. A mean-value **air path**
  (`denso/plant.py`) adds a pedal->load response: Denso has no MAF, so load comes from
  a manifold-pressure sensor, and the plant solves the manifold pressure for the
  commanded throttle and drives that sensor, so the ECU's own load (CalcLoad /
  AirCharge) follows the pedal with boost on the turbo engines. `denso/test_plant.py`
  checks it, `python denso/plant.py` prints a pull. Air path only; the immobiliser
  fuel-cut line is untouched.
- **vag** — runs an engine model across the whole ME7.5 family. The 60-2 crank
  (CC15/P2.15) and intake cam (CC8/P2.8) are wired and the air/fuel/temperature sensors
  are fed, so each ECU reaches a believable idle with injection active. A per-ECU
  registry (`vag/car/registry.py`, built from the ME7Logger maps) + one generic driver
  (`vag/car/vagcar.py`) cover **11 variants** today — all seven 1.8T R4 builds, three
  2.7T V6 (`4B/8D 0907551`), and the 4.2 V8 (`4D0907558S`) — which share the same C167
  crank/cam channels; the fleet idle test is `vag/tests/test_engine_idle.py` +
  `test_fleet_idle.py`. A mean-value **air path** (`vag/car/plant.py`, ported from me7)
  now closes the loop from pedal to load: for the throttle angle the ECU actually reads
  it solves the manifold pressure where throttle flow balances cylinder flow, then servos
  the MAF so the measured air agrees with the throttle. That gives a smooth, monotonic
  load response (idle ~2.8 g/s up to full load, with boost building on the turbo engines)
  instead of the limp value the ECU substitutes when the MAF is forced on its own;
  `vag/tests/test_plant.py` checks it, and `python vag/car/plant.py` prints a pull. Adding
  another variant is just dropping its bin in the archive if its map is already in the
  registry. One straggler (`4Z7907551R`) boots but does not sync on the shared tester
  EEPROM. Warm closed-loop lambda, cam adaptation, and byte-matched per-engine calibration
  sit in the same data-gated tier held for every platform.
  Originally a snapshot of the separate Flash Suite (Audi) project.

All four platforms now close the loop from **pedal to load**: me7 and VAG servo the
air-mass meter to a throttle-consistent model, me9 does the same through its HFM, and
Denso — which has no MAF — drives its manifold-pressure sensor instead (speed density).
In every case the model stops at the air path: fuelling, closed-loop lambda and the
immobiliser/fuel-cut lines are left exactly as they were.

A full per-platform gap analysis lives in the project doc "Emulator completion gap
analysis".

## Testing

One command runs every platform's self-tests and prints a single pass/fail:

```
python run_tests.py          # core + firmware benches
python run_tests.py --core   # only the tests that need no firmware image
python run_tests.py --list   # show the entries without running them
```

The **core** tier needs no firmware and runs anywhere (a clean clone, CI): it proves
the me9 PowerPC core, the Denso SH-2E/SH-2A cores, and the Denso restyling SBL
(flash-core, UDS and CAN flash sessions, VBF wrap) are byte-correct. The **bench**
tier needs an ECU image from the archive and boots the real firmware (VAG idle +
fleet, the VAG flash write and air-path pedal->load, the me7 reference boot/pull/fault
scan); each one **skips cleanly** when its
bin is absent, so a machine without the archive still gets a green core run. Heavier
archive-wide sweeps (full boot scores, Python-vs-C lockstep, end-to-end flash) need an
sw list or an archive path and are printed as manual commands at the end of a run.

## What is *not* in this repo

- **Stock firmware images, RAM dumps and logging libraries** are manufacturer IP and
  are not committed. The emulators read them from an external archive, by default
  `D:\Foundation\ECU_File_Archive` (and write logging XML to `D:\Foundation\ME7_Logging_Library`).
  Set the `ME7_FOUNDATION` environment variable to point elsewhere.
- **Compiled cores** (`*.dll`) are build outputs — rebuild them with each platform's
  `build_*.bat` (or the equivalent zig/gcc command noted in the platform README).
- **Vendor hardware manuals** (`denso/docs/`) and bulk generated analysis data
  (`*.csv`, `out/` research outputs) are kept locally but not tracked.

## Boundaries (intentional, not gaps)

The emulators deliberately do **not** defeat the immobiliser / anti-theft / start-enable
exchange, nor mask emissions-readiness monitors. Engine-running states that sit behind
those lines are reached only by holding the relevant lock clear in simulation; the
challenge-response itself is left unmodelled on purpose.

## Provenance

`vag/` began as a snapshot lifted from the separate Flash Suite (Audi) project; its
shared C-core primitives originate from the Volvo ME7 core. Keeping it in sync with
Flash Suite is a known open item.
