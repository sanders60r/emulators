# Automatic map finding (list item 4), 26 Nov 2026

Two tools that use what the running ECU *reads*, not byte patterns in the calibration.
The C core now keeps a per-byte read map of the flash (`cpu_rmap`): read count, the pc of
the last read, and the two return addresses on the system stack. **Needs `build_core.bat`.**

## 1. Map census: `car/mapcensus.py BIN XDF [--out] [--csv]`
Runs the virtual 50GPHJ car (key-on, crank, idle, cruise, WOT pull to 6400, overrun) and lays
the XDF over the read map. Checksum-style bulk readers are found automatically (long
contiguous runs, e.g. 0xCE42C, 0xBA65A on 50GPHJ) and the run is repeated without them.

50GPHJ with its XDF (`car/mapport_out/50GPHJ_census.txt`):
- 29,021 calibration bytes read; 8,522 inside XDF objects, **20,499 bytes in 1,787 runs that no
  object covers**, each listed with the reading code and the caller (for lookup-routine reads),
  plus an inline point-count guess.
- 507 objects read fully, 305 partly, 272 never. The never-read list is mostly functions the
  scenarios do not reach (cold/hot start, automatic gearbox, limp-home rev limits, the launch-
  control constants that only exist in patched files), so "never read" means "check", not "wrong".

## 2. Map port: `car/mapport.py REF.bin REF.xdf TARGET.bin [--truth TARGET.xdf] [--addendum OUT.xdf --name SW]`
1. Both bins run the same generic stimulus (key-on, crank, rpm/airflow sweep) with the read map on.
2. Each read calibration byte gets a site: the caller of a shared lookup routine, or the reading
   instruction itself.
3. Sites are matched between the bins by the opcodes of the 10 instructions before and after
   (operands differ between softwares: RAM and map addresses), byte window as tie-break.
4. Each reference object is placed where its matched site reads in the target; candidates are
   then scored by votes and by how many bytes (record header, axes, data, neighbours) agree.
5. **strong** = the target code reads >= 50 % of the object, enough votes, bytes alike (constants
   >= 50 %, tables >= 25 %), inline counts equal and axes still monotonic. weak / reject otherwise.

### Checked against existing definitions (strong placements, ref 50GPHJ)
| Target | Same address as its XDF | Different | Not in its XDF |
|---|---|---|---|
| 50GSHJ (sibling) | 426 | 10 | 42 |
| 50QKHJ (other code family) | 183 | 3 | 57 |
| 60GPHJ (thin, 256 objects) | 141 | 0 | **195** |
| 60GSHJ (thin, 282 objects) | 139 | 2 | **170** |

Where they differ, the read map usually says the existing XDF is the one that is off:
- **50GSHJ.xdf, low-pressure fuel pump block** (FPTAND, KINDR, KPNDR, PRGLNDMAX, PRGLNDMIN,
  CWPNDSOLAP): XDF 0x27F26..; the 50GSHJ code reads them at **0x27F6A..** (`MOV R13,[3F6A]` at
  0xD893A, the same instruction as 50GPHJ's 0xDB9EA reading 0x27FE4). 0x27F26 is a curve read
  by a lookup from 0D:8178.
- 50GSHJ.xdf DWNWABGE 0x1D434 is never read; the matched code reads 0x1D43A.
- 50QKHJ.xdf LATRO 0x1F7FE and TVRESLL 0x1FCAE are never read (LATRO has the 50GPHJ address);
  the matched code reads 0x1FFBC and 0x1F7BC.
- "18000xgp gs" (40x1 at 0x18000) is placed at 0x17FFF in 50GSHJ/60GSHJ: one byte, probably the
  object's own start, worth a look.
None of these is checked on a car.

### Addendum XDFs (strong placements the thin definitions lack)
- `car/mapport_out/60GPHJ_emu_addendum.xdf`: 182 objects
- `car/mapport_out/60GSHJ_emu_addendum.xdf`: 157 objects
Copies of the 50GPHJ objects (titles, equations, axes) with every embedded address shifted to
the placed address; each description ends with `[EMU-PORT 50GPHJ 0x... -> 60GPHJ 0x...: votes,
byte agreement, read %]`. Examples: MDNORM, KRDWSN, KE8N, CWPLGU, KLDLUL, RLKRLDA, FKMSDKMX,
PUE, TNSC, DLATRMN, FUPSRLMN. Meant to be merged with the existing 60GPHJ / 60GSHJ definitions
by the usual pipeline (the picker, category mapping), not used on their own.

## Limits
- Only what the scenarios make the code read can be found or checked. The generic stimulus is
  key-on + an rpm sweep; the virtual-car census (50GPHJ only) adds pedal, boost and speed.
- An object's size and orientation come from the reference; a target with a different record
  layout shows up as weak (header or axes check fails), not as a wrong strong placement.
- Run time: ~15 s per port, ~45 s per census.
