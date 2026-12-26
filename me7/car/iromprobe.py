"""iromprobe.py: force-read the C167 internal ROM on a Volvo P2 ME7 through the bootloader (emulator, 2 Dec 2026).

The running application locks SYSCON with EINIT, so ROMEN can't be switched on there. The bootloader path
(application reset -> PBL -> SBL in RAM) is checked here for EINIT. If it never runs EINIT, a small probe in RAM can:
  interrupts off, SYSCON.ROMEN on, copy 0x0000-0x7FFF (now the internal ROM, if any) to RAM 0x310000,
  ROMEN off, DPPs back, interrupts on, jump into Antler's SBL at 0x31C000,
and the copy is read with the SBL's BC <addr32>. Nothing is erased or written in flash.

    python car/iromprobe.py <flash.bin> [--rom irom.bin | --norom FF]
"""
import sys, os, argparse, ctypes
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from tester import Tester

ECM = 0x7A
SBL_AT, PROBE_AT, BUF = 0x31C000, 0x31E000, 0x310000

L1 = bytes.fromhex('98 42 B8 43 08 32 46 F2 00 80 3D FA')     # MOV R4,[R2+] / MOV [R3],R4 / ADD R3,#2 / CMP R2,#8000 / JMPR NE
PROBE = bytes.fromhex(
    'BE 88'            # BCLR IEN
    'A7 58 A7 A7'      # SRVWDT
    'F2 F8 02 FE'      # MOV R8, DPP1
    'F2 F9 04 FE'      # MOV R9, DPP2
    '76 89 00 04'      # OR SYSCON, #0400   (ROMEN on)
    'E6 01 00 00'      # MOV DPP1, #0      source 0x0000-0x3FFF through 0x4000
    'E6 02 C4 00'      # MOV DPP2, #0C4    destination 0x310000 through 0x8000
    'E6 F2 00 40 E6 F3 00 80') + L1 + bytes.fromhex(
    'A7 58 A7 A7'
    'E6 01 01 00'      # MOV DPP1, #1      source 0x4000-0x7FFF
    'E6 02 C5 00'      # MOV DPP2, #0C5    destination 0x314000
    'E6 F2 00 40 E6 F3 00 80') + L1 + bytes.fromhex(
    '66 89 FF FB'      # AND SYSCON, #FBFF  (ROMEN off)
    'F6 F8 02 FE'      # MOV DPP1, R8
    'F6 F9 04 FE'      # MOV DPP2, R9
    'BF 88'            # BSET IEN
    'FA 31 00 C0')     # JMPS 31:C000  (Antler's SBL)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('bin')
    ap.add_argument('--rom'); ap.add_argument('--norom', default=None)
    ap.add_argument('--sbl', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'p2_me7_sbl.bin'))
    ap.add_argument('--bc', type=int, default=24, help='BC reads to check through the SBL')
    a = ap.parse_args()
    f = open(a.bin, 'rb').read()
    c = Car(f); e = c.e; L, h = e.cpu.L, e.cpu.h
    L.cpu_set_irom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    L.cpu_einit.argtypes = [ctypes.c_void_p]; L.cpu_einit.restype = ctypes.c_int
    if a.rom:
        rom = open(a.rom, 'rb').read()[:0x8000]; L.cpu_set_irom(None, rom, 2); label = 'ROM = ' + os.path.basename(a.rom)
    elif a.norom:
        rom = bytes([int(a.norom, 16)]) * 0x8000; L.cpu_set_irom(None, rom, 2); label = 'no ROM, reads %s' % a.norom
    else:
        rom = None; label = 'no ROM model (segment 0 is the flash)'
    print('chip:', label)
    print('disassembly of the probe:'); print(e.dis(0, 0) if False else '', end='')
    e.flash_commands(True); c.run(40_000_000)
    print('application: EINIT done =', L.cpu_einit(h), ' SYSCON %04X' % e.cpu.phys_read16(0xFF12))
    t = Tester(c, log=lambda *x: None)
    t.fall_asleep()
    pbl = t.start_pbl() is not None
    print('PBL answered C6:', pbl, ' EINIT done since the reset =', L.cpu_einit(h), ' SYSCON %04X' % e.cpu.phys_read16(0xFF12),
          ' pc %06X' % e.cpu.code_phys())
    sbl = open(a.sbl, 'rb').read()
    print('load SBL:', t.load_sbl(sbl, SBL_AT) or 'OK')
    print('load probe (%d bytes):' % len(PROBE), t.load_sbl(PROBE, PROBE_AT) or 'OK')
    flash_before = e.flash_image()
    print('start probe:', t.start_sbl(PROBE_AT) or 'OK')
    for _ in range(2000): t.tick()
    print('after probe: EINIT =', L.cpu_einit(h), ' SYSCON %04X' % e.cpu.phys_read16(0xFF12), ' pc %06X' % e.cpu.code_phys())
    buf = bytes(e.cpu.phys_read8(BUF + k) for k in range(0x8000))
    ref = rom if rom else f[:0x8000]
    print('RAM copy = %s: %s' % ('the ROM' if rom else 'flash 0x0000-0x7FFF', buf == ref),
          ' (flash boot sector equal: %s)' % (buf == f[:0x8000]))
    # the SBL is alive and BC reads the copy
    def bc(x):
        t.answers(); t.send([ECM, 0xBC, x >> 24 & 0xFF, x >> 16 & 0xFF, x >> 8 & 0xFF, x & 0xFF])
        t0 = e.states
        while e.states - t0 < 0.05 * e.clock_hz():
            t.tick()
            for _, i, d in t.answers():
                if i in (0x00000021, 0x01200021): return bytes(d)
        return None
    good = 0; first = None
    for k in range(a.bc):
        x = BUF + (k * 0x8000 // a.bc & ~1)
        d = bc(x)
        if first is None: first = (x, d)
        if d is not None and d[2:8] == buf[x - BUF:x - BUF + 6]: good += 1
    print('SBL BC reads matching the copy: %d of %d   (example BC %06X -> %s)' % (good, a.bc, first[0], first[1].hex(' ') if first[1] else 'no answer'))
    print('flash unchanged by the probe:', e.flash_image() == flash_before, ' erases/programs:', e.flash_stats())


if __name__ == '__main__':
    main()
