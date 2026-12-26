# Denso on the emulator: survey and plan (16 Dec 2026)

Status: survey done, no core code written yet. Plan to be agreed first.

## What the bins are (ECU_File_Archive\Flash Bins\Denso, read only)

| File | Size | Boot block | Reset PC / SP | App header | CPU (from the image) |
|---|---|---|---|---|---|
| V_D8N44AU_41_BH10 "64F7058 Flash Bench" (2007) | 1 MB | yes, 0x0000-0x3FFFF | 0x0460 / 0xFFFFBFA0 | 0x40000, entry 0x4006C | SH7058, SH-2E |
| V_E6T30_50_1E10 backup.bin and Stage 2 (2010, S80 T6) | 1 MB | yes, 0x0000-0x7FFF | 0x0080 / 0xFFFFBFA0 | 0x8000, entry 0x806C | SH7058, SH-2E |
| V_E6T300_1B10 OLS export | 1.5 MB | odd layout (OLS export) | not a plain image | 0x4000 / 0x30000 | not used |
| V_E6T30_70_3E10 (2012 T6), SI6T_13T300 (2014 Polestar) | 2 MB | **erased: 0x0000-0x7FFF is FF** | - | 0x8000 | **not SH7058** (2 MB) |
| SI6T_13A200 (2013, US Polestar tune) | 2 MB | yes | 0x0800 / 0xFFF87FD0 | 0x8000 | **not SH7058**: RAM at 0xFFF80000, 2 MB flash, so an SH-2A part (SH7254x class, to be confirmed) |

- Every image: app header at the app start = `5A A5 A5 5A`, the Volvo/Denso build name
  (V_E6T30@@_@50_1E10 ...), a build date (10 09 06 = 2010-09-06), "Copr.DENSO2010", then
  the app entry address.
- SH7058 images: boot's vector table at 0 (reset PC, SP = top of the 48 KB on-chip RAM
  0xFFFF0000-0xFFFFBFFF). The boot jumps to the app entry. The app installs its own VBR.
- App code uses on-chip RAM heavily (15-17,000 references), and the peripheral pages
  0xFFFFE400-0xFFFFFFFF (most: 0xF000, 0xF400-0xF800, 0xEC00, 0xFF00).
- Boot ID strings at 0x2FA0 / 0x2FC8 (Volvo part numbers, e.g. 30788273 AA / 30788270 AA
  on 1E10), app part number after the app header (30785013 AA).
- The reference pack in Bosch Documents says the P3 T6 / Polestar ECM is an SH7058. The 2 MB
  images say otherwise: 2 MB flash and RAM at 0xFFF80000 do not fit an SH7058. Only the 1 MB
  images (BH10, 1E10) are SH7058.

## Plan (same pattern as ME9: Python reference core, C fast core, lockstep)

1. **sh2.py**: SH-2E reference interpreter. SH-2 integer set (delayed branches, T/S/M/Q,
   MAC, DIV0/DIV1), plus the single-precision FPU (DN=1, round to zero). Big-endian bus:
   flash 0-0xFFFFF, RAM 0xFFFF0000-0xFFFFBFFF, peripherals as logged stubs. Decoding
   cross-checked against capstone (SH, already installed) over every halfword of both
   SH7058 images; per-instruction tests like test_ppc.py.
2. **Boot BH10 and 1E10**: reset -> boot -> app entry -> OS start. Peripheral models added as
   the code asks for them (the way me9hw.py grew): interrupt controller, the OS tick timer
   (CMT / ATU-II), watchdog, flash control reads, A/D, SCI. Every unknown register access
   logged with its PC, as for ME9.
3. **sh2core.c**: C fast core with the same structure as ppccore.c (chunks, native timer and
   interrupt controller, Python callbacks for the rest), and **lockstep.py** for SH: Python
   and C cores equal over the whole boot.
4. **CAN and diagnostics**: HCAN2 model, `vj2534/server.py --ecu denso`, UDS on 0x7E0 so
   Antler Detect / read work over the virtual cable. Then RAM dumps and traces like
   ME9_Traces, and an engine model (crank/cam into the timer inputs): the hardest part.
5. **2 MB P3 T6 / Polestar (SH-2A)**: only after 1-4. Needs SH-2A instructions (32-bit forms,
   register banks) and a different peripheral map. 13A200 has its boot; the 3E10 / 13T300
   reads lack it, so they would start at the app entry with the boot's set-up done by hand.

What reuses ME9 work: the bus / trace / tap framework, the server and the virtual cable,
lockstep and trace export, and the RAM-dump and logging-file tooling. New: the SH core, the
SH7058 peripheral models.

## Needed / risks
- The register map and peripheral behaviour come from the Renesas SH7058 hardware manual
  (REJ09B0046) and the SH-2E software manual (REJ09B0316). Neither is on this PC. Downloading
  them needs Alex's OK. Like mpc561.txt, text from them stays out of git.
- No Denso bench ECU: nothing to compare against except the code itself.
- GPU: not useful for the core (one serial instruction stream). Bulk pattern search across
  bins doesn't need it at this size (1-2 MB images, 10 files).

## Status (16 Dec 2026): steps 1 and 2 done for BH10 and 1E10

Manuals (in denso\docs\, not in git): SH7058 hardware manual REJ09B0046 rev. 3.0 and SH-2E
software manual REJ09B0316 rev. 2.00, from renesas.com. `python denso/regmap.py` builds the
register name list from them.

- sh2.py: FPU, MAC with S=1 and the delay-slot PC rule now follow the software manual.
  `python denso/test_sh2_manual.py`: 41 checks from the manual's examples and tables.
  BH10's own start-up CPU self-test (0x8A9F0, returns 0x55555555) passes.
- periph.py: INTC, DMAC, I/O ports, WDT, CMT, SCI, A/D, ATU-II, modelled from the hardware manual.
  Not modelled yet: HCAN0/1 (CAN), ATU-II input captures / channel 9 events / channel 10,
  pin outputs.
- Both images reach their OS: the app runs the CMT1 0.5 ms tick (vector 192, level 9) and the
  background loop, with ATU-II, A/D and WDT interrupts. No poll breaker, no guessed memory.

Runs:

    python denso/sh7058.py "<BH10 bin>" 6000000
    python denso/sh7058.py "<1E10 bin>" 6000000 --pin PF15=1 --pin-at PA13=1@1500000

Board assumptions (every input the code reads is listed at the end of a run):
- NMI pin high (BH10's boot waits for it).
- 1E10, PA13: the boot first waits for PA13 low, and only jumps to the app when PA13 is high
  (after driving PA3/PD3). Something on the board changes it; --pin-at stands in for that.
- 1E10, PF15 = 1: with PF15 low, the app talks to a second processor over SCI0 + IRQ2
  (0x104-byte blocks with a 0x5AA5 checksum, by DMA) and stops in its error trap when nobody
  answers. PF15 high skips that link (11 places check it). Emulating that sub-CPU is open.
- SPI devices on SCI2 / SCI3 (clocked synchronous) answer 0xFF; their traffic is logged.
- CS1 external RAM: backed as RAM over the whole 4 MB space; the real chip's size is unknown.
- Analog inputs all 0.

## Step 3: C core (16 Dec 2026)

- denso\sh2core.c: C port of sh2.py (same decode patterns, same FPU / MAC / delay-slot rules).
  Flash and RAM are shared with the Python bus by pointer; every other access calls back into
  sh7058.Bus, so the peripheral models and logs are the same. Built by denso\build_sh2core.bat
  (Visual Studio, /fp:strict); denso\sh2fast.py is the ctypes binding (CSH2, same interface as
  sh2.SH2).
- Checks:
  - `python denso/test_sh2_manual.py --core c`: the 41 manual checks, all pass on the C core.
  - `python denso/lockstep.py IMAGE N [board args]`: both cores side by side on their own buses,
    full CPU state compared after every instruction, RAM / registers / CS1 / access logs every
    4096 instructions, interrupts offered to both.
  - `python denso/sh7058.py IMAGE N --core c`: the 6M-instruction reports for BH10 and 1E10 are
    identical to the Python core's.
- Lockstep result: BH10 and 1E10 (board args as above), 6,000,000 instructions each, no
  difference in CPU state, memory, registers, access logs or interrupts taken.
- Speed (one core of this PC): the C core runs about 3.4M instructions/s with its bus
  callbacks; a whole run is about 1.1M/s, because the Python ATU-II model's tick takes most
  of the time. The real chip runs 80M/s. Next speed step: the per-tick timer models (ATU-II,
  CMT, WDT) in C.

## Step 3b: peripherals in C, whole run in C (16 Dec 2026)

`sh7058hw.c` (included by `sh2core.c`) is a port of `periph.py`: INTC, DMAC, WDT, CMT, SCI, A/D,
ATU-II, I/O ports with the board pins and timed pin changes, and HCAN-II. Addresses no model
answers are kept as written (as `Bus.io` does). With `--core c`, `sh7058.py` runs the CPU, the
peripheral ticks and the interrupt checks in one C loop (`sh_run_sys`); Python is called only for
memory outside flash, RAM, CS1 and the peripheral area, and for events (SCI bytes, resets).
Afterwards `CSH2.sync_models()` copies the C state back into the Python models, so the reports
are the same as in Python mode.

- Speed: 10 emulated seconds in 10.6 s on BH10, 10.7 s on 1E10, about 75 M instructions/s,
  0.94x real time (CMT1 ticks 19986 for 10 emulated seconds, the 0.5 ms OS tick).
- `lockstep.py --hw`: Python core with Python models against the C core with C models, CPU state
  each 64-instruction chunk, all modelled registers, ports, stubs and RAM every 64 chunks:
  identical over 80M instructions (one emulated second) on BH10 and on 1E10.

## HCAN-II (16 Dec 2026)

`periph.HCAN` (reference) and the C copy model both channels: MCR reset/halt/sleep with GSR,
IRR/IMR, TXPR/TXCR/TXACK/ABACK, RXPR/RFPR/UMSR, MBIMR, 32 mailboxes with LAFM filtering, and one
frame on the bus at a time (8800 Pphi cycles, about 500 kbit/s). Vectors ERS/OVR/RM/SLE: 220-223
for HCAN0, 228-231 for HCAN1. Not modelled: error counters, bit timing, remote frames sent,
timestamps and the time-triggered mode. `lockstep.py --hw` compares the HCAN registers and
mailboxes too; identical over 12M instructions on both images.

What the code sets up (mailbox IDs after start-up):
- BH10, HCAN0, 29-bit IDs. Receive: 18DB33F1 (functional request), 18DA10F1 (physical request),
  plus a dozen 29-bit network IDs. Transmit: 18DAF110 (response), 18DDF110, 18DEF110, 18DFF110
  and network IDs. That is ISO 15765-4 with 29-bit addressing, ECU address 0x10, tester 0xF1.
  HCAN1 stays in reset.
- 1E10, 11-bit IDs. HCAN1 receives 7E0 (physical request), 7DF (functional) and 400/405; HCAN0
  mailbox 31 transmits 7E8 (response). With the board as given it sends periodic frames on
  HCAN0 (30, 125, 12A, 143, 167, 315, 385, 392, ...) and 157 on HCAN1.

## Diagnostics and the virtual cable (16 Dec 2026)

Both images speak UDS (ISO 14229) over ISO 15765-2, checked by sending requests into HCAN:
- BH10: 29-bit, request 18DA10F1, response 18DAF110, functional 18DB33F1.
- 1E10: 11-bit, request 7E0 (functional 7DF) on HCAN1, response 7E8 from HCAN0.
- Same services on both: 3E, 10 01 / 10 03 (P2 50 ms, P2* 5 s), 22 (F190 VIN empty on the
  bench images, F18C serial), 19 02 / 19 0A, OBD modes 01 and 09. 1A (KWP) is not supported (11).
- 23 ReadMemoryByAddress, format 0x14, at most 4 bytes, internal RAM and CS1 RAM only (flash and
  I/O: 31), extended session only (default: 22). Answers match RAM byte for byte.
- 2C 02 defines a DID by memory address in the F3xx range (F300 checked; F200 and F2F0 refused);
  22 F300 then returns the blocks: a logger can read many RAM values per request.
- 27 SecurityAccess: 01/03/05 not supported (12); 11 gives 22. Not looked at further.

`vj2534/server.py --ecu denso IMAGE` (`run_server_denso.bat`, port 34536) puts the ECU behind the
virtual cable, paced to real time, with ISO 15765 framing by the device. Tested with a socket
client making the PassThru calls (connect ISO15765, flow-control filter, write, read): all the
services above work on both images, multi-frame both ways.

## Antler and the Denso images (16 Dec 2026, read only: nothing in Antler changed)

Antler's data already places both: data.yaml's P3 platform (Y285/Y286/Y381) has the ECM (0x10) on
11-bit 0x7E0 at 500 kbit/s, as 1E10 answers; "P28 - V8/SI6" (Antler's P2_UDS) has it on 29-bit
0x18DA10F1, as BH10 answers. Antler's own requests, sent through the cable to the emulated ECU
(the private build itself was not driven):
- 1E10 / P3: Detect's probe (10 01 on 0x7E0) gets 50 01, so Detect would report P3. The P3 logger
  (10 03, 2C 03 F3xx, 2C 02 F3xx 24 <addr4 size2>..., up to 30 entries / 120 bytes, then 22 F3xx)
  works as Antler sends it, values match RAM. The P3 memory read (23 44 <addr4> <size1>, 256-byte
  blocks, 5 bytes skipped in the answer) gets 7F 23 13; the ECU takes 23 14 / 23 24 with at most
  4 bytes and answers 63 <data>. 27 01 gets 7F 27 12 (extended session) or 7F 27 7F (10 02).
- BH10 / P2_UDS: Antler sends P2_UDS ECM requests to 11-bit 0x7E0 (the ME9 3X25T00 override,
  kMe9P2UdsCanId), and Detect probes only 0x7E0, so Antler would not reach BH10 at 0x18DA10F1.

## Antler Denso support, tested headless (16 Dec 2026)

Antler private 1.6.8 (local build snapshots 502e226, f102063; backup of the files before:
_Snapshots\2026-12-16_antler_denso_before), with Alex's OK on the card "Add Denso support to
Antler":
- P2_UDS ECU 0x10 channel: 3E 00 on 0x7E0 first; when nothing answers, 29-bit 0x18DA10F1 (the
  Denso V8). Kept for the run (Detect starts over); Detect, the logger and the reader use it.
- Detect: after the P3 probe, the Denso V8 on 18DA10F1 -> P2_UDS, ECU 10. The software name is
  DID F194 (P3 and V8), the V8's Volvo part number F188.
- UDSReaderMemory: Denso V8 reads 10 03 + 23 24 in 4-byte blocks; P3 tries 23 44 first as before
  and takes the Denso form when it is refused (13 / 31 / 22 / 7F).
- Address logger: one identifier per 22 on the Denso V8 (two or more: 7F 22 13).
- Server: no virtual D2 CEM for --ecu denso; --tap works (BH10's ids are mapped for the tap).
- Tap: 22 answers also carry RAM from the request to the answer (ram_since_request).

Results, `Antler --cabletest` over the cable, 40 RAM channels away from the stack (test files in
%TEMP%, not in any library):

| | 1E10 (P3) | BH10 (Denso V8) |
|---|---|---|
| Detect | P3, ECU 10, SI6T_1E10_034_10w48_EU_A, 11.5 s | P2_UDS, ECU 10, BH10_001_07w33_US_BASE_R (30788536 AA), 13.3 s |
| Log 30 s | 601 rows; CSV = answers 601/601 | 601 rows; CSV = answers 601/601 |
| Answers vs RAM | 23,981 of 24,080; the 99 others are all one counter (FFFF2D5C) one step behind | 24,080 of 24,080 |
| RAM read 48 KB FFFF0000-FFFFBFFF | 50 s, file = answers; 94 answers moved under 1 ms (81 in the stack FFFF0C00-14FF) | 51 s, file = answers; 65 (56 in the stack) |

Regression with the same build: 3X25T00 Detect / log (10,089 of 10,089) / 16 KB read, P010E500
Detect / log (11,340 of 11,340) / 64 KB read (29 sub-ms values, as before), ME7 50GPHJ Detect /
log: as on 15 Dec. Self-test 0 problems, sync_audit all in sync. Nothing tried on a car.

## Named Denso logging files (16 Dec 2026)

Variable names, evidence and the curated channel lists: `DENSO_NAMES.md`. Files: `D:\Foundation\Denso_Logging_Library`
(1E10 51 / 405 channels, BH10 49 / 350), copied to Antler's private library. Tools in `names/`. C core: `sh_trace` /
`sh_reglog` (RAM access trace and register log for a PC range), used by those tools.

## Crank / cam timing on the 2 MB SH72543R builds (16 Dec 2026)

`atu3.py` (wired into `sh7254.Bus` and `Chip.run`), from the SH7254R manual section 13:
- Timer A input captures: TIOR1A edges, ICRA0-5 <- TCNTA at the edge's own time, TSRA / TIERA,
  ICIA0-5 / OVIA; TCRA.EVOSEL1 sends TIA00 to timer B.
- Timer B, the angle clock: TCNTB0 / ICRB0 / OCRB0, TCNTB1 / OCRB1 with ICRB1 / ICRB2, LDB / RLDB,
  PIMR, AGCK1 (PIM pulses per previous tooth interval), TCNTB6 / OCRB6, the corrector TCNTB3-5 /
  TCCLRB and the AGCKM count on clock-bus line 5. CMIB0 / CMIB1 / CMIB6 / ICIB0.
- Timer C: counting on its clock line (line 5 = AGCKM), compare matches, PWM clear, overflow,
  IMICnm / OVICn. Timer D: TCNT1D / TCNT2D counters only.
- Wheel: 60-2 crank, cams as toggle angles; each edge at its own peripheral-clock time and the CPU
  stopped there, so captures and interrupts are exact.
- Not modelled: timer D compares / one-shot outputs (injection and ignition: out of scope),
  noise cancellers, timers F / H / J inputs.

What the code does with it (same on 13A200, 3E10, 13T300): TIOR1A = 0x3D (crank TIA00 rising, cams
TIA01 / TIA02 both edges), TCRA = 9 (crank to timer B), PIMR = 96 per tooth, TCCLRB = 5760 per turn;
the tooth interrupt is CMIB1 (169) and the cams ICIA1 / ICIA2 (153 / 156); at the gap the code
writes LDB / TCNTB3 and starts the turn at tooth 1; timer C1 counts AGCKM and its compare
interrupt IMIC10 (184) comes at set angles. Scm_Ne equals the wheel at 250, 750, 2500 and 5000 rpm
on all three. With the engine turning, Antler's logger form (10 03, 2C 02 F300, 22 F300) reads
Scm_Ne = 1800.0 at 1800 rpm on each.

`engine_trace.py a2 e3 t3` writes `Denso_Traces\<program>\running\` (boot, key on, crank 250, idle
750, 2500 rpm, OBD 01 00-A0; exec / RAM / register maps, RAM dumps): 11.7 emulated seconds each,
no unknown instructions or callback errors. Speed then: about 0.15-0.3x real time (Python peripherals); see "2 MB peripherals in C" below.

## Map-lookup channels and sweep naming (16 Dec 2026)

Done: the proven lookup outputs of all six builds are logging channels (see DENSO_NAMES.md, "Map-lookup
outputs"); six per build were logged over 2C/22 in the emulator, each equal to RAM. Sweep-response
naming named one more table per 2 MB build, none on BH10. Open: direct lookup calls on a fixed input
grid, to name more BH10 / 2 MB tables; target boost and per-cylinder knock retard as RAM values.

## Fixed-grid lookup naming and the 2 MB OBD channels (16 Dec 2026, evening)

Done (DENSO_NAMES.md, same title): `names/grid.py` calls every lookup directly on one fixed input
grid on all six builds and names tables by equal response: 13A200 87, 3E10 89, 13T300 92, BH10 9 new
names, self-test 141 / 142. `names/prove2a.py` found nine of the 1E10's curated channels on the
three 2 MB builds by held values (load, timing, catalyst temperature, target lambda, throttle,
commanded throttle, speed, purge, fuel pump duty); not found: wideband lambda / current, rear O2
voltage and trim, relative throttle, fuel pressure, run time, wastegate duty, air-bypass valve
(no reference for the second pedal sensor; DAAC refused). Logging files rebuilt, Antler's copies
and BuiltinXml.cpp updated, sync_audit in sync. Open: target boost and per-cylinder knock retard
as RAM values; the not-found channels above (they may need the engine really running, e.g. sensor
heater / closed-loop states the emulator does not reach).

## Running-engine states for the sensors (16 Dec 2026, night)

Done: 8 of the 9 not-found 2 MB channels proven on all three builds (DENSO_NAMES.md, same title);
logging files rebuilt (curated 97 / 91 / 93), library and Antler copies updated, sync_audit in sync.

Running states modelled, all as plant models outside the ECU, none forcing ECU RAM or outputs:
- Warm-engine A/D inputs (`names/prove2a.py` RUN_BOARD) and battery 14 V.
- `afsensor.py`: the wideband (A/F) and rear O2 sensors with their heaters. The heaters are the
  ECU's own outputs, timer E channels E3.0 (front, duty in FFF8898C on 13A200) and E2.2 (rear,
  FFF88654), the same on the three builds, battery-compensated. Element temperature follows heater
  power (first order); impedance is Arrhenius (30 ohm at 750 C) and goes out on AN7 as the inverse
  of the code's formula Z = 200 (V - 0.8) / (6.3 - V); pump-cell voltage on AN6 follows the plant
  lambda (mixture / the ECU's own short and long term trims) once Z is at most 87 ohm (cal 0x1E6500);
  the rear sensor gives a narrowband switching voltage on AN21 once its element is above 350 C.
  `ecu2a.Ecu(..., plant=True)` attaches it; `sh7254.Bus.plants` ticks plant models with the bus.
- Run time counts once the wheel turns (atu3 engine): reachable.

Not reached: closed loop (PID 03 stays 01, then 08). With the plant attached the rear sensor warms
and switches, but the front heater stays at 7.5 % duty (element about 440 C, 450 ohm), because
the ECU sets pending P0031 (heater circuit) and P0131 (sensor circuit): DTC index 148 and 136 set
bits 0x4 and 0x400000 in fault word FFF80184, which hold the sensor-active flag (FFF9376C) and the
feedback release. Most likely cause: the output-driver diagnostic chip on RSPI B (not modelled,
reads back 0 = fault). Other pending codes with the engine running: P2118, P0036, U0300, P0606,
P060B, P0642. This is a modelling gap in the driver diagnostics, not the immobiliser; nothing here
touches start enable, fuel cut or timer D. Closed loop was not needed for the proofs (held values).

Open: the driver-diagnostic SPI device (would let the heater and closed loop run); the 1E10's
O2Current_B1S1 address (see DENSO_NAMES.md); target boost and knock retard as RAM values.

## Heater, sensor active, closed loop (17 Dec 2026)

Plant only again: nothing writes ECU RAM, flags or outputs; the immobiliser and fuel-cut enable
are not touched. The 16 Dec guess (diagnostic registers of the RSPI B chip) was only half of it;
the real causes, traced in the 13A200 code:

- **P0031** (DTC 0x93/0x94, front heater monitor 0x77FD4): the monitor wants a capture on timer C
  TIOC21 (TIORC2 = 0x4664, falling edge; 0x2A048 -> 0x26B44, descriptor 0x30FD0 index 9, TSRC2
  bit 1), the heater's low-side drive line read back. `atu3.TimerC.edge()` now does input capture;
  `afsensor.heater_feedback` gives one falling edge per heater PWM cycle (0 < duty < 100 %).
- **P0131** (DTC index 136, monitor 0x97E0E): the two A/F sensor terminals, read through the RSPI B
  IC's analog multiplexer (register 17 selects input k, the output goes to AN26), were 0 V. New
  `spiic.py`: the RSPI B IC (one device; frame = command, data; answer 0xE8 | parity, data, as the
  driver at 0x26732 checks), its register file and the multiplexer; afsensor puts the program's
  own bias 2.6 / 2.2 V on inputs 4 / 5. Inputs 0 / 1 (heater monitor) are read but not given.
- **Preheat**: with both cleared the heater still sat at 8 % (mode FFF92234 = 1) because its exhaust
  estimate FFF921E4 is held at 0 until FFF92120 is set (0xD70C8), which needs the cam-1 angle steady
  (|FFF88600 - FFF92050| <= 2 deg, 0xD69DC). The program measures cam 1 at two crank events per turn;
  with the old test cam (prove2a.CAMS) one gave 66 deg and the next 126 deg. `prove2a.CAMS_2A` keeps
  four teeth per 720 deg but puts the last edge 66 deg before each of those events: preheat ends at
  4 s, duty rises to ~64 %, the element passes 87 ohm, sensor active (FFF9376A = 1) at 6 s.

Result on 13A200 (AN18 = 560, 90 C; AN18 = 2000 in RUN_BOARD is 33 C, not 90 C): pending codes
with the engine running are now U0101, P2118, P0642, P0606, P0036, P060B, U0300 (no P0031 / P0131);
3E10 and 13T300 behave the same (heater regulated, Z 7 ohm, no O2 codes; pending P0606, P060B,
U0300, U0101).

**Closed loop: not reachable within scope.** Lambda feedback (FFF8FD9B, 0xB9A86) has every enable
but one: six "events since injection" counters (FFF8F89C.., 0xB5E52..) must reach 35, and they
reset while FFF88848 is 0, i.e. no injection is committed. Injection is never committed because the
program holds all six cylinders in fuel cut: FFF90218 = 1.0, 6 cylinders (FFF88797, 0x712BA), set
at 0xBD1D2 because FFF8C2CE is 0. FFF8C2CE sits in the immobiliser's authentication block
FFF8C2C4..FFF8C2CF (0xF7340..: transponder code compare, 0x5A / 0xA5 results; packed with its
neighbours into a status byte at 0x3928C). Reaching closed loop would mean setting that flag or
working around the cut, which is out of scope: stopped there. PID 03 stays 01.

O2Current_B1S1 proven live on the three builds with the sensor active (DENSO_NAMES.md, same date).
Still open: RSPI A device (driver ~0x270AC, words 2000 / 2C00 / 4000 .. BC02, answers 0; likely
behind P0606 / P060B), heater-monitor mux inputs 0 / 1.

## 2 MB peripherals in C (21 Dec 2026)

Only speed: the emulated behaviour is the same as before, instruction for instruction.
- `sh7254hw.c` (part of sh2acore.dll): INTC, CMT, RCAN, ATU-III A-G, RSPI, DMAC, ADC, ports, the wheel
  and `Chip.run`'s loop, a port of sh7254.py / atu3.py / periph.HCAN. `sh7254c.py` puts the C fields
  behind the Python models' attribute names, so tools and plant models work as before. Still Python:
  flash controller, SPI devices, timed pins, plant models.
- `sh2acore.c`: a fast loop for the common instructions (flash code, RAM / flash data, no exception);
  everything else goes through the old `step()`. Build with build_sh2acore.bat (`/std:clatest`, not /Od).
- The Python models stay as the reference: `DENSO_HW=py`, or `sh7254.Chip(..., hw=False)`. Change a
  model in both places.
- `hw_compare.py` runs two copies of this folder through the same scenarios (key on, idle, pull, UDS /
  OBD, random slicing, random register accesses) and compares all state at every checkpoint.
