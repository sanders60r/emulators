"""Wrap the proven clean-room restyling SBL as a Volvo VBF that Antler can load with `flash -s <file>`.

Antler's loader (Common/src/VBFUtil.cpp loadVBFForFlasher) parses a `.vbf` with Common/src/VBFParser.cpp
and hands it to flasher::SBLProviderVBF; the UDS flasher then streams the SBL's block(s) into ECU RAM
(34/36/37 at each block's start address) and starts it with `31 01 0301 <call>`
(UDSFlasher.cpp loadBootloader/startBootloader).  Antler's own code already names this SBL:
"the 2 MB restyling SBL call 0xFFF88800 ... DOES implement 0304" (UDSFlasher.cpp:354) -- so the entry
and the finalize behaviour we built are exactly what it expects.

On-disk format we emit (vbf_version 2.x, so a 16-bit block CRC):
  text header:  vbf_version = 2.00;  header { ... sw_part_type = SBL;  call = 0xFFF88800; ... }
  binary body:  for each block -> startAddr(4 BE) + length(4 BE) + data + crc16(data) (2 BE)
The block CRC is CRC-16/CCITT-FALSE (init 0xFFFF, poly 0x1021), byte-identical to common::crc16 in
Antler's Common/src/Crc.cpp -- the parser rejects a block whose stored CRC does not match its data.

NOTHING here touches Antler's source tree; this only produces a data file and verifies it round-trips.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbl

CALL = sbl.ENTRY        # 0xFFF88800 -- where the PBL jumps and where Antler issues 31 01 0301
LOAD = sbl.ENTRY        # the block loads at the same RAM address


def crc16(data):
    """CRC-16/CCITT-FALSE -- the exact algorithm in Antler's common::crc16 (Crc.cpp)."""
    crc = 0xFFFF
    for b in data:
        x = ((crc >> 8) ^ b) & 0xFF
        x ^= x >> 4
        crc = ((crc << 8) ^ (x << 12) ^ (x << 5) ^ x) & 0xFFFF
    return crc


def _be(v, n):
    return bytes((v >> (8 * (n - 1 - i))) & 0xFF for i in range(n))


def build_vbf(code, load=LOAD, call=CALL,
              sw_part_number="CLEANROOM_RESTYLING_SBL_0001"):
    """Return the complete VBF file bytes wrapping `code` as a single SBL block."""
    header = (
        "vbf_version = 2.00;\n"
        "header {\n"
        '\tdescription = { "Clean-room Denso P3 restyling SBL",\n'
        '\t                "SH72543R SH-2A, entry 0x%08X, emulator-proven",\n'
        '\t                "test-only -- bench/car flash gated on the owner" };\n'
        '\tsw_part_number = "%s";\n'
        "\tsw_part_type = SBL;\n"
        "\tnetwork = CAN_HS;\n"
        "\tframe_format = CAN_STANDARD;\n"
        "\tecu_address = 0x7E0;\n"
        "\tcall = 0x%08X;\n"
        "}\n" % (call, sw_part_number, call)
    ).encode("ascii")
    body = _be(load, 4) + _be(len(code), 4) + bytes(code) + _be(crc16(code), 2)
    return header + body


def parse_vbf(blob):
    """Minimal round-trip parser: returns (header_fields, [(startAddr, data, crc), ...]).

    Mirrors Antler's VBFParser just enough to confirm the file we wrote is well-formed and its block
    CRCs verify: find the header's closing '}', read a few header fields, then walk the binary blocks.
    """
    # the header is `header { ... }` and may contain nested braces (description = { ... }),
    # so find the brace that matches `header {`, not merely the first '}'.
    open_i = blob.index(b"{", blob.index(b"header"))
    depth, i = 0, open_i
    while i < len(blob):
        c = blob[i]
        if c == 0x7B:
            depth += 1
        elif c == 0x7D:
            depth -= 1
            if depth == 0:
                break
        i += 1
    end = i + 1
    text = blob[:end].decode("ascii", "replace")
    fields = {}
    for key in ("vbf_version", "sw_part_type", "call", "ecu_address"):
        i = text.find(key)
        if i >= 0:
            rest = text[i + len(key):].split("=", 1)[1].split(";", 1)[0].strip()
            fields[key] = rest
    body = blob[end:].lstrip(b" \t\r\n")       # the parser post-skips whitespace before the body
    chunks, i = [], 0
    while len(body) - i >= 10:
        start = int.from_bytes(body[i:i + 4], "big"); i += 4
        length = int.from_bytes(body[i:i + 4], "big"); i += 4
        data = body[i:i + length]; i += length
        crc = int.from_bytes(body[i:i + 2], "big"); i += 2
        chunks.append((start, data, crc))
    return fields, chunks


def main():
    code, labels = sbl.build()
    blob = build_vbf(code)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "restyling_sbl.vbf")
    with open(out, "wb") as f:
        f.write(blob)
    fields, chunks = parse_vbf(blob)
    print("Wrote %s (%d bytes)" % (out, len(blob)))
    print("  header: %s" % fields)
    for start, data, crc in chunks:
        print("  block @ 0x%08X  %d bytes  crc=0x%04X  (recompute 0x%04X %s)"
              % (start, len(data), crc, crc16(data), "OK" if crc == crc16(data) else "MISMATCH"))
    print("  call = 0x%08X  (entry/_start = 0x%08X)" % (CALL, labels['_start']))
    return out


if __name__ == '__main__':
    main()
