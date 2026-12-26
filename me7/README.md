# ME7 Emulator (Volvo P2 / P80, Bosch ME7 on C167)

Boots a Volvo ME7 flash image in software, as if it were running on the ECU,
and lets you read its RAM, the same 64 KB window (0x300000-0x30FFFF) that
Antler pulls with D2 0xBB.

Started 25 Nov 2026. Python + a small C core (no other dependencies).

**Speed:** the C core runs ~29 million instructions/s, so one simulated second
takes about 0.25 s and a full boot + RAM dump takes about 1 s. It was checked
byte-for-byte against the original Python core (same RAM and PC after
millions of instructions on 50GPHJ and 10J0MG). Without the compiled core
everything still works on the Python core, about 120x slower.


## Where the bins come from

`paths.py` points every script at **`D:\Foundation\ECU_File_Archive`** - the one
consolidated archive (ME7 all series, ME9, Denso, VAG ME7, RAM dumps, logging
files, WinOLS) built by ECU_File_Archiver - and writes logging XMLs for
`D:\Foundation\ME7_Logging_Library`. Set `ME7_FOUNDATION` to use another root.

## Setup on Windows
1. Run `build_core.bat` once (uses the same Visual Studio as Antler) -> `c167core.dll`.
   Run it again whenever `c167core.c` changes (last change 16 Dec: misfire generator on the crank wheel `cpu_crank_misfire`, pulse-train inputs `cpu_pwm_seq`); fastemu refuses an older dll.
2. `python gen_dump.py <bin> <out_RAM.bin>`.

## Files

| File | What it is |
|---|---|
| `c167core.c` | Fast C core: CPU, timers, CAPCOM, interrupts/PEC, ADC (build with `build_core.bat`) |
| `fastemu.py` | Loads the C core and plugs in the Python SSC/EEPROM/ASIC/port models; `fastemu.make(flash)` |
| `lockstep.py` | Runs the C and Python cores side by side and stops at the first difference |
| `adcmap.py` | `python adcmap.py <bin> <PID_RAM.csv>` sweeps every ADC channel and lists the named variables that react |
| `ADC_MAP_50GPHJ.md` | Result for 50GPHJ |
| `c167.py` | CPU state and memory map: flash 0x000000, ext RAM 0x300000, on-chip 0xE000-0xFFFF, DPP / EXTP / EXTS addressing |
| `c167_exec.py` | Every C166/C167 instruction (from Infineon's C166 Instruction Set Manual V2.0) |
| `periph.py` | Peripherals: GPT1/GPT2 + CAPCOM timers, compare channels, interrupt controller + PEC, ADC (single / continuous / auto-scan), ports, SSC with the SPI EEPROM and the monitoring ASIC |
| `emu.py` | Driver: `make(flash)` builds a ready ECU, `run(n)`, disassembly, register dump |
| `c167dis.py` | C167 disassembler (renamed from dis.py, which clashed with Python's own module; the old dis.py can be deleted) |
| `gen_dump.py` | `python gen_dump.py flash.bin out_RAM.bin [instructions]` writes an emulated RAM dump |
| `dumps/` | Emulated RAM dumps made so far (`*_EMU_RAM.bin`, plus `.iram.bin` = on-chip RAM 0xE000-0xFFFF) |

## Status

Boots with zero software resets and runs the task scheduler (timers, CAPCOM,
ADC, ASIC exchange all cycling) on:

| Software | Build stamp / dataset in emulated RAM |
|---|---|
| 50GPHJ (factory US R) | `70195G8 ME7010905051511` @0x303251, `23GPPVDC` @0x30A02A, part nos @0x304D53/63: same addresses as the real dumps |
| 40LNHJ | `70194L10ME7012403031508` @0x3030D6, `ECLNGVDC` @0x30A01E |
| 40LRHJ | `70194L12ME7012210071235` @0x3030D6, `ECLRIHJC` @0x30A01D |
| 20FWHJ | `52FWIVDC` @0x30A00C |
| 10J0MG (P80, 512 KB) | `C5J0EAAC` @0x3026CE: the same address the real tester car had in 0.9.22 |

Not yet: **10ERHJ** (its boot block doesn't find the "application valid" marker
in that readout and waits in programming mode).

Accuracy check (50GPHJ): of the 55,469 bytes that are identical in all seven
real 50GPHJ dumps, the emulator matches 96.4%; of the 4,533 non-zero ones,
61.5%. The misses are adaptation tables and sensor/CAN-derived values. Inputs are
still placeholders (every ADC channel = mid-scale, no CAN, blank EEPROM, no
crank signal), so treat live sensor-derived variables as not yet meaningful.


## How the hard parts were solved

* **Boot block CAN window:** waits for timer T0 to pass 0xC350. Real timers fix it.
* **EEPROM (reset 0x16):** ST 95040-style SPI EEPROM on the SSC. Starts blank (0xFF).
* **Monitoring ASIC (resets 0x12, 0x09):**
  * Init: the firmware DMA-uploads a 0x60-word block over SSC (PEC channels 0 and 4) and checks a checksum. MISO looped back to MOSI passes, because the block's last word is its own checksum.
  * Periodic: word 1 of each frame carries the ASIC's question number in bits 7..4. The firmware expects 0xA down to 0, then 3,2,1,0 repeating, changing every 4 frames. `UMAsic` produces exactly that.
  * P2.11 / P2.12 inputs must read low (power stages not disabled).
* **Chip selects differ by hardware:** the EEPROM is P8.2 on 50GPHJ but P4.7 on 10J0MG. The SSC learns each device's pin from traffic: an 8-bit frame starting with an EEPROM opcode means the EEPROM, a 96-word 16-bit frame means the ASIC.

Reset codes are from the RSTMON list in the project's "me7 fuctions" doc.

## Engine running (crank signal) - 50 series

`fastemu.FastEmu.crank(rpm, cc=(15,), bits=(15,))` drives a 60-2 crank wheel into
CAPCOM CC15 / pin P2.15. The C core also counts crank edges in timers that the
firmware puts in counter mode (T0, T7), and answers ADC channel-injection requests.

How the 50-series firmware reads the crank (found while bringing it up):
* CC15 falling-edge capture on T1; PEC channel 2 copies each tooth time to 0xF27A.
* Running: PEC count 0x18 = 24 teeth = 144 deg (one cylinder of five), the segment
  ISR (vec 0x1F, 0x3D69C) stamps 0xF21A and nmot_w = 0x727E00 / segment time.
* T0 counts teeth (counter mode); CAPCOM2 outputs (CC22/23/28-30) are scheduled on T7 (also teeth).
* Stopped: PEC count 0xFF (no interrupts). The firmware arms the per-tooth interrupts
  (PEC count 0) itself once the key is on (KL15, P2.10; see below), with or without cam
  signals. The scripts used to write PECC2 = 0 here: that stood in for the key, not for the
  cam ISRs (CC8/CC9). With the key off the ECU boots into after-run and never arms them,
  cams or not; turning the key on after boot does not wake it either (Dec 15: 50GPHJ,
  40LRHJ, 20NHHJ, key off/on x cams off/on). `s20.py` / `s40.py` / `s50.py` now turn the
  key on before boot instead of the poke, with the same rpm on every bin (2000 in, 2000 out).

Result: all 11 50-series stock bins in the archive (50GMHJ, 50GPHJ, 50GSHJ,
50QFHJ, 50QGHJ, 50QHHJ, 50QKHJ, 50WRHJ 23WRA/70WRA/72WRA/82WRA-Z6) boot with zero
resets and compute exactly the rpm fed in (2000 in -> 2000 out). The emulator found
nmot_w at 0xF410 (G/WR builds) and 0xF8AC (Q builds), matching the logging library.
Injection/ignition outputs stay off (compare registers 0xFFFF), most likely the
immobilizer, which needs CAN.

`s50.py` boots and spins every 50-series stock bin; `run_engine.py` shows rpm/load/ignition.

## Key on, engine running (26 Nov, later)

* **KL15 (ignition) is pin P2.10.** Without it the ECU boots into after-run: its
  main 10 ms task runs once, sees ignition off and switches to the power-latch
  task set, so start logic never runs. `e.pin_in('P2', 1 << 10)` turns the key on.
* With the key on the firmware syncs to the crank by itself (no PEC poke needed),
  goes start -> end-of-start (B_ST / B_STEND), enables the fuel pump (B_EKP),
  computes injection time (te_w) and ignition advance (zwout 27.8 deg at 800 rpm ->
  49.5 deg at 4000) and MAF airflow.
* The immobilizer still reports locked (B_ECULOCK FD54.6 = 1, no CAN); the engine
  logic runs anyway. `e.force_bit(addr, bit, value)` can hold any RAM bit for tests.
* Injection/ignition CAPCOM compare registers stay 0xFFFF; outputs are not needed
  for RAM/logging work.

## Behavioural address matching (first test)

`behave.record(flash)` runs a fixed stimulus script (each ADC channel low/high,
then rpm/MAF/throttle steps) and snapshots all RAM after each phase. Comparing two
softwares location by location: 50QKHJ -> 50QHHJ, scored against both library
XMLs: every channel that moved had its true 50QHHJ address among the matches,
and no unique match was wrong. But only 14 of 88 channels move with today's inputs;
boost, lambda, fuelling and pedal need CAN, the port-extender chip and injection
released. `match_test.py` is the scoring script.

## Building logging XMLs (`build_xml.py`)

For each channel of one or more template XMLs, the target address comes from
(1) the PID identifier tables and (2) the emulator's behavioural match
(`matcher.py`: trajectories over a stimulus script + region alignment, since RAM
blocks keep their order between builds and only shift). A channel is kept only
when every source that answers agrees.

Scored on 50QKHJ -> 50QHHJ against both library XMLs: 71 of 88 channels correct,
0 wrong; 62 via PID, 9 only via the emulator (tevfakge_w, fkkvs_out, pssol_w,
tabgbts_w, twistm_w, twilam_w, dlamatr_w, detazwbs, perffilt_w), 33 confirmed by
both. Unresolved (17): pedal, knock (wkr/dwkrz), lambda trims, cam position -
inputs not modelled yet.

Rules: emulator-only answers need at least 2 templates; when the PID tables all
agree and the emulator differs, PID wins (reported as "PID over emulator").
`score_pair.py` scores the method on a pair where both library XMLs exist:
H9Z -> H10 76 correct / 0 wrong; Z8Z -> H9Z 69 / 1 wrong (before the 2-template rule).

Built and filed in the logging library, each with a `_Params_build_report.csv`
(source per channel), not car-tested:
- **50QGHJ** (72 channels) and **50QFHJ** (69), templates 50QKHJ + 50QHHJ.
- **50WRHJ-Z6** (78), templates 82WRA (Z8Z), 70WRA (H9Z), 72WRA (H10) - `build_z6.py`.
- **40GMHJ** (71), templates 40GSHJ + 40GPHJ; **40LLHJ** (68), templates 40LNHJ + 40LPHJ + 40LRHJ - `build40.py`.

Twin rule (`matcher.py`): when a neighbouring word tracks the channel as well as
the pick (e.g. tevfakge_w and the te copies right after it), the match is
"ambiguous" and does not count, unless the nearest PID anchor (any identifier
both PID tables agree on, within 0x20 bytes) gives a shift that lands on one of
the twins ("aligned-anchored").

Knock channels (wkr*, dwkrz*, wkrm) are never placed by the emulator: the knock
IC isn't modelled, so their RAM only moves from side effects. PID only.

Built: 20KSHJ (65, templates 20KTHJ + 20KPSC) and 20FQMA (40, template 20FWHJ
only, so PID-confirmed channels only) - `build20.py`.

Scores (`score_all.py`, every pair with both XMLs and bins; "correct" includes
emulator-only):

| pair | correct (emu-only) | wrong | unresolved |
|---|---|---|---|
| 50QKHJ -> 50QHHJ | 70 (8) | 0 | 18 |
| 70WRA H9Z -> 72WRA H10 | 71 (5) | 0 | 13 |
| 82WRA Z8Z -> 70WRA H9Z | 72 (7) | 1 (detazwbs, single template - kept out of builds) | 14 |
| 40GPHJ -> 40GSHJ | 71 (8) | 0 | 19 |
| 40LNHJ -> 40LRHJ | 67 (9) | 0 | 16 |
| 40LPHJ -> 40LRHJ | 67 (9) | 0 | 16 |
| 20KPSC -> 20KTHJ | 63 (9) | 0 | 18 |
| 20NCHJ -> 20NKHJ | 65 (8) | 0 | 16 |
| 10ERHJ -> 10EVHJ | 42 (3) | 0 (1 disagreement, left out) | 16 |
| 10EVHJ -> 10ERHJ | 43 (3) | 0 | 16 |
| 10J0MG <-> 10R1HJ | 48 (8) each way | 0 | 8 |

10 series (`build10.py`, `score10.py`, `s10.py`): 10ENFP (43 channels), 10EPFP (42),
10EQHJ (42) from 10ERHJ + 10EVHJ; 10L0MH (45), 10N0MH (48) from 10J0MG + 10R1HJ;
10MQHJ (54) from 10MMHJ only (PID-confirmed only). 512 KB images are padded with
0xFF to 1 MB.

## Archive-wide pass (26 Nov, after the archive was consolidated)

`catalog.py` lists one bin + library entry per software; `snew.py` boot-tests,
`score_cat.py` scores, `build_cat.py` builds (templates per software in its JOBS).

- Every new bin boots with zero boot resets and reads rpm exactly, the six-cylinders
  (00E*, 0XEKMH, 30*, 60*) included. Only 1XEKMH logs one late 0x59 (older ASIC Q&A).
- New template pairs, all 0 wrong: 20FWHJ<->20FMFP 45, 20NHHJ<->20NKHJ 62,
  50GPHJ<->50GSHJ 73, 50GPHJ->50GMHJ 75, 20KTHJ->20FEMH 61.
- 23 XMLs built and filed: 50GRHJ (75), 40LISC/40LKMA (67), 20NDMA (64), 20NGHJ (65),
  20FKTH (44), 20FVHJ (46), 20L0MH (45), 20R1HJ (43), 20N0MH (43), 1XEBMH (43),
  1XEIMH (44), 1XEKMH (42), 00ENFP/00EPFP/00EVHJ/0XEKMH/30EUHJ (41 each), 30NESC (49),
  60LPHJ (59), 60LRHJ (58), 60GPHJ/60GSHJ (64).
- Six-cylinders rest on four-cylinder templates (no six has a library XML with a bin),
  so they're mostly PID-confirmed; worth a car check first.
- Still no bin: 50WRHJ Z5 (51/52/86WRA folders hold Z6, Z8Z and H10), 00NHHJ (only a
  truncated 512 KB read).

## Hardware differences found on the 20 series

- **CPU clock.** 20FWHJ/20FQMA (early ME7.0.1) run at **24 MHz**, everything later
  at 40 MHz. Seen from CAN bit timing (96 vs 80/160 clocks per bit). Without this
  the crank wheel was timed wrong and nmot read exactly 0.6x. `FastEmu.clock_hz()`
  detects it and `crank()` uses it.
- **Ignition (KL15).** P2.10 on 40/50, 20K/N and 10MMHJ/10MQHJ builds, **P4.4** on
  every 24 MHz build (20F, 10E*, 10J0MG, 10L0MH, 10N0MH, 10R1HJ). The KL15 routine
  copies the pin with two BMOVs a few bytes apart; `behave.kl15_pin()` looks for
  that pair (a lone BMOV from P2.10 exists on the 24 MHz builds too).
- **ADC scan start = ADST 0->1 edge.** The firmware requests channel injection
  with `BSET ADCON.11` mid-scan; that read-modify-write rewrites ADST=1 and must
  not restart the scan (10J0MG 0xBA6E). Restarting lost PEC results -> reset 0x08.
- Remaining resets: 10N0MH 5x reason 0x5F at boot (monitoring-ASIC handshake,
  before the stimulus starts); two non-stock 10ERHJ files and jakeTstockbin (10EVHJ)
  trip the older ASIC question/answer check (0x769DC) at engine start. All bins
  used as templates/targets run with zero resets.
- **ADC wait-for-read (ADCON.9 ADWR).** Now modelled: the next conversion waits
  until ADDAT is read (by PEC). The 20F builds move a 16-channel scan with PEC ch3
  and reset with code 0x08 if results get lost; without ADWR the 50 series also
  took a spurious second ADC interrupt per scan (and 2 resets). The reset log now
  records R12 (Volvo reset reason) and the caller (`FastEmu.srst_reasons()`).

## Timing: CPU states per instruction (26 Nov)

The core counts every instruction as a fixed number of CPU states; the timers, CAPCOM,
ADC and serial ports all tick from that count. The default stays **6**, so every earlier
result (scores, XMLs) is reproducible. It can now be set per run:

- `ME7_SPI=3` (environment), or `FastEmu.cpu.L.cpu_set_spi(h, n)`.

At 6 the CPU is slower than a real C167, so long runs hit timing-only resets. These are
reasons 0x59 / 0x5D / 0x5E / 0x5F (the Q&A watchdog error counter) on the 1998-2004 builds,
and 0x05 / 0x6110 on some 40 / 50Q builds. Stock bins showed them too, and they came and
went with tiny phase-length changes.

At 3 the whole catalog (57 softwares) boots and cranks with 0 resets. That includes
10N0MH, which used to log 5x 0x5F at boot. rpm reads the same. The patch checker and the
live bench use 3. Whether 3 or 4 is closer to the real chip (flash wait states) is not
known. Use 3 for long runs, and 6 when reproducing old numbers.

## Monitoring ASIC: answer checking (15 Dec)

Word 1 of each ASIC frame carries the question number q (bits 7..4) and a question value k
(bits 3..0). The ECU's 40 ms check (50GPHJ 0xDD308) seeds a signature with k (0x300E80 = k,
0x300E82 = f(k)). The Level-2 routines then add to it: 0x300E80 gets +1 at each of 23 places
in 0x34010-0x36AD6, and 0x300E82 gets an ADD at each of the same places. At the next check,
a decision tree maps (signature, 0x302EA0) to an answer 0..15, or 16 if nothing matches.
The answer goes out in tx word 1 at the end of the next 4-frame group. When the group's q is 0
the ECU answers 16 on purpose (0x300E6B reached 0: the module's error path gets a test).

- Timing is fine. At ME7_SPI 2, 3, 4 and 6 on 50GPHJ, every check (118-206 per run, k cycling
  0..15) had 0x300E80 = k + 26, 0x300E82 in the window and 0x302EA0 matching: all 16 questions
  are in range. The earlier "k = 2, 6, 14 always wrong" came from my logging, which lined k up
  with q's period of 4 and caught the deliberate q = 0 answers.
- `car/umtable.py` reads the answer table (k -> answer) and the start-up test addresses from
  each build. All 25 in-scope 40 MHz builds have the same table
  `[12,3,8,4,14,13,15,9,2,0,7,10,5,11,6,1]`. The 24 MHz builds use the older Q&A
  (0x769DC style) and get no table.
- `UMAsic` grades every answer, report only (`e.um.report()`). Nothing the ECU sees changes:
  the survey is identical, and so is a RAM hash after 8M instructions on 4 builds.
- `ME7_UMASIC` (environment, comma list) turns on the rest. Unset means today's behaviour:
  - `vary`: send k = 0..15 in turn; the default is k = 0, as before.
  - `startup`: put 0xFF in word 1 while the ECU runs its start-up test (engine stopped and
    request bit 0x30196C.0 set on 50GPHJ; the test sits at 0xDD2BC, and a miss adds +3 to
    0x300E6C). The bench never sets the request bit: not at boot, and not after an engine
    stop with KL15 off. So this path is wired but not yet exercised.
  - `strict[=N]`: error points +3 per wrong answer and -1 per right one. At N (default 13)
    the module drives P2.11/P2.12 high and stays tripped through ECU resets. The ECU reads
    those lines only once per boot (0xDD1F0), so the trip shows at the next reset: SRST 0x12
    when FD68.12 is set (50GPHJ: confirmed), else 0x1C.
- Rate in report mode, 30M instructions at idle, ME7_SPI 3: 100 % right on every in-scope
  build, with k = 0 and with `vary`, and every deliberate q = 0 answer is right.
- Lost ASIC frames (fixed 15 Dec). Before the fix, 96-100 % were right. The odd wrong pair was
  a whole ASIC frame going to the wrong chip select. The SSC took the most recent output pin
  that was low at the first word. On 50GPHJ, P7.2 / P7.7 (a third SPI device, 3-byte frames)
  sometimes fall between the ASIC select (P6.4) and its first word. The 96 words then went to
  "no device" (loopback), and the ECU read its own words as the question: 0x30335D +3. Under
  the vj2534 server this happened 79-96 times in 70 s, and 0x30335D peaked at 9 (reset at
  13). A chip select already learned and still low now wins. Under the server: 0 frames lost,
  0x30335D stays 0. In the survey only rl moved, by at most 0.5.

## Coolant: no TMOT hold, warm-up model (15 Dec)

* The TMOT hold (`Car.TMOT_C`) is gone. The drift back to ~55 C after start it worked around
  was the dual-range coolant NTC: once warm, the ECU switches the sensor pull-up
  (0x301636.0 / FD8E.2) and reads the second curve. A bench feeding only the cold-range
  voltage reproduces it (50GPHJ: 60.8 C at key-on, then the ECU's substitute value). `Coolant`
  feeds the range the ECU selected, so TMOT tracks `Car.coolant_c` (90.0 C for 300 s).
* `Car.cold_start(ambient_c)` (opt-in) makes the coolant warm up through the real sensor
  input (`CoolantWarmup`: one thermal mass, 30 % of the fuel energy in from the engine model's
  air flow, thermostat 86-96 C). 50GPHJ from 20 C: ~0.4 K/s during catalyst heating (first
  ~40 s), ~0.055 K/s at plain idle, 51.5 C after 300 s. Default (not called): 90 C as before;
  the survey is unchanged.
* Time to closed loop: see the next section (the LSU heater gated it, not TMOT).

## Wideband sensor heater and Ri (15 Dec)

**What the ECU reads.** On the 2005+ G builds, second-bank word 12 is the CJ125's Ri output,
not heater feedback; the PID table's name UHSV for its byte copy misleads. 50GPHJ 0x698C2:
raw Ri A72C = ((word - [5DDC]) >> 1) x [5DA4] >> 8 (offset 60, gain 8294); the hot-sensor value
is [5DD4] = 2112, i.e. word ~190. The ECU learns an Ri offset (0x30254E) with the CJ125 in
calibration mode at key-on, filters Ri (0x300546, only while the reading is steady,
|step| < 31) and turns it into a ceramic temperature (TKERLSU_W, curve 0x81046). The
heater is a software PWM bit, B_HSVE FD2E.8 (0x6EA62; post-cat B_HSHE FD2E.6), sent to a
power-stage channel (0C:FB36). Before this the bench held word 12 at mid-scale (512):
the ECU learned that as "hot" (closed loop after 5 s from cold), then flagged the heater
when it enabled it (B_EHLSU: 40.7 s cold, 101 s warm), set SFPHSV 3403 and dropped out of
closed loop for good. A constant 200 passes; 150 or 250 fail.

**Model** (`LsuSensor`, `Car.feed_lsu`; `addrs.lsu_ri` finds the word and the calibration):
* Ceramic temperature: first-order lag (9 s) toward the exhaust gas temperature, plus 1030 C
  while the ECU's heater bit is on (sampled every bench chunk, so the PWM duty heats it).
  Full heat takes 20 C to 780 C in ~12 s.
* Exhaust gas: lags (40 s) toward 300 C + 4 C per kg/h of air from the engine model (idle
  ~340 C).
* Ri: Arrhenius, x exp(11600 (1/T - 1/1053 K)), equal to the ECU's hot value at 780 C, and
  clipped at 1023 when cold.
* CJ125 calibration mode (INIT1 bit 2): the reference value, as the chip does.
* Dew-point wait: nothing extra. The ECU's own logic holds the heater low until the integrated
  air mass IWMATM_W (0x304F72) passes its threshold (B_STMTPA FD28.11), and the model follows
  the heater bit.
* Post-cat sensor (`PostSensor`): ceramic heated by gas x 0.8 plus the post-cat heater bit.
  Its voltage swing fades in between 250 and 350 C (cold: ~0.45 V bias, USHK ~94). The G
  builds have no analog post-cat heater feedback: UHSH 0x3014D4 is never written.

**Results, idling 150 s (240 s on 50GPHJ).**

| Build | Cold 20 C start | Warm 90 C start |
|---|---|---|
| 50GPHJ, 50GMHJ | 13.8 s | 70.5 s |
| 50GSHJ, 50GRHJ | 13.8 s | ~69.5 s |
| 40GSHJ | 14.0 s | 69.7 s |
| 40GPHJ | 14.0 s | 80.7 s |

* Closed loop holds for the rest of every run, and SFPHSV stays clear.
* The other fault paths these runs log are the same with and without the model, and none is
  an O2 fault: SFPHTRM (fan module), SFPFST (fuel level), SFPNDR (low-pressure fuel),
  SFPELOL, SFPMFB, SFPLLRH / SFPLKVDK on 40GPHJ.
* Cold is faster than warm because of the ECU's dew-point logic, not the sensor. From 20 C,
  catalyst heating runs ~73 kg/h of air and B_STMTPA is set at once. Warm, the bench idles at
  ~10 kg/h, and IWMATM_W needs ~60 s to pass its threshold before the heater gets full duty.
* Survey: no new faults; rl moves <= 0.1 on 50GMHJ / 50GRHJ / 40GPHJ, other lines identical.

**Not covered (19 builds).**
* 60GPHJ / 60GSHJ: two CJ125s, and the Ri code is not the pattern above (no `lsu_ri` match).
  They still drop out at 40.7 s with SFPHSV, plus SFPICLSU2 / SFPLSV2 on the second sensor.
* 17 builds of 2004 and earlier (40L*, 20*, 10MMHJ, 30NESC, 60L*): different code. Most never
  set B_LR within 150 s, warm or cold, already before this change; 40LPHJ / 40LNHJ / 60LPHJ
  reach it from cold only. 10MMHJ, 20FEMH and 30NESC log SFPHSV. Their heater feedback is the
  low-side word (`feed_heaters`, 10 builds) or none. Their closed-loop gating is the next
  thing to trace.

## Live-tuning bench (`live/`, 26 Nov)

Runs a 50GPHJ SD file with the live-FKKVS shim, with breakpoints on the FKKVS
lookup (`bench.py`, `t2.py`, `t3.py`, `t8.py`, `t9.py`). `LIVE_BIN=` picks the shim build.
Results: `D:\Foundation\Live Tuning\BENCH_RESULTS_liveFKKVS_v1.txt` and
`README_liveFKKVS_v2.txt`. These led to shim v2 (header check).

## Patch checker (`patchcheck/`, 26 Nov)

`patchcheck.py KINDS SOFTWARES [out.jsonl]` runs the Foundation patcher pages headless
(node + jsdom, `run_patcher.js`; run `npm install` in `patchcheck` once). It runs:

- SD: Speed Density
- LA: Launch Control & Anti-Lag
- MS: MapSwitch MULTI
- FF: Flex Fuel
- O2: Rear O2 Delete

It runs each on the catalog's stock bin, boots stock and patched with the same stimulus,
and reports:

- every hook that jumps into new code, and whether that code runs when the stock site runs;
- resets, stock vs patched;
- logged channels that differ from stock.

Functional tests on 50GPHJ:

- `la_func.py` / `la_fs.py`: launch, flat-shift (50-call limit, brake gate) and rolling
  anti-lag (cruise arm, pedal), forcing clutch, brake, pedal, speed and coolant.
- `ms_func.py`: the aggressive KFZW follows the cruise switch.
- `ff_func.py`: ethanol from the rear-O2 ADC (channel 7), the fuel factor, faults.

Results: `patchcheck_results_2026-11-26.txt`.

## Next steps

0. Pedal / throttle / Level-2 monitoring: see `PEDAL_ETC_50GPHJ.md`. `car/carsim.py` is a virtual 50GPHJ (pedal + second analog bank + throttle body + learned-stop flags): it starts, idles and follows the pedal with no limp. `car/wot.py` = WOT sweep (engine air model still to do). The pedal is ADC ch8 plus a PWM on P8.3 (CC19), not the SSC; `FastEmu.pwm()` drives the PWM. Open: who fills 0xF52E-0xF54A (the monitoring's second pedal reading, 0xF544), then a throttle servo. P2.7 is a CJ125 (wideband lambda IC), not a port extender.
   Virtual car WOT pull, knock IC (with knock that follows the spark advance, `Engine.octane`), throttle body flow from the ECU's own KFMSNWDK map, 2005+ fuel-level CAN frame, cylinder filling by the ECU's own load line (fupsrl / pirg), wired outdoor-temperature sensor, rear O2 Ri load (SFPHSH tested), CJ125 SSC flags, vehicle config, CAN (both modules), VVT closed loop (on-chip PWM module + cam phasers): see `VIRTUAL_CAR_50GPHJ.md`.
   Running engine on every 40/50 build (16 Dec): fuel path + adaptations, canister purge, catalyst + rear O2, torque idle, and a drive-cycle harness with OBD mode 01 readiness: `car/drivecycle.py`, see the last section of `VIRTUAL_CAR_50GPHJ.md`.
   Tune sanity check (stock vs tune on the same virtual pull, checksums, resets, limiters, duty, lambda): `car/tunecheck.py`, see `TUNECHECK_50GPHJ.md`.
   Map census and automatic map finding from the flash read map (`cpu_rmap`): `car/mapcensus.py`, `car/mapport.py`, see `MAPFIND.md`.
   Log replay (drive the virtual car from a car log; compare with the log or with another bin): `car/replay.py`, see `LOGREPLAY.md`.
   Read check (is a read or tune file sound before it is flashed: size, blank runs, every checksum, code patches vs stock, boot + crank): `readcheck.py`, see `READCHECK.md`.
   Flash test (Antler's ME7 flash path over the virtual CAN bus: PBL, SBL, erase, write, verify, boot): `car/flashtest.py`, see `FLASHTEST.md`.
   Virtual J2534 cable "ME7 Emulator" (the real Antler connects, logs and flashes the emulated ECM): `vj2534/`, see `VJ2534.md`.
   Virtual car on every ME7 software (addresses found per software from the PID tables and the code; archive survey): `car/addrs.py`, `car/survey.py`, see `PORTING.md`.
0b. Feed CAN (immobilizer approval, vehicle speed), then widen the stimulus so more channels move.
1. Realistic inputs: ADC channel map done for 50GPHJ (`ADC_MAP_50GPHJ.md`); still to do: the port-extender chip on SSC (IAT, MAP, pedal), plausible key-on values (coolant, IAT, MAP, pedal, throttle, battery), crank/cam pattern on CAPCOM so the engine "runs", CAN frames.
2. Differential mapping: drive 50GPHJ (A2L names) and a target software with the same stimulus, match RAM words by behaviour, carry names across. Check against the PID tables we already have.
3. ~~Live-tuning bench~~ done for FKKVS (`live/`).
4. ~~Speed: port the hot loop to C~~ done.

## EEPROM, memory reads and scores (1 Dec 2026)
**EEPROM model fixed.** The 2005+ builds (50GPHJ, 50WRHJ) send **two address bytes** (`03 00 10 ...`); every older
build checked (10ERHJ, 20F/20N, 40LRHJ, 50QKHJ) sends one (95040). The model assumed one everywhere, so on
50GPHJ / 50WRHJ every EEPROM read came back shifted and the firmware rewrote 22 pages at each boot.
`fastemu.make` now boots a throwaway copy until the first EEPROM read and picks the width from its length
(`_ee_probe`, ~0 s); `make(..., ee_addr_bytes=, ee_size=)` overrides it.

**EEPROM layout (`eemap.py`).** 32 pages of 16 bytes; page table in flash (50GPHJ / H10 0xD99C, 40LRHJ 0x138C2,
50QKHJ 0x14000, 20NKHJ 0x12102), one RAM mirror of 480 bytes (50GPHJ 0x3033BC, H10 0x3033BE, 40LRHJ 0x30323C,
50QKHJ 0x30323E, 20NKHJ 0x303242). Checksum pages end in a word `0xFFFF - (sum of bytes 0-13 + page - 1)`; 596 of
600 pass in 30 real car dumps (the misses: page 10 wiped in RAM). Pages: 0 marker; 1 per-car value; **2-9 fault
memory** (6-byte records, count in page 9); 10 sensitive (looks like immobiliser data: treat EEPROM dumps as
private); 11-13 one block kept three times (FF on every car); **14 throttle adaptation** (learned stops); 15-19
adaptation / configuration; **20-31 empty on every car** (zeros + valid checksum, written back at key-off: room for
data that must survive a battery disconnect). `python eemap.py <flash> [RAM dumps]` rebuilds the pages and checks
the checksums; `eemap.image_from_dump(flash, ram)` gives an EEPROM image to boot with.

**Key-off (`car/eeprom_keyoff.py`).** With a real EEPROM the firmware writes nothing while on; key-off writes the
changed fault-memory pages (2-9) within 0.05-0.18 s.

**Memory reads (`car/readprobe.py`).** Running application: D2 0xBB answers only 0x300000-0x31FFFF; **0xA7**
reads through the data pages, so 0xC000-0xFFFF (SFRs incl. SYSCON 0xFF12, IRAM, XRAM, CAN) live, 0x0000-0x7FFF ->
flash 0x10000-0x17FFF. Bootloader: Antler's own SBL answers `BC <addr>` with 6 bytes from **any** address
(segment 0, registers, XRAM, RAM). No new SBL is needed for register / RAM / segment-0 reads. Every build checked
writes SYSCON = 0xE304 / 0xE344 (ROMEN = 0) at boot: no hidden internal ROM on P2.

**Scores vs the 7 real 50GPHJ dumps** (bytes identical in all 7 / non-zero ones / named PID variables):
bare boot 97.0 % / 74.1 % / 679 of 820; virtual car (`car/carsim.py`) 98.6 % / 85.7 % / 639 of 766. A real EEPROM
image fails the throttle self-test on the bench (its page 14 holds that car's throttle stops; with the bench's own
page 14 the score is 636). What is left: CAN frames not yet sent (fuel level, key position, ABS quality, external
time), fault-path status words a car only completes while driving, CVN.

**Watchdog.** WDTCON 0xE781 at 40 MHz: ~41 ms timeout, serviced every ~10 ms (same as the Audi 360101's E201 at
24 MHz).
