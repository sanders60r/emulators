"""Prove the VBF wrapper carries the EXACT proven SBL and is well-formed for Antler.

  1. crc16 self-check against the CRC-16/CCITT-FALSE reference vector "123456789" -> 0x29B1,
     which is byte-identical to Antler's common::crc16 (same algorithm) -- so a .vbf we write will
     pass Antler's per-block CRC check in VBFParser.
  2. Round-trip: build the SBL, wrap it, parse the VBF back, and confirm the header (sw_part_type=SBL,
     call=0xFFF88800) and the single block (address + bytes + CRC) survive intact.
  3. End-to-end: take the SBL bytes *out of the parsed VBF block* and run the full flash session over
     real CAN frames through the shared harness -- the VBF-extracted image must flash byte-exact,
     proving the wrapper changes nothing.
"""
import os, sys
os.environ['DENSO_HW'] = 'py'
os.environ['DENSO_FLASH_WRITE'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbl, vbf
import test_sbl_can


def main():
    import corecheck
    reason = corecheck.missing()         # the byte-exact flash step needs the native SH-2A core
    if reason:
        print('SKIP (%s)' % reason)
        return 0
    checks = []

    # 1. CRC matches Antler's common::crc16 (CRC-16/CCITT-FALSE)
    ref = vbf.crc16(b"123456789")
    checks.append(("crc16(\"123456789\") == 0x29B1 (CCITT-FALSE == Antler)", ref == 0x29B1, "0x%04X" % ref))

    # 2. round-trip the VBF
    code, labels = sbl.build()
    blob = vbf.build_vbf(code)
    fields, chunks = vbf.parse_vbf(blob)
    checks.append(("vbf_version is 2.x (16-bit block CRC)", fields.get("vbf_version", "").startswith("2"), fields.get("vbf_version")))
    checks.append(("sw_part_type == SBL", fields.get("sw_part_type", "").upper() == "SBL", fields.get("sw_part_type")))
    checks.append(("call == 0x%08X" % sbl.ENTRY, fields.get("call", "").lower() == "0x%08x" % sbl.ENTRY, fields.get("call")))
    checks.append(("exactly one block", len(chunks) == 1, str(len(chunks))))
    start, data, crc = chunks[0]
    checks.append(("block loads at 0x%08X" % sbl.ENTRY, start == sbl.ENTRY, "0x%08X" % start))
    checks.append(("block bytes == assembled SBL", data == code, "%d vs %d bytes" % (len(data), len(code))))
    checks.append(("stored block CRC verifies", crc == vbf.crc16(data), "0x%04X" % crc))

    # 3. run the VBF-extracted SBL through the full CAN flash session
    results, data_ok, tail_ok, code_writes = test_sbl_can.run_flash_session(data, load=start)
    resp_ok = all(ok for _, _, ok in results)
    checks.append(("all %d UDS responses correct over CAN" % len(results), resp_ok, "see below" if not resp_ok else "all OK"))
    checks.append(("flash byte-exact from VBF-extracted SBL", data_ok, str(data_ok)))
    checks.append(("rest of block still erased (0xFF)", tail_ok, str(tail_ok)))

    print("VBF wrapper verification (clean-room restyling SBL):\n")
    allok = True
    for name, ok, detail in checks:
        print("  [%s] %-52s %s" % ("OK" if ok else "!!", name, detail))
        allok = allok and ok
    if not resp_ok:
        print("\n  UDS responses:")
        for n, hx, ok in results:
            print("    %-22s -> %-12s %s" % (n, hx, "OK" if ok else "FAIL"))
    print("\n  FCU code_writes: %s" % (code_writes,))
    print("\nRESULT:", "PASS" if allok else "FAIL")
    return 0 if allok else 1


if __name__ == '__main__':
    sys.exit(main())
