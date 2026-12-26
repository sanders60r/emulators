# Flash test: Antler's ME7 flash path on the emulated ECM (`car/flashtest.py`)

    python car\flashtest.py NEW.bin [--from RUNNING.bin] [--sbl car\p2_me7_sbl.bin] [--out flashed.bin]

Flashes NEW.bin into an emulated 50GPHJ ECM over the virtual CAN bus with the same frames
Antler sends, and checks every step. Both bootloaders are real code: the ECU's own primary
bootloader (PBL, 0x0000-0x7FFF of the image) and Antler's P2 ME7 secondary bootloader
(`car/p2_me7_sbl.bin`, 6260 bytes, from `Common/src/SBL.cpp` `P2_ME7_DATA`). About 30 s
wall time for ~58 s of ECU time.

## The sequence (D2 on 0x000FFFFE, frames `[ecuId, cmd, ...]`, ECM = 0x7A)
| Step | Frames | What the ECU does |
|---|---|---|
| fall asleep | `FF 86` every 5 ms for 2 s | application (engine stopped, 0x59938): clears 0x303EFE and resets (SRST 0x59942). Boot code 0x0200 sees the marker gone and runs the PBL wait loop (0x0366, ~20 ms window); the next `FF 86` reaches the PBL (broadcast id FF accepted; command 0x86 -> handler 0x834), which installs its full command table and stays |
| start PBL | `7A C0` -> `C6` | PBL answers on 0x00000021 (the application answers D2 on 0x01200021) |
| load SBL | `9C 0031C000`, 1044 data frames `A8+n ...`, `9C`, `B4 <end>` -> `B1 <sum>` | data into RAM 0x31C000; byte-sum checksum folded to 8 bits |
| start SBL | `9C 0031C000`, `A0` -> `A0` | CPU runs the SBL from RAM |
| erase | `9C 00008000`, `F8` -> `F9 00` | SBL sector table (for device 0x2258): every 16 KB page from 0x8000 up carries start address 0x8000, so 0x8000 erases the whole application; any other address answers `F9 02` (nothing matched) |
| write | `9C`, data, `9C`, `B4` -> `B1`, per block: 0x8000-0xDFFF and 0x10000-end | AMD program word by word; 0xE000-0xFFFF (internal-RAM window) and the boot sector are never written |
| wake up | `FF C8` | SBL resets (SRST 0x31C9EA); PBL window; the new software runs |

## What the emulator needed (C core, rebuild with `build_core.bat`)
- **Real software reset** (`set_ignore_srst('reset')`): SFRs back to reset values, restart at
  0, internal and external RAM kept, both CAN controllers to INIT. The virtual car re-applies
  its RAM overrides after the reboot and restarts the monitoring-ASIC stand-in.
- **Flash command machine** (`flash_commands(True)`; port of the Flash Suite pack's
  `flash29f.py`): unlock at 0xAAAA / 0x5554 (word-wide `AAAA` / `5555`), `A0` program (bits
  only 1->0), `80 .. 30` sector erase incl. several sectors in one window, `10` chip erase,
  `90` autoselect (manufacturer 0x0001, device 0x2258 = 29F800BB), `F0` reset. Erases and
  programs are counted (`flash_stats()`), the image is read back with `flash_image()`.
- **Bug fix, BCLR / BSET / BMOV / BMOVN on a PSW flag**: the instruction's own flag update
  ran after the bit write and overwrote it. The PBL's queue routine ends with `BCLR PSW.3`
  (Z = 0: "got a byte"), so the PBL never dispatched a command. On the C166 the explicit
  write wins; the core now updates flags first. (Stock WOT pull and all 96 read checks
  unchanged.)

## Results (26 Nov)
| File | Result |
|---|---|
| HiltonStage1 onto stock US 50GPHJ | every step OK; flash = file in the written areas; boot sector unchanged; the new software boots and sends its normal frames |
| 05M66STOCK | flash OK, then the ECU resets at 0x3685E after wake-up: its monitoring checksum is wrong (see READCHECK.md). This is the "flashed fine, won't start" case that Antler's checksum correction prevents |

## Limits
- One ECU on the bus; no CEM / DIM, so Antler's `setDIMTime` step is not exercised.
- Flash timing: erase and program finish at once (no DQ6 toggle period), so this proves the
  protocol and data path, not the real erase time.
- 50GPHJ only so far (1 MB, device 0x2258). Other softwares share the PBL design, but their
  application reset path to the bootloader has not been run here.
- `car/tester.py` sends the same frames as Antler's `D2ProtocolCommonSteps`, but it does not
  run Antler itself. The virtual J2534 cable (`VJ2534.md`) now lets the real Antler flash the
  emulated ECM. The same flash passes through that driver too.
