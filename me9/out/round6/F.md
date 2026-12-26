# Round 6 F: same-name duplicates and MKAUSGKRIT, settled by code (16 Dec 2026)

Output: `out/round6/F.csv` (1133 rows; columns xdf, uniqueid, title, action, part, old, new, evidence).
Scripts (`round6/F/`): `objs.py` (XDF objects with uniqueid; duplicate scan), `codeid.py` (code
matching, round 5 C method), `dupres.py` (automatic settlement of every duplicate group),
`manual.py` (the objects named in the brief and MKAUSGKRIT, read from the code; asserted),
`probe.py`, `scan_block.py` (debug / brute-force block search), `build.py` (merge, this file).
Re-run: 5 parallel `python dupres.py <XDFs> --out %TEMP%\F6\<part>.csv` runs, then `python build.py`.
No XDF or other existing file was changed.

Rows per XDF and action:

| XDF | set_address | set_conversion | rename | remove | flag_suspect | no_evidence | keep |
|---|---|---|---|---|---|---|---|
| ME9_C30_1X25T07_P010E500 | 0 | 1 | 5 | 1 | 2 | 3 | 0 |
| ME9_C30_S27442 | 5 | 0 | 8 | 0 | 2 | 5 | 0 |
| ME9_P1_1X25T05_P010C900 | 1 | 0 | 1 | 0 | 4 | 3 | 0 |
| ME9_P1_1X25T06_P010D600 | 2 | 2 | 3 | 2 | 4 | 5 | 0 |
| ME9_P1_25T_S11857 | 1 | 0 | 1 | 0 | 4 | 3 | 0 |
| ME9_P1_25T_S13190 | 2 | 2 | 3 | 2 | 4 | 5 | 0 |
| ME9_P1_25T_S17576 | 0 | 1 | 3 | 1 | 4 | 3 | 0 |
| ME9_V50_S04318 | 3 | 5 | 22 | 69 | 7 | 5 | 62 |
| ME9_V70_S27438 | 3 | 4 | 106 | 288 | 9 | 195 | 257 |

`keep` rows list the instance that stays (nothing to change). `set_conversion` new values give
only what changes: `signed=0|1`, `bits=8|16`, `eq=`. Several rows can share a uniqueid (e.g.
flag_suspect + set_conversion, or set_address per part).

## Method (dupres.py)

The duplicate scan covers every named (non `unk_`) object of the 9 Volvo ME9 XDFs. A group is a
set of objects with the same name and the same title (ignoring "(byte k of n)"). Objects that
only share a title prefix and have distinct titles (V70 `DSM - DSM_EFrzFDfp_AC`, `VcAcCtrl - ...`,
`Watchpoint - watch_addr0_h`, `BBKR - ... Stützstelle 1`) are not duplicates. They are reported
only where the Focus RS code names the place and the title does not already carry that name
(e.g. BBKR -> KRAN1..4, DNWIR -> WNWHAA/WNWHAE/WNWHRA/WNWHRE, DKVS -> DFRASTAB ...).

For each group:
* **forward**: reference images whose XDF has the object once (Focus RS only at its focus.a2l
  place; the 8 other Volvo images). Their code forming the object's address (or record header) is
  matched into the target. The masked-instruction context must be >= 10 words and >= 3 ahead of
  the runner-up, or >= 7 at the same routine offset, and the match must be mutual. The address
  formed there is a vote.
* **reverse**: the target's code forming each instance's address is matched back. The names
  formed in the references are read from focus.a2l + Focus XDF, or from the Volvo XDF names that
  are defined once and alone on their address (no `unk_`).
* The instance whose value part (z; axes are often shared) gets a Focus RS vote, or is named O
  by the Focus RS reverse match, is the object. Otherwise it needs >= 2 Volvo programs, and that
  is dropped when the Focus RS contradicts it (it names another object there, or puts O
  elsewhere).
* Each other instance falls into one of these cases:
  * Identical copy (same parts, size, sign, equation): `remove`.
  * Same place but a conversion that differs from focus.a2l: `remove`. The kept copy matches
    the A2L.
  * Its code is another object Q (Focus RS, or >= 2 Volvo programs):
    * If the XDF already defines Q on that address: `remove` (a wrongly named overlay).
    * If the XDF defines Q elsewhere: `flag_suspect`.
    * Otherwise: `rename` to "Q - description". A table whose value address is a scalar Q is
      flagged instead.
  * A byte half that no code reads: `remove`.
  * Anything else: `flag_suspect`.
* If no instance is the object but the Focus RS code places every part: `set_address` on one
  instance. A NOTE marks a target address that another XDF object already uses. Otherwise the
  result is `no_evidence`.

## The objects named in the brief (manual.py)

**TOELDNWEMX** (P010E500 0xA067E/0xA1420, P010D600 0xA06D9/0xA1410, S13190 0xA069F/0xA14A2,
S17576 0x80319/0xA109A). The two instances are a false "byte 1 / byte 2" split. Neither one is TOELDNWEMX.
* Byte 1 (0x1CCF86 / 0x1CCD76 / 0x1CCD76 / 0x1CCF76): the newer BBDNWS reads it with lbz (E500
  187D54, 187E04) and compares it with **tanslin** (intake-air temperature). This happens in both
  camshaft blocks, together with tmst limits, and sets bits 0x20 / 0x10. It is an intake-air
  temperature threshold, UBYTE, X*0.75-48 (A, round 5). The Focus RS BBDNWS (17D6A4) has no tans
  test, so focus.a2l has no name for it. -> `flag_suspect` + `set_conversion eq=X*0.75-48`.
* Byte 2 (0x1CCF87 / 0x1CCD77 / ...): its code matches the C900, CA10 and V70 code forming their
  **TDSHAKEE** (a pointer plus lbz, passed to 111220). -> `rename` TDSHAKEE (a Volvo name, not in
  focus.a2l; X*0.1 per those XDFs, unproven).
* In these programs the code has no TOELDNWEMN/EMX window, unlike Focus RS 17D6A4 and C900
  184754. It uses one 16-bit upper limit per camshaft: toelk_w < [0x1CCF82] (bit 0x80, the inlet
  block with the curve at the higher address, like KLNDNWEMN) and toelk_w < [0x1CCF80] (bit 0x40,
  outlet). The XDF titles them TOELDNWAMX / TOELDNWAMN. The TOELDNWEMX role is therefore 0x1CCF82
  (E500; 0x1CCD72 in D600/D500, 0x1CCF72 in E300). These objects are not duplicates and were not
  changed: see doubts.
* The TOELDNWEMN pair of the same XDFs: byte 1 (0x1CCF84) is **CWBBDNWS** (C900, CA10, V70) ->
  `rename`. Byte 2 (0x1CCF85) is NDNWMX (Focus RS + 8 programs), which the XDF already defines
  there -> `remove`.

**NGDNSA** (P010D600 0xA1111/0xA1411, S13190 0xA11E7/0xA14A4). Neither byte is NGDNSA. NGDNSA is
the **signed 16-bit word at 0x1C585A** (lha at A3890).
* That code is the mutual match (ctx 193/16) of the E500 code forming E500 NGDNSA. E300 and G210
  give the same match.
* The structure matches the Focus RS fuel cut-off ramps: the first block is lha NGDNSAL, the
  second lha NGDNSA, each followed by lbz threshold, slwi 8, li 0x28F, li 0x7F00, bl ramp. In
  D600 these are 0x1C585C, then 0x1C585A.
* In the key-on + engine run, A3890 reads it 470 times.
* Rows: 0xA1111/0xA11E7 get `set_address` 0x1C5858 -> 0x1C585A and `set_conversion` bits=16,
  signed=1, eq=X*0.15625 (lha; focus.a2l SWORD nmotg_sw_q0p15625; factor not shown by code).
  0xA1411/0xA14A4 get `remove` (no code forms or reads 0x1C5859; the XDF has VWE there). NGDNSAL
  (0xA1112/0xA11E8) gets `set_address` 0x1C585A -> 0x1C585C.
* 0x1C5858 is a byte compared with vfzg = VSAA in E300/E500/G210.

**DRLDYNA** (V50 S04318 0x101C2 / 0xA0DDB). P010BB00 has no DRLDYNA code. The Focus RS / C900
code (lha, signed, compared with a negated value) has no counterpart there: best match 2 words,
and a brute-force search of the C900 blocks finds at most 5 of 16 words. Both instances get
`flag_suspect`, and the names are unknown:
* 0x1C309F is an unsigned byte limit (min clamp, stored to 0x8041D8 / 0x8041D9). It also gets
  `set_conversion` signed=0 (A).
* 0x1C309E is a byte copied to 0x8041D6.

**DMLLNGEZ** (V50 0x1014E/0x1014F, V70 0x10D1E/0x10D1F). The first instance is DMLLNGEZ. Focus RS
and 7 Volvo programs give forward votes on x, y and z, and the reverse match agrees. The second
instance is **DMLLNGEZV**: by reverse match, the code forming x/y/z is DMLLNGEZV in Focus RS + 7
programs -> `rename`. Both get the conversion B proved on the bench: the same lookup call reads
either record (V50 13A110->10F004, V70 1357F0->10EC88). Axis x is s16 (`signed=1`, X*0.39063)
and axis y is u8 (`signed=0`, X*0.5). focus.a2l layout KfAxUbAyUbSstxSwSstyUbWSw agrees.

## MKAUSGKRIT (manual.py)

On 17 Dec, value matching moved it to 0x1D28C0 (P010BB00, V50 S04318 0xA01BE) and 0x1D4550
(P010C900 0xA0536). The other 5 P1 programs got the same kind of move, and G210 already had it
there. That place is the **record header of LNXQTM**:
* It holds a UWORD point count of 12, and the LNXQTM x axis starts 2 bytes later with 12 points.
* The only code forming it is the addi pointer of the LNXQTM curve lookup. BB00 CF634 matches
  Focus RS CDFD4 (ctx 117/8), and 148F3C matches 1413B8 (ctx 30/0); both form 0x1D46B8, the
  focus.a2l LNXQTM record. In the run, the lookup (pc 10FD2C, lr 148F48) reads it 30 times.

focus.a2l has no MKAUSGKRIT or MKAUSGGDSM. The only code with an MKAUSGKRIT-like pair is in V70
S27438 (185780-185838): |lha 0x804108| > [1D3976], then hysteresis 1114A8 with r5=[1D3962] and
r6=[1D3978]. That code has no counterpart in BB00, C900 or the Focus RS (brute-force masked
search: at most 9 of 26 words, no calibration reference). The pre-17-Dec addresses (0x1C6ED0 /
0x1C8A32) are formed by no code and not read in the run. So MKAUSGKRIT is not shown to exist in
these programs. -> `flag_suspect` in all 8 XDFs where it sits on the LNXQTM header. Editing it
there changes the LNXQTM point count. No address can be given.

## Doubts

* TDSHAKEE, CWBBDNWS, VSAA and similar renames rest on Volvo donors only (>= 2 programs, not in
  focus.a2l). Their conversions are the donor XDFs', not proven.
* NGDNSA D600/D500: the E-series' own NGDNSA place is backed by code structure, not by an
  accepted Focus RS match (the Focus context is too short). The XDF's VSAA at 0x1C5856 in D600/D500 is
  probably wrong too: its code is a gear bit-mask test, like Focus RS ENSAKHG (ctx 9/0, not
  accepted). Not changed.
* The BBDNWS oil limits 0x1CCF80 / 0x1CCF82 (titled TOELDNWAMN / TOELDNWAMX) are, by code, the
  outlet / inlet upper limits. The inlet/outlet assignment is inferred from the bit order and
  curve order of the Focus RS routine.
* MKAUSGGDSM (0x1C6ECE / 0x1C8A30) was kept on 17 Dec "by refutation". No code forms it either.
* The automatic rows follow the round 5 C thresholds. The `flag_suspect` / `no_evidence` rows of
  V70 (and the V70 Vc*/DSM group titles) need a human look before any removal. Identical-copy
  removals are safe by construction.
* Several set_address targets are already used by another XDF object (NOTE in evidence). The
  V50 AHTLIM/ALTLIM/AMTLIM block appears shifted by 2 bytes against the Focus RS code; only the
  duplicates were touched.
