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
| `vag/` | Bosch ME7.5 | Infineon C167 | VAG / Audi 1.8T 360101 |

### Status (as of 25 Dec 2026)

- **me7** — finished for the in-scope families: every build boots, idles closed-loop,
  pulls to the limiter, runs a full cold-OBD cycle with zero resets, and Antler
  reads/flashes/logs it over the virtual cable.
- **me9** — finished for the 8 Volvo P1 programs (closed-loop, CAN logging byte-exact,
  cross-checked against a real C30 log). P2 and Ford boot and log but stop at the
  immobiliser/PATS line.
- **denso** — all 6 builds boot, run a closed engine model (2 MB crank/cam included)
  and log byte-exact, up to the immobiliser fuel-cut.
- **vag** — the 1.8T 360101 boots, is fully exercisable over K-line, and now runs an
  engine model: the 60-2 crank (CC15/P2.15) and intake cam (CC8/P2.8) are wired, the
  air/fuel/temperature sensors are fed, and the ECU reaches a believable idle (900 rpm,
  ~2.8 g/s, ~16 % load, lambda 1.00, injection active) — see `vag/car/carsim_360101.py`
  and `vag/tests/test_engine_idle.py`. Closed-loop lambda and cam adaptation (fully warm,
  exact cam pattern) sit in the same data-gated plant-calibration tier held for every
  platform. Originally a snapshot of the separate Flash Suite (Audi) project.

A full per-platform gap analysis lives in the project doc "Emulator completion gap
analysis".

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
