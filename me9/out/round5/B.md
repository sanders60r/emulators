# Round 5 / B: XDF axis and value conversions proven by running the ECU's own lookups (16 Dec 2026)

Result: `out/round5/B.csv` (columns xdf, name, part, current_eq, proven_eq, verdict, evidence).
Scripts: `me9/round5/B/` (`rb.py` bench, `sites.py` + `routine.py` static part, `prove.py` the proof,
`batch.py` runs every XDF (5 processes at most), `finalize.py` merges). Rerun: `python batch.py && python finalize.py`
(about 10 s on the 5900X). No XDF, logging, Antler or bench source file was changed. Nothing was patched.
No immobiliser, injection-enable or start-enable override was used, and no CAN was fed.

## Method

1. **Bench.** Each program boots on the C core for 0.5 s of key-on with nothing forced. That gives
   r2/r13, initialised RAM and a stack. Then interrupts are masked (MSR[EE] = 0) and the RAM is
   snapshotted. Every call starts again from that snapshot, so lookup hints left by an earlier
   call cannot leak into the next. The sentinel return address is a stop point in the calibration
   area.
2. **Lookup library.** It is a contiguous block of code, found in every image from the u8 map-value
   interpolation pattern (P010E500 0x10CE04, P010C900 0x10A800). It holds:
   - map value interpolations: u8 / s8 / u16 / s16;
   - shared-axis searches, plain and with a previous-position hint;
   - maps with pointer arguments (r3..r9) or with an inline record (r3, input in r4 / r5);
   - curves.

   From each routine's own code, `routine.py` reads:
   - the input register of each axis (the operand of the first `cmpw`);
   - how the breakpoints are loaded (lbz, lbz+extsb, lhz, lha);
   - the stop after each `slwi r12,i,16 / add` (the position, idx<<16 | frac);
   - the inner value interpolation or the curve tail (how the values are loaded).
3. **Call sites.** Every `bl` into the library whose straight-line argument block forms a pointer
   into the XDF object (lis/addi, r2-relative, constant propagation). Execution starts after the
   last conditional branch of the block, with the pointer registers known there preset.
4. **Read map.** Each call is run once with the C core's flash read map on. The bytes each axis
   segment and the value code read show which XDF part is searched as axis 0 or axis 1 and which
   part is interpolated as values.
5. **Type grid (signed / unsigned, size).** The call is stopped at the `bl`. The object is copied
   to scratch RAM (0x83E000) with this axis replaced by a synthetic one. The synthetic axis has the
   XDF's count and the width the routine loads, and it is monotonic only when read as signed (or
   only when read as unsigned). The pointer registers are moved to the copy, and the input
   register is set to each synthetic breakpoint and each midpoint. Only the routine's own
   interpretation gives exact positions (for example s8 5/5 against u8 2/5).
   - If neither interpretation is exact, the XDF part does not line up with the axis the routine
     searches. That evidence is dropped.
   - The values of a call count only if an axis of the same call lines up.
6. **Unit grid (factor).** The RAM variable the block loads into the input register is written
   with each stored raw breakpoint and each midpoint. The routine's position must come out exact
   (for example nmot_w: 31/31). The axis is then in that variable's raw units:
   - If the variable is a proven channel (`channel_scaling_2026-12-17.csv`, verdict proven), the
     axis conversion is the channel's.
   - If it is not, `derive()` finds the ECU code that stores the variable. It runs that code from
     the load of a proven channel (or from a store of the same register to a proven channel) with
     11 values and fits V = k * channel + v0. Examples: P1 byte 0x7FB1D3 = nmot_w/160, giving
     X*40 (+-0.4 %); 0x7FB8E6 = rl_w>>5, giving X*0.75; KFETATE's y input = mifa_w/256, giving
     X*0.3906.
   - A variable the block writes itself before the load (a loop index) is fed as a register
     instead.
7. **Values (factor).** Two cases settle the values' factor:
   - The result is converted to float right after the call (`stw r3 / lfd / fsub magic`) and
     divided or multiplied by a constant. The constant is read on the bench at that instruction.
   - The result is stored straight into a proven channel.

   Otherwise only the element type of the values is proven.
8. **Verdict.**
   - `fix`: the proven size, sign or factor differs from the XDF, or the routine reads the part as
     something else (structure).
   - `proven_current`: the disputed property is proven equal.
   - `no_evidence`: everything else.

   For sign fixes the evidence says whether any stored element has its top bit set, that is
   whether the physical values change or only the type does.

Targets:
- **Disputed set:** every `unproven` object in `xdf_conversions_2026-12-17.csv`, over all 9 XDFs
  with a Volvo image (P010E500 and P010C900 first; V70 S27438 runs its xRom image, which has no
  channel list).
- **Control set:** the 26 axis-conversion fixes already applied (`xdf_fixes_applied`, conversion
  x / y; there are no z fixes on tables).

## Counts

| set | proven_current | fix | no_evidence |
|---|---|---|---|
| unproven maps / curves (149 parts) | 34 | 56 | 59 |
| unproven constants (A2L VALUE, 726) | - | - | 726 (not read through a lookup; out of reach of this method) |
| control: applied axis fixes (52 parts) | 35 | 16 | 1 |

Per XDF (map/curve parts: proven / fix / none; control: proven / fix / none; constants):

| XDF | maps p | f | n | control p | f | n | constants |
|---|---|---|---|---|---|---|---|
| ME9_C30_1X25T07_P010E500 | 4 | 6 | 6 | 3 | 5 | 0 | 111 |
| ME9_C30_S27442 (P010G210) | 7 | 6 | 7 | 4 | 1 | 1 | 116 |
| ME9_P1_1X25T05_P010C900 | 0 | 6 | 6 | 6 | 0 | 0 | 48 |
| ME9_P1_1X25T06_P010D600 | 1 | 6 | 6 | 1 | 5 | 0 | 107 |
| ME9_P1_25T_S11857 (P010CA10) | 0 | 6 | 6 | 6 | 0 | 0 | 48 |
| ME9_P1_25T_S13190 (P010D500) | 1 | 6 | 8 | 7 | 5 | 0 | 114 |
| ME9_P1_25T_S17576 (P010E300) | 6 | 6 | 3 | 2 | 0 | 0 | 108 |
| ME9_V50_S04318 (P010BB00) | 1 | 6 | 6 | 6 | 0 | 0 | 45 |
| ME9_V70_S27438 | 14 | 8 | 11 | 0 | 0 | 0 | 29 |

## Findings

Every case below was run on each program that has the object.

- **KFETATE** (all 9 XDFs). Map routine 0x10F534 in P010E500: axis 0 is s8, axis 1 is u8, values u8.
  - x: the XDF has unsigned; the routine reads s8 (synthetic s8 5/5, u8 2/5). Fix to signed. No
    stored breakpoint has bit 7 set, so this changes the type only.
  - y: the XDF has signed; the routine reads u8 (u8 9/9, s8 1/9). Fix to unsigned. The stored
    axis 20..255 is not monotonic when read as signed, so the physical values change.
  - Factor of y: X*0.390625 proven. The input is mifa_w/256, from the ECU code storing it.
- **KFPIRGRES.** Routine 0x10F39C.
  - x: s16. Fix unsigned to signed; one breakpoint has bit 15 set.
  - y: u16. Fix signed to unsigned. The input is nmot_w, so X*0.25 is proven (26/26 exact).
- **DMLLNGEZ.** Routine 0x10ED78.
  - x: s16, fix to signed; 5 of 6 breakpoints are negative.
  - y: u8, fix to unsigned.
- **KFRBGOF** (V50, V70):
  - x: s16, fix to signed (type only).
  - y: u8, fix to unsigned. X*40 is proven: the input is the nmot/160 byte.
- **KFLDRQ0/1/2 y** (shared axis SLD04LDUB, s8 search 0x10D3E0): signed, as the XDF has it. The
  XDF is right and A2L UBYTE is not the Volvo layout. proven_current.
- **KLAMAT and KFBMAT values.** The ECU divides the raw result by 64000.0 (float constant 0xF277C
  in P010E500, read on the bench at the fdiv). The physical factor is 1/64000 = 1.5625e-05, which
  is the XDF's current value; the A2L's 1/65536 is not the Volvo software. KLAMAT x is u8, as in
  the XDF; it is a loop index 0..5.
- **KFZWWLNM y** (G210, V50): the input is tans, so X*0.75-48 is proven (the current XDF has it).
- **LAMFLGSL x** (G210, control): the input is tmot, so X*0.75-48 is proven.
- **Control.** Every applied axis-factor fix that could be reached is confirmed:
  - KFZWMN x/y: nmot_w and rl_w, so X*0.25 and X*0.0234375 (E500, G210, E300).
  - KLPRDKVSFL x and KLPRDKVSOL x: nmot_w, so X*0.25.
  - KFDWSZ2 / KFDZWAL / KFDZWMNWE: x is the nmot/160 byte, so X*40; y is rl_w>>5, so X*0.75
    (C900, CA10, D500, BB00).
- **New in the control set: KLPRDKVSFL / KLPRDKVSOH / KLPRDKVSOL are 4x4 maps, not curves.**
  - The inline-record map routine 0x10DDE8 (header nx=4, ny=4) searches the XDF's "z" as the
    breakpoints of axis 1: for SFL that input is mifa_w (X*0.0015258789, u16); for OH it is
    nmot_w (X*0.25). The real 4x4 values follow at +8.
  - KLPRDKVSOH x and KLPRDKVSOL x are read u16 while the XDF has signed (type only).
  - KLPRDKVSOH's x input comes from a register (not settled).

## no_evidence (maps / curves)

- **FNSSM value factor** (1/128 in the XDF, 1/64 in the A2L). The result goes to a RAM byte that
  is not a channel. In P010E500 it is later shifted left by 6 into a path that adds 0x1000. That
  points to 1/64 but is not proven.
- **KLAF, MRFAVW, DMLLRLMNN/MXN, KFMRESKH, WNWRPSA/E, CDCAAA/ZZZ, KLDIFSEG:** no lookup call reads
  them. KLAF is a 513-word table read by its own indexing code.
- **KFWKSTN y:** the input register is computed (clrlwi) from other code.
- **KDLASHKP x:** the input is a live-in register.
- **V70:** no proven channels for that image.
- **KFDZMNST (S27442 / G210).** The XDF y and z do not line up with the code: the record at
  0x1C6846 is a 12-point u16 curve (count 12, inline). The synthetic test is exact for neither
  type, so the XDF definition itself is misplaced.

## Doubts

- Floats are taken to be physical values (ME9 convention). The 1/64000 proof rests on that. The
  divide is the ECU's own.
- The derived factors are slope fits through floor()ed results: +-0.4 to 0.5 %. They are accepted
  only when the XDF's factor lies inside that interval; the raw relation (/160, >>5, /256) is
  shown in the evidence.
- Many "fix" verdicts are sign only, where no stored element has the top bit set ("type only" in
  the evidence). They matter for edits, not for the values shown today.
- The "not linear" disputes (KLAF, KDLASHKP) come from `xdfcheck.lin_of`, which rejects equations
  in exponent notation (`e-05` matches its letter test). `X*3.051757812e-05` is linear. That is a
  checker artefact, not an XDF error.
- Objects that appear twice in one XDF (DMLLNGEZ in V50 and V70) were checked once, at the first
  definition.
- The axis input sometimes comes from a register computed earlier (not from RAM). Sign and size
  are still proven by the type grid, but the factor is then not settled.
