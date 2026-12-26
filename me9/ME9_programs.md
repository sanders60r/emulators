# ME9 P1 programs in the emulator

All eight Volvo P1 programs boot on the same hardware models as P010E500 (`me9hw.py`) and run
10 simulated seconds with ignition on, no reset request and no halt (15 Dec 2026). Run one:

    python me9/runprog.py <bin> <program> --seconds 10 --keyon 1 --dumps <dir> --out <dir>

Program-specific values are found in each image by code matching, not hard-coded:
- **Monitoring module answer table** (`me9hw.find_monitor_table`): the lookup
  `cmpwi r3,0x10 / bge / addi r4,r13,TABLE / slwi r5,r3,2 / lbz r10,ADJ(r13)`.
- **DPTRAM microcode record** (`me9hw.Dptram`): records `src, checksum, words<<16, ptr, signature`
  scanned in the flash; the one whose source matches the DPTRAM at the first signature read.
- **Reset requests**: the shutdown routine's 0x2222 write to TPU A (0x704002), reason in r31.
- **Fatal halt**: the reset-block branch at 0 (`runprog.fatal_handler`) is a stop point.

| Program | Image (`ECU_File_Archive\Flash Bins\ME9\`) | 10 s run | Monitor right / wrong | DPTRAM record | Monitor table / adj (r13+) | M instr/s (8 runs + a lockstep at once) |
|---|---|---|---|---|---|---|
| P010BB00 | S04318 - 20201/WinOLS (Volvo V50 S04318).bin | ok | 170 / 2, ec 0 | 0xDFC24 | 0x75EC / 0x4359 | 68.0 |
| P010C900 | S11857 - 1X25T05/2006 V50 T5 AWD B5254T3 - S11857 P010C900 sw 30684642 A - Dave R - read_P1_20261129_212638.bin | ok | 170 / 2, ec 0 | 0xDC008 | 0x76EC / 0x443C | 64.1 |
| P010CA10 | S11857 - 1X25T05/2007 V50 2.5T - S11857 sw 31219147 AA - read_P1_20261127_103722.bin | ok | 170 / 2, ec 0 | 0xD9828 | 0x773C / 0x44EB | 67.5 |
| P010D500 | S13190 - 1X25T06/volvoori0261209038_xRom.bin | ok | 170 / 2, ec 0 | 0xDE438 | 0x776A / 0x44A2 | 69.2 |
| P010D600 | S17576 - 1X25T06/ME9 S17576 1X25T06 P010D600 - sw 31219148 AA - read_P1_20261128_131313.bin | ok | 170 / 2, ec 0 | 0xDC0C8 | 0x77CA / 0x4556 | 67.5 |
| P010E300 | S17576 - 1X25T07/30650454StockWimmoDec.Bin | ok | 170 / 2, ec 0 | 0xE0634 | 0x794A / 0x4682 | 69.7 |
| P010E500 | S17576 - 1X25T07/2008 V50 T5 B5254T7 - S17576 P010E500 sw 31286244 AA - accel - read_P1_20261128_185530.bin | ok | 170 / 2, ec 0 | 0xDE2A4 | 0x79CA / 0x475E | 64.9 |
| P010G210 | S17576 - 1X25T09/read_P1_20261119_170207.bin | ok | 170 / 2, ec 0 | 0xE2E4C | 0x7A2A / 0x45D0 | 66.7 |

The 2 "wrong" monitor answers per run are the ECU's deliberate wrong answers (its self-test of
the monitoring module); the error counter stays 0.

Per-program stalls:
- **P010BB00**: the car read `S04316 - 20201\read_P1_20261121_172628.bin` stays in the boot block's
  CAN download loop (0x90F40: waits for a CAN frame FF 86 in TouCAN A MB1). Cause: the image is
  damaged. The boot block's application check (0x910F8) needs 0x5A5A5A5A at [0x90038],
  [0x9003C] and 0x20000; the first two read FF. Further, 0x40000-0x7FFFF is blank and everything
  from 0x9FFFA on is shifted by 6 bytes against `mau.bin` and the S04318 WinOLS file (patching
  the markers in the emulator then runs into zeros at 0xE95E0). `S04318 - 20201\WinOLS (Volvo
  V50 S04318).bin` (same code as `mau.bin`, different calibration) runs cleanly and is used.
  `runprog.valid_markers` patches missing markers in the emulator copy only, for other reads.
- **All programs**: without terminal 15 every program goes into after-run at about 2.6 s and
  parks in its power-down loop (see ME9_P010E500.md, "Key-on"). `me9hw.MpioPins` holds KL15
  high; B_KL15 (identifier 0x1064) reads 1 for the whole run in all eight.
- No other per-program stall: C900, CA10, D500, D600, E300 and G210 needed no new model.

Logging check: `python me9/logcheck.py <outdir> --json .. --md ..` (see the logging library's
README, "Checked by emulator").

## PS50F100: Ford Focus RS 2.5 (I525PFO3, 0261209476), 16 Dec 2026

Image: `_Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin`
(identity `54/1/ME90C/2/I525PFO3//PS50F100/`, "Bosch.GS_002_0045.Project.MED9", ERCOSEK V4.1.16).
It is the same ME9 platform as the Volvo programs and needed **no new hardware model**:

| 10 s key-on (runprog.py) | Monitor right / wrong | DPTRAM record | Monitor table / adj (r13+) | M instr/s |
|---|---|---|---|---|
| ok, no reset, no halt | 170 / 2, ec 0 | 0xDE628 | 0x71FA / 0x4513 | 75.3 (alone) |

Every code-matched value was found the same way as on P1 (monitor table, DPTRAM record, fatal
handler 0x110F0, fault paths r13+0x24C6 x 194, MSHFMU r2-0x6584, cam pattern table). Two P1
patterns are **not** in this image: the immobiliser state byte and the CAN immobiliser answer
flag (`find_immo` / `find_can_immo` return None), so no immobiliser hold of any kind applies to
it on the bench, and none was added.

Engine profile (`enginerun.py IMAGE PS50F100 --can feed`, 250/1200/800/800/800/3000/3000/800/800):
nmot_w follows the wheel exactly (249.5 / 1199.75 / 799.5 / 2999.75 rpm), rl_w, ps_w, msdk_w,
te_w and the ignition angles move (zwout 1 while cranking, about 245 at idle), no reset.
Channel addresses: no logging file exists, so they are xport.py's votes from the 8 P1 programs
(`me9/xport/PS50F100.csv`, 70 of 72 channels placed; read through `chanmap.py`), which also
lets air.py / air.Boost run on it.

CAN (Ford layer, 11-bit; `canrx.py`, `fordcan.py`): A sends 0x200 0x201 0x205 0x231 (10 ms),
0x420 0x428 (100 ms), 0x4F0 0x4F1; B sends 0x40, 0x270, 0x280, 0x4F3. Receives: A 0x46 0x80 0x190
0x211 0x430 0x433 0x4B0 0x4F2, B 0x212, diagnostics 0x7DF / 0x7E0 on B. Ford descriptors have no
update bits, and the driver drops a frame whose length is not its table's (0x80 = 7, 0x430 = 2,
0x4F2 = 4 bytes). Fault paths at the end of the profile:

| CAN | faults | |
|---|---|---|
| quiet (TouCAN model, nothing sent) | 16 | |
| fordcan feed | 12 | cleared 0x8024CE (0x190 missing), 0x802630 / 0x802632 / 0x802634 (0x4B0 wheel speeds missing), no new ones |

The feed is zeros except 0x433 byte 1 = 1 (a 2-bit field there at 0 sets 0x80260A / 0x80260C).
**0x46 is not sent:** it is a request/answer exchange (byte 0 looked up in a command table at
0xEB680 by 0xA3740, answered through 0x10B914), possibly Ford's PATS immobiliser, and the bench
does not model or stand in for that. Left: the 10 key-on paths (0x8024C0 0x8024D0 0x8024D6
0x802538 0x80253A 0x802572 0x8025B8 0x8025E4 0x802620 0x802638) plus 0x8025A0 and 0x80263A, not
decoded (whether either belongs to the missing 0x46 exchange is open).

### PS50F100: round-3 port of the P1 bench work (16 Dec 2026, night)

**Identifiers carried by code.** The Focus has no Volvo identifier table, so the 25 identifiers
the bench models read (lambda: lamsoni ua ri heater ushk rl rk fr frm lamsons B_LRS B_HSHE
heater-at-temp B_SBBVK; cams: set points, deltas, duties, edge angles, cam-control condition;
cut pattern 161D; throttle set point 1905) were carried from the 8 P1 tables the xport.py way
(`tools/xportid.py`, result `xport/PS50F100_ids.csv`, votes per identifier; most 8 of 8 programs,
B_LRS weak: 2 votes). `vcar.identifier_ram` falls back to that file when a program has no table,
so lambdasens.py and the cam / cut readouts work on the Focus. Flags carried from P010E500 the
same way: shutoff-test cut r13-0x549C (P1 -0x586A), result word r13-0x3BA0 (-0x3EA0), DV-E
adaptation r13-0x2F12 (-0x2EAE), monitor init r13-0x570D (-0x5B15).

| 24 s profile, CAN feed | faults | shutoff-test cut | test result | LSU |
|---|---|---|---|---|
| before (input 8 off, old throttle enable) | 14 | 1 | 0x94949494 (fail) | - |
| now | 16 | **0** | 0 (not armed) | - |
| now, --lambda | 14 | 0 | 0 | heats to 750 C, Ri 82 ohm, lamsoni follows the plant |

Gone: 0x802638. New: 0x802506 / 0x802508 (index 0x27 / 0x28, the DV-E adaptation paths, as on
P1 once the throttle is really driven) and 0x802560. Unlike P1, 5 s of key-on before cranking
does not clear 0x27 / 0x28 and the adaptation-stored bit stays clear (r13-0x2F12 = 0x04): the
Focus throttle channels are probably not dve.py's default (0x01 / 0x15 / 0x18); not swept yet.

**Stopped: the injection cut on the Focus is its engine-enable (PATS) path.** The cut pattern
(0x804503, 0xA78FC) is 0xFF whenever r13-0x783C is non-zero; bit 7 there comes from r13-0x7274
(0xA3A24), set to 0xFFFF from the request word r13+0x42C4 (0xB9C9C, from r13+0x4647, written
only by 0x10B520-0x10C0D4, the module that answers the 0x46 exchange) unless r13-0x549B is 1,
which 0xCAAA0 / 0x189A00 set only when a received block reads 7F C4 3B 80 4C. That is a key /
code check in the immobiliser exchange that 0x46 carries; the bench does not send 0x46 or stand
in for it, so the cut stays and closed loop (fr held at 1.0) cannot be shown on this image.

**Throttle (17 Dec 2026).** Two Focus-only gaps kept the DV-E from adapting:
- ADC pin self-test: every 32nd 10 ms slot 0x23708 drives QADC B port QA7 low as an output
  (0x31808, id 0x1F) and wants channel 0x1F under 21 / 512; after 7 failures it sets the throttle
  shut-off reason r13-0x7EDC. P1 runs the same test with a count limit of 0xFF, so it never
  latches there. engine.Qadc now converts a port-QA pin switched to output at the level driven.
- Throttle body: the unlearned defaults are pot 1 = 508 and pot 2 = 3588 counts at the lower stop
  (r13-0x51E2 / -0x51D4; P010E500: 632 / 3430), so with P1's sensor curve the return-spring check
  read the blade 165 counts too open and failed (0x436B / 0x436C bit 0, adaptation request
  0x436A bit 3, power stage held off). dve.Throttle.ZERO gives PS50F100 0.62 / 4.38 V.
With both, 5 s of key-on passes the spring check, learns the stops and stores the adaptation
(r13-0x2F12 = 0x07): paths 0x802506 / 0x802508 (index 0x27 / 0x28) are gone.

| 24 s run with 5 s key-on, CAN feed, --lambda | faults | DV-E adaptation |
|---|---|---|
| before round 3 (17 paths, see above) | 17 | 0x04, not stored |
| now | 14 | 0x07, stored |

**Warm restart: the image's calibration checksums.** After a reset that is not a power-on the
program sums 69 flash blocks (0xC24C0, descriptors with sum and ~sum, `tools/ps50_blocksum.py`)
and asks for reset 0x134 on a mismatch unless a shutdown marker 55 AA says the reset was its own
(0xC22A4). Blocks 7, 8 and 9 (0x5C42F0-0x5C7FFF, 0x5C8000-0x5CFFFF, 0x5D0000-0x5D7FFF: the
calibration) do not match their stored sums in this image, so it was edited without correcting
them; a real ECU would reset the same way. Not a bench gap; the archive file is not changed. On a
scratch copy with only those three sums corrected the warm run has no reset, "camshaft control"
comes on (cam-control condition 1) and the exhaust cam follows its set point (delta 230 -> 112,
duty 14176), even with injection still cut by PATS.

## Archive sweep (`sweep.py`)

`python me9/sweep.py --md me9/out/archive_sweep_2026-12-16.md --json ...` runs every 2 MB file
under the ME9 archive (any extension, recursive), one image per SHA-1, 10 s key-on in parallel
(`--jobs`, default CPU threads - 2), and reports program id, ok / reset / stall / halt and the
fault paths at the end. 16 Dec 2026: 51 files, 47 distinct images, 26 s wall on the 5900X (22 jobs):
43 ok (all 8 P1 programs' other reads and tunes, 4 P020G200 images, the Focus RS), 3 reset 0x136
(three P010G210 `f_*` files), 1 error (the damaged P010BB00 read). Details and notes in the report.
