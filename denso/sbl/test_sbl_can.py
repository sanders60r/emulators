"""Drive a full UDS flash session through the SBL over REAL CAN frames -- the SBL's own main loop
(ISO-15765 reassembly -> uds_dispatch -> single-frame reply), on the emulated SH-2A core with the
RCAN peripheral ticking.  This is the end-to-end proof that the transport works, not just the
dispatcher: nothing here calls uds_dispatch directly; every request goes in as 11-bit CAN frames on
0x7E0 and every response comes back out on 0x7E8, exactly as a J2534 tester would see it.

We stage the SBL at 0xFFF88800 and pre-configure the two mailboxes the 13A200 PBL leaves operational
at handoff -- MB0 receiving 0x7E0, MB2 transmitting 0x7E8, channel A out of reset -- then set pc to
_start and let the chip run.  The harness plays tester: it sends a first frame, waits for the SBL's
flow-control (30 00 00) before sending consecutive frames (the RCAN tick drains RX before TX, so
queueing CFs early would wedge the FC), and reassembles the reply.

Sequence (region 0 target, 1 KB at 0x10000), same as the direct-dispatch test but over the wire:
  31 01 FF00 <addr><len>   erase      34 00 44 <addr><len>   download
  36 01..04 <256 each>     transfer   37   exit              31 01 0304   finalize
Then assert flash[0x10000:0x10400] == what we sent and the rest of the 64 KB block is 0xFF."""
import os, sys
os.environ['DENSO_HW'] = 'py'
os.environ['DENSO_FLASH_WRITE'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
DENSO = os.path.dirname(HERE)
sys.path.insert(0, DENSO); sys.path.insert(0, HERE)
import sbl, sh7254

REQ_ID = 0x7E0
RESP_ID = 0x7E8
TARGET = 0x10000
NBYTES = 1024
DATA = bytes((i * 7 + 0x11) & 0xFF for i in range(NBYTES))


def be4(v):
    return bytes([(v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


def isotp_frames(data):
    """Segment a UDS message into 8-byte CAN payloads (SF, or FF + CFs)."""
    data = bytes(data)
    if len(data) <= 7:
        return [bytes([len(data)]) + data.ljust(7, b'\0')]
    frames = [bytes([0x10 | (len(data) >> 8), len(data) & 0xFF]) + data[:6]]
    rest, sn, i = data[6:], 1, 0
    while i < len(rest):
        chunk = rest[i:i + 7]
        frames.append((bytes([0x20 | (sn & 0xF)]) + chunk).ljust(8, b'\0'))
        i += 7; sn = (sn + 1) & 0xF
    return frames


def run_flash_session(code, load=None):
    """Stage `code` as the SBL at `load` (default its entry), simulate the PBL handoff, and drive the
    full erase/download/transfer/exit/finalize session as real CAN frames.  Returns
    (results, data_ok, tail_ok, code_writes).  Shared by this test and the VBF round-trip test."""
    if load is None:
        load = sbl.ENTRY
    # Inert flash substrate only (the CAN session erases/programs offset 0x10000 and checks it),
    # so a deterministic 2 MB buffer makes this (and the VBF test that reuses it) firmware-free.
    img = bytes((i * 11 + 0x5A) & 0xFF for i in range(sh7254.FLASH_END))
    ch = sh7254.Chip(img, hw=False)
    bus = ch.bus

    # stage the SBL in RAM at its entry
    off = load - sh7254.RAM0
    bus.ram[off:off + len(code)] = code

    # simulate the PBL handoff: channel A operational, MB0 RX 0x7E0, MB2 TX 0x7E8
    bus.rcan.mcr[0] = 0                                   # out of reset/halt/sleep
    m = bus.rcan.mem[0]
    def put16(o, v): m[o] = (v >> 8) & 0xFF; m[o + 1] = v & 0xFF
    put16(0x100, (REQ_ID & 0x7FF) << 2)                  # MB0 CONTROL0: STDID 0x7E0
    m[0x110] = 0x02                                       # MB0 CONTROL1 high byte: MBC = 2 (receive)
    put16(0x140, (RESP_ID & 0x7FF) << 2)                 # MB2 CONTROL0: STDID 0x7E8
    m[0x150] = 0x01                                       # MB2 CONTROL1 high byte: MBC = 1 (transmit)
    # LAFM (mailbox +4) left 0 -> exact ID match

    # enter the SBL main loop
    ch.cpu.pc = load
    ch.cpu.r[15] = sbl.STACK
    ch.cpu.sr = ch.cpu.sr | 0xF0

    def drain_tx():
        out = list(bus.rcan.tx[0]); bus.rcan.tx[0].clear(); return out

    def run_until(pred, label, max_iters=800, chunk=20000):
        collected = []
        for _ in range(max_iters):
            ch.run(chunk)
            collected += drain_tx()
            if pred(collected):
                return collected
        raise RuntimeError("timeout waiting for %s (pc=%08X, tx so far=%s)"
                           % (label, ch.cpu.pc, [(hex(i), d.hex()) for i, _, d in collected]))

    def request(data):
        frames = isotp_frames(data)
        bus.rcan.rx[0].append((REQ_ID, 0, frames[0]))
        collected = []
        if len(frames) > 1:
            # a real tester holds CFs until the ECU's flow control arrives
            collected = run_until(lambda c: any((d[0] & 0xF0) == 0x30 for _, _, d in c), "flow control")
            for f in frames[1:]:
                bus.rcan.rx[0].append((REQ_ID, 0, f))

        def got(c):
            return any(i == RESP_ID and (d[0] & 0xF0) == 0x00 for i, _, d in c)
        collected += run_until(got, "response")
        for ident, _, d in collected:
            if ident == RESP_ID and (d[0] & 0xF0) == 0x00:
                return bytes(d[1:1 + (d[0] & 0xF)])
        return None

    results = []

    r = request(bytes([0x31, 0x01, 0xFF, 0x00]) + be4(TARGET) + be4(NBYTES))
    results.append(('31 01 FF00 erase', r.hex(), r == bytes([0x71, 0x01, 0xFF, 0x00, 0x00])))

    r = request(bytes([0x34, 0x00, 0x44]) + be4(TARGET) + be4(NBYTES))
    results.append(('34 RequestDownload', r.hex(), r == bytes([0x74, 0x20, 0x01, 0x02])))

    for seq in range(1, 5):
        chunk = DATA[(seq - 1) * 256: seq * 256]
        r = request(bytes([0x36, seq]) + chunk)
        results.append(('36 %02X TransferData' % seq, r.hex(), r == bytes([0x76, seq])))

    r = request(bytes([0x37]))
    results.append(('37 TransferExit', r.hex(), r == bytes([0x77])))

    r = request(bytes([0x31, 0x01, 0x03, 0x04]))
    results.append(('31 01 0304 finalize', r.hex(), r == bytes([0x71, 0x01, 0x03, 0x04, 0x00])))

    r = request(bytes([0x3E, 0x00]))
    results.append(('3E TesterPresent', r.hex(), r == bytes([0x7E, 0x00])))

    r = request(bytes([0x22, 0xF1, 0x90]))
    results.append(('22 (unsupported)', r.hex(), r == bytes([0x7F, 0x22, 0x11])))

    programmed = bytes(bus.flash[TARGET:TARGET + NBYTES])
    tail = bus.flash[TARGET + NBYTES:0x20000]
    data_ok = programmed == DATA
    tail_ok = all(b == 0xFF for b in tail)
    return results, data_ok, tail_ok, list(bus.fcu.code_writes)


def main():
    import corecheck
    reason = corecheck.missing()         # clean SKIP on a clone without the native SH-2A core
    if reason:
        print('SKIP (%s)' % reason)
        return 0
    code, _ = sbl.build()
    results, data_ok, tail_ok, code_writes = run_flash_session(code)

    print("UDS over RCAN / ISO-15765 (request 0x7E0 -> response 0x7E8):")
    all_resp_ok = True
    for name, hx, ok in results:
        print("  %-22s -> %-12s %s" % (name, hx, "OK" if ok else "FAIL"))
        all_resp_ok = all_resp_ok and ok
    print("\nflash[0x%05X:0x%05X] == 1 KB sent over CAN : %s" % (TARGET, TARGET + NBYTES, data_ok))
    print("rest of 64 KB block erased (0xFF)          : %s" % tail_ok)
    print("FCU code_writes: %s" % (code_writes,))

    ok = all_resp_ok and data_ok and tail_ok
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
