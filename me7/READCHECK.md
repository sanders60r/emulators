# Read check (`readcheck.py`)

Checks a flash read or a tune file before it is used, archived or flashed.

    python readcheck.py BIN [BIN ...] [--no-boot] [--out report.txt]

Each file gets OK / WARN / FAIL, worst line wins. About 1.5 s a file (boot included).

## Checks

| Check | What it does | FAIL / WARN when |
|---|---|---|
| size | 512 KB or 1 MB | any other size |
| identity | the archive's own identification (`ECU_File_Archiver.identify_flash`: Volvo ID block, else code fingerprint) | WARN on a first-half 1 MB read, a mirrored upper half, or no identity at all |
| blank | long FF / 00 runs. With a stock read of the same code: bad if the stock has data there. Without: bad unless a correct checksum covers the run, or it is plain FF above the last checksummed block (unprogrammed top of flash on the 20/40/10 series) | FAIL; says so when the upper part is padding (512 KB read saved as 1 MB) |
| checksums | scans the whole file for 16-byte descriptors (start, end, sum, ~sum) and re-adds every one: the monitoring table (0x17C7C on 50GPHJ, 0x17A24 20KTHJ, 0x179C8 10J0MG) and the block table at 0x1F800 | monitoring sum wrong: FAIL (the running software checks it; 50GPHJ resets at 0x3685E). Block sums wrong: WARN (checked by the flash tool / boot, not by the running software; the emulator boots fine; correct before flashing). Descriptors past the end of the file: FAIL (short read) |
| code | diff against a stock read of the same software and code release (catalog bins, then everything under `Flash Bins\Stock`), each changed stretch classed by what the stock software does with those bytes in key-on + 2000 rpm crank (execution profile and flash read map from the C core, checksum-type bulk readers left out) | WARN: places in code the stock software runs, labelled with the XDF object they hit (XDF picker folder) |
| added | changed stretches where stock is filler (FF / 44 / 00): new code or relocated maps | INFO |
| data | changes in bytes the software reads as data (maps), and in bytes not touched in key-on/crank | INFO |
| per-car | 0xE000–0xFFFF (what the reader saw in the internal-RAM window; the ECU ignores it) and 0x6005–0x6007 | INFO |
| boot | 20 M instructions of key-on in the fast emulator, then a 2000 rpm crank signal; rpm read from NMOT_W (logging-library PID table, else code pattern) | FAIL: resets in key-on. WARN: wrong rpm |

If more than 8 KB of running code differ from the stock reference, the file is a different code build (for example 23WRA Build A vs Build B, same fingerprint) and the code is not compared.

## Archive sweep 2026-11-26 (96 flash bins) - `out/readcheck_archive_2026-11-26.txt`

80 OK, 13 WARN, 3 FAIL.

- **FAIL `05M66STOCK.bin`** (50GPHJ 21GPPVD0): monitoring sum 0x17800–0x17CAB wrong, the emulator resets at 0x3685E. 8 block sums wrong as well. The file is not stock: it was edited and saved without checksum correction.
- **FAIL `C70_T5_2000_orig.BIN`** (1XEBMH, the catalog's 1XEBMH bin): 00 from 0x90000 to the end, monitoring and 6 block sums wrong. A partial or damaged read. It still boots in the emulator, so this software's monitoring check does not reset in 20 M instructions.
- **FAIL `10ERHJ/readout.bin`**: upper 512 KB all 00, 4 block sums wrong, 0 rpm. A 512 KB read saved as 1 MB.
- **WARN `Flash.bin`** (20N0MH): upper 512 KB mirrors the lower half.
- **WARN, block sums only** (tunes saved without correction, and two "stock" files):
  - `robt5 stock.bin`
  - `superstock.bin`
  - `20R1HJ ..._TUN.bin`
  - `15-16psi.bin`
  - `05S2.bin`
  - `05RStage4.bin`
  - `05+ M66 S1.bin`
  - `05+M66-S2maxCC.bin`
  - `5120-v1.12.bin`
  - `Volvo_S60 R_Man_2005+_Stage_1.bin`
- **Code patches found, matching the 50GPHJ XDF**:

  | File | Patches |
  |---|---|
  | `05+M66-S2maxCC` | ZWOUT hacks, antilag main call, 0x52006 call, lean burn call/NOP/jump, misfire detection hack, 51 KB written into empty flash (KFZWMN copies, PIN code, KFDLDIMXG, LC thresholds) |
  | `5120-v1.12` / `05RStage4` | the 5120 fho_w / fhom_w divisions |
  | `S60R_AWD_STAGE_2_v3` | KFZW 1–4, KFLDRX and KFLDRL map moves (map switching) |
  | `00R5120Man` | 8 two-byte changes |

- HiltonStage1: OK, no code changes, all checksums correct.

Synthetic checks: a 16 KB FF hole is caught three ways (blank, block sum, 0 rpm); a single flipped code byte is caught by its block sum and the code diff; a half read is caught by identity and 32 descriptors past the end.
