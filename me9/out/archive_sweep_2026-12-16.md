# ME9 archive sweep, 2026-12-16

`python me9/sweep.py --md ...` (sweep.py): every 2 MB file under `ECU_File_Archive\Flash Bins\ME9`, 10 s key-on on the C core (no engine, no CAN, no immobiliser model), 22 jobs in parallel, 26 s wall.

51 files, 47 distinct images: 43 ok, 3 reset, 1 error.

Result: ok = 10 s with no reset request, no halt, OS tick running; reset = first reset request (reason in r31); stall = OS tick stopped or the PC parked; halt = fatal handler. Faults = fault-path words not 0 / 0x2002 at the end (the bench has no sensors beyond key-on defaults, so these are not car faults).

| Program | SW | Result | Detail | Monitor | Faults | Image(s) |
|---|---|---|---|---|---|---|
| P010BB00 | 20201 | ok |  | 170/2 ec 0 | 16 | _Make not confirmed\S04316 - 20201\mau.bin |
| P010BB00 | 20201 | ok |  | 170/2 ec 0 | 16 | _Make not confirmed\S04318 - 20201\WinOLS (Volvo V50 S04318).bin |
| P010C900 | 1X25T05 | ok |  | 170/2 ec 0 | 15 | S11857 - 1X25T05\2006 V50 T5 AWD B5254T3 - S11857 P010C900 sw 30684642 A - Dave R - read_P1_20261129_212638.bin<br>_Make not confirmed\S11857 - 1X25T05\f_000c34.bin |
| P010CA10 | 1X25T05 | ok |  | 170/2 ec 0 | 15 | S11857 - 1X25T05\2007 V50 2.5T - S11857 sw 31219147 AA - read_P1_20261127_103722.bin<br>_Make not confirmed\S11857 - 1X25T05\f_000b1f.bin |
| P010CA10 | 1X25T05 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S11857 - 1X25T05\flashed_P1_20261128_130754.bin |
| P010D500 | 1X25T06 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S13190 - 1X25T06\volvoori0261209038_xRom.bin |
| P010D600 | 1X25T06 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T06\ME9 S17576 1X25T06 P010D600 - sw 31219148 AA - read_P1_20261128_131313.bin<br>_Make not confirmed\S17576 - 1X25T06\f_000c02.bin |
| P010E300 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T07\30650454StockWimmoDec.Bin |
| P010E300 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17596 - 1X25T07\WinOLS (Volvo C30 (---------------) - S17596).bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | S17576 - 1X25T07\2008 V50 T5 B5254T7 - S17576 P010E500 sw 31286244 AA - accel - read_P1_20261128_185530.bin<br>_Make not confirmed\S17576 - 1X25T07\f_000c00.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T07\f_0008e3.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T07\read_P1_20261122_163538.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T07\read_P1_20261123_183337.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T07\BACKUP.BIN |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T07\C30 T5 me9 with polestar YV1MK675182081975 ecm 31286085 ori.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T07\c30 t5 no chk test.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T07\c30 t5 no chk test_fixed.bin |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27865 - 1X25T07\BACKUP110526.BIN |
| P010E500 | 1X25T07 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27865 - 1X25T07\WinOLS (Volvo V50 (Stage 2 + Vmax + Decat + CS) - S27865).bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S17576 - 1X25T09\read_P1_20261119_170207.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\2010 Tuned.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\31286085_sw030441_ver087231_FULL_FLASH_manual.Bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\BLKC30_STG0.BIN |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\C30 T5 YV1672MKXB2235407 AUTO Hilton stage 2+ TQ delete - READ.BIN |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\JB88-C30-V1-200.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\JB88-C30-V1.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\JB88-C30-V2.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\Write.bin |
| P010G210 | 1X25T09 | reset | reason 0x136 pc 0x26150 at 2.22 s | 41/2 ec 0 | 9 | _Make not confirmed\S27442 - 1X25T09\f_000613.bin |
| P010G210 | 1X25T09 | reset | reason 0x136 pc 0x26150 at 2.22 s | 41/2 ec 0 | 9 | _Make not confirmed\S27442 - 1X25T09\f_00062b.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\f_0006e2.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\f_0007ae.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\f_0007f3.bin |
| P010G210 | 1X25T09 | reset | reason 0x136 pc 0x26150 at 2.22 s | 41/2 ec 0 | 9 | _Make not confirmed\S27442 - 1X25T09\f_0007fe.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\flashed_P1_20261122_215955.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\read_P1_20261120_214107.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\read_P1_20261121_182238.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\read_P1_20261121_192956.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\read_P1_20261125_113229.bin |
| P010G210 | 1X25T09 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S27442 - 1X25T09\read_P1_20261125_180328.bin |
| P020G200 | 3X25T00 | ok |  | 170/2 ec 0 | 17 | S27438 - 3X25T00\0261209108_xRom v70.bin |
| P020G200 | 3X25T00 | ok |  | 170/2 ec 0 | 17 | S27438 - 3X25T00\Me9 V70 2.5T no check.bin |
| P020G200 | 3X25T00 | ok |  | 170/2 ec 0 | 17 | S27438 - 3X25T00\Me9 V70 2.5T no check_fixed.bin |
| P020G200 | 3X25T00 | ok |  | 170/2 ec 0 | 17 | S27438 - 3X25T00\WinOLS (HADLEYS-HOPE_100783.ols (Version 1) - _nochktest fixed.bin |
| P020G200 | 3X25T00 | ok |  | 170/2 ec 0 | 17 | S27438 - 3X25T00\WinOLS (HADLEYS-HOPE_100783.ols (Version 1) - _nochktest.bin |
| PS50F100 | I525PFO3 | ok |  | 170/2 ec 0 | 15 | _Make not confirmed\S34255 - I525PFO3\Ford_Focus_RS_2.5_305_PS_0261209476_501201.bin |
| ? | ? | error | Unimplemented('0x00000000 at 0xE95E0') |  | - | _Make not confirmed\S04316 - 20201\read_P1_20261121_172628.bin |

## Notes

- **error, `S04316 - 20201\read_P1_20261121_172628.bin`**: the damaged P010BB00 read (ME9_programs.md,
  "P010BB00"): with the boot markers patched it runs into zeros at 0xE95E0 (not an instruction).
- **reset 0x136 on three P010G210 files (`f_00062b`, `f_0007fe`, `f_000613`)**: solved 16 Dec 2026.
  It is the program's own background checksum. 0x24180-0x24280 sums one calibration block in
  16-bit words, 1000 bytes per pass (0x24FA0), using the descriptor at 0x5CA590 (+0 start,
  +4 end, +8 expected sum); a mismatch sets r13-0x7E83 bit 7, and 0x24678-0x246D8 then asks for
  reset 0x136 unless the "check off" byte r2-0xCF8 (0x1CA4F8) is 0x55. The block is
  0x1CA0E8-0x1CA58F. Checked in all 20 G210 images: the sum is wrong in exactly these three
  (so they are tuned or edited calibrations whose checksum was not corrected) and right in all
  the others; the other block (0x20030-0x261CF) is right everywhere. `2010 Tuned.bin` and
  `f_0007ae` carry 0x55 in the check-off byte. The 9 boot-header bytes play no part (swapping
  them changes nothing; swapping the calibration from a good image clears the reset).
- The two P020G200 "fixed" files and their originals are distinct images (checksum fixes) and all run.
