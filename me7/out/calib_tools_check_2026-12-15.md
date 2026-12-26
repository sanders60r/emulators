# Calibration tools vs the corrected XDFs (15 Dec 2026)

Alex asked: "Make sure all the calibration tools are also updated if necessary."

## What was checked
Every address-holding entry in the four tool pages that Antler embeds, compared with the XDF of the same build after today's
fixes (ME7 picker 7db8b57 … 9e81ef3, ME9 picker 8795670 + e5c9466). For each entry: is there an XDF object at that address,
does its name match, and do bits, sign, factor and axis addresses agree. Scope: ME7 40/50/60/WRA builds and all ME9 programs
(the older families were compared too; their results are in the CSV but nothing there was changed).

| tool (master → Antler copy → .inc) | entries in scope | agree with XDF | XDF has no object there | differ |
|---|---|---|---|---|
| LDRPID_Boost_Suite (KFLDRL, KFLDIMX, DSUGRAD, CWMDAPP + 9 companion maps) → BoostDefs.inc | 349 | 331 | 17 | 1 |
| FKKVS_Correction → FkkvsDefs.inc | 44 | 40 | 4 | 0 |
| Injector_Base_Correction (KRKTE, TVUB, FKKVS) → InjectorDefs.inc | 105 | 91 | 7 | 7 (expected, see below) |
| KFZW_Knock_Blender (KFZW 1-4 + axes) → KnockDefs.inc | 166 | 142 | 24 | 0 |

Per entry: `calib_tools_check_2026-12-15.csv` (next to this file). The older LDRPID_Precontrol_Generator page (not in Antler):
its 36 KFLDRL entries all agree.

## Changed (backup: `_Snapshots\calib_tools_before_2026-12-15`)
1. **Boost Suite, KFLDRQ2 rpm axis, 23WRA / 51WRA / 72WRA / 82WRA-XC90R (50WRHJ)**: 0x12792 → 0x127B0. In the bins, 0x127B0
   holds a 16-point rising record (count 16); from 0x12792 the tool read 38…150 then 16, 20, 30 (count byte 31, not this map's
   axis). Same 30-byte-early pattern as the 50Q/00N/60L fix of this morning. (Not in BoostDefs.inc: Antler's boost screen
   uses only KFLDRL/KFLDIMX and six other maps; the page itself uses it.)
2. **Injector Base Correction, TVUB voltage axis, 40LISC / 40LKMA / 40LLHJ / 40LNHJ / 40LPHJ / 40LRHJ**: axis moved to the
   record in front of the data (0x15FC9 … 0x1623D, = TVUB address − 5) and its factor to 0.0703125 V/bit. Proven by code in
   40LLHJ (0x7F598): `MOVBZ R12,[0x15FD4]` (count) / `R13=#0x15FD5` (axis) / `R14=#0x15FDA` (data) / `R15=UB`, then the curve
   routine. The axis reads 114, 142, 170, 199, 227 = 8.0, 10.0, 12.0, 14.0, 16.0 V. The old axis (0x1BD31 …) was five points
   inside another curve's axis that happened to read 8-16 V with 0.09988. Only the display of the TVUB voltages changes;
   the 5 TVUB values the tool writes were already at the right address.

Pages copied to `Antler\CalibrationTools`, Antler rebuilt (1.6.8, private): self-test 755 checks, 0 problems; snapshot
commit f35d0c6 (InjectorDefs.inc regenerated). sync_audit: ALL IN SYNC.

## ME9 (all programs)
138 entries (KFLDRL, KFLDIMX, 7 companion maps, FKKVS, KRKTE, KFZW 1-4): all agree with the XDFs. None of them sits on an
item that today's audit made signed, split, widened or renamed, so no tool entry needed a change.

## No change needed, but worth knowing
- KFLDIMX (40L*, all ME9): the tool keeps one axis, which is the XDF's y (pressure) axis. Same map, no difference.
- 82WRA (one tool key for four code variants): the KRKTE candidates 0x238C8 / 0x236D0 / 0x23634 / 0x23776 are tried in
  order and the range check (0.008-0.6 ms/%) picks the right one in every variant's bins (0x238C8 is FRAUS on XC90R and
  unused on 51code; both are rejected by the range check).
- Builds whose XDF has no object at the tool address (40GMHJ, 50GRHJ, 60GPHJ, 60GSHJ KFZW/KFLDRL/LDR maps; 60GP/60GS/40LISC
  FKKVS; 60LPHJ TVUB): the XDFs of these were built only where the bin proved a placement, so they leave these maps out. I
  checked the tool addresses in the bins: KFZW axes have count 16/12 and rise (400-6520 rpm), FKKVS te axes rise
  0.7-18 ms. The tools also validate every address in the loaded bin before using it.

## Left open (for the ME7 audit thread; I didn't edit ME7 XDFs)
- **40L* XDFs, TVUB x axis factor** says 0.09988; per the code and the data it is 0.0703125 (axis then reads 8-16 V).
- **50QFHJ**: the XDF calls 0x1C22C ZKPLGRU; the boost suite has UMDYLDR there, which matches the byte layout of 50QG/QK
  (UMDYLDR at 0x1C269 / 0x1C31A, same position in the same block). Probably a misnamed XDF item.
- **60LPHJ / 60LRHJ XDFs** place KFZW 1-4 at 0xE7880… (a relocated map area from a tuned definition) on axes 0x13A50 /
  0x13A94; the knock tool uses the stock 0x111C4… maps, whose axes are valid in the stock bins.
- 82WRA-51code XDF names 0x238C8 "unk_0238C8" (it is 0 in those bins).
