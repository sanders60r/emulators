# ME7 40- and 50-series check, 2026-12-15

Every 40* and 50* stock software in the catalog (24 builds, one clean stock read each) run on the
ME7 emulator: survey, 150 s start tests from 20 C and warm, an engine-running write check of every
channel in each logging file, and every XDF object checked against the flash read map.
All rows are in `fifty_series_check_2026-12-15.csv` next to this file.

## B1. Boot, crank, full-load pull

`car/survey.py --jobs 12` (key-on, crank, idle, 4000 rpm full load): idle rpm, relative load rl and
requested load rlsol at the 4000 rpm point, resets, stored and pending faults.

| software | idle rpm | rl @4000 | rlsol @4000 | resets | stored faults | pending |
|---|---|---|---|---|---|---|
| 50GPHJ | 900 | 85.9 | 105.9 | - | 0 | - |
| 50GSHJ | 900 | 117.0 | 134.9 | - | 0 | - |
| 50GMHJ | 900 | 86.0 | 105.9 | - | 0 | - |
| 50GRHJ | 900 | 116.9 | 135.0 | - | 0 | - |
| 50GNHJ | 900 | 86.0 | 105.9 | - | 0 | - |
| 50QFHJ | 807 | 71.0 | 116.6 | - | 0 | - |
| 50QGHJ | 852 | 66.7 | 100.7 | - | 0 | - |
| 50QHHJ | 852 | 66.6 | 100.7 | - | 0 | - |
| 50QKHJ | 852 | 67.5 | 100.7 | - | 0 | - |
| 50WRHJ-H8 | 900 | 124.4 | 161.5 | - | 0 | - |
| 50WRHJ-H9Z | 900 | 86.2 | 105.9 | - | 0 | - |
| 50WRHJ-H10 | 900 | 86.0 | 105.9 | - | 0 | - |
| 50WRHJ-Z5 | 900 | 121.7 | 117.6 | - | 0 | - |
| 50WRHJ-Z6 | 900 | 121.7 | 117.6 | - | 0 | - |
| 50WRHJ-Z8Z | 900 | 85.1 | 109.5 | - | 0 | - |
| 40GPHJ | 900 | 113.8 | 119.4 | - | 0 | - |
| 40GSHJ | 900 | 119.8 | 118.1 | - | 0 | - |
| 40GMHJ | 900 | 121.9 | 118.1 | - | 0 | - |
| 40LLHJ | 807 | 70.1 | nan | - | 0 | - |
| 40LPHJ | 807 | 70.1 | nan | - | 0 | - |
| 40LRHJ | 807 | 70.3 | nan | - | 0 | - |
| 40LNHJ | 807 | 70.4 | nan | - | 0 | - |
| 40LISC | 807 | 67.5 | nan | - | 0 | - |
| 40LKMA | 807 | 67.6 | 0.0 | - | 0 | - |

The Q- and L-type builds (50Q*, 40L*) idle at 807-852 rpm and run a lower rl at this point: they
use a different torque structure (no rlsol word on 40L*). 50Q* rl moved from about 76 to 67 when
the immobiliser bit was corrected (the old bench cut injection on part of the cylinders).
50WRHJ-H9Z, H10 and Z8Z moved from about 103-107 to 85-86 (now the same as 50GPHJ) when the
coolant input was fixed: the bench fed the hot-range sensor through the cold-range curve, so
these ECUs read 139.5 C at 90 C and ran their hot-engine corrections (`addrs.tmot_curve2`).

### O2 closed loop (start tests, 150 s)

B_LR = lambda control active. "first" is the time it first went to 1; it held (no drop back) in
every run. SFP = stored fault paths at the end, with their status.

| software | cold 20 C: first B_LR | warm: first B_LR | resets | faults stored at 150 s |
|---|---|---|---|---|
| 50GPHJ | 13.8 s | 70.6 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPNDR |
| 50GSHJ | 13.8 s | 69.6 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPMFB, SFPNDR |
| 50GMHJ | 13.8 s | 70.5 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPNDR |
| 50GRHJ | 13.8 s | 69.3 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPMFB, SFPNDR |
| 50GNHJ | 13.8 s | 70.2 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPNDR |
| 50QFHJ | 8.4 s | 8.6 s | 0/0 | none |
| 50QGHJ | 9.9 s | 59.3 s | 0/0 | none |
| 50QHHJ | 9.9 s | 60.4 s | 0/0 | SFPSF15T, SFPSF2T |
| 50QKHJ | 9.9 s | 58.9 s | 0/0 | SFPSF15T, SFPSF2T |
| 50WRHJ-H8 | 14.0 s | 69.4 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPMFB |
| 50WRHJ-H9Z | 13.8 s | 70.3 s | 0/0 | SFPELOL, SFPFST, SFPHTRM |
| 50WRHJ-H10 | 13.8 s | 70.8 s | 0/0 | SFPELOL, SFPFST, SFPHTRM |
| 50WRHJ-Z5 | 13.8 s | 69.4 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPMFB |
| 50WRHJ-Z6 | 14.0 s | 69.4 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPMFB |
| 50WRHJ-Z8Z | 13.8 s | 71.2 s | 0/0 | SFPELOL, SFPFST, SFPHTRM |
| 40GPHJ | 14.0 s | 80.1 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPLKVDK, SFPLLRH |
| 40GSHJ | 14.0 s | 69.7 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPLLRH |
| 40GMHJ | 14.0 s | 69.4 s | 0/0 | SFPELOL, SFPFST, SFPHTRM, SFPLLRH, SFPMFB |
| 40LLHJ | 8.4 s | 8.6 s | 0/0 | none |
| 40LPHJ | 8.4 s | 8.6 s | 0/0 | none |
| 40LRHJ | 8.4 s | 8.6 s | 0/0 | SFPSF15T, SFPSF2T |
| 40LNHJ | 8.4 s | 8.6 s | 0/0 | SFPSF15T, SFPSF2T |
| 40LISC | 8.4 s | 8.6 s | 0/0 | none |
| 40LKMA | 8.4 s | 8.6 s | 0/0 | none |

What the remaining stored faults are (all from parts of the car the bench does not model, none
from the engine model itself):

- SFPHTRM: the cooling fan / HTR module.
- SFPFST: the fuel level sensor.
- SFPELOL: a car-side input not identified yet (seen on every G / WR build, never on Q / L).
- SFPMFB: MIL request line feedback (H8, Z5, Z6 only).
- SFPNDR (50G*): DECOS low-pressure fuel control. SFPLLRH, SFPLKVDK (40G*): idle control and a
  knock-control check. SFPSF15T / SFPSF2T (50QHHJ, 50QKHJ, 40LRHJ, 40LNHJ): status 0x82, noted
  but not stored.

## B2. Logging channels, engine running

Each channel's address is watched with the RAM write map (C core) through key-on, idle, cruise,
a full-load pull to 6200 rpm and overrun:

- **confirmed**: written by ECU code while the engine runs (and, for the common channels, a
  plausible value at idle / full load);
- **suspect**: written only while the ECU initialises, or an implausible value;
- **not written**: no code write at all.

"PID table" = the software's own identifier table (`*_PID_RAM.csv`) gives the same address.

| software | file | channels | confirmed | suspect | not written | agrees with PID table | not in PID table | PID table differs |
|---|---|---|---|---|---|---|---|---|
| 50GPHJ | 50GPHJ_5120_Params.xml | 88 | 87 | 1 | 0 | 63 | 25 | 0 |
| 50GPHJ | 50GPHJ_Full_Params.xml | 1622 | 1262 | 360 | 0 | 1306 | 316 | 0 |
| 50GPHJ | 50GPHJ_Params.xml | 89 | 88 | 1 | 0 | 64 | 25 | 0 |
| 50GSHJ | 50GSHJ_Full_Params.xml | 1547 | 1280 | 267 | 0 | 1179 | 368 | 0 |
| 50GSHJ | 50GSHJ_Params.xml | 94 | 93 | 1 | 0 | 64 | 30 | 0 |
| 50GMHJ | 50GMHJ_Full_Params.xml | 1541 | 1248 | 293 | 0 | 1197 | 344 | 0 |
| 50GMHJ | 50GMHJ_Params.xml | 89 | 88 | 1 | 0 | 64 | 25 | 0 |
| 50GRHJ | 50GRHJ_Full_Params.xml | 1576 | 1298 | 278 | 0 | 1197 | 379 | 0 |
| 50GRHJ | 50GRHJ_Params.xml | 93 | 92 | 1 | 0 | 64 | 29 | 0 |
| 50GNHJ | 50GNHJ_Full_Params.xml | 1654 | 1289 | 365 | 0 | 1306 | 348 | 0 |
| 50GNHJ | 50GNHJ_Params.xml | 89 | 88 | 1 | 0 | 64 | 25 | 0 |
| 50QFHJ | 50QFHJ_Full_Params.xml | 907 | 713 | 194 | 0 | 541 | 366 | 0 |
| 50QFHJ | 50QFHJ_Params.xml | 86 | 85 | 1 | 0 | 34 | 52 | 0 |
| 50QGHJ | 50QGHJ_Full_Params.xml | 903 | 706 | 197 | 0 | 541 | 362 | 0 |
| 50QGHJ | 50QGHJ_Params.xml | 86 | 85 | 1 | 0 | 34 | 52 | 0 |
| 50QHHJ | 50QHHJ_Full_Params.xml | 911 | 715 | 196 | 0 | 542 | 369 | 0 |
| 50QHHJ | 50QHHJ_Params.xml | 88 | 87 | 1 | 0 | 34 | 54 | 0 |
| 50QKHJ | 50QKHJ_5120_LDRPID_Params.xml | 16 | 16 | 0 | 0 | 9 | 7 | 0 |
| 50QKHJ | 50QKHJ_Full_Params.xml | 943 | 743 | 200 | 0 | 545 | 398 | 0 |
| 50QKHJ | 50QKHJ_LDRPID_Params.xml | 16 | 16 | 0 | 0 | 9 | 7 | 0 |
| 50QKHJ | 50QKHJ_Params.xml | 89 | 88 | 1 | 0 | 34 | 55 | 0 |
| 50WRHJ-H8 | 50WRHJ-H8_Full_Params.xml | 1526 | 1251 | 275 | 0 | 1200 | 326 | 0 |
| 50WRHJ-H8 | 50WRHJ-H8_Params.xml | 89 | 88 | 1 | 0 | 64 | 25 | 0 |
| 50WRHJ-H9Z | 50WRHJ-H9Z_5120_Params.xml | 88 | 87 | 1 | 0 | 63 | 25 | 0 |
| 50WRHJ-H9Z | 50WRHJ-H9Z_Full_Params.xml | 1625 | 1275 | 350 | 0 | 1308 | 317 | 0 |
| 50WRHJ-H9Z | 50WRHJ-H9Z_Params.xml | 89 | 88 | 1 | 0 | 64 | 25 | 0 |
| 50WRHJ-H10 | 50WRHJ-H10_5120_Params.xml | 85 | 84 | 1 | 0 | 64 | 21 | 0 |
| 50WRHJ-H10 | 50WRHJ-H10_Full_Params.xml | 1600 | 1262 | 338 | 0 | 1280 | 320 | 0 |
| 50WRHJ-H10 | 50WRHJ-H10_Params.xml | 86 | 85 | 1 | 0 | 64 | 22 | 0 |
| 50WRHJ-Z5 | 50WRHJ-Z5_Full_Params.xml | 1485 | 1226 | 259 | 0 | 1185 | 300 | 0 |
| 50WRHJ-Z5 | 50WRHJ-Z5_Params.xml | 83 | 81 | 2 | 0 | 64 | 19 | 0 |
| 50WRHJ-Z6 | 50WRHJ-Z6_Full_Params.xml | 1490 | 1232 | 258 | 0 | 1185 | 305 | 0 |
| 50WRHJ-Z6 | 50WRHJ-Z6_Params.xml | 88 | 87 | 1 | 0 | 64 | 24 | 0 |
| 50WRHJ-Z8Z | 50WRHJ-Z8Z_Full_Params.xml | 1579 | 1236 | 343 | 0 | 1277 | 302 | 0 |
| 50WRHJ-Z8Z | 50WRHJ-Z8Z_Params.xml | 89 | 83 | 6 | 0 | 64 | 25 | 0 |
| 40GPHJ | 40GPHJ_Full_Params.xml | 1665 | 1293 | 372 | 0 | 1293 | 372 | 0 |
| 40GPHJ | 40GPHJ_Params.xml | 91 | 85 | 6 | 0 | 61 | 30 | 0 |
| 40GSHJ | 40GSHJ_Full_Params.xml | 1635 | 1283 | 352 | 0 | 1275 | 360 | 0 |
| 40GSHJ | 40GSHJ_Params.xml | 91 | 90 | 1 | 0 | 61 | 30 | 0 |
| 40GMHJ | 40GMHJ_Full_Params.xml | 1515 | 1236 | 279 | 0 | 1185 | 330 | 0 |
| 40GMHJ | 40GMHJ_Params.xml | 88 | 87 | 1 | 0 | 61 | 27 | 0 |
| 40LLHJ | 40LLHJ_Full_Params.xml | 910 | 716 | 194 | 0 | 539 | 371 | 0 |
| 40LLHJ | 40LLHJ_Params.xml | 81 | 81 | 0 | 0 | 34 | 47 | 0 |
| 40LPHJ | 40LPHJ_Full_Params.xml | 926 | 728 | 198 | 0 | 540 | 386 | 0 |
| 40LPHJ | 40LPHJ_Params.xml | 83 | 78 | 5 | 0 | 34 | 49 | 0 |
| 40LRHJ | 40LRHJ_Full_Params.xml | 917 | 732 | 185 | 0 | 543 | 374 | 0 |
| 40LRHJ | 40LRHJ_Params.xml | 83 | 83 | 0 | 0 | 34 | 49 | 0 |
| 40LNHJ | 40LNHJ_Full_Params.xml | 823 | 675 | 148 | 0 | 540 | 283 | 0 |
| 40LNHJ | 40LNHJ_Params.xml | 83 | 83 | 0 | 0 | 34 | 49 | 0 |
| 40LISC | 40LISC_Full_Params.xml | 919 | 733 | 186 | 0 | 538 | 381 | 0 |
| 40LISC | 40LISC_Params.xml | 81 | 81 | 0 | 0 | 34 | 47 | 0 |
| 40LKMA | 40LKMA_Full_Params.xml | 919 | 719 | 200 | 0 | 538 | 381 | 0 |
| 40LKMA | 40LKMA_Params.xml | 81 | 76 | 5 | 0 | 34 | 47 | 0 |

### Suspects in the curated files

| software | channel | address | why | idle | full load |
|---|---|---|---|---|---|
| 50GPHJ | toel | 0x304DDB | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50GSHJ | toel | 0x304DCC | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50GMHJ | toel | 0x304DDB | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50GRHJ | toel | 0x304DDC | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50GNHJ | toel | 0x304DDB | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50QFHJ | toel | 0x3049A6 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50QGHJ | toel | 0x3049A5 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50QHHJ | toel | 0x3049A4 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50QKHJ | toel | 0x3049AF | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-H8 | toel | 0x304E62 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-H9Z | toel | 0x304E64 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-H10 | toel | 0x304E54 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-Z5 | lamsbg_w | 0x30290E | written only while the ECU initialises (4 writes), then constant | 1 | 1 |
| 50WRHJ-Z5 | toel | 0x304E1D | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-Z6 | toel | 0x304E22 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-Z8Z | toel | 0x304E19 | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 50WRHJ-Z8Z | fzabg_w_1 | 0x302B24 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 50WRHJ-Z8Z | fzabg_w_2 | 0x302B26 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 50WRHJ-Z8Z | fzabg_w_3 | 0x302B28 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 50WRHJ-Z8Z | fzabg_w_4 | 0x302B2A | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 50WRHJ-Z8Z | fzabg_w_5 | 0x302B2C | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | fzabg_w_1 | 0x302B48 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | fzabg_w_2 | 0x302B4A | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | fzabg_w_3 | 0x302B4C | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | fzabg_w_4 | 0x302B4E | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | fzabg_w_5 | 0x302B50 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40GPHJ | toel | 0x304DDB | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 40GSHJ | toel | 0x304DCC | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 40GMHJ | toel | 0x304DDB | written only while the ECU initialises (4 writes), then constant | 90.14 | 90.14 |
| 40LPHJ | fzabg_w_1 | 0x30245A | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LPHJ | fzabg_w_2 | 0x30245C | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LPHJ | fzabg_w_3 | 0x30245E | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LPHJ | fzabg_w_4 | 0x302460 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LPHJ | fzabg_w_5 | 0x302462 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LKMA | fzabg_w_1 | 0x30245A | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LKMA | fzabg_w_2 | 0x30245C | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LKMA | fzabg_w_3 | 0x30245E | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LKMA | fzabg_w_4 | 0x302460 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |
| 40LKMA | fzabg_w_5 | 0x302462 | written only while the ECU initialises (4 writes), then constant | 0 | 0 |

No curated file has an address the PID table contradicts (0 in the last column for every file),
and the suspects are channels the bench does not drive (where the PID table has the name, it
gives the same address):

- **toel** (oil temperature): written only while the ECU initialises; the bench feeds no oil
  temperature input, so the code keeps its start value (90.14 C).
- **fzabg_w_1..5** (misfire counters, 40GPHJ, 40LPHJ, 40LKMA, 50WRHJ-Z8Z): written only when a
  misfire is counted, and the bench engine does not misfire.
- **lamsbg_w** (50WRHJ-Z5): the lambda setpoint limit; it stays at its init value of 1.0.

### Not written at all (all-channels files only)

0 channels in the all-channels files were never written by code in the run:

| software | channel | address | PID table | why |
|---|---|---|---|---|

The all-channels files (`*_Full_Params.xml`) have many more suspects: they list every RAM
variable, including state kept from the last drive, diagnosis counters and adaptation values
that do not change on a short bench run. Their suspect lists are in the CSV (file column).

## B3. XDF map addresses against the flash read map

The XDF each build gets from the picker (`xdf_picker.identify`, by fingerprint) is checked object
by object against which calibration bytes the code reads during the same run.

- **read fully / partly / never**: how much of the object the code read;
- **passed to a lookup**: the code hands exactly this address to a map / curve lookup routine
  (from the ME7_Disasm build whose `code_maps.csv` fits this flash). Counted as read when the
  run read part of it (the interpolator reads only the cells it needs), and listed apart when
  the run never took the path. Such an object is not tested for a shift.
- **likely shifted**: a table that is never read while a table of exactly the same size, moved
  by d bytes (|d| <= 0x20), is read fully and belongs to no XDF object.

"Never read" is not an error by itself: many maps are used only in conditions the bench run
does not reach (cold start, diagnosis, limp home, other variants).

| software | XDF | read fully (or a lookup argument) | read partly | never read: passed to a lookup | never read, no lookup | likely shifted |
|---|---|---|---|---|---|---|
| 50GPHJ | 50GPHJ.xdf | 0 | 230 | 39 | 210 | 0 |
| 50GSHJ | 50GSHJ.xdf | 0 | 236 | 38 | 233 | 1 |
| 50GMHJ | 50GMHJ.xdf | 0 | 230 | 39 | 203 | 0 |
| 50GRHJ | 50GRHJ.xdf | 0 | 133 | 38 | 130 | 1 |
| 50GNHJ | 50GPHJ.xdf | 0 | 231 | 39 | 209 | 0 |
| 50QFHJ | 50QFHJ.xdf | 0 | 129 | 44 | 177 | 0 |
| 50QGHJ | 50QGHJ.xdf | 0 | 194 | 47 | 250 | 0 |
| 50QHHJ | 50QHHJ.xdf | 0 | 206 | 46 | 264 | 1 |
| 50QKHJ | 50QKHJ.xdf | 0 | 172 | 47 | 204 | 1 |
| 50WRHJ-H8 | 82WRA_50WRHJ.xdf | 0 | 203 | 39 | 213 | 0 |
| 50WRHJ-H9Z | 70WRA_50WRHJ.xdf | 0 | 195 | 36 | 178 | 2 |
| 50WRHJ-H10 | 23WRA_50WRHJ.xdf | 0 | 188 | 32 | 171 | 0 |
| 50WRHJ-Z5 | 82WRA-51code_50WRHJ.xdf | 0 | 230 | 10 | 188 | 1 |
| 50WRHJ-Z6 | 82WRA-51code_50WRHJ.xdf | 0 | 150 | 27 | 140 | 2 |
| 50WRHJ-Z8Z | 52WRA_50WRHJ.xdf | 0 | 184 | 33 | 171 | 2 |
| 40GPHJ | 40GPHJ.xdf | 0 | 185 | 36 | 169 | 2 |
| 40GSHJ | 40GSHJ.xdf | 0 | 232 | 37 | 190 | 1 |
| 40GMHJ | 40GMHJ.xdf | 0 | 119 | 31 | 127 | 1 |
| 40LLHJ | 40LLHJ.xdf | 0 | 93 | 33 | 135 | 0 |
| 40LPHJ | 40LPHJ.xdf | 0 | 113 | 33 | 144 | 0 |
| 40LRHJ | 40LRHJ.xdf | 0 | 116 | 30 | 146 | 1 |
| 40LNHJ | 40LNHJ.xdf | 0 | 116 | 29 | 139 | 0 |
| 40LISC | 40LISC.xdf | 0 | 103 | 32 | 133 | 0 |
| 40LKMA | 40LKMA.xdf | 0 | 115 | 33 | 140 | 0 |

### Likely shifted objects, checked against the disassembly

The first run of this check (without the lookup rule) flagged 53 objects. The ME7 audit checked
every one against the static code (`ME7_Disasm/out/audit/shifted_check.csv`): **none moves**.
42 are addresses the code passes exactly to a lookup routine (the bytes beside them are separate
scalars, read one by one); 6 are FKLDOBG, where the code reads the XDF's first and last byte and
indexes the 8 bytes between (the -11 block is scalars); 5 have no static proof either way but
match the sibling builds byte for byte at the XDF address, so they stay. The bench run simply
never executed those paths. With the lookup rule, these are left flagged:

| software | XDF | object | address | the same size is read at | audit verdict |
|---|---|---|---|---|---|
| 50GSHJ | 50GSHJ.xdf | FKLDOBG - Correction factor for Delta rl in the overboost mode | 0x1BB27 | 0x1BB1C (-11) | XDF bytes read directly; keep |
| 50GRHJ | 50GRHJ.xdf | FKLDOBG - Correction factor for Delta rl in the overboost mode | 0x1BB5B | 0x1BB50 (-11) | XDF bytes read directly; keep |
| 50QHHJ | 50QHHJ.xdf | Hardware identification: EPROM-Stueli-Nummer | 0x18025 | 0x1800B (-26) | no static evidence either way; keep |
| 50QKHJ | 50QKHJ.xdf | Time LDR overboost stays active | 0x1C12E | 0x1C126 (-8) | XDF address passed to a lookup routine; keep |
| 50WRHJ-H9Z | 70WRA_50WRHJ.xdf | CARCONFNUM | 0x188FD | 0x18905 (+8) | no static evidence either way; keep |
| 50WRHJ-H9Z | 70WRA_50WRHJ.xdf | LDORXN - Maximum Corrected Specified Load when Over Boosting | 0x1BD83 | 0x1BD8B (+8) | XDF address passed to a lookup routine; keep |
| 50WRHJ-Z5 | 82WRA-51code_50WRHJ.xdf | FTMLAKH - tmot-correction of lambda-weighting at catalyst heating | 0x196F6 | 0x196D6 (-32) | XDF address passed to a lookup routine; keep |
| 50WRHJ-Z6 | 82WRA-51code_50WRHJ.xdf | FKLDOBG - Correction factor for Delta rl in the overboost mode | 0x1B9B0 | 0x1B9A5 (-11) | no static evidence either way; keep |
| 50WRHJ-Z6 | 82WRA-51code_50WRHJ.xdf | Characteristic line minimum engine speed for diagnosis outlet camshaft | 0x1D369 | 0x1D388 (+31) | no static evidence either way; keep |
| 50WRHJ-Z8Z | 52WRA_50WRHJ.xdf | FKLDOBG - Correction factor for Delta rl in the overboost mode | 0x1B9CE | 0x1B9C3 (-11) | XDF bytes read directly; keep |
| 50WRHJ-Z8Z | 52WRA_50WRHJ.xdf | Characteristic line minimum engine speed for diagnosis outlet camshaft | 0x1D27D | 0x1D29C (+31) | no static evidence either way; keep |
| 40GPHJ | 40GPHJ.xdf | Correction factor for Delta rl in the overboost mode | 0x1BB43 | 0x1BB38 (-11) | XDF bytes read directly; keep |
| 40GPHJ | 40GPHJ.xdf | Zeit fuer LDR-Overboost aktiv | 0x1BB82 | 0x1BB7A (-8) | XDF address passed to a lookup routine; keep |
| 40GSHJ | 40GSHJ.xdf | Correction factor for Delta rl in the overboost mode | 0x1BB18 | 0x1BB0D (-11) | XDF bytes read directly; keep |
| 40GMHJ | 40GMHJ.xdf | Correction factor for Delta rl in the overboost mode | 0x1BB42 | 0x1BB37 (-11) | XDF bytes read directly; keep |
| 40LRHJ | 40LRHJ.xdf | LDORXN - Maximum Corrected Specified Load when Over Boosting | 0x1C164 | 0x1C174 (+16) | XDF address passed to a lookup routine; keep |

No XDF address is changed by this check.

## B4. 50WRHJ-H10_5120_Params.xml and 50WRHJ-H10_PID_RAM.csv

- **50WRHJ-H10_5120_Params.xml** is the H10 logging file for a "5120" tune: pvd_w with factor
  0.15625 (doubled from 0.078125) and without pssol_w. Antler already applies exactly this rule
  in code (`mode5120()` = 2 for 50wrhj-h10: only pvd_w doubled, chosen per file and kept in
  Antler.settings), and it deliberately carries no 5120 files (embed_xml.py and scanLibrary skip
  them). Carrying it would give two ways to do the same thing.
- **50WRHJ-H10_PID_RAM.csv** is the ECU's identifier table for the H10 code (PID -> RAM address,
  with a Jump column before the address). It is the evidence the logging file was built and
  checked from, and the emulator uses it (address table, fault names, this check). Antler logs by
  address and never reads PID tables.
- **Recommendation:** Antler should carry neither. No change made.
