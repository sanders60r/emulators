# Round 5, part D: unproven / conflict logging channels, KFTKRVFN / KFTKRVFSN y axis (16 Dec 2026)

`D.csv` (68 rows) has a verdict for every row in this part. All 68 are **proven_current**: there is
nothing to fix in the logging files or the XDFs. Nothing was edited; the files were only read.

Scripts are in `me9/round5/D/`:
- `carry.py`: carries a RAM address by code match. It uses xport.py's window (6 instructions
  before, 4 after, displacements masked) from the programs where VIDA or the Ford A2L name the
  address. r13 = 0x7FFFF0 in all ten images.
- `prove_channels.py`: builds the channel rows (stdout csv).
- `upndm_klpnd.py`: finds the ECU's KLPND curve (volts to kPa) and the word it is fed.
- `bench_te.py`: bench check of te_w against the program's te_l (1 us long word). Its output was
  saved to the scratchpad as bench_te.json.
- `xdf_yaxis.py`: builds the XDF rows (stdout csv) from the map lookup routine's record layout.
- `xref.py`: helper that finds code references to an address.

Rebuild: `python prove_channels.py > a.csv; python xdf_yaxis.py > b.csv; cat a.csv b.csv > D.csv`
(set BENCH_TE to the bench json).

## Channels (the 20 unproven and 10 conflict rows of channel_scaling_2026-12-17.csv)

| channel | programs | result | evidence |
|---|---|---|---|
| B_ldimxr | P010BB00, P010C900, P010D500, P010D600, PS50F100 | address and raw byte proven | Code match from the VIDA programs (0x15DE/0x15DF = RAM bits 2/3) and the A2L (B_ldimxn mask 4, B_ldimxp mask 8 at 0x803511) gives the file's address in each program: 0x8034AD, 0x8034AD, 0x8034BD, 0x8034BD, 0x803511, with 32 to 82 windows each. Each program stores the byte with `ori 4` / `ori 8`. The byte also holds other LDRPID flags (bits 0, 4, 5), so read the logged value as a bit field. |
| ldagrid | P010BB00, PS50F100 | proven | Code match gives 0x8034AE (13 windows from 8 programs) and 0x803512 (11 windows). A2L `stldia` "Actual grid point for boost control adaption" is UBYTE `dez` at 0x803512. |
| b_lrs (identifier 0x1048) | 8 P1 files (9 rows) | proven | VIDA's table gives B_LRS as a RAM bit (bit 5), so the answer is 0/1 and byte x1 is right. P010BB00's table reads a whole byte (0x7FA763). Its only writer (0xA7038) stores `li r6,0/1`, and the code is the same as the Focus B_lrs byte 0x7FAA45 (A2L mask 0x01). |
| id_1905 (wdkdlr_w), signed=false | 10 rows | proven | The single writer stores `(x>>4)&0xFFF`, a 12-bit value from 0 to 4095 (0 to 100 %). It is never negative, so signed and unsigned read the same. The A2L type is UWORD. VIDA's "signed" is harmless. |
| te_w | P020G200, PS50F100 | address and x0.016 ms proven | PS50F100: A2L `tef_w` (UWORD, 16 us per bit) at 0x7FB6B6. P020G200: code match gives 0x7FB6AA (16 windows, 8 programs). Bench: te_w x0.016 equals te_l x0.001 ms to within 1 LSB at 800 to 3000 rpm, for both programs and for the P010E500 reference. |
| upndm_w | P020G200, PS50F100 | address and kPa conversion proven | The word given to the KLPND lookup is 0x7FB242 / 0x7FB1AE (the latter matches the A2L). KLPND is the same curve in all programs checked: 0.5 V = 50 kPa, 4.5 V = 1000 kPa, i.e. raw x0.0724748 - 68.71. The file's x0.072479248 - 69 (VIDA's formula) is within 0.28 kPa of it. |

## XDF: KFTKRVFN / KFTKRVFSN y axis (P010C900, S11857, V50 S04318)

All six XDFs **already hold** the +1 address: y = 0x1D3BF8 / 0x1D3CA4 (P010C900), 0x1D3C02 / 0x1D3CAE
(S11857), and 0x1D1FEA / 0x1D2096 (S04318). Each XDF description has a note "ME9 check 15 Dec 2026: y axis
... -> ...". So the move script's "could not apply" means the change was already in place. Its
source (ME9_definitions_conflicts_2026-12-15.csv) still listed the old odd addresses. Each axis is a
normal EMBEDDEDDATA axis: no shared axis, no labels, and the same address form as the other axes.

Code proof: `lis rX,0x5D / addi rX,rX,record` (calibration is addressed at the image address
+ 0x400000) puts the record in r3 for the lookup routine (0x10B974 / 0x1093CC / 0x10E538). The
routine starts `lha nx,0(r3); lha ny,2(r3); lhau x0,4(r3)` and takes the y axis at r3+4+2*nx, with
the data after y. So:
- y = record + 4 + 2*16, which is the XDF's y address in all six.
- y is 16-bit, count 4, signed (lha / lhax), so mmedtypeflags 0x1 is right.
- The data follows at y + 8, which is the XDF's z address.

y reads -8/-5/-3/0 raw, i.e. -6/-3.75/-2.25/0 at x0.75. The old odd addresses read
-23553/-1793/-1025/-768.

## Doubts
- upndm_w: the ECU's own offset is -68.71 kPa, not -69, a difference of up to 0.28 kPa (about 4
  LSB). It is left as is because the file uses VIDA's formula, like the seven P1 files.
- b_lrs on the P1 programs rests on VIDA's identifier table (RAM bit 5 means the answer is 0/1),
  plus the earlier tap check that one-bit identifiers answer with that bit. No identifier answer
  was captured on the bench in this round.
- B_ldimxr is logged as the whole flag byte. A raw value other than 0, 4, 8 or 12 is expected,
  because the byte holds other LDRPID flag bits.
- The P020G200 te_l address used for the bench was carried from PS50F100 alone (3 windows). It
  agreed with te_w on every sample, which supports both addresses.
