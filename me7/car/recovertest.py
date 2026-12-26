"""Cold power-on recovery: can the ECU's loader (PBL) be caught at ignition-on, over CAN,
without the engine software helping? Scenarios on 50GPHJ:
  A  healthy software, key on: FF 86 from the first instant, then C0
  B  application erased (0x8000 up all FF), as after an erase that was cut short
  C  application half written (erase done, write stopped at 0x40000)
  D  software that resets itself (05M66-style: monitoring checksum wrong) - we fake it by a
     bad byte in the code area the monitoring check covers? (not done: needs the real file)
Each: start PBL (C0 -> C6), load + start the SBL, erase, write the stock file, wake up, and
check the stock software runs."""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from tester import Tester
from flashtest import blocks, SBL_DEFAULT

import addrs as _addrs
_for_flash = _addrs.for_flash
GOOD = None
def cold_catch(flash, log, spam_ms=2000, first_c0=False, late_ms=0):
    # the bench's addresses come from the intact file (an erased image has no code to find them in)
    _addrs.for_flash = lambda f, log=None: _for_flash(GOOD)
    import carsim as _cs; _cs.addrs.for_flash = _addrs.for_flash
    c = Car(flash); e = c.e; e.flash_commands(True)
    t = Tester(c, log=lambda *a: None)
    t.quiet = True
    hz = e.clock_hz(); per = 5e-3 * hz; nxt = late_ms / 1000 * hz; t_end = (spam_ms + late_ms) / 1000 * hz
    first_pbl = None
    while e.states < t_end:
        if e.states >= nxt:
            t.send([0xFF, 0x86]); nxt += per
            if first_c0: t.send([0x7A, 0xC0])
        t.tick()
        if first_pbl is None and e.cpu.code_phys() < 0x8000 and e.states > 0.001 * hz:
            first_pbl = e.states / hz * 1000
    t.answers()
    pc = e.cpu.code_phys()
    return c, t, pc, first_pbl

def recover(name, flash_in_ecu, good, sbl, log=print):
    w = time.time()
    c, t, pc, first = cold_catch(flash_in_ecu, log, late_ms=300 if name.startswith('E') else 0)
    e = c.e
    res = ['%s: after 2 s of FF 86 from key-on, pc %05X (%s)' % (name, pc, 'in the loader' if pc < 0x8000 else 'in the application')]
    d = t.start_pbl()
    res.append('  C0 -> %s' % ('C6' if d else 'no answer'))
    if not d: return res, False
    for label, err in (('load SBL', t.load_sbl(sbl, 0x31C000)), ('start SBL', t.start_sbl(0x31C000)), ('erase', t.erase(0x8000))):
        res.append('  %s: %s' % (label, err or 'OK'))
        if err: return res, False
    for a, b in blocks(len(good)):
        err = t.write_chunk(good[a:b], a); res.append('  write %06X-%06X: %s' % (a, b - 1, err or 'OK'))
        if err: return res, False
    img = e.flash_image()[:len(good)]
    bad = sum(1 for a, b in blocks(len(good)) for k in range(a, b) if img[k] != good[k])
    res.append('  flash = file: %s' % ('yes' if not bad else '%d bytes differ' % bad))
    f0 = len(c.bus.tx); n0 = len(e.srst_reasons())
    t.wake_up(); t_end = e.states + 1.5 * e.clock_hz()
    while e.states < t_end: t.tick()
    app = sum(1 for tt, i, dd in c.bus.tx[f0:] if i == 0x0062401E)
    pc = e.cpu.code_phys(); resets = e.srst_reasons()[n0 + 1:]
    okrun = app > 50 and pc >= 0x8000 and not resets
    res.append('  wake-up: app frames %d, pc %05X, resets after %d -> %s' % (app, pc, len(resets), 'RUNS' if okrun else 'NOT RUNNING'))
    res.append('  (%.0f s wall)' % (time.time() - w))
    return res, okrun and not bad

if __name__ == '__main__':
    good = open(sys.argv[1], 'rb').read(); GOOD = good
    sbl = open(SBL_DEFAULT, 'rb').read()
    which = sys.argv[2] if len(sys.argv) > 2 else 'ABC'
    cases = {}
    if 'A' in which: cases['A healthy'] = good
    if 'B' in which: cases['B app erased'] = good[:0x8000] + b'\xff' * (len(good) - 0x8000)
    if 'C' in which:
        half = bytearray(b'\xff' * len(good)); half[:0x8000] = good[:0x8000]; half[0x8000:0xE000] = good[0x8000:0xE000]
        half[0xE000:0x10000] = good[0xE000:0x10000]; half[0x10000:0x40000] = good[0x10000:0x40000]
        cases['C half written'] = bytes(half)
    if 'D' in which:
        hang = bytearray(good); hang[0x8200:0x8202] = b'\x0d\xff'   # JMPR cc_UC, $ : loops forever at the software's entry
        cases['D hangs at start'] = bytes(hang)
    if 'E' in which:   # the same, but nothing is sent until 300 ms after key-on (too late for the window)
        hang = bytearray(good); hang[0x8200:0x8202] = b'\x0d\xff'
        cases['E hangs, late start'] = bytes(hang)
    for k, img in cases.items():
        r, ok = recover(k, img, good, sbl)
        print('\n'.join(r)); print('  =>', 'RECOVERED' if ok else 'FAILED'); sys.stdout.flush()
