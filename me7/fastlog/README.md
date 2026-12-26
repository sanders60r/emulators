# Fast logger for Volvo ME7 50-series (emulator work, 1 Dec 2026; all 50-series builds 3 Dec 2026)

## 3 Dec 2026: every 50-series code build
The patch now covers all 13 code builds in `ECU_File_Archive\Flash Bins\Stock\50-series` (33 files):

| Software | Code build | Stock CC27 handler | Code zone 0xFE000 | Bus |
|---|---|---|---|---|
| 50GMHJ | 70195G6 | 00:AEEC | 0x44 fill | 500k |
| 50GPHJ | 70195G8 | 00:AEEC | 0x44 fill | 500k |
| 50GSHJ | 70195G10 | 00:AED0 | 0x44 fill | 500k |
| 50QFHJ | 70195Q5 | 03:0072 | erased (0xFF) | 250k |
| 50QGHJ | 70195Q6 | 03:0072 | erased (0xFF) | 250k |
| 50QHHJ | 70195Q7 | 03:0072 | erased (0xFF) | 250k |
| 50QKHJ | 70195Q8Z | 03:0072 | erased (0xFF) | 250k |
| 50WRHJ | 70195H8 / H9Z | 00:AF06 | 0x44 fill | 500k |
| 50WRHJ | 70195H10 | 00:AEEA | 0x44 fill | 500k |
| 50WRHJ | 70195Z5 / Z6 | 00:AF24 | 0x44 fill | 500k |
| 50WRHJ | 70195Z8Z | 00:AF08 | 0x44 fill | 500k |

- Same hook on every build (CC27 vector 0x80EC, 1 kHz on all 13), same code (the last instruction
  jumps to the build's own handler), same RAM (0x307400-0x3077FF: zero in all 59 real RAM dumps,
  every build, and untouched in the emulator), same CAN objects (13/14 unused on every build).
- **The 2003-04 Q builds run their high-speed bus at 250 kbit/s** (CAN1 BTR 0x4904). At one frame
  per ms the patch halved the ECU's own frames there. New: config byte +9 = send every n-th tick;
  0 (Antler's default) = automatic: every 2nd tick when the CAN1 baud prescaler is > 1 (250k), every
  tick at 500k. Code is now 944 bytes (50GPHJ's old 874-byte version is not recognised by Remove).
- The Q builds answer D2 on 0x01000021 (2005+: 0x01200021): `fastlog_sweep.py` accepts both.
- `survey50.py <bin> <emu>`: stock run (CC27 rate, objects 13/14, RAM block, frame rates), then
  patched: 25 channels, frames unchanged, stop, lease. All 13 builds pass: 110-111 records/s at
  500k, 55 at 250k, stock frames unchanged, no resets.
- Main sweep scenarios on H10, Z8Z (13/13) and 50QKHJ (all pass on the checks that matter; the
  sweep's fixed 950 frames/s and 2005+ frame-ID expectations do not apply at 250k).
- 50QKHJ at 6500 rpm: the emulated ECU already sends its own frames at 80/s stock (CPU limit at
  this rpm in the emulator); with the patch at half rate they stay at 80/s.
- Antler's real logger (fltest) through the virtual cable: H10 110.5 rows/s, 50QKHJ 55.6 rows/s
  (27 channels), test pattern exact in every row.
- Antler's checksum correction fixes every patched build (rows 0x8000-0xBFFF and 0xFC000-0xFFFFF on
  2005+, 0x8000-0xBFFF and the end checksum on the Q builds).
- Antler's patch tool (Private.inc, FastLogPatch.inc from `gen_cpp.py`) matches the Python patcher
  byte for byte on all 33 files, refuses a second add, and Remove gives back the stock file.

Status: **emulator only.** Not flashed to a car. Antler's private build has the reader (Fast log tick box on
the Logging screen) and the patch tool (Private tab), tested against this emulator through the virtual cable.

## Why stock logging is slow
Stock D2 logging (`AA` define, `A6 F0 00 01/04` read/stream) answers through the Volcano CAN scheduler
(0xE3750), which sends at most one frame per descriptor per 10 ms tick. So D2 gets one 8-byte frame
every 10 ms whatever we ask: 25 word channels = 12.7 records/s streaming (12.4 on the car).
There is no RAM hook on 50GPHJ (OS task list and Volcano callback table are in flash; 30 RAM far
pointers fuzzed, none called), so a faster path needs a small flash patch.

## What the patch does (`fastlog_patch.py`)
- Hooks the 1 kHz CC27 interrupt (trap 0x3B): vector 0x80EC `JMPS 00:AEEC` becomes `JMPS 0F:E000`.
  874 bytes of code at 0xFE000 (0x44 fill; clear of MapSwitch, SD, launch/anti-lag and flex v7 zones).
  The routine saves R0-R9, does its work, restores them and jumps on to the stock handler.
- Idle until the tester writes a config block in free RAM 0x307400 with D2 0xBA (no security access
  needed above 0x303EFE). RAM is cleared at every key cycle and at a software reset (checked), so the
  car runs stock until a logger switches it on.
- Each 1 ms tick: sample the whole item list into a buffer at the start of a record (consistent
  snapshot), then put up to `budget` frames into **CAN1 objects 13 and 14** with its own 29-bit id
  (default 0x1FFFFE21: lowest priority, only uses idle bus time).
- **Objects 11 and 12 are NOT free**: 11 is the ECU's D2 request receiver (0x000FFFFE), 12 is
  0x18DA10F1. The first version took 11-14 and D2 went deaf. Now it claims only objects the firmware
  left invalid, checks every tick that they are still its own (MSGVAL, config, id), gives one up if
  the firmware takes or resets it, and re-claims after a CAN re-init.
- Lease: a word the tester renews; it counts down 1 per ms and the logger stops itself at 0
  (cable pulled, Antler crashed, bus asleep). Stop = magic word 0; objects are freed.
- Bounds: at most 48 items, 252-byte record, 36 frames; a bad config cannot write past the buffer.
- Frame order: the C167 sends pending objects lowest number first. A new frame only goes into an
  object above every one of ours still waiting, so a record's frames never overtake each other.
  (Found through Antler + the virtual cable, which sends frames one at a time like a real bus: the
  first version lost ~2 % of records that way.)
- A 1 ms tick counter (state +14). Antler logs it as a hidden first item and times every record by
  the ECU's own clock, so the CSV time column has no PC jitter.

Frame: byte 0 = frame index (bits 0-5) | record counter (bits 6-7); bytes 1-7 = record bytes.

## Tester protocol
1. Write magic = 0 (stop; lease does not count while stopped).
2. Write config bytes +2 onward (budget, frames/record, id, item count, lease, items).
3. Write magic 0x4C46. Renew the lease (+10) about every second while logging.
4. Stop: magic = 0.
Never re-configure a running logger: the old lease keeps counting during the upload and can run out
just before the new magic word lands (found by the stress test).

## Results on the emulated 50GPHJ (virtual car)
| Channels (words) | Stock D2 stream | Fast logger, 1 frame/ms | 2 frames/ms |
|---|---|---|---|
| 8 | 33 rec/s | 249 rec/s | |
| 25 | 12.7 rec/s | **110 rec/s** | 221 rec/s |
| 45 | | 71 rec/s | 142 rec/s |
(Sweep figures include the test pattern and the tick counter in the record.)
Through Antler's own logger code and the virtual J2534 cable: 11 channels 248.7 rec/s, 27 channels
110.5 rec/s, every record 4-5 / 9-10 ms apart, none incomplete.
Bus load from our frames: ~27 % of 500 kbit/s at 1 frame/ms, ~54 % at 2 frames/ms (keep 1 on a car
until the real bus load is measured). CPU: ~2.1 % of instructions (avg 276 per tick).

Sweep on the final patch (874 bytes): **39 / 39 pass** (23 named scenarios + 16 randomised stress runs). Named scenarios: rates at 4/8/25/46 channels and budget 1/2, stock D2 stream
at the same time (33 rec/s, unchanged), lease expiry and renewal, engine off, revving, 6500 rpm, bad
config, budget 0, 20 start/stop cycles, firmware taking object 13, CAN re-init, warm reset (RAM is
cleared: logger off, ECU fine), bus sleep (FF 86), patched but never enabled, unpatched baseline, 30 s run.
Slowest D2 0xBA answer seen: 37.8 ms (behind the stock D2 stream); give writes a 100 ms+ timeout.

Checks in every scenario: no ECU resets, every stock ECM frame at its normal rate, test pattern correct
in every record, record counter shows no lost records, D2 still answers, nothing sent after stop.

## Running the sweep on the PC
```
cd D:\Foundation\emulators\me7\fastlog
python fastlog_sweep.py --jobs 16 --stress 200
```
`--jobs` = processes at once (one per core is right). `--stress N` adds N randomised runs (engine
state, pedal, channel mix incl. IRAM, budget 1-4, D2 logging on top, lease expiry, CAN re-init,
stop/start). Results print per scenario and go to `fastlog_sweep_results.json`.
`--only rate_25,steal` runs a subset. Defaults: bin = the 23GPPVD0 factory read in the archive,
channels = built-in list of 46 VIDA word PIDs.

## Before a car
- Flash a patched bin only after Antler can read it (Antler: config upload, lease renew, J2534 filter
  on 0x1FFFFE21, decoder). Checksums: the patch does not correct them.
- First car test: key on, engine off, 8 channels, budget 1, watch for DTCs and that VIDA/DICE still talk.

## Antler (private build)
- **Logging screen:** "Fast log" tick box beside 5120, shown for 50GPHJ logging files. Ticked, Antler
  writes the config, renews the lease every second, reads the frames and writes the CSV as usual.
  "on" beside it while the patch is sending. No patch on the ECU: Antler sees no frames within
  ~1.5 s, says so in antler.log and logs the normal way (stream, then asking per sample).
- **Private tab, Fast-log patch:** pick a bin, Add patch / Remove patch, saves `<name>_fastlog.bin`
  (or `_nofastlog`). Refuses non-50GPHJ code, a changed vector or a used zone. Checksums: Antler's
  own correction at flash time fixes the two table rows (0x8000-0xBFFF, 0xFC000-0xFFFFF) and the end
  checksum; the corrected bin was booted and fast-logged on the emulator (221/221 records, no resets).
- `gen_cpp.py` writes `Antler\src\FastLogPatch.inc` (public since Antler 1.7.0) from `fastlog_patch.py`. Run it after any
  change to the patch.
- Code: `Logger\src\Logger.cpp` (`Logger::fastLog`), `Logger\logger\Logger.hpp` (`setFastLog`,
  `fastLogActive`), `Antler\src\main.cpp` (`g_fastLog`, `drawFastLogCheck`, startLogging),
  `Antler\src\main.cpp` (`fastlogui`, public since 1.7.0).

## Test it on the PC with the private Antler
1. `python fastlog\make_test_bin.py` writes `fastlog\50GPHJ_fastlog_test.bin` (or use the Private tab).
2. `vj2534\run_server_engine.bat fastlog\50GPHJ_fastlog_test.bin`
3. Private Antler: ME7 Emulator cable, Detect car, Logging, tick Fast log, Start logging.
   antler.log shows "Fast log: running" and the samples/s every 10 s.

## antler_test (Linux harness, how the Antler code was tested here)
Builds Antler's real Logger.cpp + Common + j2534 sources on Linux with small stand-ins for the
registry / YAML parts (`testutil.cpp`, `compat.h`), and the virtual cable driver as a .so.
`fltest <driver.so> <seconds> <fast 0/1> <channels>` writes a test pattern with 0xBA, logs, and
checks the decoded values. `patchtool.cpp` runs the Private-tab patch code on files; `cks.cpp` runs
Antler's checksum correction.
