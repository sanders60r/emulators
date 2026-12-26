# VW / Audi ME7 emulator (for Antler's private build)

A folder of its own, like `emulators\me7` is for the Volvo side. Antler does not carry the emulator: when this
folder is at `D:\Foundation\emulators\vag` (or where the `VAGEMU_DIR` environment variable points), Antler's
Cable box lists **VW / Audi Emulator**. Pick it, press Detect car, and read, write and log as on a car.

| Folder / file | What |
|---|---|
| `ecu\` | the flash file the emulated ECU runs. Put one `.bin` here (512 KB or 1 MB). With several, the newest is used. |
| `state\` | what is "in" the emulated ECU: its flash and EEPROM after writes. Made on first use. |
| `reset_ecu.bat` | forgets `state\`: the ECU starts from the file in `ecu\` again. |
| `fastcore\` | the Audi-side emulator (from `VAGtools\tools\fastcore`): the file's real firmware on a C167 core, K-line modelled bit by bit. `c167core_x86.dll` / `c167core_x64.dll` are the core, built from `c167core.c` (`*_prev.dll` = the 28 Nov build). `cs2_360101_keyon.bin` = the car's CS2 chip registers at key-on. |
| `antler_tests\` | Antler test tools and the car's CPU ROM (`irom_7555_360101.bin`); see its README. |
| `tests\` | two files `fastcore` needs (`fw360101.py`, `c167emu.py`). |

How it differs from the Volvo emulator: there is no server window to start. Antler's bridge loads the emulator
for each command (one command = one ignition-on) and saves the ECU's flash and EEPROM to `state\` afterwards.

Limits: set up for the ME7.5 1.8T (4B0906018CH / 360101 is the tested one; 4B0906018DC, 06A906032HN / HS and
066906032E started in earlier runs). The 2.7T, 512 KB and ME7.1.1 files do not start. No engine or sensors are
behind it, so it stores fault codes. Needs Python 3 (the 32-bit one is the tested one).

This is a snapshot taken 2026-11-28. The emulator itself belongs to the Audi-side project (Flash Suite chat);
to update, copy `VAGtools\tools\fastcore\*.py` and `c167core.c` here and rebuild the two DLLs.

## Local additions (1 Dec 2026, on top of the 28 Nov snapshot)
Made in the Antler project; the Flash Suite side can take them as they are (all opt-in or matching the car).
- **CPU ROM.** `FastECU(..., irom=bytes)`: the C167's internal ROM at 0x0000-0x7FFF while SYSCON.ROMEN = 1, as on
  every 360101 car (same ROM on tester 7555 and CarDay11). Needs the new DLLs. With it the emulator matches the
  car's SYSCON (E604) and Antler's Read CPU ROM returns the car's ROM byte for byte.
- **Clock strap.** With `irom=` the strap RP0H defaults to the car's **0xC1** (CarDay11 register read). The IROM
  picks its baud constants from RP0H.5; me75fast's old 0xE0 broke the speed change.
- **CS2 chip (0x480000).** Default contents = the car's key-on registers (`cs2_360101_keyon.bin`), not two fake
  bytes. Map: 0x08 battery via main relay, 0x0C brake booster pressure, 0x0E cruise off-tip, 0x12 cruise main
  switch, 0x16 **ambient pressure**, 0x1A idle-target input, 0x1E temperature before throttle, 0x42 switch byte
  (bit 3 brake, bit 6 clutch: active low; bit 4 resume, bit 5 set), 0x48 B_ldpi. Helpers: `ecu.brake()`,
  `ecu.clutch()`, `ecu.cruise_set()`, `ecu.cruise_resume()`, `ecu.cs2_set(reg, v)`. `cs2='none'` = old behaviour.
  Note: the CS2 buffer is one per process (a C global), shared by every FastECU in it.
- **EEPROM.** `fastemu.make` now finds the EEPROM's address width from the firmware; me75fast states 1 byte /
  512 B for the 360101 (95040, checked against the car).
- **`cpu_wdt_stats`** (longest gap between watchdog services) and **`EMU_POLL_HZ`** (finer event timing for byte
  timing; default unchanged).
- **Scores** against tester 7555's engine-off RAM (764 named variables of the 360101 .ecu): 669 stock set-up,
  685 with the car's sensor voltages, **700 with the car's CS2 registers** (ambient pressure, brake, clutch, cruise
  switches right). The rest: CAN / cluster inputs, crash signal, EGT input, throttle motor.
DLLs were built with zig (UCRT runtime, built into Windows 10/11) and are not yet run on Windows; the `_prev`
DLLs are the old ones if anything misbehaves.
