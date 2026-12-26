# Antler tests on the VW / Audi emulator (1 Dec 2026)

Tools used to test Antler 1.6.0's K-line code against the real 360101 firmware on this emulator.
Nothing here is used by Antler or by the emulator itself; the emulator files are unchanged.

| File | What |
|---|---|
| `emuserver.py` | TCP front: Antler's C++ K-line code (the ktest harness) talks to the emulated ECU. Emulated time follows the wall clock. `emuserver.py <flash.bin> <port> [--eeprom e.bin] [--keep] [--irom cpu_rom.bin --rp0h 0xC0] [--glitch P] [--echo-fail-baud B]`; op `Q` reports IP samples, ASC0 set-up, resets. Expects `fastcore\` and `me7suite\` beside it (or edit the paths). |
| `c167core_wdt_stats.patch` | adds `cpu_wdt_stats` (longest gap between SRVWDT) to c167core.c |
| `me75fast_poll.patch` | `EMU_POLL_HZ`: finer event handling. The default 4000 Hz quantises byte timing to 0.25 ms and caps any byte-by-byte sender at ~4 KB/s above 52800; use 50000 for speed measurements (emulated time only) |
| `bcrate.py` | RAM-service read speed per baud, in emulated time |
| `ramhandler2.py`, `asmext.py`, `ramhandler_orig.py`, `t5.py` | the Flash Suite RAM handler plus SID 0xBD (line-speed read by PEC channel 7, non-blocking). Proven on the emulator, not shipped: no faster than the firmware's own sender. See the project doc `antler-160-emulator-testing-360101-speed-2026-11-30.md` |

## The car's CPU ROM (30 Nov 2026, tester 7555's Read CPU ROM)

On a 360101 car SYSCON reads E604: ROMEN = 1, so the CPU runs 0x0000-0x7FFF from the C167's internal ROM, **not** from
the flash's boot sector. The two are different builds of the same boot code (3831 bytes differ; the K-line sender,
echo check, resend state 0x27, dispatcher 0x2D70 and transaction end 0x2FE6 are the same). The emulator ran the flash
copy until now.

| File | What |
|---|---|
| `irom_7555_360101.bin` | the car's internal ROM (32 KB), read with Antler's Read CPU ROM |
| `c167core_irom.patch` | `cpu_set_irom(cpu, rom, on)`: segment-0 reads below 0x8000 come from the ROM while SYSCON.ROMEN = 1 and ROMS1 = 0; sets ROMEN (as the EA pin does) |
| `emu_kline_fast_irom.patch` | `FastECU(..., irom=bytes, rp0h=0xC0)` |

**Use `--rp0h 0xC0` with the IROM.** The IROM picks its baud constants from RP0H.5 (the flash copy uses RP0H.6).
me75fast's default strap 0xE0 has bit 5 set, which makes the IROM pick the wrong constants: no answer after the
speed change. With 0xC0 the emulator matches the car: SYSCON E604, Antler's Read CPU ROM returns the car's ROM
byte for byte with the same log lines (405 of 512 blocks equal), and Detect, speed Test (to 187500), EEPROM
(identical to the car's), RAM, fault codes and a 1 MB flash read at 124800 (identical) all pass, no resets.

Through `emuserver.py`, fast init falls back to slow init with or without the IROM (wall-clock bridge timing; the
1.6.0 code does the same). In-process the IROM build answers fast init exactly as the car: `83 F1 10 C1 EF 8F C3`.

## 1 Dec 2026: more tests (scripts here)
| File | What it found |
|---|---|
| `cs2map.py` | what each CS2 register means (table in `..\README.md`) |
| `afterrun.py` | key-off: fault-memory pages 23-25 written within 1 s; the after-run ends at ~890 s (counter 8900, flag FD90.7): the ECU stays up ~15 min after key-off |
| `stuck_listen.py` | after an echo failure at 124800 the ECU sends `07` every 30 ms for as long as it runs (2 min tested): no retry limit, no reset |
| `sfr_compare.py` | car key-on registers vs emulator: RP0H 0xC1, SSCBR 0x0A on the car; input pins high on the car: P2.14/15, P3.0, P4.5, P6.7, P7.7, P8.3/4/6 |
The `--rp0h 0xC0` advice above still works; `0xC1` (the car's value) is now the default with `--irom`.
