"""End-to-end flash-write regression test for the VAG ME7.5 core.

Drives the real AMD 29F800B command machine in the C167 core (the same FSM the
firmware uses to reflash itself) through the public write API and proves:

  * sector erase sets the sector to 0xFF and is counted,
  * program writes a known pattern byte-exact with no bit errors,
  * program can only clear bits (1->0): raising a bit without erasing first is
    reported as a program bit-error, as a real flash chip does,
  * the boot block and the rest of the image are left untouched,
  * with the command machine disabled, writes to flash are ignored (protection).

Needs a firmware image from the archive; SKIPs cleanly when none is present.

    python tests/test_flash_write.py [sw]
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_VAG = os.path.dirname(_HERE)
for p in (os.path.join(_VAG, 'fastcore'), os.path.join(_VAG, 'car')):
    if p not in sys.path:
        sys.path.insert(0, p)

import me75fast
from vagcar import find_bin

FB = 0x800000           # ME7.5 flash base
AAA, A54 = FB + 0xAAA, FB + 0x554   # AMD 29F800B command addresses (word mode)
SEC = 0x40000           # a 64 KB sector well clear of the boot block
PATTERN = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x12, 0x34, 0x56, 0x78])


def main():
    sw = sys.argv[1] if len(sys.argv) > 1 else '1037360101'
    fp = find_bin(sw)
    if not fp:
        print('SKIP (no firmware image) for %s' % sw)
        return 0
    flash = open(fp, 'rb').read()
    m = me75fast.ME75(flash)
    e = m.e
    img0 = bytes(e.flash_image())
    tgt = FB + SEC

    def w(a, v):
        e.cpu.phys_write8(a, v)

    def cmd(seq):
        for a, v in seq:
            w(a, v)

    checks = []

    def check(name, ok):
        checks.append(ok)
        print('  %-42s %s' % (name, 'OK' if ok else 'FAIL'))

    e.flash_commands(True)

    # 1) sector erase
    cmd([(AAA, 0xAA), (A54, 0x55), (AAA, 0x80), (AAA, 0xAA), (A54, 0x55), (tgt, 0x30)])
    img = bytes(e.flash_image())
    st = e.flash_stats()
    check('sector erased to 0xFF', all(b == 0xFF for b in img[SEC:SEC + 0x10000]))
    check('erase counted (window 0x%X:+0x10000)' % SEC,
          st['erases'] >= 1 and (SEC, 0x10000) in st['erased'])

    # 2) program a known pattern, full unlock per byte
    for i, bv in enumerate(PATTERN):
        cmd([(AAA, 0xAA), (A54, 0x55), (AAA, 0xA0), (tgt + 0x10 + i, bv)])
    img = bytes(e.flash_image())
    st = e.flash_stats()
    check('pattern programmed byte-exact', img[SEC + 0x10:SEC + 0x10 + len(PATTERN)] == PATTERN)
    check('program count >= pattern length, no bit errors',
          st['programmed'] >= len(PATTERN) and st['program_bit_errors'] == 0)

    # 3) a flash cell can only be cleared: raising a bit without an erase must fault
    errs_before = e.flash_stats()['program_bit_errors']
    cmd([(AAA, 0xAA), (A54, 0x55), (AAA, 0xA0), (tgt + 0x10, 0xFF)])   # try to set bits back to 1
    check('raising a bit without erase is a program bit-error',
          e.flash_stats()['program_bit_errors'] > errs_before)

    # 4) nothing outside the erased sector moved
    check('boot block (0..0x4000) untouched', img[:0x4000] == img0[:0x4000])
    check('flash outside the erased sector unchanged',
          img[:SEC] == img0[:SEC] and img[SEC + 0x10000:] == img0[SEC + 0x10000:])

    # 5) protection: with the command machine off, writes to flash are ignored
    e.flash_commands(False)
    a = tgt + 0x20
    before = e.cpu.phys_read8(a)
    w(a, before ^ 0xFF)
    check('write ignored when command machine disabled', e.cpu.phys_read8(a) == before)

    ok = all(checks)
    print('\nRESULT:', 'PASS' if ok else 'FAIL')
    if ok:
        print('PASS: VAG flash program/erase is byte-exact (%s)' % sw)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
