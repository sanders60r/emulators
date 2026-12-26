# Live part K: wkrm / wkrma in P010G210 (S27442) and per-cylinder knock retard channels

Scripts: `me9/live/K/kcarry.py` (code-match carry from focus.a2l), `kbench.py` (bench run), `kreport.py` (writes K.csv).
Data: `me9/live/K/kcarry.json`, `kbench.json`, `kbench.out`. Table: `me9/out/live/K.csv`.

## Method
Focus RS (PS50F100) RAM measurements from focus.a2l were carried to P010G210 by code match: each Focus
instruction that addresses a measurement (r13 = 0x7FFFF0, r2 = 0x5CB1F0 in both images, or lis+d) is
taken with `xport.window` (6 before / 4 after, displacements masked) and looked up in G210. A unique
hit gives the address the G210 instruction uses.

## wkrm 0x804643 and wkrma 0x804644: proven
* Focus 0x11D824 `stb wkrm` (0x80454F) matches G210 0x12B2F0 `stb r5,0x4653(r13)` = **0x804643**.
* Focus 0x11D854 `stb wkrma` (0x804550) matches G210 0x12B320 `stb r5,0x4654(r13)` = **0x804644**. Four
  Focus read sites of wkrma also match G210 reads of 0x804644 (0x17A280, 0x173810, 0x173854, 0x1738A0).
* The neighbourhood matches the Focus layout too: wkr[5] 0x80463D (Focus 0x804549), wkrdy 0x804642
  (0x80454E, two matched stores), wkrm, wkrma. The offset is +0xF4 for all of them.

The logging addresses are correct. The conversion, UBYTE × -0.75 °, matches the A2L (`zw_ub_qn0p75`).

## Why they are 0: the value is legitimately 0 when there is no knock retard
G210 routine 0x12B2C4 is the same code as the Focus routine at 0x11D7F8. The Focus routine reads
`lbz -0x4AC9(r13)`, which is 0x7FB527 = **wkrmv** in the A2L. So the A2L names its input. The routine:
```
wkrm  = (wkrmv  < 0) ? min(-wkrmv, 127)  : 0      ; 0x12B2C4-0x12B2F0
wkrma = (wkrmav < 0) ? min(-wkrmav, 127) : 0      ; 0x12B2F4-0x12B320
wkr[zzylkr] = (wkrv[zzylkr] < 0) ? min(-wkrv,127) : 0   ; 0x12B324-0x12B360
```
* wkrmv (0x7FB248, SBYTE ×0.75) is written at 0x12B0A0. It is the mean of wkrv[0..4] (0x7FB249) over the
  cylinders that are not masked off. wkrv is the internal signed retard, where a negative value means retard.
* wkrmav (0x7FB247) is written at 0x12B2B8:
  * It is 0 when B_kr (0x7FA5C4, knock control active) is 0.
  * Otherwise it is min(0, wkrmv + the mean of a 5-byte calibration table at 0x5C806E). That table is all
    zeros in G210.
  * Under safety retard (B_krdws, 0x7FA5C7) the per-cylinder value is krdwsw.
  * So in this calibration wkrma equals wkrm unless safety retard is active.
* Both outputs therefore stay 0 unless knock control has actually retarded a cylinder. Zero for the whole
  log means no knock retard was applied during it. The code does not create a non-zero value without knock
  events or safety retard.
* The live log agrees: above 80 % load, zwout equals the logged zwbas in 238 of 245 samples. Caveat: that
  zwbas channel is marked "[check]".

## Bench (kbench.py)
P010G210 ran under `enginerun.run` with **find_immo / find_can_immo patched to None** in that process.
No immobiliser, injection-enable or start-enable override was used, and there was no CAN model. Profile:
key-on, crank, idle, then 2500–5000 rpm at 60–90 % pedal, then back to idle.
* Routine 0x12B2C4 ran 248 times. It took the zero path for wkrm, wkrma and wkr every time and the negative
  path 0 times.
* 0x804643 and 0x804644 were each written 248 times, by 0x12B2F0 and 0x12B320. All values were 0.
* wkrmv was written 7 times by 0x12B0A0, value 0. B_kr went 0 → 1. B_kl stayed 0 (no knock modelled).
* Limitation: the knock-control cylinder counter zzylkr only took the values 0 and 4. As a result only wkr[4]
  was written (by 0x12B360). The knock evaluation IC is not modelled on the bench.

## Per-cylinder channels to add (details in K.csv)
| name | G210 | type | conversion | note |
|---|---|---|---|---|
| wkr[0..4] | 0x80463D–0x804641 | UBYTE | ×-0.75 ° | per-cylinder knock retard; same scaling as wkrm (**primary**) |
| dwkrz[0..4] | 0x7FB22B–0x7FB22F | SBYTE | ×0.75 ° | retard actually applied, including safety retard |
| wkrv[0..4] | 0x7FB249–0x7FB24D | SBYTE | ×0.75 ° | internal signed source of wkr (optional) |
| wkrdy | 0x804642 | UBYTE | ×-0.75 ° | dynamic (tip-in) retard |
| wkrmv / wkrmav | 0x7FB248 / 0x7FB247 | SBYTE | ×0.75 ° | signed sources of wkrm / wkrma |
| B_kr, B_krdws, B_kl | 0x7FA5C4, 0x7FA5C7, 0x7FA5EE | UBYTE | flag | KC active, safety retard, knock detected |
| krdwsw | 0x7FB233 | SBYTE | ×0.75 ° | safety retard value |
| rkr_w[0..4], ikr_w[0..4] | 0x7FB414.., 0x7FB3F2.. | UWORD | ×7.629e-5 V | knock reference level / integrator |
| ke[0..4], zzylkr, lkr_w | 0x7FB203.., 0x7FB1FA, 0x7FB380 | | | threshold, KC cylinder counter, load threshold |

The adaptation maps wkra (0x804B34, 160 bytes, ×-0.75) and wkrav (0x801A76) were carried from four read
sites each. They are maps, not channels, so they are not in the CSV.

## Doubts
* The wkr, wkrv and dwkrz index is the knock-control counter zzylkr. That is probably firing-order
  position, not cylinder number. The index-to-cylinder mapping was not proven.
* wkrmv has no unique window match. Its address rests on the code structure: the G210 averaging code at
  0x12B0A0, and the Focus routine at 0x11D7F8 reading the A2L wkrmv.
* rkr_w and ikr_w have reads only, no matched writers.
* A non-zero value was not shown on the bench, because no knock was injected.
