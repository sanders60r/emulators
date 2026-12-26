"""VAG / Audi ME7.5 engine bench -- Audi A4 1.8T (4B0906018CH, software 1037360101).

Brings the VAG emulator up to the level of the Volvo ME7 / ME9 / Denso benches:
it boots the stock 360101 firmware on the fast C167 core, spins a virtual 60-2
crankshaft and intake cam, feeds the air / fuel / temperature sensors, and runs
the ECU's own engine model to a believable idle with injection active.

Everything here was discovered empirically in the emulator (crank/cam channels,
ADC map, sensor transfer curves) and cross-checked against the ME7Logger
characteristics file (me7_std.map) for the named RAM addresses.

Discovered on this ECU:
  Crankshaft (60-2) : CAPCOM1 CC15 / P2.15, falling-edge capture (CCM3 nibble 15 = 0xA).
                      Driving it makes nmot read the commanded rpm exactly.
  Intake cam (G40)  : CAPCOM1 CC8 / P2.8, falling-edge capture (CCM2 nibble 8 = 0xA).
  CPU clock         : 24 MHz.
  Sensor ADC bank (on-chip, 16 channels):
      ch0  HFM / MAF      raw ~150 -> 0 g/s ... ~870 -> 127 g/s   (idle ~270 -> 2.8 g/s)
      ch1  throttle plate low raw = closed                        (idle ~170 -> 0 %)
      ch6  O2 / lambda    raw ~300 -> lambda 1.00
      ch10 coolant NTC    limited range (peaks ~43-49 C; the full warm path clamps)
      ch5  battery        (set by emu_kline_fast at boot)
  Idle operating point reached: 900 rpm, 2.8 g/s, rl ~16 %, lambda 1.00, ti ~5-6 ms.

Immobiliser (Wegfahrsperre / WFS): the tester EEPROM image shipped with the bench
satisfies the ECU, so injection runs without any override. This bench contains NO
immobiliser defeat and performs none; the real-car start-enable handshake is out of
scope by project policy, exactly as the Volvo bench leaves anti-theft alone. Closed-
loop lambda (B_lr) and cam adaptation (B_nws) need a fully warm engine and the exact
cam tooth pattern -- that is the data-gated plant-calibration tier, held for every
platform pending real-car logs.

Firmware is NOT shipped (manufacturer copyright). Point VAG_360101_BIN at your own
1 MB 360101 image; the tester EEPROM / irom live under antler_tests/.
"""
import os
import sys

# ---------------------------------------------------------------- import paths
_HERE = os.path.dirname(os.path.abspath(__file__))
_VAG = os.path.dirname(_HERE)                       # emulators/vag
_FOUNDATION = os.path.dirname(os.path.dirname(_VAG))  # D:\Foundation (repo parent)


def _ensure_paths():
    for p in (os.path.join(_VAG, 'fastcore'), os.path.join(_VAG, 'tests')):
        if p not in sys.path:
            sys.path.insert(0, p)
    # me7suite (eeprom helpers that fw360101 imports) lives outside the repo.
    cands = []
    if os.environ.get('VAG_ME7SUITE'):
        cands.append(os.environ['VAG_ME7SUITE'])
    cands += [os.path.join(_FOUNDATION, 'VAGtools', 'tools'),
              os.path.join(_VAG, 'tools')]
    for c in cands:
        if os.path.isdir(os.path.join(c, 'me7suite')) and c not in sys.path:
            sys.path.insert(0, c)
            break


_ensure_paths()


def _find_flash():
    if os.environ.get('VAG_360101_BIN'):
        return os.environ['VAG_360101_BIN']
    cand = os.path.join(_FOUNDATION, 'ECU_File_Archive', 'Flash Bins', 'VAG ME7',
                        '4B0906018CH - 1.8L R4-5VT', '0001 - 1037360101',
                        '2001 Audi A4 1.8T 4B0906018CH-0261207216-360101.bin')
    if os.path.exists(cand):
        return cand
    raise FileNotFoundError(
        'Set VAG_360101_BIN to a 1 MB 1037360101 flash image (firmware is not shipped).')


def _find_irom():
    if os.environ.get('VAG_360101_IROM'):
        return os.environ['VAG_360101_IROM']
    cand = os.path.join(_VAG, 'antler_tests', 'irom_7555_360101.bin')
    return cand if os.path.exists(cand) else None


# ------------------------------------------------- named RAM channels (me7_std.map)
#   name -> (address, size_bytes, factor, offset, signed)   value = raw*factor + offset
ADDR = {
    'nmot':      (0x00F89C, 1, 40.0,        0.0, False),  # engine speed
    'nmot_w':    (0x00F89E, 2, 0.25,        0.0, False),  # engine speed (word)
    'nmot_um':   (0x38081A, 1, 40.0,        0.0, False),  # engine speed, monitoring copy
    'nmotll':    (0x38094E, 1, 10.0,        0.0, False),  # idle-range engine speed
    'nsol':      (0x380ADC, 1, 10.0,        0.0, False),  # idle target speed
    'ti_b1':     (0x381FC6, 2, 0.00266667,  0.0, False),  # injector on-time, bank 1 (ms)
    'te_w':      (0x381FC4, 2, 0.00266667,  0.0, False),  # effective injection time (ms)
    'rl':        (0x00F9B5, 1, 0.75,        0.0, False),  # relative air charge (%)
    'rlmax_w':   (0x382314, 2, 0.0234375,   0.0, False),  # max achievable charge (turbo) (%)
    'mshfm_w':   (0x00F9A8, 2, 0.0277778,   0.0, False),  # HFM mass air flow (g/s)
    'lamsoni_w': (0x381AA6, 2, 0.000244141, 0.0, False),  # lambda actual
    'lamsons_w': (0x381FF6, 2, 0.000244141, 0.0, False),  # lambda setpoint
    'tmot':      (0x380A40, 1, 0.75,      -48.0, False),  # coolant temp (C)
    'tans':      (0x380A3F, 1, 0.75,      -48.0, False),  # intake air temp (C)
    'wdkba':     (0x3809B9, 1, 0.392157,    0.0, False),  # throttle plate angle (%)
    'wped':      (0x3809A8, 1, 0.392157,    0.0, False),  # accel pedal (%)
    'wnwi_w':    (0x3849BC, 2, 0.00390625,  0.0, True),   # cam angle (deg KW)
    'wnwise_w':  (0x3829D6, 2, 0.00390625,  0.0, True),   # intake cam angle (deg KW)
    'zwnws':     (0x380B9C, 1, 0.75,        0.0, True),   # base ignition angle (deg KW)
}
# bit flags:  name -> (address, size_bytes, mask)
FLAG = {
    'B_lr':    (0x00FD96, 2, 0x8000),  # lambda control active (closed loop), bank 1
    'B_lrhk':  (0x00FD98, 2, 0x0800),  # lambda control behind cat
    'B_nws':   (0x00FDA0, 2, 0x8000),  # cam control condition
    'B_phade': (0x38311D, 1, 0x0080),  # crank/intake-cam adaptation done
}

# ADC sensor channels + a warm-ish idle recipe (raw counts)
MAF_CH, THR_CH, O2_CH, COOL_CH = 0, 1, 6, 10
IDLE_SENSORS = {MAF_CH: 270, THR_CH: 170, O2_CH: 300, COOL_CH: 250}


def _s16(v):
    return v - 65536 if v > 32767 else v


class VagCar:
    """Virtual Audi 1.8T for the 360101 ECU: crank + cam + sensors -> running idle."""

    CRANK_CC = 15
    CAM_CC = 8
    PORT = 'P2'
    F = 24_000_000          # CPU clock
    TEETH = 60
    MISSING = 2             # 60-2 trigger wheel

    def __init__(self, flash=None, irom=None, boot_ms=1500):
        import emu_kline_fast as K
        if flash is None:
            flash = open(_find_flash(), 'rb').read()
        elif isinstance(flash, str):
            flash = open(flash, 'rb').read()
        if irom is None:
            irp = _find_irom()
            irom = open(irp, 'rb').read() if irp else None
        elif isinstance(irom, str):
            irom = open(irom, 'rb').read()
        self.ecu = K.FastECU(flash, boot_ms=boot_ms, irom=irom)
        self.e = self.ecu.e
        self._cranking = False

    # -- inputs -------------------------------------------------------------
    def set_sensors(self, **raw):
        """set_sensors(maf=270, thr=170, o2=300, cool=250) or by channel keyword."""
        m = {'maf': MAF_CH, 'thr': THR_CH, 'throttle': THR_CH,
             'o2': O2_CH, 'lam': O2_CH, 'cool': COOL_CH, 'coolant': COOL_CH}
        for k, v in raw.items():
            ch = m.get(k)
            if ch is None:
                raise KeyError('unknown sensor %r' % k)
            self.e.adc(ch, int(v))

    def idle_sensors(self):
        for ch, v in IDLE_SENSORS.items():
            self.e.adc(ch, v)

    def crank(self, rpm):
        self.e.crank(rpm, cc=(self.CRANK_CC,), port=self.PORT, bits=(self.CRANK_CC,),
                     teeth=self.TEETH, missing=self.MISSING, fcpu=self.F)
        self._cranking = True

    def cam(self):
        # intake cam window on CC8; one falling edge per 720 deg (phase refined later)
        self.e.cam2(0, [(90.0, 180.0)], cc=(self.CAM_CC,), port=self.PORT, bits=(self.CAM_CC,))

    # -- sequence -----------------------------------------------------------
    def start(self, idle_rpm=900, crank_rpm=250, crank_s=0.6):
        """Feed idle sensors, spin the starter, then settle at idle."""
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

    # -- outputs ------------------------------------------------------------
    def read(self, name):
        c = self.e.cpu
        if name in FLAG:
            a, sz, mask = FLAG[name]
            v = c.phys_read16(a) if sz == 2 else c.phys_read8(a)
            return 1 if (v & mask) else 0
        a, sz, fac, off, signed = ADDR[name]
        v = c.phys_read16(a) if sz == 2 else c.phys_read8(a)
        if signed:
            v = _s16(v) if sz == 2 else (v - 256 if v > 127 else v)
        return v * fac + off

    def sample(self, names=None):
        names = names or (list(ADDR) + list(FLAG))
        return {n: self.read(n) for n in names}


def _demo():
    car = VagCar()
    car.start()
    base = car.now()
    cols = ['nmot', 'tmot', 'rl', 'ti_b1', 'mshfm_w', 'lamsoni_w', 'wdkba', 'B_lr', 'B_nws']
    print('  t     ' + '  '.join('%9s' % c for c in cols))
    for dt in (0.5, 1.5, 3.0, 5.0, 8.0, 11.0):
        car.ecu.run_until(base + dt)
        s = car.sample(cols)
        print('  +%4.1f  ' % dt + '  '.join('%9.2f' % s[c] for c in cols))
    print('\nidle reached: %.0f rpm, %.1f g/s, rl %.1f%%, lambda %.2f, ti %.2f ms'
          % (car.read('nmot'), car.read('mshfm_w'), car.read('rl'),
             car.read('lamsoni_w'), car.read('ti_b1')))


if __name__ == '__main__':
    _demo()
