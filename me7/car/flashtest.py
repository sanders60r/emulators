"""Flash a bin into the emulated ECM the way Antler does, over the virtual CAN bus, and check
the result. Uses the ECU's own primary bootloader (PBL, in the flash image) and Antler's
secondary bootloader (SBL) for P2 ME7, so the whole path runs real code on both sides.

    python car/flashtest.py NEW.bin [--from RUNNING.bin] [--sbl p2_me7_sbl.bin] [--out flashed.bin]

Steps (Antler: D2ProtocolCommonSteps.cpp, Antler/src/main.cpp write plan for ME7):
  1. the ECU runs RUNNING.bin (default: the catalog stock file of the same software)
  2. fall asleep: FF 86 every 5 ms for 2 s. The application (engine stopped) clears 0x303EFE and
     resets; the PBL (0x0000-0x7FFF) sees the next FF 86 and stays (handler 0x834 opens its command set)
  3. 7A C0 -> C6                      start PBL
  4. 9C 0031C000, 6260 bytes, 9C, B4 -> B1 <sum>, 9C, A0 -> A0    load and start the SBL in RAM
  5. 9C 00008000, F8 -> F9 00        erase: the SBL erases every page from 0x8000 to the end
  6. 0x8000-0xDFFF and 0x10000-end   written, each checked by the SBL (B4 -> B1)
  7. FF C8                           wake-up: the SBL resets, the PBL hands over, the new software runs
The file is written as it is: Antler corrects the checksum tables first (run readcheck.py on it).
"""
import sys, os, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from carsim import *
from tester import Tester, d2_checksum

HERE = os.path.dirname(os.path.abspath(__file__))
SBL_DEFAULT = os.path.join(HERE, 'p2_me7_sbl.bin')
BLOCKS_1MB = ((0x8000, 0xE000), (0x10000, 0x100000))


def blocks(n):
    return [(a, min(b, n)) for a, b in BLOCKS_1MB if a < n]


def flash(new, running, sbl, log=print):
    rep = []; ok = True
    def step(name, err, t0):
        nonlocal ok
        rep.append((name, 'OK' if not err else 'FAIL: ' + err, time.time() - t0)); log('%-28s %s' % (name, 'OK' if not err else 'FAIL: ' + err))
        if err: ok = False
        return not err
    c = Car(running); e = c.e; e.flash_commands(True)
    c.run(40_000_000)                                    # key on, engine stopped
    t = Tester(c, log=log)
    w = time.time(); t.fall_asleep()
    step('fall asleep (FF 86, 2 s)', None if e.cpu.code_phys() < 0x8000 else 'the ECU is not in its bootloader (pc %05X)' % e.cpu.code_phys(), w)
    w = time.time(); d = t.start_pbl()
    if not step('start PBL (C0 -> C6)', None if d else 'no C6 answer', w): return rep, None, c
    w = time.time()
    if not step('load SBL %d bytes at 0x31C000' % len(sbl), t.load_sbl(sbl, 0x31C000), w): return rep, None, c
    w = time.time()
    if not step('start SBL (A0)', t.start_sbl(0x31C000), w): return rep, None, c
    w = time.time()
    if not step('erase from 0x8000 (F8)', t.erase(0x8000), w): return rep, None, c
    for a, b in blocks(len(new)):
        w = time.time()
        if not step('write 0x%06X-0x%06X' % (a, b - 1), t.write_chunk(new[a:b], a), w): return rep, None, c
    img = e.flash_image()[:len(new)]
    bad = [k for a, b in blocks(len(new)) for k in range(a, b) if img[k] != new[k]]
    w = time.time()
    step('flash = file in written areas', None if not bad else '%d bytes differ, first 0x%06X' % (len(bad), bad[0]), w)
    step('boot sector untouched', None if img[:0x8000] == running[:0x8000] else 'changed', w)
    w = time.time(); n0 = len(t.resets); f0 = len(c.bus.tx)
    t.wake_up()
    t_end = e.states + 1.5 * e.clock_hz()
    while e.states < t_end: t.tick()
    # the application's own frames: any ID it sent before the flash other than D2 answers
    # (0x0062401E on the 2005+ and N3T builds; the 20K*/20FEMH set uses other IDs)
    own = {i for tt, i, dd in c.bus.tx[:f0] if i not in (0x00000021, 0x01200021)} or {0x0062401E}
    app = sum(1 for tt, i, dd in c.bus.tx[f0:] if i in own)
    resets = [(a, r) for a, r, _ in e.srst_reasons()][n0 + 1:]   # the first one is the SBL's own reset
    pc = e.cpu.code_phys()
    step('wake-up: new software runs', None if app > 50 and 0x8000 <= pc < 0x100000 and not resets
         else 'app frames %d, pc %05X, resets after boot %s' % (app, pc, ['%05X' % a for a, _ in resets[:3]]), w)
    return rep, img, c


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bin'); ap.add_argument('--from', dest='running'); ap.add_argument('--sbl', default=SBL_DEFAULT)
    ap.add_argument('--out')
    a = ap.parse_args()
    new = open(a.bin, 'rb').read()
    running = open(a.running, 'rb').read() if a.running else open(catalog.B('50GPHJ'), 'rb').read()
    sbl = open(a.sbl, 'rb').read()
    t0 = time.time()
    rep, img, c = flash(new, running, sbl)
    print('%s in %.0f s (ECU time %.1f s)' % ('FLASH OK' if all(r[1] == 'OK' for r in rep) else 'FLASH FAILED',
                                             time.time() - t0, c.e.states / c.e.clock_hz()))
    if a.out and img: open(a.out, 'wb').write(img)
