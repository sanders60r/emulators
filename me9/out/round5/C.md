# Round 5 C: open definition conflicts settled by the address the code reads (16 Dec 2026)

Input: the 213 rows of `out/conflicts_settled_2026-12-17.csv` with verdict `open`.
Output: `out/round5/C.csv` (definition, object, current, code_matched, verdict, new, evidence).
Scripts: `round5/C/resolve.py` (the method, docstring), `round5/C/probe.py` (debug: one object's
reference sites and their matches). No XDF, logging or Antler file was changed.

| verdict | rows |
|---|---|
| keep_current | 68 |
| move | 37 |
| other_address | 3 |
| no_evidence | 105 |

## Method

For each conflicting part (x / y / z) of the object in the target program T:

1. **References.** The Focus RS image with its XDF, where the XDF part must sit at the
   focus.a2l address (within 8 bytes of the CHARACTERISTIC, for the record header). Also the other
   Volvo images (8 P1 programs + V70 S27438) whose XDF has the object at an address that is not
   in dispute. A Volvo program is not used when the object is still open there, when its
   address is within 32 bytes of any of that program's still-open places, or when its XDF puts
   two objects on that address.
2. **Reference call sites.** These are the instructions in the reference image that form the
   part's address: r2-relative D-form, lis + D-form, or lis/addi pointers passed to a lookup
   (`xdfcheck/refs.py`). The match is the exact address, or for a table the record header or another
   part of the same record. No record offsets are used for scalars, which was the weakness of the
   15 Dec port.
3. **Matching to T.** The T site that forms a calibration address and has the longest run of
   identical masked instructions around the reference site. The mask covers branch targets,
   load/store displacements, and addi/lis immediates; ori/andi/cmpi/rlwinm constants are kept, so
   repeated codeword-bit blocks stay apart. A match is accepted when it has at least 10 words and
   leads the runner-up by at least 3, and it is mutual (T's best partner is the same reference
   site). A context of 7 words or more with no rival is also accepted when the site is at the
   same offset from the routine entry (`stwu r1`) in both images. The address the matched T
   instruction forms is the vote.
4. **Decision per part.** The Focus RS vote decides when there is one. Otherwise the never-in-conflict
   Volvo donors decide when they agree, or with a 3:1 majority of programs.
   `other_address` needs Focus or at least 2 programs. A Volvo-based decision is dropped when the
   Focus RS code at the chosen address is another A2L object ("contradicted").
5. **Reverse identification.** The T code forming each candidate is matched back to the
   references (Focus: A2L names). If one candidate's code is another object Q and the other has
   no matched code, the result is "by refutation" (18 keep_current rows; see doubts). If both
   candidates are other objects, the row is no_evidence ("neither candidate").
6. **Same record.** A part with no decision follows a decided part of the same record when the
   distance between the two parts is the same in current and code-matched.
7. **Run evidence.** Last reader PC / LR per flash byte from the key-on + engine-run fmap
   (`%TEMP%\me9probe\fmap_<prog>.pkl`). "run-confirmed" means the decided address is read in the
   run by the matched instruction, or by a lookup that matched call returns to (49 decided rows).

Evidence strings: `R pc[entry+off]->T pc[entry+off] ctx N/M`. Here N is the identical context in
words, M is the runner-up, and entry+off is the routine entry and offset. `rec+k` means a
record-relative reference. `cur/cm code is Q(progs)` is the reverse identification.

## Decisions and their basis

| verdict | basis | rows |
|---|---|---|
| keep_current | Focus RS code (A2L-backed) | 43 |
| keep_current | Volvo donors never in conflict | 7 |
| keep_current | by refutation (code-matched address is another object; current has no matched code) | 18 |
| move | Focus RS code | 34 |
| move | Volvo donors never in conflict | 3 |
| other_address | Focus RS code | 3 |

## move / other_address

| definition | object | current | new | verdict | basis | run-confirmed |
|---|---|---|---|---|---|---|
| ME9_V50_S04318 | KFRAT | x=0x1D1262 z=0x1D126C | x=0x1D22F6 z=0x1D2300 | move | Volvo donors never in conflict: D500,D600,E300,E500,G210 | yes |
| ME9_V50_S04318 | KFWKSTAB | y=0x1C5542 z=0x1C5546 | x=0x1C553A y=0x1C5542 z=0x1C5546 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_V50_S04318 | TDHEHFME | z=0x1CB1AE | z=0x1CB07E | move | Volvo donors never in conflict: C900,CA10,D500,D600,E300,E500,G210 | yes |
| ME9_V50_S04318 | ZKNS | z=0x1D3FDA | z=0x1D3AB6 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_V50_S04318 | ZNSUB | z=0x1D3FDB | z=0x1D3AB7 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T05_P010C900 | DMLLRLMNF | z=0x1D5C2F | z=0x1D570B | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_P1_1X25T05_P010C900 | ZKNS | z=0x1D5C22 | z=0x1D56FE | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T05_P010C900 | ZNSUB | z=0x1D5C23 | z=0x1D56FF | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S11857 | CDATVV | z=0x1D462F | z=0x1D467B | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S11857 | CWNSABG | z=0x1D4674 | z=0x1D462F | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S11857 | DMLLRLMNF | z=0x1D5C3D | z=0x1D5719 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_P1_25T_S11857 | ZKNS | z=0x1D5C30 | z=0x1D570C | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S11857 | ZNSUB | z=0x1D5C31 | z=0x1D570D | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S13190 | DMLLRLMNF | z=0x1D5497 | z=0x1D4F73 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_P1_25T_S13190 | ZKNS | z=0x1D548A | z=0x1D4F66 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S13190 | ZNSUB | z=0x1D548B | z=0x1D4F67 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T06_P010D600 | CDATVV | z=0x1D406F | z=0x1D40B6 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T06_P010D600 | CWKONLS | z=0x1D40AB | z=0x1D40AA | move | Focus RS (A2L-backed): FOCUS; disagreeing: 1D40AB by D500 | yes |
| ME9_P1_1X25T06_P010D600 | CWMDAPP | z=0x1D40AF | z=0x1D40AE | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T06_P010D600 | CWPWF | z=0x1D40B2 | z=0x1D40B1 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_P1_1X25T06_P010D600 | DMLLRLMNF | z=0x1D54C9 | z=0x1D4FA5 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_P1_1X25T06_P010D600 | ZKNS | z=0x1D54BC | z=0x1D4F98 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_1X25T06_P010D600 | ZNSUB | z=0x1D54BD | z=0x1D4F99 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_1X25T07_P010E500 | CDATVV | z=0x1D4309 | z=0x1D4351 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_1X25T07_P010E500 | CWNSABG | z=0x1D434A | z=0x1D4309 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_1X25T07_P010E500 | DLIMXDNS | x=0x1C9AD2 z=0x1D5873 | x=0x1C9AD2 z=0x1D534F | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_1X25T07_P010E500 | DMLLRLMNF | z=0x1D5879 | z=0x1D5355 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_1X25T07_P010E500 | S6MA50C | x=0x1D3ACF z=0x1D3ACF | x=0x1C90E6 z=0x1C90E6 | move | Volvo donors never in conflict: E300,G210 |  |
| ME9_C30_1X25T07_P010E500 | ZKNS | z=0x1D586C | z=0x1D5348 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_1X25T07_P010E500 | ZNSUB | z=0x1D586D | z=0x1D5349 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_S27442 | CDATVV | z=0x1D4481 | z=0x1D44C9 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_S27442 | CWNSABG | z=0x1D44C2 | z=0x1D4481 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_S27442 | DLIMXDNS | x=0x1C946E z=0x1D59FD | x=0x1C946E z=0x1D54D9 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_S27442 | KFWKSTAB | y=0x1C6832 z=0x1C6836 | x=0x1C682A y=0x1C6832 z=0x1C6836 | move | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_S27442 | TMDNWAMX | z=0x1CC92C | z=0x1CC92D | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_S27442 | ZKNS | z=0x1D59F6 | z=0x1D54D2 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_C30_S27442 | ZNSUB | z=0x1D59F7 | z=0x1D54D3 | move | Focus RS (A2L-backed): FOCUS | yes |
| ME9_P1_25T_S17576 | KFMRESKH | x=0x1D52A7 y=0x1C8E27 z=0x1D50D2 | x=0x1D52A7 y=0x1C8E27 z=0x1D50D4 | other_address | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_S27442 | KFMRESKH | x=0x1D54C1 y=0x1C87D1 z=0x1D52EC | x=0x1D54C1 y=0x1C87D1 z=0x1D52EE | other_address | Focus RS (A2L-backed): FOCUS |  |
| ME9_C30_S27442 | TMDNWEMX | z=0x1CC92E | z=0x1CC92F | other_address | Focus RS (A2L-backed): FOCUS | yes |

## no_evidence (105)

- **33 rows: no reference code at all.** These are DSM_EFrzFPrioDfp_*, DTX*, FTY* (fault-path
  arrays reached through index tables; none is referenced directly in any image) and IMG_CDVEL.
  Code cannot place them at a call site; the arrays need the fault-path index tables.
- **About 50 rows: reference code exists, but no match passes.** The main case is the DNS* block (DNSAH,
  DNSAL, DNSALH, DNSLL, DNSLLK, DNWEK, DVSA, ENSAKHG, VSAA, NGDNSA, CWNWEGTR) in P010D500 / D600 /
  E300 / E500 / G210. Their routine at A35xx-A3Bxx has no counterpart in Focus RS, C900, CA10,
  BB00 or V70 (best contexts 1-9 words). Other cases: CDLSVST / CDBKVP (P1 programs), WPRMX,
  MKAUSGGDSM, and KFMRESKH in some programs.
- **6 rows: neither candidate.** For CDLSVST in E300/E500/G210, the current address's code is CWAD
  (Focus) / CDLSV (V70) and the code-matched address's code is CDEHFM. CWNWEGTR in D500/D600 and
  CWKTAGRA in D600 are the same kind of case.
- **6 rows: contradicted.** For S6M0201 in C900/CA10, D500/D600 vote to add x=0x1CE9E0, but in Focus
  that code is TMILAS. For IMG_CHSV in E500/G210, V70 votes current, but in Focus that code is
  IMG_CULSU. For MKAUSGGDSM (two rows), the G210 vote is record-relative and Focus calls that
  code LNXQTM.
- **8 rows: lean only.** One Volvo donor points to a third address (DNSAH via the V70 init copy
  loop; MBIOELMX via G210).

## Doubts

- Volvo donors are trusted only as far as their own XDF. Never in conflict does not mean
  verified: a whole family can share a wrong layout. Focus RS (A2L) is the only independent
  reference. 80 of the 108 decided rows rest on Focus code; 10 rest on Volvo donors only, and 18
  are keep_current by refutation (current address has no matched code).
- Focus RS code disagrees with several Volvo XDFs. That points to wrong places in the donor
  programs' own definitions, which were not in conflict, so check them:
  - E300 for KLFZWMNST, KLPRDKVSFL / SOL, and KLPRDKVSOH (with G210).
  - D500, D600, E300, E500 and G210 for KFRAT. In C900 / CA10 both maps are read in the run,
    by different routines.
  - BB00, D500, D600, E300, E500 and G210 for S6M0184.
  - C900, CA10, D500, D600, E500 and G210 for KATBFXM.
  - BB00, C900, CA10, D500, D600 and E300 for DRLSOLA.
  - D500 for CWKONLS.
  - Many Volvo XDFs have KFMRESKH where Focus has MRESKH.
- The 17 Dec data verdict that moved BB00 / C900 MKAUSGKRIT to 0x1D28C0 / 0x1D4550 is suspect:
  in Focus RS that code is LNXQTM.
- The DNS* block XDFs in D500/D600 and E300/E500/G210 put two objects on one byte
  (CWSAWE+DNSAL, DNWEOFF+ENSAKHG, DNSLL+DNVSA). The Focus order is CWNWEGTR, CWSAWE, DNSAH,
  DNSAL, DNSALH, DNSLL, DNSLLK, DNVSA, DNWEK, DNWEOFF, DVSA, ENSAKHG, VSAA, VWE (bytes), then
  NGDNSA and NGDNSAL (words). On the even word alignment of NGDNSA, the E300/E500/G210 current
  block (CWNWEGTR at 0x1C5848) fits that order. That is a layout argument, not a code proof, so
  those rows stay no_evidence or by refutation.
- KFMRESKH (E300 / G210): the Focus-matched lookup call (lis/addi r3 then bl 0x10D324,
  193-word context) passes z = current + 2. So the move is to 0x1D50D4 / 0x1D52EE, not to the
  code-matched 0x1D5176 / 0x1D5390, which is MRESKH in Focus. Neither place was read in the run.
- MBIOELMX in D500, D600, E300 and E500 already has a different address in the XDF (one byte
  higher) than the 17 Dec 'current'. Something changed these XDFs after 17 Dec. The rows are
  no_evidence, and the evidence carries a NOTE.
- KFWKSTAB (BB00 / G210): the move adds an axis part that the current XDF
  lacks. For KFWKSTAB the x axis address comes from Focus code (193-word context). For S6M0184
  the Focus XDF's x equals z, so it is kept, with nothing to change.
- Bench: no new engine runs were made. The run evidence is the existing fmap from 15 Dec
  (key-on + 11 s run), with no overrides beyond those of that run.
