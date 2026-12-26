# Clean-room 2 MB Denso restyling SBL — reconstruction spec & build log (25 Dec 2026)

Path B from `DENSO_EMULATOR_STATE_AND_PLAN_2026-12-25.md`: build a clean-room 2 MB restyling SBL
and prove it in the emulator, no car and no ModUnlock bytes. Greenlit 25 Dec (reversible, emulator
only; a real/bench flash stays gated on Alex; immobiliser off-limits). This doc is the working spec
and the running log.

---

## 1. PBL ↔ SBL contract — confirmed against the 13A200 boot (primary evidence)

13A200 is the only 2 MB image on hand with an intact boot block (3E10 / 13T300 reads have the boot
erased). Its PBL (reset PC 0x0800, SP 0xFFF87FD0; boot block 0x0000–0x7FFF) was read from the
byte-exact disassembly `Bin_Coverage/out/sh/13A200/13A200.lst`.

**The SBL is NOT signature-gated.** Findings:
- The PBL's RoutineControl dispatch (0x3590) maps **`31 01 0301` → execute** and recognises
  **`0304`** (compared at 0x35A2) — the exact routine IDs Antler's `UDSFlasher` drives.
- The execute handler `sub_002184`: masks interrupts (SR imask=15), loads **r4 = 0xFFF88800**, and
  calls `sub_00200C`, which is a bare **`jmp @r4`** — it jumps straight into the staged SBL. No hash,
  no RSA, no asymmetric crypto anywhere in the 32 KB boot (swept: no SHA/MD5/RSA/CRC32 constants).
- The only integrity primitive in the boot is a **CRC16-CCITT table (poly 0x1021) at 0x6184** — the
  `0x37 RequestTransferExit` block check. `sub_002170` is a plain "is 0xFFF88800 loaded (≠0xFFFFFFFF)?"
  presence check, not a signature.

So ModUnlock's `.enc` encryption is its own IP protection, not an ECU requirement: the ECU runs a
**plaintext** SBL after SecurityAccess. A clean-room SBL will be accepted and executed.

**The programming sequence the SBL plugs into** (ModUnlock universal model = Antler `UDSFlasher`):
`FallAsleep → 10 02 (programming session) → 27 SecurityAccess → 34/36/37 download SBL to RAM →
31 01 0301 (execute) → [SBL now resident] CheckFlash CRC16 → 31 01 FF00 erase → 34/36/37 write →
31 01 0304 finalize → ECUReset`.
- **Entry fixed at 0xFFF88800.** The restyling SBL image is `0xFFF88000` (0x7A4) + `0xFFF88800`
  (0x4D70) ≈ 0x5514 bytes; the PBL jumps to 0xFFF88800.
- **Security:** `0x27` SecurityAccess, the derived Volvo/Ford family LFSR key already in Antler's
  UDS flasher for the T2 path (`generate_key_volvo_ford`). This is the diag-class flash key, **not**
  the immobiliser challenge. (To re-confirm the exact level/seed on the restyling target when driving
  the full session in the emulator.)

## 2. SH72543R code-flash (user MAT) programming spec — from the hardware manual

For both the emulator FCU model and the SBL itself (manual R01UH0480EJ0400, §5 & §25):
- **Read** addresses: `0x00000000–0x001FFFFF` (2 MB user MAT).
- **P/E window:** `0x80800000–0x809FFFFF`, a **linear mirror**: `P/E_addr = 0x80800000 + ROM_offset`.
  `FENTRYR` FENTRY0 (bit0) enters region 0 (offsets 0–0xFFFFF), FENTRY1 (bit1) region 1
  (0x100000–0x1FFFFF); write key is `FEKEY = 0xAA` in the high byte (e.g. `0xAA01`). EEPROM entry is
  `0xAA80` (bit7). Clear by writing 0.
- **Program unit: 256 bytes.** FACI: `E8 → N(words) → WA → WD1..WDN → D0`; N = 0x80 for a 256-byte line.
- **Erase: block units**, FACI `20 → D0` at a P/E address in the block. SH72543R user-MAT erase map:
  - EB00–07: **8 × 8 KB** → offsets `0x00000–0x0FFFF`
  - EB08–16: **9 × 64 KB** → offsets `0x10000–0x9FFFF`
  - EB17–27: **11 × 128 KB** → offsets `0xA0000–0x1FFFFF`  (= 2 MB)
- Status/errors via FSTATR (0xFFFFA900 region), already modelled.

## 3. Emulator harness — DONE (this session, local, default-off)

`denso/sh7254.py` `FCU`: added an **emulator-only code-flash P/E path**, gated by env
`DENSO_FLASH_WRITE` (default **off**). When off, every existing run is byte-identical (verified: C
core and Python core both boot 13A200 to pc 0x37784, icount 8e6, 0 unknown ops / 0 callback errors,
identical interrupt counts). When on, the FCU honours ROM P/E commands (entry 1/2) against the shared
2 MB program image using the exact EB erase map and 256-byte program unit above, and
`handles()`/`mem_rd` cover the `0x80800000` window so both cores route through the one Python model
(`CBus` reuses it via callbacks; the image is shared by pointer, so reprogrammed bytes execute).

Harness check (`scratchpad/test_codeflash.py`, **PASS**): default-off leaves the image untouched;
flag-on erases a 64 KB block to 0xFF, programs 256 bytes, a CPU-side read sees the new bytes, the rest
of the block stays erased; the data-flash (EEPROM) path is unchanged.

## 4. The clean-room SBL — design (next)

A small SH-2A resident program, entry at **0xFFF88800**, that is a UDS-over-RCAN flash server:
- Owns RCAN channel + ISO-15765; answers the programming-session UDS the PBL hands over to.
- `31 01 FF00 <addr><len>` → FACI block-erase over the range (EB map).
- `34 00 44 <addr><len>` / `36 <seq> <data>` / `37 <crc16>` → buffer + FACI 256-byte program into
  code flash, CRC16-CCITT check on `37`.
- `31 01 0304` → finalize / report `checkValidApplication`; then idle for the PBL/host reset.
- Matches Antler's `createVBFForDensoP3Restyling` / `SBLProviderVBF` so the output drops straight in.

**Open build questions:**
1. **Toolchain.** The repo only builds the x86 emulator DLLs (`cl`). Need an SH-2A assembler path for
   the SBL: a GCC-SH cross-compiler if available, else hand-assembled SH-2A (feasible — reuse the
   emulator's own encoder/decoder knowledge to assemble a few hundred instructions). TBD.
2. **Prove-in-emulator harness.** Either drive the full `10 02 → 27 → 34/36/37 → 31 01 0301` session
   through `vj2534/server.py` against the emulated PBL (most faithful, needs the PBL to stay in
   programming mode), or stage the SBL at 0xFFF88800 and invoke the PBL execute path directly, then
   let the SBL erase/program the (now write-enabled) image and verify. Start with the direct harness.
3. Re-confirm the restyling `0x27` level/seed when the session runs.

## 5. Boundaries & coordination
- Everything so far is under `emulators\denso`; nothing in Antler or the shared tree was touched.
  Coordinate with the ModUnlock/P3 thread before any Antler-side change (it owns the restyling VBF /
  SBL-picker code).
- Immobiliser / CEM start-enable / anti-theft stays off-limits. The flash `0x27` is the diag-class
  key, separate from that boundary.
- An emulator-proven SBL is a **candidate**; a bench/real-car flash stays gated on Alex's call.
- Path A (capture the OEM plaintext SBL off a B6304 T3/T4/T5 car with a CAN logger) stays open as the
  cross-check / OEM-bytes source for when Alex next has a matching car.
