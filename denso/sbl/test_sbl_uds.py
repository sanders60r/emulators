"""Drive a full UDS flash session through the SBL's uds_dispatch, on the real emulated SH-2A core,
and verify the emulated 2 MB code flash ends up holding exactly what we 'downloaded'.

Sequence (region 0 target, 1 KB at offset 0x10000):
  31 01 FF00 00010000 00000400   erase the 64 KB block spanning the target
  34 00 44   00010000 00000400   request download
  36 01 <256>  36 02 <256>  36 03 <256>  36 04 <256>   transfer 1 KB
  37                              transfer exit
  31 01 0304                      finalize
Then assert flash[0x10000:0x10400] == our data and the rest of the block is erased (0xFF)."""
import os, sys
os.environ['DENSO_HW'] = 'py'
os.environ['DENSO_FLASH_WRITE'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
DENSO = os.path.dirname(HERE)
sys.path.insert(0, DENSO); sys.path.insert(0, HERE)
import sblasm, sbl, sh7254

REQ  = 0xFFF8B000
RESP = 0xFFF8B800
DRV  = 0xFFF88700          # jsr trampoline (free RAM below the SBL entry)

TARGET = 0x10000
NBYTES = 1024
DATA = bytes((i * 7 + 0x11) & 0xFF for i in range(NBYTES))


def be4(v):
    return bytes([(v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF])


def main():
    import corecheck
    reason = corecheck.missing()         # clean SKIP on a clone without the native SH-2A core
    if reason:
        print('SKIP (%s)' % reason)
        return 0
    code, L = sbl.build()
    # Non-delayed halt loop (sett; bt): a `bra dhalt` leaves a delayed branch pending when run()
    # stops right after it, which corrupts the next call once we reset pc. sett;bt never does.
    drv = sblasm.asm("drv:\n jsr @r8\n nop\ndhalt:\n sett\n bt dhalt\n", DRV)
    DHALT = DRV + 4

    # Inert flash substrate only (the session erases/programs offset 0x10000 and checks it),
    # so a deterministic 2 MB buffer makes this firmware-free with identical coverage.
    img = bytes((i * 11 + 0x5A) & 0xFF for i in range(sh7254.FLASH_END))
    ch = sh7254.Chip(img, hw=False)
    bus = ch.bus

    def rput(addr, data): bus.ram[addr - sh7254.RAM0:addr - sh7254.RAM0 + len(data)] = data
    def rget(addr, n):    return bytes(bus.ram[addr - sh7254.RAM0:addr - sh7254.RAM0 + n])

    rput(sbl.ENTRY, code)
    rput(DRV, drv)

    def call(target, req_bytes):
        rput(REQ, req_bytes)
        rput(RESP, b'\x00' * 64)
        ch.cpu.r[4] = REQ
        ch.cpu.r[5] = len(req_bytes)
        ch.cpu.r[6] = RESP
        ch.cpu.r[8] = target
        ch.cpu.r[15] = sbl.STACK
        ch.cpu.sr = ch.cpu.sr | 0xF0
        ch.cpu.pc = DRV
        for _ in range(400):
            ch.cpu.run(300)
            if DHALT <= ch.cpu.pc <= DHALT + 2:
                break
        else:
            raise RuntimeError("dispatch did not return (pc=%08X)" % ch.cpu.pc)
        n = ch.cpu.r[0] & 0xFFFF
        return rget(RESP, n)

    D = L['uds_dispatch']
    results = []

    r = call(D, bytes([0x31, 0x01, 0xFF, 0x00]) + be4(TARGET) + be4(NBYTES))
    results.append(('31 01 FF00 erase', r.hex(), r == bytes([0x71, 0x01, 0xFF, 0x00, 0x00])))

    r = call(D, bytes([0x34, 0x00, 0x44]) + be4(TARGET) + be4(NBYTES))
    results.append(('34 RequestDownload', r.hex(), r == bytes([0x74, 0x20, 0x01, 0x02])))

    for seq in range(1, 5):
        chunk = DATA[(seq - 1) * 256: seq * 256]
        r = call(D, bytes([0x36, seq]) + chunk)
        results.append(('36 %02X TransferData' % seq, r.hex(), r == bytes([0x76, seq])))

    r = call(D, bytes([0x37]))
    results.append(('37 TransferExit', r.hex(), r == bytes([0x77])))

    r = call(D, bytes([0x31, 0x01, 0x03, 0x04]))
    results.append(('31 01 0304 finalize', r.hex(), r == bytes([0x71, 0x01, 0x03, 0x04, 0x00])))

    # TesterPresent + an unknown service, for the response paths
    r = call(D, bytes([0x3E, 0x00]))
    results.append(('3E TesterPresent', r.hex(), r == bytes([0x7E, 0x00])))
    r = call(D, bytes([0x22, 0xF1, 0x90]))
    results.append(('22 (unsupported)', r.hex(), r == bytes([0x7F, 0x22, 0x11])))

    programmed = bytes(bus.flash[TARGET:TARGET + NBYTES])
    tail = bus.flash[TARGET + NBYTES:0x20000]
    data_ok = programmed == DATA
    tail_ok = all(b == 0xFF for b in tail)

    print("UDS responses:")
    all_resp_ok = True
    for name, hx, ok in results:
        print("  %-22s -> %-12s %s" % (name, hx, "OK" if ok else "FAIL"))
        all_resp_ok = all_resp_ok and ok
    print("\nflash[0x%05X:0x%05X] == downloaded 1 KB : %s" % (TARGET, TARGET + NBYTES, data_ok))
    print("rest of 64 KB block erased (0xFF)        : %s" % tail_ok)
    print("FCU code_writes: %s" % (bus.fcu.code_writes,))

    ok = all_resp_ok and data_ok and tail_ok
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
