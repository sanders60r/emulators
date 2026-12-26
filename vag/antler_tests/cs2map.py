"""cs2map.py: what each register of the CS2 chip (0x480000) means to the 360101 firmware (found 1 Dec 2026).
    python cs2map.py <flash.bin> <eeprom.bin> <irom.bin> <cs2_keyon.bin> <ecu file .ecu>
Boots the IROM build with the car's key-on CS2 snapshot (CarDay11 cs2_a.bin), then changes one register (and each
bit of the switch byte 0x42) and lists the named variables that move. Result: see the emulators\vag README."""
import sys, os, re
H = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(H, '..', 'fastcore'), H]
from emu_kline_fast import FastECU
fl, ee, ir, cs2, ecu = [open(p, 'rb').read() if i < 4 else p for i, p in enumerate(sys.argv[1:6])]
V = []
for l in open(ecu, encoding='latin-1'):
    p = [x.strip() for x in re.split(r',(?![^{]*})', l.strip())]
    if len(p) >= 10 and p[2].startswith('0x'):
        try: V.append(dict(n=p[0], a=int(p[2], 16), sz=int(p[3]), mask=int(p[4], 16), sg=int(p[6]), f=float(p[8]), o=-float(p[9])))
        except ValueError: pass
def off(a): return a - 0x380000 if 0x380000 <= a < 0x388000 else 0x8000 + a - 0xE000 if 0xE000 <= a < 0xE800 else 0x8800 + a - 0xF600 if 0xF600 <= a < 0xFE00 else None
def val(d, v):
    o = off(v['a'])
    if o is None: return None
    x = int.from_bytes(d[o:o + v['sz']], 'little', signed=bool(v['sg']))
    return (1 if x & v['mask'] else 0) if v['mask'] else x * v['f'] + v['o']
ADC = {0: 0, 1: 155, 3: 868, 4: 480, 6: 306, 8: 147, 9: 74, 5: 664, 10: 566, 14: 537, 13: 920}   # tester 7555, engine off
def run(mod):
    b = bytearray(cs2[:256]); [b.__setitem__(k, v) for k, v in mod.items()]
    e = FastECU(fl, ee, irom=ir, cs2=bytes(b), boot_ms=10)
    for ch, raw in ADC.items(): e.L.cpu_set_adc(e.h, ch, raw)
    e.run_until(4); return e.ram() + bytes(e.e.cpu.iram[0xE000:0xE800]) + bytes(e.e.cpu.iram[0xF600:0xFE00])
base = run({}); bv = [val(base, v) for v in V]
def show(label, mod):
    d = run(mod); ch = ['%s %g->%g' % (v['n'], bv[i], val(d, v)) for i, v in enumerate(V) if val(d, v) != bv[i] and v['n'] not in ('B_bxf7',) and not v['n'].startswith(('ctr', 'perf', 'tmotrvmx', 'tolc'))]
    print('%-24s %s' % (label, ' '.join(ch[:8])))
for reg in (0x06, 0x08, 0x0C, 0x0E, 0x10, 0x12, 0x16, 0x18, 0x1A, 0x1E, 0x20, 0x22, 0x48, 0x5A):
    show('reg %02X %02X->%02X' % (reg, cs2[reg], (cs2[reg] + 0x60) & 0xFF), {reg: (cs2[reg] + 0x60) & 0xFF})
for bit in range(8):
    show('reg 42 bit %d (car %d)' % (bit, cs2[0x42] >> bit & 1), {0x42: cs2[0x42] ^ (1 << bit)})
