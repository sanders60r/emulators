# ME7 Emulator & Live Tuning — Progress Briefing

Nov 26, 2026 · @Alex

## Purpose and context

The ME7 emulator now boots every Volvo ME7 software in the archive, drives it as a virtual car, and talks to the real Antler through a virtual J2534 cable. Read, flash, logging, fault codes and Detect all work end to end on 50GPHJ (2005) and 40LRHJ (2004). This briefing brings another assistant up to date on that work, from the start (25 Nov 2026) to 26 Nov, 22:00.

- **Platform:** Volvo P2 (S60/V70/S80/XC70/XC90), Bosch ME7.0.1 on an Infineon C167CS. 1 MB flash (some early 512 KB), D2 diagnostics over CAN (500k on 2005+, 250k before).
- **Reference car:** Alex's S60 R, software **50GPHJ** (B5254T4, 2.5 l, K24 turbo). Second test car file: an XC90 2.5T, software **40LRHJ**.
- **Antler:** Alex's Volvo ECU tool (`D:\Foundation\Antler`), built on VolvoTools (prometey1982). It has a public build and a **private build** (`ANTLER_PRIVATE`). Everything emulator-related lives in the private build only.
- **Emulator code:** `D:\Foundation\emulators\me7` (Python + a C core). The ECU file archive is `D:\Foundation\ECU_File_Archive` (`Flash Bins\Stock`), reached through `paths.py` / `catalog.py`.
- **Goal:** first, logging addresses for every software so Antler can detect any car. Then a bench for live RAM editing and tune checks, so testing doesn't need the car.

## The ME7 emulator (25 Nov)

A C167 emulator in Python with a C core (`c167core.c`, about 29 M instructions/s, lockstep-identical to the Python core). It boots any Volvo ME7 bin in about a second. **All 57 softwares in the archive, 00 to 60 series, four- and six-cylinder, 512 KB and 1 MB, boot with zero resets and read back the exact rpm fed in.** On 50GPHJ the key-on RAM matches 96.4 % of the 55,469 bytes that are identical across seven real RAM dumps.

- **Modelled:** the full C166/C167 instruction set, DPP/EXTP/EXTS, interrupts and PEC, GPT1/GPT2 and CAPCOM timers, the ADC (auto-scan, channel injection, wait-for-read), ports, the SSC, on-chip CAN (both modules), and the on-chip PWM module.
- **Hardware found by booting:**
  - CPU clock: 40 MHz on the 50/40/60 series, 20K/N and others; 24 MHz on 20F\*, 10E\*, 1X\*, 00E\*, 10J0MG and 30EUHJ (taken from the CAN bit timing).
  - KL15 (ignition on) is on P2.10 at 40 MHz and on P4.4 at 24 MHz.
  - The EEPROM is ST 95040-style on the SSC.
  - The monitoring ASIC is on the SSC (CS P6.4).
  - The crank is a 60-2 wheel on CC15 / P2.15.
- **Timing:** states per instruction is a setting (`ME7_SPI`). At 3, all 57 softwares boot and crank with no timing-only resets.
- **First product: logging XMLs** for every Volvo ME7 software in the library (`build_xml.py`, `build_cat.py`), except 50WRHJ Z5 (no bin) and 00NHHJ (truncated read). Addresses come from the PID tables plus behavioural matching in the emulator; scored pairs show 0 wrong. They are in the library but not yet car-tested.
- **On Windows:** `build_core.bat` builds `c167core.dll`. `fastemu.py` declares argument types for every core call (64-bit handles). numpy is needed only when porting a software other than 50GPHJ.

## Live tuning (23–26 Nov)

Live FKKVS (fuel correction) editing is designed, checked on the car's RAM, and passes every emulator bench test, but **the shim has not been flashed or driven yet**. The idea: a small patch in flash makes the ECU read one map from a RAM copy while a switch word is set, and Antler writes that copy over D2 (`0xBA` write, `0xBB` read) while the engine runs. All of it lives in the private Antler build only (`Antler\private\`, git-ignored; `release.bat` refuses to ship a private exe).

| Date | Step | Result |
| --- | --- | --- |
| 26 Nov | Emulator bench of shim v1 and v2 (`emulators\me7\live\`) | Stock path identical; live path 0 mismatches over 320 points; one-cell edit changes only its neighbourhood; flag toggling 0 errors; soak with 3360 live writes, 0 resets. v1 found one hazard: switch on with an empty block gives FKKVS = 0. **v2 fixes it** (uses RAM only if both header words at 0x308010/12 are 0x0010). |
| 24 Nov | Map-home canary on the car (0x308004–0x308263), engine running | Passed for 45 minutes: the ECU never touched the 608 bytes. Upper RAM 0x31xxxx is not a mirror. |
| 23 Nov | FKKVS shim v1 on willow.bin (Alex's daily, 50GPHJ 70195G8) | 37-byte patch: hook at 0x89A66 → shim at 0xE4680; switch word 0x308008 = 0xA55A; 580-byte block copy at 0x308010 (page 0xC2). Not flashed. |
| 23 Nov | Redirect design | KFZW needs its RAM copy in page 0xC0 (16-bit pointer); FKKVS's interpolator takes the page in R13, so any free page works. FKKVS chosen first. |
| 23 Nov | RAM poke test at 0x307000 (private Antler tab) | Passed with the engine off and running. |

**Rules for Antler's live writer (from the bench):**

1. Clear the switch, write axes and cells, then the header, then set the switch last.
2. Write each 16-bit cell as one aligned word. Byte-by-byte writes produced one-shot spikes of up to \~15 %.
3. For whole-map changes, clear the switch first, so the engine sees stock values for a moment, not torn ones.
4. Live writes during logging must go through the logger's own connection, between its reads.

**Files:** `D:\Foundation\Live Tuning\willow_liveFKKVS_v2.bin` (+ README). Antler's Fueling / Boost control / Ignition tabs have a "Live (coming soon)" section; the live FKKVS screen is not built.

## The virtual car on 50GPHJ, and the tools built on it (26 Nov)

The emulated 50GPHJ ECU now runs a whole drive with no fault path set and no reset: key-on, throttle self-test, crank, idle, cruise, and a WOT pull from 2000 rpm to the limiter (about 2.2 bar, rl 165–172 %). Code: `car/carsim.py` (Car), `car/engine.py` (mean-value engine and turbo), `car/canbus.py`.

**What had to be modelled** (details in `VIRTUAL_CAR_50GPHJ.md`, `PEDAL_ETC_50GPHJ.md`):

- **Pedal:** a duty input, 0.08 released to 0.60 floored, plus its monitoring copy on second-bank word 11.
- **Throttle:** pots on ADC ch1/ch2/ch3, H-bridge enable on P2.11. The motor model is described in the all-softwares section.
- **Sensors:** boost on second-bank word 10, ambient pressure on word 9, coolant (dual-range NTC) on ch13, MAF servoed on ch0 until the ECU reads the model airflow.
- **Wideband:** a CJ125 interface on the SSC (P2.7), plus SSCCON error-flag semantics.
- **Knock IC:** integrator on ADC ch15, window on P8.0.
- **Cams:** a VVT cam model with intake and exhaust phasers, holding duty about 45 %.
- **CAN:** ABS speed, BCM brake, SWM cruise buttons and the CEM global parameters (SignalConfigID check).
- **EEPROM-backed learn flags and vehicle configuration**, plus a monitoring-ASIC stand-in that follows the ECU's own question check.

**Tools that use the virtual car:**

| Tool | What it does | Result so far |
| --- | --- | --- |
| Flash test (`car/flashtest.py`) | Runs the real PBL/SBL flash sequence into the emulated 29F800 flash | HiltonStage1 onto stock 50GPHJ: OK, the new software boots. 05M66STOCK flashes but resets (bad monitoring checksum): the "flashed fine, won't start" case. |
| Read check (`readcheck.py`) | Is a read or tune file sound before flashing: size, identity, checksums, code vs stock, boot test | Archive sweep of 96 bins: 80 OK, 13 WARN, 3 FAIL |
| Log replay (`car/replay.py`) | Drives the ECU from a logged drive and compares its outputs, or runs one log on two bins | Self-check on a synthetic pull: rl correlation 0.998. Real logs still needed. |
| Tune check (`car/tunecheck.py`) | WOT pull on stock vs tune; flags checksum errors, resets, cuts, injector duty, overboost, lean targets | 10 archive tunes checked |
| Patch checker (`patchcheck/`) | Runs the five patcher pages (SD, LA, MS, FF, O2) on all 57 stock bins | 87 patched bins: 0 dead hooks, 0 patch-caused resets |
| Map finding (`car/mapcensus.py`, `car/mapport.py`) | Uses what the running ECU reads to find maps and port XDFs | 50GPHJ: 20,499 read calibration bytes no XDF object covers; 60GPHJ/60GSHJ get 170–195 new placements; found 50GSHJ.xdf's fuel-pump block off by 0x44 |
| Live bench (`live/`) | The FKKVS shim tests | See the live tuning section |

## Virtual J2534 cable: the real Antler on the emulated car (26 Nov)

The private Antler lists one more cable, **"ME7 Emulator"**, and then reads, flashes, logs, reads fault codes and detects the car exactly as on a real one. Every Antler function passed on both a 2005 and a 2004 software on 26 Nov.

**How it works:** Antler (32-bit) → `me7emu_j2534.dll` (32-bit stdcall PassThru driver, loaded directly by the private build, no registry) → TCP 127.0.0.1:34534 → `vj2534\server.py`, which runs the virtual car in real time. The server:

- takes the ECM bus bit rate from the firmware's CAN setup;
- applies J2534 PASS/BLOCK filters and periodic messages;
- treats `FF 86` / `FF C8` as bus sleep and wake;
- leaves every other bus open but silent;
- answers as a virtual CEM (VIN on `B9 FB`) and a virtual DIM (takes Antler's clock-set message on the 125k body bus).

The public build never shows this cable.

| Antler function | 50GPHJ (2005, 500k) | 40LRHJ (Alex's XC90 2.5T file, 2004, 250k) |
| --- | --- | --- |
| Detect (VIN, software, dataset) | 50GPHJ, 70195G8, 23GPPVDC | 40LRHJ, 70194L12, ETLRIHJC |
| Dash clock sync on Detect (new, private build) | "dash clock set to 20:41" | "dash clock set to 21:29" |
| Logging, streamed (53 channels) | 7.7 samples/s | 7.6 samples/s |
| Fault codes: read, status, clear | Clean | Works; 5 slow codes after a few minutes (open item) |
| Read ECU (full 1 MB) | All 63 checksum entries match | 109 s, all 47 entries match |
| Flash, then wake-up | HiltonStage1, verified block by block, about 70 s | 106 s, ECM restarts on the new flash |

A read differs from the source file only in 0xE000–0xFFFF, which is the C167's internal RAM window and reads back live RAM on a real ECU too. The stream keep-alive is refused (`7F A6 10`) while streaming, exactly as Alex's real S60 does; the next private build logs that at DEBUG instead of ERROR.

**Server window keys** (no restart needed between logging and read/flash):

- `e` engine on/off;
- `0`–`9` / `f` pedal 0–90 % / 100 %;
- `+` / `-` rpm;
- `w` full-throttle pull 2000→6500 rpm in 12 s;
- `h` help.

With the pedal released, the engine follows the ECU's own idle target (NSOL). Antler correctly refuses to read or flash while it sees 900 rpm.

**Start it:** `cd D:\Foundation\emulators\me7\vj2534`, then `run_server.bat FILE.bin` (engine off) or `run_server_engine.bat FILE.bin` (idling). The default file is stock 50GPHJ.

## The virtual car on every ME7 software (26 Nov)

**16 of the archive's 56 readable softwares now run the full drive fault-free, up from 4 that morning.** Every one runs with no reset (20N0MH is an incomplete read). Details and the survey table: `PORTING.md` (project doc `emulator-porting-all-softwares-2026-11-26`).

| Group | Status |
| --- | --- |
| 2005+ builds (50GPHJ, 50GSHJ, 50GMHJ, 50GRHJ, 50WRHJ-Z6, 40GMHJ, 40GPHJ, 40GSHJ, 60GPHJ, 60GSHJ) | All fault-free, full load |
| 2003–2004 N3T builds (40LRHJ, 40LNHJ, 40LISC, 40LKMA, 60LPHJ, 60LRHJ) | Fault-free in the survey; 40LRHJ also passed every Antler function |
| 20NCHJ, 20NKHJ, 40LLHJ, 50QGHJ/QFHJ, 20N/20K others | 1–4 paths left (intake temp, boost-sensor plausibility, brake) |
| 1999–2002 builds (20F\*, 10E\*, 1X\*, 0X\*, 00\*, 30EUHJ, 512 KB files) | CAN speed and ID checks now pass; the throttle self-test never starts, so the throttle stays shut (open) |

**How each piece was made generic:**

1. **RAM addresses per software** (`car/addrs.py`, cached in `car/addrcache/`):
   - The software's own PID table is ground truth for named variables (software name from the `XXXXXX.a2l` ident).
   - `addrport.Porter` matches the 24 bytes around each code site that uses a variable, with the operand masked, and votes (≥ 60 % must agree). 21 of 22 right against PID tables.
   - `alignport` aligns the two codes as a whole, grown from about 300 shared PID names: 40LRHJ goes from 550 to 2,900 mapped variables. It is used only where it scores ≥ 90 % on held-back PID names (40LRHJ 95 %).
2. **Second analog bank** (boost, ambient, pedal check copy, cam feedback): its base is found from the unpack routine. It sits at 0xF52E on 50GPHJ, 0xF52C on 50GSHJ, 0xF526 on 40GPHJ, 0xF538 on 60GPHJ, and in external RAM on older builds (0x300212 on 40LRHJ). The old fixed address caused the 2005+ builds' pressure faults. In external RAM the words are written, not held, after start-up; holding them failed the ECU's RAM test (SRST).
3. **Throttle = motor model from the pins**, the same on every build: duty = PWM channel 2 (PW2/(PP2+1)), direction P7.2 open / P7.7 close, P2.11 = bridge off. It is second order (15 ms time constant, return spring, limp-home preload), stepped every 2500 instructions. This fixed the 2005+ key-on throttle test. The old model, where the blade followed the setpoint, could not pass it.
4. **Cam solenoid duty** comes from PWM channels 0/1. **A second CJ125** on P3.7 is needed for the 60G\* builds.
5. **CAN frames per generation:** the car reads which IDs the ECU listens for.
   - 2005+: the 50GPHJ set.
   - 2003–2004: the Bosch ME7.0.1 N3T signal list (project file "Volvo ME7.0.1 CAN.pdf").
   - 1999–2002: decoded from the ECU's own Volcano receive descriptors (page 4), matched to the N3T signals by position.
   - nodeconfID is read from each flash: 0x010A (2005+), 0x0107 (40LRHJ/20NCHJ), 0x0103 (10MMHJ/20FWHJ).
6. **Boost sensor on the -2004 builds:** ((raw<<5)·gain>>14) + offset in 0.039 mbar, with gain and offset found per file (40LRHJ 0x170B2/0x170B4).
7. **Bench turbo sized per software:** max boost = highest request / 0.65, at most 1.4 bar. This stopped 40LRHJ's overboost fault; 50GPHJ is unchanged.

## Open items, working rules and where things are

**Open, in priority order:**

1. **Slow fault codes on 40LRHJ** after a few minutes of idling: 913C throttle adaptation, 530B MIL request line, 2810 O2 heater, 6100 fan PWM module, 2000 coolant sensor. A longer survey that reads codes the way Antler does comes first.
2. **1999–2002 builds:** at key-on the ECU never starts its throttle self-test (duty stays at 20, PWM2 idle), so something earlier holds throttle control off.
3. Single paths left on 20NCHJ/20NKHJ (intake temp), 40LLHJ and 50QGHJ/QFHJ (boost-sensor plausibility).
4. **Bench idle:** rpm is set, not driven by torque, so idle load reads high on 40LRHJ.
5. **Live tuning:** flash `willow_liveFKKVS_v2.bin` and drive it, then build the live FKKVS screen with writes shared with the logger.
6. Log replay needs real car logs: copy a few into `D:\Foundation\emulators\me7\logs\`.
7. Not modelled: ME9 / UDS on the cable, the immobilizer challenge (forced off after init), CEM vehicle configuration (`B9 FC`).

**Working rules on this project:**

- Files in `D:\Foundation` are the truth. Re-read them before editing.
- Write with an mtime guard, then read the file back and compare before calling it delivered. A stale upload once overwrote Antler's `main.cpp`.
- Alex runs Antler's `build.bat` himself; "build it" means getting the code ready. Never publish or release.
- Emulator features stay in the private Antler build only. The public build must never list the cable.
- Ask only when there's a real question. Never approve UAC or permission prompts on his PC.
- On Alex's PC, Python 3.15 is used; numpy is installed now. A stray `dis.py` once hid Python's own `dis` module and has been deleted.

**Where things are:**

| What | Where |
| --- | --- |
| Emulator, virtual car, tools | `D:\Foundation\emulators\me7` (`README.md`, `PORTING.md`, `VJ2534.md`, `VIRTUAL_CAR_50GPHJ.md`, `FLASHTEST.md`, `READCHECK.md`, `LOGREPLAY.md`, `MAPFIND.md`, `TUNECHECK_50GPHJ.md`) |
| Virtual J2534 cable | `emulators\me7\vj2534` (`server.py`, `me7emu_j2534.dll`, `run_server*.bat`) |
| Live tuning files | `D:\Foundation\Live Tuning` (`willow_liveFKKVS_v1/v2.bin` + READMEs) |
| Antler private code | `D:\Foundation\Antler\Antler\private` (`Private.inc`, `build_private.bat`) |
| ECU file archive | `D:\Foundation\ECU_File_Archive\Flash Bins\Stock` |
| Project docs (claude.ai, "Volvo Modification Project") | `claude/emulator-*-2026-11-2*.md`, `claude/live-tuning-*.md`, `claude/me7-emulator-2026-11-25.md` |
