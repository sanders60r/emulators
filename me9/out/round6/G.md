# Round 6 G: placements that round 5 C showed wrong but never put in its conflict list

Output: `out/round6/G.csv` (56 rows: 16 set_address, 16 keep, 24 flag_suspect). No XDF was changed.
Scripts are in `round6/G/`:
- `place.py` does the per-object analysis.
- `fmatch.py` holds the helpers and the reverse naming.
- `write_g.py` writes the CSV.
- `sanity.py` prints the values.
- `pattern.py` searches for the FBZFRAT->KFRAT call shape.
- `gdis.py` / `near.py` are for disassembly and routine-neighbour matching.
- `dump.py` lists the XDF placements and uniqueids.
- `xdfu.py` parses objects by uniqueid. V70 has KFMRESKH twice.

The method is round 5 C's matcher (`round5/C/resolve.py`: `best`/`accept`, ≥10 words leading by ≥3, or ≥7 words with no rival at the same routine offset, and the match must be mutual), applied per part:
- **Tier F.** Every Focus RS site that forms an address of the object's own focus.a2l record (or a shared axis / its count byte) votes for T address = T formed + (Focus part − Focus formed).
- **Tier D.** Only for parts with no tier-F vote. Volvo programs whose placement tier F proved act as donors.
- **Reverse.** T code that forms the current address is matched back to Focus and named by focus.a2l.
- **Sanity.** Values at the new place are compared with the Focus RS values, axes are checked for monotonicity, every set_address is checked for overlap with other objects in the same XDF, and the 15 Dec run fmap shows whether the new place was read.

## Decisions

| object | program(s) | action | new | basis |
|---|---|---|---|---|
| KFRAT | C900, CA10, V70 | keep | – | Focus 1770F4 → ctx 193/0. Round 5's other candidate is KLTVTUMTA (both XDFs have it there), which is why both were read in the run |
| KFRAT | BB00 | keep | – | Same FBZFRAT→KFRAT call (registers swapped, so only 4 words match), and the record bytes equal Focus KFRAT. **Do not apply C's BB00 move to 1D22F6: that is KLTVTUMTA** |
| KFRAT | D500, D600, E300, E500, G210 | flag_suspect | – | The current place is KLTVTUMTA (Focus code ctx 77–127). The KFRAT call shape, the FRA routine and the KFRAT record bytes are all missing from these images, so KFRAT looks absent here |
| KFMRESKH | E300, G210, V70 table 0x11607 | keep | – | z / x / y formed by Focus code (193 / 102 / 193) |
| KFMRESKH | BB00, C900, CA10, D500, D600, E500, V70 const 0x118F2 | flag_suspect | proven map x/y/z | The 16-bit scalar sits exactly on MRESKH (3 Focus sites ctx 193/0 each), so it is MRESKH misnamed. The KFMRESKH map (6×4, 8-bit, external axes) is proven at the listed addresses and needs a new map object, not a move |
| MRESKH | E300, G210 | keep | – | Focus MRESKH code ctx 193 |
| KLFZWMNST | E300 | set_address | x=1D3417 z=1D341E | Focus 17922C, ctx 165–169. The old place is KFTHMDMMS (ctx 193, bytes equal to Focus KFTHMDMMS). The new record equals the Focus record byte for byte |
| S6M0184 | BB00 | set_address | x=z=1CF069 | Focus C6B38 ctx 127/0. The old place is CANINITMAX/TBUSOFFMX code. The bytes 01 84 85 equal Focus |
| S6M0184 | C900, CA10, V70 | keep | – | ctx 145/146 |
| S6M0184 | D500, D600, E300, E500, G210 | flag_suspect | (candidate) | The current place is TBUSOFFMX (ctx 12/0) and CANINITMAX at −1. Candidates: D500/D600 1D0C77 (pointer table 1C5E5C, no direct code), E300 1D0E7F, E500 1D0ECF, G210 1D0825 (same-shape code but only 5 words, because S6D is lhz here and lbz in Focus). All hold 01 84 85 |
| KATBFXM | C900, CA10, D500, D600 | set_address | see csv | Focus 13ECA8.. ctx 90 (C900/CA10) or 65 (D500/D600). The old record is ZKARIH1, with bytes identical to Focus ZKARIH1 |
| KATBFXM | E300, E500, G210 | flag_suspect | – | The old record is ZKARIH1 (ctx 118 / 24). The KATBFXM routine matches by only 7–8 words |
| KATBFXM | BB00, V70 | keep | – | ctx 90 |
| DRLSOLA | C900, CA10, D500, D600, E300 | set_address z | 1C6524 / 1C6500 / 1C89B0 / 1C89B8 / 1C8ADC | Focus 1268F4 ctx 88–157, read in the run by the matched code. The old z is AHEKABB+2. The x axis is proven where it is |
| DRLSOLA | BB00 | flag_suspect | z=1C4AB4 (layout only) | x is proven. DRLSOLA's own site has no match (3/1); the neighbours FASKIV1..TMASKIV1 are proven at 1C4AB0–2 |
| DRLSOLA | E500, V70 | keep | – | |
| CWKONLS | D500 | set_address | z=1D4076 | 7 Focus sites ctx 154–180. The old 1D4078 is CWLREBMD in C900/CA10/V70 (ctx 193) |
| KLPRDKVSFL/OH/OL | E300 (address only) | set_address | x=1D29C6/1D29D4/1D29E6, z=+8 | Focus 175108 ctx 126–131. The new x and z equal the Focus values exactly. The old places are formed by no KLPRDKVS code |
| KLMISALULL | E300 | set_address z | 1C8AFC | Found by the overlap check: the old z is FASKIV1. Focus 1269D0 ctx 165/0 |
| KLMISALULL | BB00 | flag_suspect | z=1C4AD4 (layout only) | The old z is FASKIV1 |
| S6M2180 | D500, D600 | flag_suspect | – | The XDF puts it on the KATBFXM record header (count word), which Focus KATBFXM code forms |

## Doubts

- **KLPRDKVSFL/OH/OL in other programs.** The same Focus match places them in D500 (1D27B8/C6/D8), D600 (1D27F0/FE/2810), E500 (1D2A4C/5A/6C) and G210 (1D24FC/250A/251C). In all four programs the XDF has them about 0x26E0 lower. I left those out of the CSV because they are outside the scope and another agent handles the layout. G210's XDF has no OL.
- **KFRAT in D500 / D600 / E300 / E500 / G210.** "Absent" is an inference. It rests on four things:
  - the whole FRA routine fails to match;
  - no call of the FBZFRAT→KFRAT shape exists;
  - the KFRAT record bytes are not in the image;
  - the D500 FBZFRAT is itself on TVHKLSUV code (Focus ctx 55).

  A rewritten FRA could still use a KFRAT with other breakpoints.
- **BB00 KFRAT keep, and the BB00 DRLSOLA/KLMISALULL z candidates, are not code-proven by the C rule.** The keep rests on call-shape identity and identical bytes. The z candidates are layout inferences.
- **The S6M0184 candidates rest on data and pointers, not on matched code.** They are flag_suspect only.
- **KFMRESKH x in BB00** is accepted by the ≥7-word same-offset rule (ctx 9/0), not by the 10-word rule.
- **Focus ST XDF not checked.** There is no Focus ST image, so the ST KFMRESKH placement was not checked by code.
- **Run evidence** comes from the 15 Dec fmap. No new bench runs were made.
