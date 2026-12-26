# Denso cable-test files (16 Dec 2026)

Test logging files for `Antler --cabletest <report> log <s> <file>` against `vj2534/server.py --ecu denso`.
Not tuning files: 40 RAM words picked because they change over 200 ms and stay put within 4 ms,
away from the stack (FFFF0C00-FFFF14FF). Names are only their addresses.

- `denso_v8_test.xml`  BH10 (Denso V8, P2_UDS, 29-bit 18DA10F1): 30 x 32-bit, 6 x 16-bit, 4 x 8-bit.
- `denso_si6_test.xml` 1E10 (P3, 7E0): the same mix.
- `denso_si6_bad.xml`  the 1E10 file plus a flash address (0x00001000) the ECU refuses: the log
  must fail ("Start failed: Request out of range").
- `check_denso.py`     `vj2534/check_me9_tap.py` log / read for these files (check_me9_tap reads any
  file with `<bitlength>` as a ModUnlock identifier file):
  `python check_denso.py log <xml> <csv> <tap>` / `python check_denso.py read <bin> <tap> FFFF0000`.

Results with them are in ../DENSO_PLAN.md ("Antler Denso support, tested headless").
