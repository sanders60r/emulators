# Round 5 / A: code evidence for the "unproven" XDF conversions (16 Dec 2026)

Input: `out/xdf_conversions_2026-12-17.csv`, the 864 rows with the verdict `unproven`. Each disputed
part (value z, x axis, y axis) of each XDF instance became one row of `out/round5/A.csv`, 906 rows in all.
Scripts: `me9/round5/A/`:

- `ctx.py`: image, calibration reference sites (xdfcheck/refs.py), and an annotated disassembly
  (`python ctx.py P010E500 KFETATE`).
- `sym.py`: a forward symbolic interpreter starting at each load of the object. It begins up to 16
  instructions before the site and follows short forward branches. It tracks linear forms of the
  calibration value and of RAM variables, and records cmp / store / add / sub relations, the
  sign extension or zero-extension in use, and the call arguments.
- `routine.py`: what a lookup routine does with each argument: element width and sign of the loads
  made through it (lha/lhax, or extsb/extsh of the loaded value), and which input argument those
  elements are compared with. It follows nested calls, for example 10F534 -> 10CE04.
- `names.py`: names for RAM variables that the A2L placement left unnamed. A name is carried from the
  other 9 programs (including the Focus RS PS50F100) by an exact masked window match of each r13
  access. It is used only when votes from at least 2 other programs agree.
- `analyze.py`: per-program driver (`python analyze.py P010E500 --pkl ...`).
- `report.py`: verdicts and csv. `manual.csv` holds the manual overrides (KFDZMNST and CDCAAA/CDCZZZ).

## Rules

- **Element size**: the width of the load instructions at every site (lbz/lhz/lha/lwz), or of the
  element loads in the lookup routine for table parts.
- **Sign**:
  - lha, or extsb/extsh of the loaded value before use, means signed.
  - Use in a compare, an add or a shift with no extension means unsigned (zero-extended).
  - Mixed sign or no use leaves the sign open.
- **Factor / offset**: a relation with a RAM variable whose Ford A2L conversion is known and whose
  A2L width equals the width of the code's load.
  - cmp or store: same quantity, so the RAM conversion applies after the shifts and multiplies
    the code applies to either side.
  - add: the object is a difference, so offset 0.
  - `K - C`: an amount subtracted, so a difference.
  - sub: the factor only.
  - All relations at all sites must agree.
  - For an axis, the input variable the routine compares the axis with gives the factor.
  - For a record map routine with two inputs, argument order follows axis order. This was checked
    on 115FE8.
  - For values, the variable the lookup result is stored to gives the factor.
- **Unit clash guard**: sometimes the code relates the object to a variable of another physical
  kind than the A2L name says (rpm against temperature, a time constant against a voltage, a
  temperature against a dimensionless variable). The factor is then not taken, and the row says
  `UNIT CLASH`. In those cases either the XDF object at that address or the RAM name placement is
  doubtful.

Verdicts:

- `fix`: the code proves at least one attribute different from the XDF. `proven_eq` gives the proven
  type and equation. "(factor not shown by code)" means only the type changes.
- `proven_current`: every disputed attribute is shown to be what the XDF has.
- `no_evidence`: everything else. The evidence column still lists what was seen.

## Counts

| XDF | fix | proven_current | no_evidence |
|---|---|---|---|
| ME9_C30_1X25T07_P010E500 | 35 | 4 | 91 |
| ME9_C30_S27442 | 31 | 11 | 95 |
| ME9_P1_1X25T05_P010C900 | 30 | 1 | 31 |
| ME9_P1_1X25T06_P010D600 | 34 | 4 | 87 |
| ME9_P1_25T_S11857 | 26 | 1 | 35 |
| ME9_P1_25T_S13190 | 36 | 4 | 94 |
| ME9_P1_25T_S17576 | 34 | 6 | 86 |
| ME9_V50_S04318 | 30 | 4 | 29 |
| ME9_V70_S27438 | 13 | 21 | 33 |
| **total** | **269** | **56** | **581** |

The 269 fixes break down as follows (71 distinct name/part pairs):

- **Sign only (111).**
  - Map axes where the XDF has the x and y sign flags the wrong way round: KFETATE x SBYTE / y UBYTE,
    KFPIRGRES x SWORD / y UWORD, DMLLNGEZ x SWORD / y UBYTE, KFRBGOF x SWORD / y UBYTE. Each comes
    from the lookup routine (for example 10F534, 10F39C, 10ED78 in P010E500), and in each case the
    A2L type is right.
  - Scalars read with extsb: KRDWA, KRDWKLA, DYADMX, DYAFVS, DCTUMMDTMN, WNWAFMX, DNDLLRU,
    REDHYOC/UC.
  - A few the other way: NGDNSA and DRLDYNA are unsigned.
- **Factor (139) and sign plus factor (19).** Examples:
  - NTUMTA, NDTMHSU and NSWO1 are compared with nmot, so X*40.
  - NMXALU and NMNFENWVPE are compared with nmot_w, so X*0.25.
  - The 8-bit temperatures (TMSSSXTCO/U, TMDHSC, TUMGDPAC1, RAMPDEC, TMSH, TOELATMN and others) are
    compared with tmot/tumg/tans/tmst, so X*0.75-48. TMSTCLST is added to a temperature, so it is a
    difference: X*0.75.
  - TMHSVFHI/LO and VLSD are compared with vfzg, so X*1.25. TMHSMLLO and MLDTAMN/MX are compared
    with ml, so X*4.
  - PSPVDKUG is stored to pspvdb_w, so X*2^-15. RDUNDEFR feeds temp3rde_w = 780 - C, so X*0.1.
  - DNTIPDYN is compared with ngfil, giving SBYTE X*100. DNLLSTS: C<<4 is added to NSTAT*40, giving
    SBYTE X*4 rpm.
  - USMIN/USMAX are compared with ushk_w, giving X*0.0048828125-1.
  - UCPMIN, CLUMINA and BPALSP/BPARSP get 100/255 (rel_q0p392) instead of 0.390625.
- The 56 proven_current rows include:
  - KFLDRQ0/1/2 y: the group prelookups, for example 10D3E0 in P010E500, extsb the axis, so the XDF's
    SBYTE is right and the A2L's UBYTE does not apply.
  - UBNLMN (stored to ubsol, 0.0942 V).
  - KLPRVMSI, KLIDXFOMI1, KFFWLW y and KFZWWLNM y (axis inputs).
  - Several 8-/16-bit size disputes settled by the load width.

## Doubts

- Factors come from the Ford A2L conversion of the RAM variable, so the same-name RAM quantisation
  is assumed for Volvo; the width is checked. RAM names come from the ME9_Disasm A2L placement, plus
  carried names marked `~`. A wrong placement would give a wrong factor. The unit clash guard catches
  only cross-kind errors.
- Some objects are related to a quantity that their name does not describe, which suggests the XDF
  address picks up a different constant there:
  - TOELDNWEMN in S13190 is compared with nmot.
  - ZDKATAD/ZDKATSH in S27442 are compared with ubsq_w.
  - NGDNSA is compared with vfzg.
  - ZFMODTUM and NWPMBBR are compared with vfzg.
  - KFDZMNST (S27442 and V70): the code reads the record with a curve routine over tmotab, which
    does not match the XDF's map layout. Left as no_evidence; see `manual.csv`.
  - The guard is conservative. In V50, the KFZWWLNM y axis of the 0.75-scaled instance is compared
    with rl (relative load, 0.75 %/bit), which is exactly the XDF's X*0.75. Because the A2L calls the
    axis a temperature, the row is held as no_evidence. A reviewer may accept it as proven_current.
- Duplicate XDF instances of one name are told apart by matching the dispute text (size, sign,
  equation). Rows are per instance, so the same name/part can appear twice.
- Most no_evidence rows fall into three groups:
  - The object is only compared with function arguments or unnamed locals.
  - It is passed to library routines (timers, filters, ramps, such as 1111B0, 1100F0 or 110B44)
    whose semantics were not modelled. Most time constants (AHTIME*, TD*, TT*) are in this group.
  - A curve's result is stored to an unnamed variable. The FNSSM, KFBMAT, KLAMAT and KFMRESKH
    values are in this group.
- KLAF and KDLASHKP are disputed only because the checker could not parse `X*3.051757812e-05`
  (e-notation). Their XDF equation already equals the A2L conversion.
