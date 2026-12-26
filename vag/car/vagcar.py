"""Generic VAG / Audi ME7.5 engine bench, driven by the per-ECU `registry.py`.

One driver for every VAG ME7.5 variant: pick an ECU by its software number, the
registry supplies the curated RAM channel map and the family hardware wiring
(crank/cam capture channels, CPU clock, sensor ADC channels + idle recipe), and
this boots the stock firmware and runs the engine model to idle -- the same path
proven on the Audi 1.8T 360101 (see carsim_360101.py), now generalised.

Firmware bins are NOT shipped. They are resolved from the external archive
(env VAG_ARCHIVE, default D:\\Foundation\\ECU_File_Archive\\Flash Bins\\VAG ME7)
by matching the software number; set VAG_<sw>_BIN to point one explicitly.

The C167 internal ROM and the tester EEPROM (fw360101) are shared across the ME7.5
hardware; V6/V8 families are marked provisional in the registry until their wiring
is confirmed by the boot/idle discovery tests. No immobiliser defeat: injection
runs because the tester EEPROM satisfies the ECU, exactly as on the Volvo bench.
"""
import os
import sys
import glob

_HERE = os.path.dirname(os.path.abspath(__file__))
_VAG = os.path.dirname(_HERE)
_FOUNDATION = os.path.dirname(os.path.dirname(_VAG))


def _ensure_paths():
    for p in (os.path.join(_VAG, 'fastcore'), os.path.join(_VAG, 'tests'), _HERE):
        if p not in sys.path:
            sys.path.insert(0, p)
    cands = []
    if os.environ.get('VAG_ME7SUITE'):
        cands.append(os.environ['VAG_ME7SUITE'])
    cands += [os.path.join(_FOUNDATION, 'VAGtools', 'tools'), os.path.join(_VAG, 'tools')]
    for c in cands:
        if os.path.isdir(os.path.join(c, 'me7suite')) and c not in sys.path:
            sys.path.insert(0, c)
            break


_ensure_paths()
import registry


def _archive_root():
    return os.environ.get('VAG_ARCHIVE',
                          os.path.join(_FOUNDATION, 'ECU_File_Archive', 'Flash Bins', 'VAG ME7'))


def find_bin(sw, part=None):
    """Locate a firmware image for software number `sw` (e.g. '1037360101' or '360101')."""
    env = os.environ.get('VAG_%s_BIN' % sw.replace('1037', ''))
    if env and os.path.exists(env):
        return env
    short = sw.replace('1037', '')
    root = _archive_root()
    hits = []
    for ext in ('*.bin', '*.ori', '*.ORI', '*.BIN'):
        hits += glob.glob(os.path.join(root, '**', ext), recursive=True)
    hits = [h for h in hits if short in h]
    if part:
        pref = [h for h in hits if part in os.path.basename(h)] or \
               [h for h in hits if part in h]
        hits = pref or hits
    # prefer a plausibly full 1 MB image
    hits.sort(key=lambda h: (abs(os.path.getsize(h) - (1 << 20)), len(h)))
    return hits[0] if hits else None


def _s(v, size, signed):
    if not signed:
        return v
    if size == 2:
        return v - 65536 if v > 32767 else v
    return v - 256 if v > 127 else v


def drivable():
    """software numbers in the registry that have a firmware image available."""
    out = []
    for sw, e in registry.ECUS.items():
        if find_bin(sw, e['part']):
            out.append(sw)
    return out


class VagCar:
    PORT = 'P2'
    TEETH, MISSING = 60, 2

    def __init__(self, sw, flash=None, irom=None, boot_ms=1500):
        if sw not in registry.ECUS:
            raise KeyError('unknown ECU software %r (have %s)' % (sw, list(registry.ECUS)))
        self.sw = sw
        self.ecu_cfg = registry.ECUS[sw]
        self.part = self.ecu_cfg['part']
        self.fam = registry.FAMILIES[self.ecu_cfg['family']]
        self.chans = self.ecu_cfg['chans']
        self.flagmap = self.ecu_cfg['flags']
        import emu_kline_fast as K
        if flash is None:
            fp = find_bin(sw, self.part)
            if not fp:
                raise FileNotFoundError('no firmware image for %s %s' % (self.part, sw))
            flash = open(fp, 'rb').read()
        elif isinstance(flash, str):
            flash = open(flash, 'rb').read()
        if irom is None:
            irp = os.path.join(_VAG, 'antler_tests', 'irom_7555_360101.bin')
            irom = open(irp, 'rb').read() if os.path.exists(irp) else None
        elif isinstance(irom, str):
            irom = open(irom, 'rb').read()
        self.ecu = K.FastECU(flash, boot_ms=boot_ms, irom=irom)
        self.e = self.ecu.e

    # inputs ---------------------------------------------------------------
    def set_adc(self, maf=None, thr=None, o2=None, cool=None):
        s = self.fam['sensors']
        for key, v in (('maf', maf), ('thr', thr), ('o2', o2), ('cool', cool)):
            if v is not None and key in s:
                self.e.adc(s[key], int(v))

    def idle_sensors(self):
        self.set_adc(**self.fam['idle'])

    def crank(self, rpm):
        cc = self.fam['crank_cc']
        self.e.crank(rpm, cc=(cc,), port=self.PORT, bits=(cc,),
                     teeth=self.TEETH, missing=self.MISSING, fcpu=self.fam['clock'])

    def cam(self):
        cc = self.fam['cam_cc']
        if cc is None:
            return
        self.e.cam2(0, [(90.0, 180.0)], cc=(cc,), port=self.PORT, bits=(cc,))

    def start(self, idle_rpm=900, crank_rpm=250, crank_s=0.6):
        self.idle_sensors()
        t0 = self.ecu.now()
        self.crank(crank_rpm)
        self.cam()
        self.ecu.run_until(t0 + crank_s)
        self.crank(idle_rpm)

    def run(self, seconds):
        self.ecu.run_until(self.ecu.now() + seconds)

    def now(self):
        return self.ecu.now()

    # outputs --------------------------------------------------------------
    def has(self, name):
        return name in self.chans or name in self.flagmap

    def read(self, name):
        c = self.e.cpu
        if name in self.flagmap:
            a, sz, mask = self.flagmap[name]
            v = c.phys_read16(a) if sz == 2 else c.phys_read8(a)
            return 1 if (v & mask) else 0
        a, sz, fac, off, signed, is_temp = self.chans[name]
        v = c.phys_read16(a) if sz == 2 else c.phys_read8(a)
        v = _s(v, sz, signed)
        return v * fac - off if is_temp else v * fac + off

    def sample(self, names=None):
        names = names or (list(self.chans) + list(self.flagmap))
        return {n: self.read(n) for n in names if self.has(n)}


def _demo(sw='1037360101'):
    car = VagCar(sw)
    print('ECU %s (%s), family %s' % (sw, car.part, car.ecu_cfg['family']))
    car.start()
    base = car.now()
    cols = [c for c in ('nmot_w', 'tmot', 'rl', 'ti_b1', 'mshfm_w', 'lamsoni_w', 'wdkba') if car.has(c)]
    for dt in (0.5, 1.5, 3.0, 5.0):
        car.ecu.run_until(base + dt)
        s = car.sample(cols)
        print('  +%4.1f  ' % dt + '  '.join('%s=%.2f' % (c, s[c]) for c in cols))


if __name__ == '__main__':
    _demo(sys.argv[1] if len(sys.argv) > 1 else '1037360101')
