"""Fast ME7 emulator: C core (c167core.so) + Python SSC/EEPROM/ASIC/port models.

Same interface as emu.make(): fastemu.make(flash) -> FastEmu with .run(n),
.cpu (iram/extram/R()/phys_read*), .p, .ssc, .eeprom, .um.
"""
import ctypes, os, collections, sys

_here = os.path.dirname(os.path.abspath(__file__))
_lib = None


def _load():
    global _lib
    if _lib:
        return _lib
    so = os.path.join(_here, 'c167core.so' if os.name != 'nt' else 'c167core.dll')
    src = os.path.join(_here, 'c167core.c')
    if not os.path.exists(so) or os.path.getmtime(so) < os.path.getmtime(src):
        if os.name == 'nt':
            raise RuntimeError("c167core.dll missing or older than c167core.c - run build_core.bat")
        cc = 'gcc -O2 -shared -fPIC -o "%s" "%s"' % (so, src)
        if os.system(cc) != 0:
            raise RuntimeError("could not build c167core (need gcc): " + cc)
    L = ctypes.CDLL(so)
    vp = ctypes.c_void_p
    L.cpu_new.restype = vp; L.cpu_new.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    for name, args, res in (
            ('cpu_free', [vp], None), ('cpu_hook', [vp, ctypes.c_uint32, ctypes.c_int, ctypes.c_int], None),
            ('cpu_profile', [vp, ctypes.c_int], None),
            ('cpu_iram', [vp], ctypes.POINTER(ctypes.c_uint8)), ('cpu_ext', [vp], ctypes.POINTER(ctypes.c_uint8)),
            ('cpu_prof', [vp], ctypes.POINTER(ctypes.c_uint32)),
            ('cpu_read8', [vp, ctypes.c_uint32], ctypes.c_uint32), ('cpu_read16', [vp, ctypes.c_uint32], ctypes.c_uint32),
            ('cpu_write8', [vp, ctypes.c_uint32, ctypes.c_uint32], None),
            ('cpu_write16', [vp, ctypes.c_uint32, ctypes.c_uint32], None),
            ('cpu_get_ip', [vp], ctypes.c_uint32), ('cpu_icount', [vp], ctypes.c_uint64),
            ('cpu_states', [vp], ctypes.c_uint64), ('cpu_run', [vp, ctypes.c_uint64], ctypes.c_int),
            ('cpu_set_adc', [vp, ctypes.c_int, ctypes.c_uint32], None), ('cpu_get_adc', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_set_ignore_srst', [vp, ctypes.c_int], None), ('cpu_srst_count', [vp], ctypes.c_uint32),
            ('cpu_srst_pc', [vp, ctypes.c_int], ctypes.c_uint32), ('cpu_srst_r4', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_int_stats', [vp], ctypes.POINTER(ctypes.c_uint32)), ('cpu_status_pc', [vp], ctypes.c_uint32),
            ('cpu_set_bp', [vp, ctypes.c_uint32], None), ('cpu_set_spi', [vp, ctypes.c_int], None),
            ('cpu_pwm', [vp, ctypes.c_int, ctypes.c_int, ctypes.c_double, ctypes.c_double, ctypes.c_uint32, ctypes.c_int, ctypes.c_int], None), ('cpu_last_pc', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_set_callbacks', [vp, ctypes.c_void_p, ctypes.c_void_p], None),
            ('cpu_native_ports', [vp, ctypes.c_int], None), ('cpu_set_pin_in', [vp, ctypes.c_int, ctypes.c_uint32], None),
            ('cpu_get_pin_in', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_crank', [vp, ctypes.c_int, ctypes.c_double, ctypes.c_int, ctypes.c_int, ctypes.c_uint32, ctypes.c_int, ctypes.c_int], None),
            ('cpu_crank_period', [vp, ctypes.c_double], None),
            ('cpu_crank_misfire', [vp, ctypes.c_int, ctypes.POINTER(ctypes.c_double), ctypes.c_double, ctypes.c_int], None),
            ('cpu_crank_misfires', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_pwm_seq', [vp, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double)], None),
            ('cpu_srst_r12', [vp, ctypes.c_int], ctypes.c_uint32), ('cpu_srst_ret', [vp, ctypes.c_int], ctypes.c_uint32), ('cpu_set_adwr', [vp, ctypes.c_int], None),
            ('cpu_cam', [vp, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint32, ctypes.c_int, ctypes.c_int], None),
            ('cpu_crank_edges', [vp], ctypes.c_uint64),
            ('cpu_force', [vp, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32], ctypes.c_int),
            ('cpu_force_clear', [vp], None),
            # handles are 64-bit pointers: every function needs argtypes, or 64-bit Windows
            # passes the handle as a 32-bit int (OverflowError)
            ('cpu_flash_cmds', [vp, ctypes.c_int, ctypes.c_int], None), ('cpu_flash_stat', [vp, ctypes.c_int], ctypes.c_uint32),
            ('cpu_rmap', [vp, ctypes.c_int], None), ('cpu_rmap_cnt', [vp], ctypes.POINTER(ctypes.c_uint8)),
            ('cpu_rmap_ignore', [vp, ctypes.c_uint32, ctypes.c_uint32], None), ('cpu_rmap_pc', [vp], ctypes.POINTER(ctypes.c_uint32))):
        f = getattr(L, name); f.argtypes = args; f.restype = res
    _lib = L
    return L


RD = ctypes.CFUNCTYPE(ctypes.c_uint16, ctypes.c_uint32)
WR = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int)


class CpuStruct(ctypes.Structure):
    pass


class _Hooks(dict):
    def __init__(self, cpu, kind):
        super().__init__()
        self.cpu, self.kind = cpu, kind

    def __setitem__(self, a, fn):
        if a == 0xFFA0:          # ADC is native in the C core
            return
        super().__setitem__(a, fn)
        self.cpu._sync_hook(a)


class CCPU:
    """Python-facing view of the C core, compatible with what periph.py uses."""
    def __init__(self, flash):
        L = _load()
        self.L = L
        self._flash = ctypes.create_string_buffer(bytes(flash), len(flash))
        self.h = L.cpu_new(self._flash, len(flash))
        self.iram = (ctypes.c_uint8 * 0x10000).from_address(ctypes.addressof(L.cpu_iram(self.h).contents))
        self.extram = (ctypes.c_uint8 * 0x20000).from_address(ctypes.addressof(L.cpu_ext(self.h).contents))
        self.read_hooks = _Hooks(self, 'r')
        self.write_hooks = _Hooks(self, 'w')
        self._rd = RD(self._rd_cb)
        self._wr = WR(self._wr_cb)
        L.cpu_set_callbacks(self.h, ctypes.cast(self._rd, ctypes.c_void_p), ctypes.cast(self._wr, ctypes.c_void_p))
        self.periph = None
        self.srst_log = []
        self._err = None

    # hook plumbing
    def _sync_hook(self, a):
        self.L.cpu_hook(self.h, a, int(a in self.read_hooks), int(a in self.write_hooks))

    def _rd_cb(self, a):
        try:
            return self.read_hooks[a](a) & 0xFFFF
        except Exception as e:
            self._err = e
            return 0

    def _wr_cb(self, a, v, mask):
        try:
            self.write_hooks[a](a, v, mask)
        except Exception as e:
            self._err = e

    # memory / registers
    def phys_read8(self, a): return self.L.cpu_read8(self.h, a)
    def phys_read16(self, a): return self.L.cpu_read16(self.h, a)
    def phys_write8(self, a, v): self.L.cpu_write8(self.h, a, v)
    def phys_write16(self, a, v): self.L.cpu_write16(self.h, a, v)
    def _r16i(self, a): return self.iram[a] | (self.iram[a + 1] << 8)
    def _w16i(self, a, v): self.iram[a] = v & 0xFF; self.iram[a + 1] = (v >> 8) & 0xFF
    def cp(self): return self._r16i(0xFE10)
    def psw(self): return self._r16i(0xFF10)
    def R(self, n): return self.phys_read16(self.cp() + 2 * n)
    def setR(self, n, v): self.phys_write16(self.cp() + 2 * n, v)

    @property
    def ip(self): return self.L.cpu_get_ip(self.h)

    def code_phys(self): return (self.iram[0xFE08] << 16) | self.ip

    @property
    def icount(self): return self.L.cpu_icount(self.h)

    @property
    def struct(self):
        return None


class FastEmu:
    def __init__(self, flash):
        import periph
        self.cpu = CCPU(flash)
        spi = os.environ.get('ME7_SPI')        # CPU states per instruction; default 6 (see README "Timing")
        if spi: self.cpu.L.cpu_set_spi(self.cpu.h, int(spi))
        self.p = periph.Periph(self.cpu)
        self.flash = bytes(flash)

    @property
    def states(self):
        return self.cpu.L.cpu_states(self.cpu.h)

    def run(self, n):
        r = self.cpu.L.cpu_run(self.cpu.h, n)
        if self.cpu._err:
            e, self.cpu._err = self.cpu._err, None
            raise e
        return r

    def adc(self, ch, raw=None):
        """get or set the 10-bit ADC input of channel ch"""
        if raw is None:
            return self.cpu.L.cpu_get_adc(self.cpu.h, ch)
        self.cpu.L.cpu_set_adc(self.cpu.h, ch, raw)

    def set_ignore_srst(self, on=True):
        """True: log SRST and carry on (bench default). False: stop. 'reset': a real software
        reset (SFRs to reset values, restart at 0, RAM kept), logged like the others."""
        self.cpu.L.cpu_set_ignore_srst(self.cpu.h, 2 if on == 'reset' else 1 if on else 0)

    def srst_log(self):
        L, h = self.cpu.L, self.cpu.h
        n = L.cpu_srst_count(h)
        return [(L.cpu_srst_pc(h, i), L.cpu_srst_r4(h, i)) for i in range(min(n, 64))], n

    def srst_reasons(self):
        """(pc, R12) per logged reset - Volvo reset routines take the reason in R12 (stored to the reset-cause word)."""
        L, h = self.cpu.L, self.cpu.h
        n = L.cpu_srst_count(h)
        return [(L.cpu_srst_pc(h, i), L.cpu_srst_r12(h, i), L.cpu_srst_ret(h, i)) for i in range(min(n, 64))]

    def int_stats(self):
        a = self.cpu.L.cpu_int_stats(self.cpu.h)
        return {i: a[i] for i in range(128) if a[i]}

    def status_pc(self):
        return self.cpu.L.cpu_status_pc(self.cpu.h)

    PORT_NAMES = {'P2': 0, 'P3': 1, 'P4': 2, 'P6': 3, 'P7': 4, 'P8': 5}

    def pin_in(self, port, value=None):
        i = self.PORT_NAMES[port]
        if value is None:
            return self.cpu.L.cpu_get_pin_in(self.cpu.h, i)
        self.cpu.L.cpu_set_pin_in(self.cpu.h, i, value)

    def clock_hz(self):
        """CPU clock the firmware was written for, from its CAN bit timing
        (Volvo P2 high-speed CAN is 250 kbit/s on early cars, 500 kbit/s later).
        20FWHJ/20FQMA: 96 states/bit at 250k = 24 MHz; later builds 40 MHz."""
        btr = self.cpu.phys_read16(0xEF04)
        if btr == 0: return 40e6
        states = 2 * ((btr & 0x3F) + 1) * (3 + ((btr >> 8) & 15) + ((btr >> 12) & 7))
        for rate in (500e3, 250e3, 125e3):     # Volvo ME7 boxes run at 40 MHz or (early 20F) 24 MHz
            if states * rate in (40e6, 24e6):
                return states * rate
        return 40e6

    def crank(self, rpm, cc=(8, 9), port='P2', bits=(8, 9), teeth=60, missing=2, fcpu=None):
        """Drive a 60-2 crank wheel at rpm (0 = stop). fcpu None = detect from CAN setup."""
        L, h = self.cpu.L, self.cpu.h
        if fcpu is None: fcpu = self.clock_hz()
        if not rpm:
            L.cpu_crank(h, 0, 1.0, teeth, missing, 0, 0, 0)
            return
        period = fcpu * 60.0 / (rpm * teeth)   # states per tooth slot
        mask = sum(1 << n for n in cc)
        bm = sum(1 << b for b in bits)
        L.cpu_crank(h, 1, period, teeth, missing, mask, self.PORT_NAMES[port], bm)

    def cam(self, slot_on, slot_off, cc=(6,), port='P2', bits=(6,), on=True):
        """Cam level high between crank slots slot_on..slot_off (0..119 over two revs)."""
        mask = sum(1 << n for n in cc)
        bm = sum(1 << b for b in bits)
        self.cpu.L.cpu_cam(self.cpu.h, 1 if on else 0, slot_on, slot_off, mask, self.PORT_NAMES[port], bm)

    def flash_commands(self, on=True, device=0x2258):
        """Let the firmware program / erase its flash (AMD 29F800B command set; device id 0x2258
        = 29F800BB). Off (default): writes to flash are only counted."""
        L = self.cpu.L
        L.cpu_flash_stat.restype = ctypes.c_uint32
        L.cpu_flash_cmds(self.cpu.h, 1 if on else 0, device)

    def flash_stats(self):
        L = self.cpu.L; L.cpu_flash_stat.restype = ctypes.c_uint32; h = self.cpu.h
        n = L.cpu_flash_stat(h, 2)
        return dict(programmed=L.cpu_flash_stat(h, 0), program_bit_errors=L.cpu_flash_stat(h, 1), erases=n,
                    writes=L.cpu_flash_stat(h, 3),
                    erased=[(L.cpu_flash_stat(h, 100 + i), L.cpu_flash_stat(h, 200 + i)) for i in range(min(n, 64))])

    def flash_image(self):
        return bytes(self.cpu._flash.raw[:len(self.cpu._flash.raw)])

    def cam2(self, i, windows, shift=0.0, cc=(8,), port='P2', bits=(8,), on=True):
        """Angle cam i (0 intake, 1 exhaust): high in each (a, b) crank-degree window over 720,
        all shifted by `shift` degrees (VVT advance). Replaces the slot cam."""
        L = self.cpu.L
        if not hasattr(L, '_cam2set'):
            D8 = ctypes.c_double * 8
            L.cpu_cam2.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, D8, D8, ctypes.c_double,
                                   ctypes.c_uint32, ctypes.c_int, ctypes.c_int]
            L.cpu_cam2_shift.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_double]
            L._cam2set = D8
        D8 = L._cam2set
        a = D8(*[w[0] for w in windows]); b = D8(*[w[1] for w in windows])
        L.cpu_cam2(self.cpu.h, i, 1 if on else 0, len(windows), a, b, shift,
                   sum(1 << n for n in cc), self.PORT_NAMES[port], sum(1 << x for x in bits))

    def cam2_shift(self, i, shift):
        self.cpu.L.cpu_cam2_shift(self.cpu.h, i, float(shift))

    def pwm(self, k, hz, duty, cc=(19,), port='P8', bits=(3,), on=True, fcpu=None):
        """PWM signal on a capture pin (generator k = 0..3). Default: the PWM pedal
        track of 50GPHJ, P8.3 / CC19."""
        fcpu = fcpu or self.clock_hz() or 40e6
        mask = sum(1 << n for n in cc); bm = sum(1 << b for b in bits)
        self.cpu.L.cpu_pwm(self.cpu.h, k, 1 if on else 0, fcpu / hz, duty, mask, self.PORT_NAMES[port], bm)

    def pwm_seq(self, k, frames, fcpu=None):
        """Generator k (set up with pwm() first) as a repeating pulse train: frames = [(hz, duty),
        ...] up to 8, one per period. Empty = plain PWM again."""
        fcpu = fcpu or self.clock_hz() or 40e6
        n = len(frames)
        per = (ctypes.c_double * max(1, n))(*[fcpu / hz for hz, d in frames])
        dut = (ctypes.c_double * max(1, n))(*[d for hz, d in frames])
        self.cpu.L.cpu_pwm_seq(self.cpu.h, k, n, per, dut)

    def profile(self, on=True):
        self.cpu.L.cpu_profile(self.cpu.h, 1 if on else 0)

    def hits(self, lo, hi):
        p = self.cpu.L.cpu_prof(self.cpu.h)
        return {a: p[a >> 1] for a in range(lo & ~1, hi, 2) if p[a >> 1]}

    def force_bit(self, addr, bit, value):
        """Hold one bit of a RAM word at value (applied every 8 instructions)."""
        a = addr & ~1
        b = bit + (8 if addr & 1 else 0)
        self.cpu.L.cpu_force(self.cpu.h, a, 0xFFFF & ~(1 << b), (1 << b) if value else 0)

    def force_word(self, addr, value):
        self.cpu.L.cpu_force(self.cpu.h, addr & ~1, 0, value & 0xFFFF)

    def force_clear(self):
        self.cpu.L.cpu_force_clear(self.cpu.h)

    def misfire(self, prob=(), amp=0.03, offset=0):
        """Misfire generator on the crank wheel: prob[k] = chance that firing segment k (720 deg /
        len(prob), segment 0 starting `offset` tooth slots after the gap) misfires; its tooth
        periods stretch by up to amp. Empty prob = off."""
        n = len(prob); arr = (ctypes.c_double * max(1, n))(*prob)
        self.cpu.L.cpu_crank_misfire(self.cpu.h, n, arr, float(amp), int(offset))

    def misfires(self, n=5):
        return [self.cpu.L.cpu_crank_misfires(self.cpu.h, k) for k in range(n)]

    def crank_edges(self):
        return self.cpu.L.cpu_crank_edges(self.cpu.h)

    def rd8(self, a):
        return self.cpu.phys_read8(a)

    def dis(self, a, n=20):
        import c167dis as D
        return D.listing(self.rd8, a, n)


def _ee_probe(flash, limit=12_000_000):
    """How many address bytes the firmware's SPI EEPROM driver sends: boot a throwaway copy until its first read
    (03) completes. 1 = 95040 style (A8 in the opcode, 512 bytes: Volvo 10/20/40 series, 50QKHJ, Audi 360101),
    2 = two address bytes (Volvo 50GPHJ / 50WRHJ). Measured on the transaction length: command + address + 8 or 16
    data bytes. Falls back to 1 if no read is seen."""
    e = make(flash, None, allow_python=False, ee_addr_bytes=2, ee_size=4096)
    e.set_ignore_srst(True)
    seen = []; cur = []; ee = e.eeprom; ox, osel = ee.xfer, ee.select
    def xf(b): cur.append(b); return ox(b)
    def sel(on):
        if not on and cur:
            if cur[0] & 0xF7 == 0x03 and len(cur) >= 10: seen.append(len(cur))
            cur.clear()
        return osel(on)
    ee.xfer, ee.select = xf, sel
    done = 0
    while not seen and done < limit:
        e.run(500_000); done += 500_000
    try: e.cpu.L.cpu_free(e.cpu.h)
    except Exception: pass
    if not seen: return 1
    return 2 if (seen[0] - 3) % 8 == 0 else 1


def make(flash, eeprom=None, allow_python=True, ee_addr_bytes=None, ee_size=None):
    """Fast emulator if the C core is available, otherwise the pure-Python one.
    ee_addr_bytes / ee_size: the SPI EEPROM model. None = find the address width from the firmware (_ee_probe);
    2-byte parts are modelled as 1 KB (Bosch Volvo ME7.0.1: SY_EEPROM_SIZE 1024), 1-byte parts as 512 bytes."""
    try:
        _load()
    except Exception as ex:
        if not allow_python:
            raise
        import emu as EM
        print("C core unavailable (%s) - using the slow Python core" % ex, file=sys.stderr)
        e = EM.make(flash, eeprom)
        e.cpu.ignore_srst = False
        e.cpu.srst_log = []
        return _PyAdapter(e)
    import periph
    from periph import SSC, SPIEeprom95x, install_ports, UMAsic
    e = FastEmu(flash)
    e.ssc = SSC(e.p)
    if ee_addr_bytes is None:
        ee_addr_bytes = _ee_probe(flash)
    if ee_size is None:
        ee_size = 1024 if ee_addr_bytes == 2 else 512
    if eeprom is not None and len(eeprom) < ee_size:
        eeprom = bytes(eeprom) + b'\xff' * (ee_size - len(eeprom))
    e.eeprom = SPIEeprom95x(ee_size, ee_addr_bytes, eeprom)
    e.ee_addr_bytes = ee_addr_bytes
    e.um = UMAsic()
    e.ssc.eeprom = e.eeprom
    e.ssc.um = e.um
    install_ports(e.p)
    # port pin reads are handled natively in the C core
    for pa in (0xFFC0, 0xFFC4, 0xFFC8, 0xFFCC, 0xFFD0, 0xFFD4):
        dict.pop(e.cpu.read_hooks, pa, None)
        e.cpu._sync_hook(pa)
    e.cpu.L.cpu_native_ports(e.cpu.h, 1)
    return e


class _PyAdapter:
    """Gives the pure-Python Emu the FastEmu method names."""
    def __init__(self, e):
        self.__dict__['_e'] = e

    def __getattr__(self, k):
        return getattr(self._e, k)

    def adc(self, ch, raw=None):
        if raw is None:
            return self._e.p.adc_inputs[ch]
        self._e.p.adc_inputs[ch] = raw & 0x3FF

    def set_ignore_srst(self, on=True):
        self._e.cpu.ignore_srst = on

    def srst_log(self):
        l = self._e.cpu.srst_log
        return [(a, r4) for _, a, r4, _ in l[:64]], len(l)

    def int_stats(self):
        return dict(self._e.p.stats)
