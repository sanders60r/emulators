"""Virtual car inputs for 50GPHJ: pedal (analog ch8 + PWM P8.3/CC19), the second analog
bank (0xF52E-0xF54A, channels 16-30, fed with real-car values), and a throttle body."""
import random, os, sys, math, collections
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('ME7_SPI', '3')
import fastemu, behave, catalog, canbus
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import addrs

R = lambda e, a: e.cpu.phys_read16(a)
B = lambda e, a: e.cpu.phys_read8(a)
S16 = lambda v: v - 65536 if v > 32767 else v

# second analog bank, word k = channel 16+k, ADDAT format (channel tag in bits 12-15).
# Defaults: raw values from a real 50GPHJ (VIDA PID table "Raw RAM value").
BANK2 = {0: 512, 1: 407, 2: 1023, 3: 924, 4: 511, 5: 433, 6: 920, 7: 512, 8: 208,
         9: 809, 10: 'pvdk', 11: 'pedal', 12: 512, 13: 512, 14: 873}
# word 9 = ambient pressure sensor (UDSU), word 10 = boost pressure sensor before the
# throttle (-> 0x30192C -> PVDKDS via cal 0x171A2 gain / 0x171A4 offset), word 11 = the
# monitoring copy of pedal track 1 (compared with ch8 at 0x364D8). Word 5 = E-box temperature
# (0x3FE5C -> 0x301944 -> TEBX 0x30400B; 433 gives TEBX 129 as in the real dumps; 0 = SFPTX).
# Words 3 / 6 = intake / exhaust cam solenoid feedback (ch19 -> 0x3012CE at 0x49A2E, ch22 -> 0x3012E4):
# near battery voltage while the duty is low; below 154/255 for 5 s = short to ground (FD18.9,
# SFPENWSE / SFPANWSE 3203). Real dumps 199..244; 924 / 920 = Alex's car (231 / 230).
# The ADC samples the low-side driver directly, so a sample reads low (transistor on) with
# probability = duty (0x301A84 intake, 0x301AA4 exhaust); without that the duty >= 5 % /
# feedback > 154 check (FD18.10, open circuit) counts to 550 and sets SFPENWSE 3103. Car.feed_cams.

# The 1999-2002 ME7.0 builds (ETM on CAN, `Etm.present`) have a different second bank: 16 words at
# 0x300228 (20FWHJ A_AD0..15), unpacked by 0x45ADA / 0x45BF4 (20FWHJ). Their boost sensor is on-chip
# ch14 (UDSL_W), not here. Raw values from the 20FWHJ PID table's real-car column:
#   0 UHSV (front O2 heater stage, >>2) 221*4    1 UHSV2 0 (no bank 2)   2 UHSH (rear heater) 220*4
#   3 UHSH2 0    5 UTSG (E-box temperature) 99*4    7 UDST_W (tank pressure) 672
#   9 UDSU_W (ambient pressure) 796   10 WTUM (outdoor temperature, >>2) 178*4   11 UBR_W (brake
#   pedal sensor) 643 (50GPHJ's pedal copy there stored SFPBREMS)   12 U5V2_W (half supply) 512
#   13 UTANS_W (intake air temperature) 654   14 BS (acceleration sensor, >>2) 255*4
#   4 / 6 / 8 / 15: not used by the code (copied only): mid-scale.
BANK2_ME70 = {0: 884, 1: 0, 2: 880, 3: 0, 4: 512, 5: 396, 6: 512, 7: 672, 8: 512, 9: 796, 10: 712,
              11: 643, 12: 512, 13: 654, 14: 1020, 15: 512}

def pvdk_raw(flash, mbar, A=None):
    import struct
    A = A or addrs.REF
    if A.get('PVDK_OLD') and not (A.get('PVDK_GAIN') and A.get('PVDK_OFS')):
        ga, oa, *sh = A['PVDK_OLD']    # -2004 builds: ((raw << 5) * gain >> 14 or 15) + offset, 0.0390625 mbar
        sh = sh[0] if sh else 14
        g = struct.unpack_from('<H', flash, ga)[0]; o = struct.unpack_from('<h', flash, oa)[0]
        if g: return max(0, min(1023, round(((mbar / 0.0390625) - o) * (1 << sh) / 32 / g)))
    if not (A.get('PVDK_GAIN') and A.get('PVDK_OFS')): return max(0, min(1023, round(mbar / 1013.0 * 512)))
    g = struct.unpack_from('<H', flash, A['PVDK_GAIN'])[0]; o = struct.unpack_from('<h', flash, A['PVDK_OFS'])[0]
    if not g: return max(0, min(1023, round(mbar / 1013.0 * 512)))
    return max(0, min(1023, round(((mbar / 0.078125) - o) * 65536 / g / 64)))

class Car:
    def __init__(self, flash, pedal=0.08, servo=True):
        self.f = flash
        # Addresses of everything the car reads or writes, for this software (50GPHJ's, or found
        # in this software by the code that uses them: addrs.py / addrport.py).
        A = self.A = addrs.for_flash(flash, log=print)
        e = self.e = fastemu.make(flash); e.set_ignore_srst(True); e.pin_in(*behave.kl15_pin(flash))
        e.A = A
        for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
        self.bank2 = dict(BANK2_ME70 if Etm.present(flash) else BANK2)
        self.coolant_ch = 1 if Etm.present(flash) else 13
        # Second-bank words the ECU range-checks (10MMHJ word 2, 23..213 in raw/4: SFPBREMS at
        # key-on with 50GPHJ's 1023 there): mid-range when the default falls outside.
        for k, (lo, hi) in (A.get('BANK_RANGES') or {}).items():
            k = int(k); v = self.bank2.get(k)
            if isinstance(v, int) and not lo * 4 <= v <= hi * 4 + 3: self.bank2[k] = (lo + hi) * 2
        self.set_outdoor(self.outdoor_c)
        self.pvdk = 1013.0
        # Boost sensor scale: the ECU's pressure unit. 5120-type tunes double
        # every pressure unit and halve the boost-sensor gain for a 3-bar sensor; feeding a stock
        # sensor signal through their gain made the ECU read 2 bar at idle (SFPLDO, load cut).
        # Static, from the file: PVDE (0x171A0, boost substitute value = 1013 mbar in the tune's
        # unit; stock 12967 = 0.078125 mbar/bit at 0x30192C). Both 5120 tunes in the archive hold
        # 6483 -> 0.5. (PU_W is not usable: it adapts towards the boost sensor.)
        import struct
        # Only where the 2005+ boost conversion was found: PVDE sits right before its gain there.
        # On the -2004 builds (PVDK_OLD) the ported PVDE was a wrong word (40LLHJ / 40LPHJ:
        # pscale 1.25 / 0.75, boost sensor 1265 / 760 mbar at key-on, SFPDSVLU).
        pvde = (struct.unpack_from('<H', flash, A['PVDE'])[0]
                if A.get('PVDE') and A.get('PVDK_GAIN') else 12967)
        self.pscale = (round(pvde / 12967.0 * 4) / 4) if 3000 < pvde < 30000 else 1.0
        # -2004 builds: the boost conversion read from the code can miss a factor (50QFHJ read
        # 2026 mbar at key-on). There the bench checks itself against the ECU's own PVDKDS_W
        # (0.0390625 mbar) and corrects pfix (`check_boost`); the 2005+ builds keep pfix = 1.
        self.pfix = 1.0; self._pv_addr = None
        if A.get('PVDK_OLD') and not A.get('PVDK_GAIN'):
            sw = A.get('_software') or addrs.software_name(flash)
            v = addrs._pid(sw).get('PVDKDS_W') if sw else None
            self._pv_addr = v if isinstance(v, int) else None
        # 1999-2002 ME7.0 builds (20FWHJ ...): the throttle is a separate CAN node, the ETM (see Etm)
        self.etm = Etm(self) if servo and Etm.present(flash) else None
        self.tb = self.etm or (Throttle(e, A) if servo else None)
        self.learned = False; self.learn_at = 2_000_000; self.srst_seen = 0; self.srst_mode = 'ignore'
        if self.coolant_ch == 1:
            # ME7.0 (20FWHJ): the RAM test over 0x300000.. ends at ~1.16 M instructions and the cam
            # solenoid key-on test (calc_VINWS) samples bank word 4 from ~1.52 M, so the second
            # bank must be written before that (at 2 M it read 0 = short -> SFPNWE)
            self.learn_at = 1_350_000
        self.cool = Coolant(flash, A)
        self.cj = CJ125(); e.ssc.pin_dev[(0xFFC0, 7)] = self.cj
        # wideband Ri / heater (addrs.lsu_ri): the 2005+ G builds read the CJ125's Ri on a bank word
        self.lsu = LsuSensor(self.coolant_c) if self.A.get('LSU_RI') and self.A.get('HEAT_LSU') else None
        self.post = PostSensor(self.coolant_c) if self.lsu is not None and self.A.get('HEAT_POST') else None
        # second CJ125 (bank 2 sensor) on P3.7 in the builds that have one (60GPHJ / 60GSHJ);
        # unused on 50GPHJ
        self.cj2 = CJ125(); e.ssc.pin_dev[(0xFFC4, 7)] = self.cj2
        # second wideband (60GPHJ / 60GSHJ: bank word 13, heater B_HSVE2), read through cj2
        self.lsu2 = (LsuSensor(self.coolant_c) if self.lsu is not None and self.A.get('LSU_RI2')
                     and self.A.get('HEAT_LSU2') else None)
        self.knock = KnockIC(e, A)
        self.bus = canbus.CanBus(e, log_tx=False); self.frames = CanFrames(self); self.chunks = 0
        # Monitoring ASIC: step its question on the ECU's own check (0x300E6B = question the
        # 40 ms check at 0xDD354 expects next), as the real module does on the ECU's answer.
        e.um.sync = lambda e=e: B(e, A['ASIC_Q'])
        self.asic_setup(flash, os.environ.get('ME7_UMASIC', ''))
        if self.um_data: self.um_data_setup(flash)
        self.fuel_pressure_setup(flash)
        # SSCCON bits 8-11 are error-detect ENABLES while SSCEN=0 and error FLAGS while SSCEN=1.
        # Plain RAM keeps the enables, so the CJ125 driver (0x32A3E) read them back as errors
        # (job status 0x83 -> F58A bit 7 -> SFPICLSU / SFPHC05). Read them as no-error.
        def _ssccon(a, cpu=e.cpu):
            v = cpu._r16i(0xFFB2)
            return v & ~0x0F00 if v & 0x8000 else v
        e.cpu.read_hooks[0xFFB2] = _ssccon
        # P6.7 high: power-stage fault line OK. Low clears nothing, it reports injectors,
        # purge, fan, MIL, DM-TL and heater power stages as faulty (SFPEV1-5, SFPTEVE ...).
        e.pin_in('P6', e.pin_in('P6') | 0x80)
        # Cam sensors: intake CC8 / P2.8, exhaust CC9 / P2.9, falling edges captured (CCM2 = 2).
        # The ECU wants 4 falling edges per 720 deg, 180 apart (adaptation WNWSP_W_1..4 = 8000,
        # 19520 ... in 1/128 deg crank); edges at CAM_X + 180k give WNWISE ~ 0 / WNWE = 3136 (park),
        # as in real dumps. Unequal teeth (cam high at one crank gap and low at the other) are what
        # the phase check needs (equal teeth -> SFPPH / SFPPH2 3403).
        self.cam_shift = [0.0, 0.0]
        for i, (cc, b) in enumerate(((8, 8), (9, 9))):
            e.cam2(i, [((self.CAM_X + 180 * k - w) % 720, (self.CAM_X + 180 * k) % 720)
                       for k, w in enumerate(self.CAM_TEETH)], cc=(cc,), bits=(b,))
        self.set_pedal(pedal)

    # Data answers from the monitoring module (opt-in). The ECU asks the module for a few ADC
    # conversions in the same 0x60-word frame as the watchdog question (50GPHJ: built 0x6436C,
    # e.g. 0x0E11 0x0003 + 5 command words = the DM-TL pump current, slot 3) and reads the
    # answers back from the next frame (0x644F0 / 0x6456C, blocks tagged 0xEE) into the slot's
    # buffer (0x300680 -> 0x302896 -> IPTES_W). Words 4..0x3B of the answer are copied by
    # 0x64544 to a fixed list of RAM words (the second analog bank 0xF52E.. and switch inputs
    # 0xFD94..); this answer gives them back their own current values, so nothing there
    # changes. Word 1 (watchdog question) and the start-up / strict options are untouched.
    um_data = os.environ.get('ME7_UMDATA', '') == '1'    # env ME7_UMDATA=1 turns it on

    def fuel_pressure_setup(self, flash):
        """Fuel pressure sensor (2003-04 50Q* builds; 40L* and 2005+ have none): ADC word 0xF7xx
        -> curve (MOV R4,0F7xxH; SHL R4,#4; ...; MOV R12,#curve; CALLS); the setpoint is the word
        the ECU substitutes on a sensor fault. The bench reads the setpoint back through the curve,
        so the actual pressure follows it (left at raw 0x200 the deviation ran to -1250: ECM-211A)."""
        import re, struct
        self._fp = None; self._fp2 = None
        m = re.search(rb'\xF2\xF4(..)\x5C\x44\xF6\xF4..\xE6\xFC(..)\xF0\xD4\xDA\x04..\xF6\xF4(..)', flash, re.S)
        if not m or not 0xF700 <= int.from_bytes(m.group(1), 'little') < 0xF800:
            # 2005+ builds with a rail pressure sensor (code reads F_AD14, MOV Rx,0F7DCh; 0.5-4.5 V =
            # 50-1000 kPa, KLPND): not fed before, so the ECU saw no pressure (SFPNDR on 50G*, long
            # injection times with XP). Fed from PSOLLND_W, trimmed on PISTND_W, dithered (project
            # review 17 Dec 2026, proof review-pump-xp/pull_fp.py).
            try:
                import addrs
                P = addrs._pid(addrs.software_name(flash))
            except Exception:
                P = {}
            a, b = P.get('PSOLLND_W'), P.get('PISTND_W')
            if isinstance(a, int) and isinstance(b, int) and re.search(rb'\xF2.\xDC\xF7', flash, re.S):
                self._fp2 = (a, b); self._fp_i = 0.0; self._fp_q = 0.0
            return
        curve = 0x14000 | (int.from_bytes(m.group(2), 'little') & 0x3FFF)
        s = re.search(rb'\xF2\xF4(..)\xF6\xF4(..)\xDB\x00\xF2\xF4' + re.escape(m.group(3)) + rb'\xF6\xF4\2\xDB\x00', flash, re.S)
        if not s: return
        n = struct.unpack_from('<H', flash, curve)[0]
        if not 2 <= n <= 16: return
        xs = list(struct.unpack_from('<%dH' % n, flash, curve + 2)); ys = list(struct.unpack_from('<%dH' % n, flash, curve + 2 + 2 * n))
        sp = 0x300000 | (int.from_bytes(s.group(1), 'little') & 0x3FFF)
        self._fp = (sp, xs, ys)
        # The ECU's (filtered) actual word, from its deviation code (MOV R4,sp; SUB R4,act; ...).
        # One ADC count is ~11.6 pressure units, so the nearest count left a constant +3 deviation
        # that the PI and its adaptation integrated without bound (ECM-211A type 8 at ~800 s).
        # The feed now trims on the actual (slow I, not at boot) and dithers between adjacent
        # counts so the mean reading equals the setpoint.
        self._fp_act = None; self._fp_i = 0.0; self._fp_q = 0.0
        for m in re.finditer(rb'\xF2\xF4(..)\x22\xF4(..)\x8D\x04\x7D\x06\xE6\xF4\xFF\x7F', flash, re.S):
            if 0x300000 | (int.from_bytes(m.group(1), 'little') & 0x3FFF) == sp:
                self._fp_act = 0x300000 | (int.from_bytes(m.group(2), 'little') & 0x3FFF); break

    def feed_fuel_pressure(self):
        if self._fp2:
            a, b = self._fp2
            p = R(self.e, a)                              # psollnd_w, 0.1 kPa
            if p < 3000: p = 4000                         # before the pump control runs
            pist = R(self.e, b)
            if 3000 <= R(self.e, a) and abs(p - pist) < 200: self._fp_i = max(-150.0, min(150.0, self._fp_i + 0.01 * (p - pist)))
            up = 1638 + (p + self._fp_i - 500) * (14746 - 1638) / 9500.0
            v = up / 16 + self._fp_q; c = int(round(v)); self._fp_q = v - c
            self.e.adc(14, max(0, min(1023, c)))
            return
        if not self._fp: return
        sp, xs, ys = self._fp
        p = R(self.e, sp)
        if p <= ys[0]: x = xs[0]
        elif p >= ys[-1]: x = xs[-1]
        else:
            i = next(i for i in range(len(ys) - 1) if ys[i] <= p <= ys[i + 1])
            x = xs[i] + (p - ys[i]) * (xs[i + 1] - xs[i]) / max(1, ys[i + 1] - ys[i])
        if self._fp_act:
            err = p - R(self.e, self._fp_act)
            if abs(err) < 40: self._fp_i = max(-16.0, min(16.0, self._fp_i + 0.01 * err))
        v = (x + self._fp_i) / 16 + self._fp_q; c = int(round(v)); self._fp_q = v - c
        self.e.adc(14, max(0, min(1023, c)))    # 0xF7DA = ch 14 (probed on 50QFHJ)

    def um_data_setup(self, flash):
        import re
        m = re.search(rb'\x46\xfd\xd0\x3f.{2,8}?\xe6\xf4(..)', flash, re.S)
        p = re.search(rb'\xe6\xf4(..)\x88\x40\xe0(.)\xe0\x4d\xe0\x5e\xe6\xff', flash, re.S)
        if not m or not p: return
        self._um_tab = int.from_bytes(m.group(1), 'little')
        self._um_pump = (p.group(2)[0] >> 4, int.from_bytes(p.group(1), 'little'))
        self._um_tx = [0] * 0x60; self._um_req = []; self._um_out = []; self._um_dest = None
        self.e.um.reply = self._um_reply
        sw = self.A.get('_software') or addrs.software_name(flash)
        pid = addrs._pid(sw) if sw else {}
        if isinstance(pid.get('ISADMTL'), int) and isinstance(pid.get('B_DMTLMV'), tuple):
            self.dmtl = DmtlPump(pid['ISADMTL'], pid['B_DMTLMV'])

    def _near(self, a):
        """16-bit data address -> physical, through the ECU's DPP registers."""
        return (R(self.e, 0xFE00 + 2 * (a >> 14)) & 0x3FF) * 0x4000 + (a & 0x3FFF)

    def _um_reply(self, i, tx):
        e = self.e
        if i == 0:
            req = []; w = self._um_tx; j = 0x47
            while 0x47 <= j < min(len(w), 0x5F):
                h = w[j]; n = (h >> 8) // 2
                if (h & 0xFF) not in (0x11, 0x22, 0x33) or n == 0: break
                if (h & 0xFF) == 0x11 and j + n <= len(w): req.append((w[j + 1] & 0xFF, w[j + 2:j + n]))
                j += n
            self._um_req = req; self._um_tx = [0] * 0x60; self._um_tx[0] = tx
            out = []
            for slot, cmds in req:
                vals = [self.um_adc(slot, c) for c in cmds]
                if None in vals: continue
                out += [((4 + 2 * len(vals)) << 8) | 0xEE, slot] + vals
            self._um_out = out[:0x5F - 0x3C - 1]
            if self._um_dest is None:
                tab = self._near(self._um_tab)
                self._um_dest = [self._near(R(e, tab + 2 * k)) for k in range(0x38)]
            self._um_on = True
            return 0x781E
        if not getattr(self, '_um_on', False): return None
        if i >= 0x5E: self._um_on = False
        self._um_tx[i] = tx
        if i < 4: return None
        if i < 0x3C: return R(e, self._um_dest[i - 4])
        k = i - 0x3C
        return self._um_out[k] if k < len(self._um_out) else 0

    def um_adc(self, slot, cmd):
        """Raw 10-bit answer for one requested conversion, or None (no answer for the slot)."""
        if self._um_pump[0] == slot:
            return self.dmtl.raw(self) if self.dmtl is not None else None
        return None

    dmtl = None

    def asic_setup(self, flash, opts=''):
        """Monitoring-ASIC answer checking (periph.UMAsic). The answer table comes from the build
        (car/umtable.py) and is always graded, report only. `opts` (env ME7_UMASIC), comma list:
        'vary' = cycle the question value k 0..15; 'startup' = 0xFF for the start-up test;
        'strict' or 'strict=N' = drive P2.11/P2.12 high at N error points (default 13, the
        ECU's own limit). Empty = today's behaviour, byte for byte."""
        import umtable
        e = self.e; um = e.um
        t = self.asic_table = umtable.parse(flash)
        um.answers = t['answers'] if t else None
        for o in filter(None, (s.strip() for s in opts.split(','))):
            if o == 'vary': um.vary_k = True
            elif o == 'startup':
                if t and t['start']:
                    nmot, flag = t['start']
                    um.startup = lambda e=e, n=nmot, f=flag: B(e, n) == 0 and R(e, f) & 1
            elif o.startswith('strict'):
                um.strict = int(o.split('=')[1]) if '=' in o else 13
                def pins(on, e=e):
                    v = e.pin_in('P2'); e.pin_in('P2', (v | 0x1800) if on else (v & ~0x1800))
                um.pins = pins
            else:
                raise ValueError('ME7_UMASIC: unknown option %r' % o)

    # Oil level / temperature sensor (PWM, P2.6 / CC6). The ECU captures both edges on T1
    # (CCM1 CC6 = 0xB, 0.8 us ticks) and measures in 40 us units (ticks / 50). A frame is three
    # pulses, high first: temperature (period 98..122 ms, TOEL from the high time: 20..80 %
    # duty -> TOEL 0..255, oil C = TOEL x 0.784 - 40), level (same period, T2DUTY), then a long
    # pulse (period 1.10..1.32 s, high no longer than the mean of the first two periods) that
    # closes the frame (decoder 0xD6CA4, check 0xD7494, TOEL 0xD5F8A on 50GPHJ). Without it
    # TOEL keeps its start value. oil_c follows coolant with a lag, warmer under load.
    oil_c = None
    OIL_LEVEL_DUTY = 0.5
    OIL_TAU_S = 300.0

    def feed_oil(self, hook=None):
        e = self.e
        if not getattr(self, '_oil_on', False):
            if not self.learned: return
            ccm1 = R(e, 0xFF54)
            self._oil_on = ((ccm1 >> 8) & 0xF) == 0xB and not (R(e, 0xFFC2) & 0x40)
            self._oil_t = e.states / e.clock_hz(); self._oil_sent = None
            if self.oil_c is None: self.oil_c = self.coolant_c
            if not self._oil_on: return
        t = e.states / e.clock_hz(); dt = t - self._oil_t; self._oil_t = t
        target = self.coolant_c + 15.0 * min(1.0, getattr(hook, 'mdot', 0.0) / 200.0)
        self.oil_c += (target - self.oil_c) * min(1.0, dt / self.OIL_TAU_S)
        if self._oil_sent is not None and abs(self.oil_c - self._oil_sent) < 0.5: return
        self._oil_sent = self.oil_c
        d = 0.2 + max(0.0, min(200.0, self.oil_c + 40.0)) / 333.2
        if not getattr(self, '_oil_pwm', False):
            e.pwm(1, 9.09, d, cc=(6,), port='P2', bits=(6,)); self._oil_pwm = True
        e.pwm_seq(1, [(9.09, d), (9.09, self.OIL_LEVEL_DUTY), (0.833, 0.046)])

    def set_pedal(self, d):
        self.d = d; raw = round(d * 1023)
        self.e.adc(8, raw); self.e.pwm(0, 200, d)
        self.e.force_clear()
        self.feed()

    # Things the bench does not model yet, forced after init (forcing them earlier trips
    # the RAM init check, reset 0x12):
    #   FD54.6 = B_ECULOCK (immobilizer). Without CEM approval over CAN the ECU suppresses all
    #   injectors (0x3015C5 = FF via 0x30079A.7), holds lambda at the fixed 1.046 (FD4C.10).
    OVERRIDES = [('B_ECULOCK', 0)]
    # Coolant: TMOT is no longer held. The old drift back to ~55 C after start was the
    # dual-range NTC: the ECU switches its pull-up (0x301636.0 / FD8E.2) once warm and reads
    # the other curve, and the bench kept feeding the cold-range voltage. Feeding the range the
    # ECU has selected (Coolant, step()) keeps TMOT on target (50GPHJ: 90.0 C for 300 s).
    coolant_c = 90.0     # coolant sensor: dual-range NTC (see Coolant)
    # Coolant NTC channel: ch13 on the 40 MHz builds; ch1 on the ME7.0 ETM builds (20FWHJ: ch1 ->
    # 0x3001F8 -> calc_WTMOT 0x44806, raw >> 8 picks one of four curves -> WTMOT 0x3006F6 ->
    # TMOTLIN 0x3046F2, 0x60040). Set in __init__.
    warmup = None        # CoolantWarmup: coolant_c follows a warm-up model (cold_start)

    # Outdoor temperature (17 Dec, round 4). The 2005+ G builds (and 50WRHJ-H8) read a wired
    # outdoor temperature sensor on second-bank word 0 (50GPHJ: 0x301926 >> 2 = WTUM 0x3014DA,
    # curve 0x26A26 -> TUMLIN -> TUMG 0x304D30, 0xC216C). The real-car default 512 read 41 C,
    # which also fed the soak-time model (TABSTM_W) and the leak test's cold-start condition.
    # set_outdoor() inverts this software's curve (found by its code, outdoor_curve); builds
    # without it are unchanged. cold_start(t) sets it to t as well.
    outdoor_c = 20.0
    def set_outdoor(self, temp_c):
        self.outdoor_c = temp_c
        cur = outdoor_curve(self.f)
        if not cur: return
        ax, val = cur
        tgt = (temp_c + 48.0) / 0.75
        for i in range(len(ax) - 1):
            a, b = val[i], val[i + 1]
            if min(a, b) <= tgt <= max(a, b) and a != b:
                w = ax[i] + (tgt - a) / (b - a) * (ax[i + 1] - ax[i]); break
        else:
            w = ax[0] if tgt > val[0] else ax[-1]
        self.bank2[0] = int(round(w * 4 + 2))
        if hasattr(self, 'e') and getattr(self, 'tb', None) is not None: self.feed()

    def cold_start(self, ambient_c=20.0):
        """Coolant starts at ambient and warms up with the engine (CoolantWarmup), through the
        real sensor input. Default (not called): coolant held at coolant_c = 90 C, as before."""
        self.warmup = CoolantWarmup(ambient_c); self.coolant_c = ambient_c
        self.set_outdoor(ambient_c)
        if self.lsu is not None: self.lsu.t = self.lsu.gas = ambient_c
        if self.lsu2 is not None: self.lsu2.t = self.lsu2.gas = ambient_c
        if self.post is not None: self.post.t = ambient_c
        # Intake air temperature: held at raw 407 (30.75 C) it read 10 K over a 20 C ambient at
        # the cold start and then jumped at hot idle, which the newer intake temperature
        # plausibility check (Z5 0x94C9E..0x95332, member of SFPTA) left pending. On a cold start
        # it now follows ambient + 0.3 x (coolant - ambient), closed loop on TANSLIN (step).
        try:
            import addrs
            self._tans = addrs._pid(addrs.software_name(self.f)).get('TANSLIN')
        except Exception:
            self._tans = None
        self._tans_raw = float(self.bank2.get(1, 407))
    speed = 0.0          # km/h, sent by the virtual ABS module over CAN (see CanFrames)

    def feed(self):
        raw = round(self.d * 1023)
        self.e.force_clear()
        if self.learned:
            for name, v in self.OVERRIDES:
                if self.A.get(name):
                    a, b = self.A[name]; self.e.force_bit(a, b, v)
        base = self.A.get('BANK2') or 0xF52E; nb = self.A.get('_bank2_len') or 15
        if getattr(self, 'etm', None) is not None:      # ME7.0: boost sensor on on-chip ch14 (UDSL_W)
            self.e.adc(14, pvdk_raw(self.f, self.pvdk * self.pscale * self.pfix, self.A))
        for k, v in self.bank2.items():
            if k >= nb: continue
            v = raw if v == 'pedal' else pvdk_raw(self.f, self.pvdk * self.pscale * self.pfix, self.A) if v == 'pvdk' else v
            self.bank_put(k, (k << 12) | (v & 0x3FF))

    # Third tooth 60 (was 90): its rising edge sat 41 deg after the 360-deg gap, so a cam advanced
    # 41+ deg by the VVT read high at both gaps (SFPPH). 60 leaves 71 deg; VVT_MAX is 48.
    CAM_X, CAM_TEETH = 131.0, (150, 30, 60, 60)
    # EEPROM-backed values, as on a real car: 0x303353 'throttle stop learned' flags; 0x30318D /
    # 0x30318E cam-system flags kept from earlier drives (0x30318E.0 = both cam diagnoses passed,
    # 0x46698; without it the VVT release B_NWS, FD16.14, stays off and the cams stay parked).
    # F0 / 01 in three real S60 R RAM dumps (0x303180.. is the EEPROM mirror: part number, VIN).
    LEARNED = {'B_LRNWS': 0x07, 'B_PHADA': 0xF0, 'PHADA2': 0x01}
    # Vehicle configuration bytes 0x304000-0x30400A. A real car gets them from the CEM over CAN
    # and keeps them in EEPROM (mirror 0x3034BC); the bench has neither, so init leaves them 0.
    # Byte 0x304009 picks the vmax limit (0xA5EE: table 0x1BEC1/0x1BECC, 1/128 km/h, entry 1 = 250
    # km/h; else 0x1BEE2 = 174.7 km/h). The speed limiter is the controller at 0x50000 (FD22.5).
    # Values from Alex's own 50GPHJ car (alexS0r RAM dump), the same in all 23GPPVDC dumps.
    VEHICLE_CONFIG = bytes.fromhex('ea0002010302 4b4b 020105'.replace(' ', ''))

    def run(self, n, chunk=20000, hook=None):
        for _ in range(max(1, n // chunk)): self.step(chunk, hook)

    quiet = False      # True while a tester holds the bus asleep (FF 86): the other modules are silent

    def step(self, chunk=20000, hook=None, sub=None):
        """One bench chunk. sub = (n, fn): run the chunk in pieces of n instructions and call fn()
        after each (the virtual J2534 device moves its frames there); the car itself still steps
        once per chunk."""
        motor = self.tb is not None and self.tb.MODE == 'motor'
        if sub:
            for _ in range(chunk // sub[0]):
                t0 = self.e.states; self.e.run(sub[0]); self.check_reset(); sub[1]()
                if motor: self.tb.motor((self.e.states - t0) / self.e.clock_hz())
        elif motor:
            n = self.tb.SUB
            for _ in range(chunk // n):
                t0 = self.e.states; self.e.run(n); self.check_reset()
                self.tb.motor((self.e.states - t0) / self.e.clock_hz())
        else:
            self.e.run(chunk)
            self.check_reset()
        if not self.learned and self.e.cpu.icount >= self.learn_at:
            for name, v in self.LEARNED.items():
                if self.A.get(name): self.e.cpu.phys_write8(self.A[name], v)
            if self.A.get('VEHCFG'):
                for i, v in enumerate(self.VEHICLE_CONFIG): self.e.cpu.phys_write8(self.A['VEHCFG'] + i, v)
            self.learned = True; self.feed()
        if self.tb: self.tb.step()
        self.chunks += 1
        if not self.quiet: self.frames.step(self.chunks)
        self.bus.step()
        if self.warmup is not None:
            self.coolant_c = self.warmup.step(self.e.states / self.e.clock_hz(), getattr(hook, 'mdot', 0.0))
            if getattr(self, '_tans', None) and self.learned and self.chunks % 20 == 0 and isinstance(self.bank2.get(1), int):
                want = self.outdoor_c + 0.3 * (self.coolant_c - self.outdoor_c)
                got = B(self.e, self._tans) * 0.75 - 48
                self._tans_raw = max(20.0, min(1000.0, self._tans_raw + 0.5 * (got - want)))
                self.bank2[1] = int(self._tans_raw); self.bank_put(1, (1 << 12) | int(self._tans_raw))
        if self.lsu is not None and self.learned: self.feed_lsu(hook)
        self.feed_oil(hook)
        self.feed_fuel_pressure()
        if self.A.get('COOLANT_CURVES'):
            # 40L-style builds (addrs.coolant_curves): exact raw for the target in the range the
            # ECU has selected (40LRHJ: 90 C = raw ~48 cold set, ~510 hot set).
            if not hasattr(self, '_cinv'): self._cinv = coolant_inverse(self.f, self.A['COOLANT_CURVES'])
            w, b = self.A['COOLANT_CURVES']['bit']
            hot = (R(self.e, w) >> b) & 1
            t = max(0, min(255, int(round((self.coolant_c + 48) / 0.75))))
            self.e.adc(self.coolant_ch, self._cinv[hot][t])
        elif self.A.get('TMOT_CURVE') and self.A.get('COOLRANGE'):
            self.e.adc(self.coolant_ch, self.cool.raw(self.coolant_c, B(self.e, self.A['COOLRANGE']) & 1))
        elif self.A.get('TMOT'):
            # This software's sensor curves / range bit are not known (40LRHJ ...): servo the NTC
            # input until the ECU's own TMOT reads the target (NTC: more raw = colder), as the MAF
            # is servoed. Read with 50GPHJ's curve it sat at -38 C and set SFPTM (2000) at 83 s.
            # Servo on TMOTLIN (the linearised sensor; TMOT turns into a substitute value once the
            # ECU flags the sensor). 40LRHJ splits the 10-bit raw into 4 curves per range and
            # switches range (FD50.14) on TMOTLIN, so the loop just follows the range switch.
            if not hasattr(self, '_ntc'):
                self._ntc = float(self.cool.raw(self.coolant_c, 0))
                sw = self.A.get('_software') or addrs.software_name(self.f)
                v = addrs._pid(sw).get('TMOTLIN') if sw else None
                self._tmotlin = v if isinstance(v, int) else self.A['TMOT']
            want = (self.coolant_c + 48) / 0.75; got = B(self.e, self._tmotlin)
            if self.learned: self._ntc = max(40.0, min(1000.0, self._ntc + 0.15 * (got - want)))
            self.e.adc(self.coolant_ch, int(self._ntc))
        self.feed_cams(); self.move_cams(); self.check_boost()
        if hook: hook(self)

    CAM_FB = ((3, 'TANWE_DUTY'), (6, 'TANWA_DUTY'))     # (bank2 word, duty word 0..0xFFFF)
    # VVT phasers (CVVT, intake and exhaust): the solenoid duty (the words above, 0..0xFFFF) moves
    # the cam; at the holding duty it stays put (the ECU's adapted value TANWRHFE / TANWRHFA,
    # 0x3012D0 / 0x3012E6, 114/255 ~ 45 % in Alex's car). Advance in crank degrees, 0 = park,
    # up to VVT_MAX; VVT_RATE = crank deg/s at full duty away from the holding duty.
    VVT_MAX, VVT_RATE, VVT_HOLD = 48.0, 150.0, 0.45
    def bank_put(self, k, word):
        """Second analog bank word k. In internal RAM (50GPHJ 0xF52E) it is held (forced); in the
        external RAM of the older builds (40LRHJ 0x300212) it is written, since the ECU's RAM
        test (0xB6B9C on 40LRHJ, 0x300000-0x302FFE) writes and reads back every cell there and a
        held word fails it (SRST). No ECU code writes that buffer while running.
        Called at start-up too, so a write there waits until learned (past the test)."""
        base = self.A.get('BANK2') or 0xF52E
        if k >= (self.A.get('_bank2_len') or 15): return
        if base >= 0x300000:
            # the RAM test runs at start-up (0x80382 on 40LRHJ) in passes over the whole range,
            # so nothing is written there until the ECU is past it
            if self.learned: self.e.cpu.phys_write16(base + 2 * k, word)
        else: self.e.force_word(base + 2 * k, word)

    def cam_duty(self, i):
        """Solenoid duty 0..1 of cam i (0 intake, 1 exhaust): the on-chip PWM module's channel i
        (PW / (PP + 1)), the same on every ME7 software seen; the RAM duty word if that channel
        is not running."""
        cpu = self.e.cpu
        if cpu.phys_read16(0xFF30) >> i & 1:
            pp = cpu.phys_read16(0xF038 + 2 * i)
            if pp: return min(1.0, cpu.phys_read16(0xFE30 + 2 * i) / (pp + 1.0))
        a = self.A.get(self.CAM_FB[i][1])
        return R(self.e, a) / 65535.0 if a else None

    def move_cams(self):
        t = self.e.states; dt = (t - getattr(self, '_vvt_t', t)) / self.e.clock_hz(); self._vvt_t = t
        for i, (_, name) in enumerate(self.CAM_FB):
            duty = self.cam_duty(i)
            if duty is None: continue
            # holding duty: the ECU's own TANWRHFE / TANWRHFA, read once (first value in 0.2..0.8
            # after the engine turns; 0.369 on every build checked). Fixed at 0.45 the cam settled
            # 5 deg short of target on the 1000 rpm cold-idle builds, which never learn the hold
            # (SFPANWS on 50GRHJ). Not tracked live: the ECU's adaptation would chase the bench.
            hs = self.__dict__.setdefault('_hold', [None, None])
            if hs[i] is None and self.learned and self.e.A.get('NMOT_W') and R(self.e, self.e.A['NMOT_W']) > 0:
                a = self.A.get(('TANWRHFE', 'TANWRHFA')[i]); h = B(self.e, a) / 255.0 if a else None
                if h is not None and 0.2 < h < 0.8: hs[i] = h
            hold = hs[i] if hs[i] is not None else self.VVT_HOLD
            v = self.VVT_RATE * (duty - hold) / (1.0 - hold if duty > hold else hold)
            sh = max(0.0, min(self.VVT_MAX, self.cam_shift[i] + v * dt))
            if sh != self.cam_shift[i]:
                self.cam_shift[i] = sh; self.e.cam2_shift(i, sh)
    def check_reset(self):
        n = self.e.cpu.L.cpu_srst_count(self.e.cpu.h)
        if n != self.srst_seen:                   # the ECU rebooted (SRST in 'reset' mode)
            self.srst_seen = n
            if self.srst_mode == 'reset':
                self.e.force_clear(); self.learned = False; self.learn_at = self.e.cpu.icount + 2_000_000
                um = self.e.um; sync = um.sync; um.__init__(); um.sync = sync   # the monitoring module restarts too
                return True
        return False

    def real_resets(self, on=True):
        """Let SRST reboot the ECU (bootloader work) instead of being logged and skipped."""
        self.srst_mode = 'reset' if on else 'ignore'
        self.e.set_ignore_srst('reset' if on else True)

    def check_boost(self):
        """Correct pfix from the ECU's own boost reading, every ~75 ms after start-up, when it is
        off by 2-20 % (damped, 0.25..4)."""
        if self._pv_addr is None or not self.learned or self.chunks % 50: return
        got = R(self.e, self._pv_addr) * 0.0390625
        if got < 200 or self.pvdk < 200: return
        r = self.pvdk / got
        # A reading that did not move after the last correction is not the sensor the bench
        # feeds (50QGHJ: the ported word sat at 982 mbar while pfix climbed to 2.4 and stored
        # SFPDSL at start): stop correcting for good.
        last = getattr(self, '_pv_last', None)
        if last is not None and abs(got - last) < 1:
            self._pv_addr = None; return
        self._pv_last = None
        # small corrections only: a reading the ECU has frozen after flagging the sensor (50QFHJ
        # 2026 mbar) must not be chased
        if 0.02 < abs(r - 1) < 0.2:
            self.pfix = max(0.25, min(4.0, self.pfix * r ** 0.7)); self.feed()
            self._pv_last = got

    def feed_heaters(self):
        """O2-sensor heater feedback words (-2004 builds, addrs.heaters): the ECU's low-side
        driver line reads battery (920) while the heater is off and low (20) while it is on;
        a mid-scale value is an open circuit (40LRHJ SFPHSV, 2810)."""
        for k, (w, b) in self.A.get('HEATERS') or ():
            on = (R(self.e, w) >> b) & 1
            self.bank_put(k, (k << 12) | (20 if on else 920))

    def feed_lsu(self, hook=None):
        """Wideband sensor Ri (addrs.lsu_ri, 2005+ G builds): the ceramic heats with the ECU's own
        heater output (HEAT_LSU, a software PWM bit) and the exhaust gas; the CJ125's Ri reading
        (second bank word, 50GPHJ word 12) falls as it heats. In calibration mode (INIT1 bit 2)
        the CJ125 reads its reference resistor, i.e. the hot-sensor value, as the real chip does;
        the ECU learns its Ri offset there at key-on."""
        e = self.e
        rpm = R(e, self.A['NMOT_W']) * 0.25 if self.A.get('NMOT_W') else 0.0
        mdot = getattr(hook, 'mdot', None)
        if mdot is None: mdot = 0.012 * rpm                  # ~10 kg/h at idle
        if rpm < 300: mdot = 0.0
        s = self.lsu
        self._feed_one(s, self.A['LSU_RI'], self.A['HEAT_LSU'], self.cj, mdot)
        if self.lsu2 is not None:
            self._feed_one(self.lsu2, self.A['LSU_RI2'], self.A['HEAT_LSU2'], self.cj2, mdot)
        if self.post is not None:
            w, b = self.A['HEAT_POST']
            self.post.step(e.states / e.clock_hz(), (R(e, w) >> b) & 1, s.gas)

    def _feed_one(self, s, ri, heat, cj, mdot):
        e = self.e
        if s.cal is None:
            dpp1 = e.cpu._r16i(0xFE02) & 0x3FF
            rd = lambda a: e.cpu.phys_read16(dpp1 * 0x4000 + (a & 0x3FFF))
            s.cal = dict(word=ri['word'], off=rd(ri['off']),
                         ref=rd(ri['off']) + rd(ri['target']) * 512.0 / max(1, rd(ri['gain'])))
        w, b = heat
        t = s.step(e.states / e.clock_hz(), (R(e, w) >> b) & 1, mdot, self.coolant_c)
        k = s.cal['word']
        raw = s.cal['ref'] if cj.init1 & 0x04 else s.cal['off'] + (s.cal['ref'] - s.cal['off']) * s.ri_ratio(t)
        self.bank_put(k, (k << 12) | int(max(0, min(1023, raw))))

    def feed_cams(self):
        import random
        self.feed_heaters()
        if getattr(self, 'etm', None) is not None:            # ME7.0: words 3 / 6 are not cam feedback
            self.feed_me70_io(); return
        for i, (k, name) in enumerate(self.CAM_FB):
            hi = BANK2[k]; d = self.cam_duty(i)
            v = 20 if d is not None and random.random() < d else hi
            self.bank_put(k, (k << 12) | v)

    NWS_HI, NWS_LO = 920, 20
    def feed_me70_io(self):
        """Power-stage feedback of the ME7.0 builds (20FWHJ code):
        - Cam solenoid (NWS, output channel 0x22 = P7.0 / PWM ch0, table 0x153AA): its low-side line
          is ADC 'channel 0x14' = second-bank word 4 (0x12A56 -> A_AD4 0x300230) -> VINWS 0x304758
          (word >> 2, calc_VINWS 0x7D614). Key-on test: off it must read above 133 (0x1B255; 123..133 =
          open load, <= 123 = short), on below 184 (0x1B254). Battery level while off, low while on;
          while PWM ch0 runs the pin is latch XOR POUT0 (high fraction (PP0+1-PW0)/(PP0+1)).
        - Fuel pump relay (output 0x13 = P8.1): its feedback is R_P2.13 (0xFD9E, channel 0x21 ->
          0x77648), an input image the monitoring module's answer fills (copy list 0x12C90). Pump
          commanded on with the feedback 0 stored SFPKPE 3203 (0x77C9A). The bench writes the image:
          bit 13 = P8.1."""
        import random
        cpu = self.e.cpu
        on = bool(cpu.phys_read16(0xFFD0) & 1)              # P7.0 latch (the key-on test drives it)
        if cpu.phys_read16(0xFF30) & 1:                     # PWM ch0 running: pin = latch XOR POUT0,
            pp = cpu.phys_read16(0xF038)                     # POUT0 high while PT0 >= PW0
            hi = max(0.0, (pp + 1.0 - cpu.phys_read16(0xFE30)) / (pp + 1.0))
            on ^= random.random() < hi
        self.bank_put(4, (4 << 12) | (self.NWS_LO if on else self.NWS_HI))
        if self.learned:
            v = cpu.phys_read16(0xFD9E) & ~0x2000
            if cpu.phys_read16(0xFFD4) & 2: v |= 0x2000
            cpu.phys_write16(0xFD9E, v)

    def start(self, rpm=900, hook=None, wait_dve=True):
        self.run(20_000_000, hook=hook)
        # Key-on throttle self test and lower-stop learn (0xC7840 / 0xC7EEA) takes ~2 s; cranking
        # before it ends aborts it on engine speed (0x9775 = 0x18 -> SFPDVEUB). Wait for FD6C.5
        # (test finished), as a driver waiting at key-on would; 3 s at most.
        dw, db = self.A.get('DVE_DONE') or (0xFD6C, 5)
        while wait_dve and not (R(self.e, dw) >> db) & 1 and self.e.states < 120_000_000:
            self.run(400_000, hook=hook)
        self.e.crank(250, cc=(15,), bits=(15,)); self.run(3_000_000, hook=hook)
        # Start flare: the engine holds `rpm` for FLARE_S before the idle model takes it down. The
        # ECU only ends the start when nmot passes a TMOT curve: 20FWHJ 0x7921E, NMOT > 20 (800 rpm,
        # curve 0x1B21F) -> B_STEND FD8A.12. With the idle model stepping down at once from the
        # ECU's still-lagging rpm, nmot topped out at 684 rpm, the start never ended, and with it the
        # dew-point integrator (3047EC, cleared while FD8A.11 at 0x3F40E), the sensor-ready chain
        # and lambda control (FD40.15 / B_LR) never came.
        self.e.crank(rpm, cc=(15,), bits=(15,))
        fi = getattr(hook, 'follow_idle', None)
        if fi: hook.follow_idle = False
        t0 = self.e.states / self.e.clock_hz()
        while self.e.states / self.e.clock_hz() < t0 + self.FLARE_S:
            self.run(200_000, hook=hook)
        if fi: hook.follow_idle = fi
        self.run(4_000_000, hook=hook)
    FLARE_S = 0.5

class CoolantWarmup:
    """Lumped coolant temperature (one thermal mass, engine block + ~8 l coolant).
    Heat in: a share of the fuel energy, from the engine model's air flow (kg/h, lambda 1).
    Heat out: a small loss to ambient, plus the radiator once the thermostat opens
    (OPEN_C -> FULL_C), which holds the coolant near 90 C. 50GPHJ idling from 20 C: ~0.4 K/s
    during catalyst heating (high air flow, first ~40 s), then ~0.055 K/s at plain idle
    (~10 kg/h air, ~2.4 kW into the coolant): 20 -> 80 C in roughly 20 minutes of idling."""
    C_J_K = 45e3          # J/K: ~8 l coolant (33 kJ/K) + the hot part of the block
    SHARE = 0.30          # of the fuel energy into the coolant
    LOSS = 5e-4           # 1/s, to ambient with the thermostat shut
    OPEN_C, FULL_C, RAD = 86.0, 96.0, 0.08   # thermostat, radiator 1/s when fully open
    def __init__(self, ambient_c):
        self.amb = ambient_c; self.t = ambient_c; self.last = None
    def step(self, now_s, mdot_kg_h):
        if self.last is None: self.last = now_s
        dt = now_s - self.last; self.last = now_s
        if dt <= 0: return self.t
        q = self.SHARE * (mdot_kg_h / 3600.0) / 14.7 * 43e6          # W into the coolant
        op = max(0.0, min(1.0, (self.t - self.OPEN_C) / (self.FULL_C - self.OPEN_C)))
        k = self.LOSS + op * self.RAD
        self.t += dt * (q / self.C_J_K - k * (self.t - self.amb))
        return self.t


class LsuSensor:
    """Wideband (LSU) ceramic temperature and its internal resistance.
    Ceramic: first-order lag (TAU) toward the exhaust gas temperature, plus HEAT_RISE while the
    heater is on (full duty from 20 C reaches 780 C in ~12 s, as an LSU 4.9 lights off in ~10 s;
    full duty settles ~1000 C over the gas, so the ECU's heater loop runs ~45-65 % at idle).
    Exhaust gas at the sensor: lags (GAS_TAU) toward 300 C + 4 C per kg/h of air (idle ~340 C,
    850 C max); with the engine stopped it cools toward the coolant.
    Ri: Arrhenius, Ri / Ri(T_HOT) = exp(EA (1/T - 1/T_HOT)); cold, the CJ125's output saturates.
    TAU 20 s (was 9): with 9 s the ECU's heater loop limit-cycled, the ceramic swinging +-25 K
    every few seconds around ~790 C, so TKERLSU_W kept leaving the heater check window (685..800 C
    for 60 s, 0x686A4 on 50GPHJ) and the upstream heater check (SFPHSV) never completed; at 20 s
    it holds within +-2 K (light-off from 20 C now ~25 s at full power). HEAT_TAU smooths the
    heater output bit a little."""
    T_HOT, EA, TAU, HEAT_RISE, GAS_TAU, HEAT_TAU = 780.0, 11600.0, 20.0, 1030.0, 40.0, 0.05
    def __init__(self, t0):
        self.t = t0; self.gas = t0; self.last = None; self.cal = None; self.heat = 0.0
    def step(self, now, heater_on, mdot, coolant_c):
        if self.last is None: self.last = now
        dt = now - self.last; self.last = now
        if dt <= 0: return self.t
        tgt = min(850.0, 300.0 + 4.0 * mdot) if mdot > 0 else coolant_c
        self.gas += (tgt - self.gas) * min(1.0, dt / self.GAS_TAU)
        self.heat += ((1.0 if heater_on else 0.0) - self.heat) * min(1.0, dt / self.HEAT_TAU)
        eq = self.gas + self.HEAT_RISE * self.heat
        self.t += (eq - self.t) * min(1.0, dt / self.TAU)
        return self.t
    def ri_ratio(self, t):
        return math.exp(min(30.0, self.EA * (1.0 / (t + 273.0) - 1.0 / (self.T_HOT + 273.0))))


class DmtlPump:
    """DM-TL leak-check pump as the ECU sees it: its current, read through the monitoring module
    (`Car.um_adc`). Raw counts of the module's 10-bit conversion (50GPHJ: IPTES_W = raw x 23.67).
    The pump runs in the leak test's measuring states (ISADMTL 20..49). With the change-over valve
    at rest (B_DMTLMV = 0) it pumps through the 0.5 mm reference orifice: a steady current REF.
    With the valve switched it pumps into the tank: the current starts below REF (free flow) and
    climbs as the tank pressurises; a tight tank ends above REF (pass), a leak bigger than the
    reference stays below it. `leak` = 0 tight, 1 = the size of the reference orifice."""
    REF = 175; OFF = 4; START = 0.70; TIGHT = 1.40; TAU = 150.0   # REF: IPTES ~4140, inside the 50GPHJ window 2458..6554 (0x2426A / 0x24268)
    leak = 0.0
    def __init__(self, isa, mv):
        self.isa, self.mv = isa, mv; self.t_tank = None
    def raw(self, car):
        e = car.e; now = e.states / e.clock_hz()
        st = B(e, self.isa)
        if not 20 <= st < 50:
            self.t_tank = None; return self.OFF
        if not (B(e, self.mv[0]) >> self.mv[1]) & 1:
            self.t_tank = None; return self.REF
        if self.t_tank is None: self.t_tank = now
        end = self.TIGHT - (self.TIGHT - 0.85) * min(1.0, self.leak)
        x = 1.0 - math.exp(-(now - self.t_tank) / self.TAU)
        return int(round(self.REF * (self.START + (end - self.START) * x)))


class PostSensor:
    """Post-cat narrowband (heated, switching type): ceramic lags (TAU) toward the gas after the
    catalyst (~0.8 x the LSU's gas temperature) plus HEAT_RISE with the ECU's post-cat heater
    output on (HEAT_POST, 50GPHJ FD2E.6). Its voltage swing fades in between ~250 and 350 C.
    The heater adds HEAT_RISE x (1 - gas part / GAS_HOT): ~350 K in cool gas, less as the exhaust
    itself heats the tip (17 Dec, round 4: was a flat +650 C, which put the ceramic near
    1100 C with the heater on and the sensor's Ri near 0; a heated post-cat sensor runs about
    400..700 C)."""
    TAU, HEAT_RISE, GAS_HOT = 20.0, 350.0, 900.0
    def __init__(self, t0): self.t = t0; self.last = None
    def step(self, now, heater_on, gas_c):
        if self.last is None: self.last = now
        dt = now - self.last; self.last = now
        if dt > 0:
            g = 0.8 * gas_c
            eq = g + (self.HEAT_RISE * max(0.0, 1.0 - g / self.GAS_HOT) if heater_on else 0.0)
            self.t += (eq - self.t) * min(1.0, dt / self.TAU)
    def active(self): return max(0.0, min(1.0, (self.t - 250.0) / 100.0))


class CanFrames:
    """Frames the rest of the car sends the ECM (CAN2 receive objects, 50GPHJ). Signal layout
    from the ECM's Volcano descriptors (page 4 + handle: [+3] bytes, [+4] last byte in the frame
    buffer, [+6]/[+8] update-bit mask/byte, [+0xA] frame-received byte); bit b0 = LSB of the
    last data byte, as in the Volvo lists.
      0x00E24026 ABS:  VehicleSpeedABS bytes 6-7, 0.01 km/h (handle 0x624 -> 0x3025AA -> VFZG_W,
                       1/128 km/h); update bit byte 2 bit 6; QF byte 4 bits 2-3 = 01.
      0x00224024 BCM:  brake pedal sensor; update bit byte 1 bit 6 (handle 0x2CE) -> A56C.12;
                       QF_UBPAC byte 4 bits 3-4 = 3 (0xC5F78 wants 3). Without it SFPBREMS.
      0x11100024 SWM:  cruise buttons byte 6 bits 2-6 (0 = none pressed; 0x1E all = lever
                       fault), check byte 4 bits 2-6 = ~buttons, sequence byte 3 bits 2-4,
                       update bit byte 6 bit 7 (handle 0x2EA -> FD26.14). Without it SFPFGRH.
      0x10A2407C CEM:  global parameters, block number in byte 0. Block 1 bytes 6-7 =
                       SignalConfigID, compared (0x5705E) with the ECM's nodeconfID (handle 0x41E,
                       0x010A on 50GPHJ) and with its complement; both must arrive or the
                       identifier check times out (0x57938, SFPIDE)."""
    EVERY = 7                      # bench chunks between frames: ~10 ms at SPI 3 (20 ms was too
                                   # slow for the brake frame check: missed cycles -> SFPBREMS)
    def __init__(self, car):
        self.car = car; self.n = 0; self.gen = None
        import re
        m = re.search(rb'\xD7\x40(.)\x00\x25\x8F(..)\xE6\xF4\x10\x00', car.f, re.S)
        self._alive = ((m.group(1)[0] << 14) | (int.from_bytes(m.group(2), 'little') & 0x3FFF)) if m else None
        self._alive_b2 = None
        self.nodeconf = nodeconf_id(car.f) or 0x010A
        # B_AUTGET (automatic gearbox), from this software's own PID table (FD00.4 on the 2003+
        # builds). Gearbox frames are sent / corrected only while the ECU has it set.
        sw = car.A.get('_software') or addrs.software_name(car.f)
        v = addrs._pid(sw).get('B_AUTGET') if sw else None
        self._autget = v if isinstance(v, tuple) else None

    def automatic(self):
        if self._autget is None: return False
        a, b = self._autget
        return bool((R(self.car.e, a) >> b) & 1)

    def listening(self):
        """Extended IDs of the ECU's valid receive objects on both CAN modules."""
        bus = self.car.bus; ids = set()
        for base, _ in canbus.MODULES:
            for k in range(1, 16):
                o = base + 16 * k
                if bus.field(o, 3) == canbus.SET and not bus.r8(o + 6) & 8:
                    ids.add(bus.obj_id(o)[0])
        return ids

    def step(self, k):
        if k % self.EVERY: return
        if self.gen is None:
            ids = self.listening()
            if 0x00E24026 in ids: self.gen = 'P2-2005'
            elif 0x00A24026 in ids: self.gen = 'N3T'
            elif 0x00300036 in ids: self.gen = 'P2-early'
            elif ids and k > 2000: self.gen = 'other'
            if self.gen is None: return
        self.n += 1
        if self.gen == 'P2-2005': self.step_2005()
        elif self.gen == 'N3T': self.step_n3t()
        else: self.step_mapped()

    MAPPED = None                  # {target id: reference id}, set on first step_mapped
    # 1999-2002 builds take a signal as new when its update bit changes, not while it is set:
    # 10MMHJ's vehicle-speed flag (handle 0x43A -> 0x90F4.7 -> 0x8F34.9) never rose with the bit
    # held at 1, and SFPSF5T stored after ~6 s. The bench sends every update bit 1, 0, 1, 0 ...
    TOGGLE = True
    def step_mapped(self):
        """1999-2002 builds and the frame sets the bench has no list for (20K*, 20FEMH): the N3T
        and early generators fill their frames, and canmap refills each into the frame of this
        file that shares the most signals with it, with the file's own update bits set."""
        import canmap
        if self.MAPPED is None:
            self.lay = canmap.layout(self.car.f)
            own = set(canmap.REF) & set(self.lay) if self.gen == 'P2-early' else set()
            self.MAPPED = canmap.plan(self.lay, own)
            self.by_ref = collections.defaultdict(list)
            for t, r in self.MAPPED.items(): self.by_ref[r].append(t)
        bus = self.car.bus; sent = []
        real = bus.send; bus.send = lambda i, d: sent.append((i, bytes(d)))
        try:
            if self.gen == 'P2-early': self.step_early()
            else: self.step_n3t(); self.step_early()
        finally:
            bus.send = real
        done = set()
        if not hasattr(self, 'tog'): self.tog = collections.Counter()
        if self.gen == 'P2-early' and self.automatic():
            tcm = self.tcm_frame(self.TCM_EARLY)
            if tcm:                        # sent as built, instead of the mapped fill
                t = self.TCM_EARLY; done.add(t); self.tog[t] += 1
                if self.TOGGLE and self.tog[t] % 2: tcm = canmap.clear_updates(tcm, self.lay[t])
                real(t, tcm)
        etm = getattr(self.car, 'etm', None)
        if self.gen == 'P2-early' and etm is not None:
            # the throttle module's frames (Etm), built from this file's layout, update bits toggled
            for t, vals in ((Etm.RX_ETM, {(16, 13): etm.code(), (32, 8): etm.pedal_pwm(), (56, 3): 3}),
                            (Etm.RX_MON, {(32, 16): 0xAAAA})):
                sigs = self.lay.get(t)
                if not sigs: continue
                v = 0
                for l, w, u in sigs:
                    v |= (vals.get((l, w), 0) & ((1 << w) - 1)) << l
                    if u is not None: v |= 1 << u
                d = v.to_bytes(8, 'big'); done.add(t); self.tog[t] += 1
                if self.TOGGLE and self.tog[t] % 2: d = canmap.clear_updates(d, sigs)
                real(t, d)
        for i, d in sent:
            if i in canmap.GLOBAL:
                if i in self.lay or i in self.listening_ids(): real(i, d)
                continue
            for t in self.by_ref.get(i, ()):
                if t in done: continue
                done.add(t)
                d2 = canmap.fill(d, canmap.REF[i], self.lay[t], same=(t == i))
                if i in self.TCM_REFS and t != i and self.automatic():
                    d2 = self.no_torque_limit(d2, self.lay[t])
                self.tog[t] += 1
                if self.gen == 'P2-early' and self.TOGGLE and self.tog[t] % 2:
                    d2 = canmap.clear_updates(d2, self.lay[t])
                real(t, d2)
        if self.gen == 'P2-early':         # own frames with no layout found: as written
            for i, d in sent:
                if i not in done and i not in canmap.GLOBAL and i not in self.MAPPED: real(i, d)

    # Gearbox (TCM) frames of the N3T list. Every 10-bit signal in them is a torque value, 0x1FF =
    # no limit. A frame of another set mapped onto one of them can carry a torque field the N3T
    # frame has elsewhere, which the plain fill leaves at 0 = limit to zero torque: 20KPSC's
    # 0x0042C02A b48-57 is the TCM torque-limit request (MKGES_TCM), so the automatic 20K* builds
    # sat at throttle 11 %, rl 5 at 4000 rpm with no fault stored.
    TCM_REFS = (0x0080402A, 0x02A00022)

    @staticmethod
    def no_torque_limit(payload, sigs):
        v = int.from_bytes(payload, 'big')
        for l, w, _ in sigs:
            if w == 10: v = (v & ~(0x3FF << l)) | (0x1FF << l)
        return v.to_bytes(8, 'big')

    # 2005+ gearbox frame 0x00C0402A, signals as the ECU's receive descriptors give them (canmap),
    # found by sending marker values (60GPHJ): b0-9 -> MKGS_TCM and b16-25 -> MKGES_TCM / MKMX_TCM
    # (raw - 512; 0x3FF = 511 = no limit, as the N3T builds read), b26-28 = gear (GEAR_TCM /
    # GANGAUTI). Without it the automatic 2005+ builds read gear 0: engine-speed limit B_NMAX on,
    # torque cut, throttle ~19 % and rl 29 at 4000 rpm on 60GPHJ, with no fault stored.
    TCM_2005 = 0x00C0402A
    # 1999-2002 gearbox frame 0x0020003A (10MMHJ), found the same way: b0-9 -> MKGS_TCM, b16-25 ->
    # MKGES_TCM / MKMX_TCM (raw, 0x1FF = 511 = no limit), b10-12 = gear. The plain mapping filled
    # it from the brake frame: torque cut (MIFA 57000 -> MISOLV 7500), throttle 11 %, rl 20.
    TCM_EARLY = 0x0020003A
    TCM_VALUES = {TCM_2005: {(0, 10): 0x3FF, (16, 10): 0x3FF, (26, 3): 3},
                  TCM_EARLY: {(0, 10): 0x1FF, (16, 10): 0x1FF, (10, 3): 3}}

    def tcm_frame(self, ident):
        """Gearbox frame `ident` for this file's layout (gear 3, no torque limit, 2-bit flags 01,
        update bits set), or None where the ECU does not listen for it or lacks those signals."""
        if not hasattr(self, '_tcm'): self._tcm = {}
        if ident not in self._tcm:
            self._tcm[ident] = None
            if ident in self.listening_ids():
                import canmap
                sigs = canmap.layout(self.car.f).get(ident) or []
                vals = self.TCM_VALUES[ident]
                if all(any((l, w) == k for l, w, _ in sigs) for k in vals):
                    v = 0
                    for l, w, u in sigs:
                        v |= vals.get((l, w), 1 if (w == 2 and u is None) else 0) << l
                        if u is not None: v |= 1 << u
                    self._tcm[ident] = v.to_bytes(8, 'big')
        return self._tcm[ident]

    def tcm_2005(self):
        return self.tcm_frame(self.TCM_2005)

    _ids = None
    def listening_ids(self):
        if self._ids is None: self._ids = self.listening()
        return self._ids

    FUEL = 0x30                    # each fuel level signal (TFST / TFST2, raw); 2 x 0x60 read as an over-full tank
    def step_2005(self):
        bus = self.car.bus
        v = max(0, min(0xFFFF, int(self.car.speed * 100)))
        bus.send(0x00E24026, bytes([0, 0, 0x40, 0, 0x04, 0, v >> 8, v & 0xFF]))
        bus.send(0x00224024, bytes([0, 0x40, 0, 0, 0x18, 0, 0, 0]))
        if self.n % 2: return              # the rest every ~20 ms
        btn = 0
        bus.send(0x11100024, bytes([0, 0, 0, ((self.n >> 1) & 7) << 2, ((~btn) & 0x1F) << 2, 0, 0x80 | (btn << 2), 0]))
        if self.automatic():
            tcm = self.tcm_2005()
            if tcm: bus.send(self.TCM_2005, tcm)
            # Gearbox frame 0x11000022 (Z5 / Z6: 0x3025AE bit 12 only with it received; without,
            # SFPMFB stored at 2 s): 10-bit field 0x3FF, 2-bit flags 01, update bits set.
            if 0x11000022 in self.listening_ids():
                if not hasattr(self, '_f11'):
                    import canmap
                    v = 0
                    for l, w, u in canmap.layout(self.car.f).get(0x11000022) or []:
                        v |= (0x3FF if w == 10 else (1 if (w == 2 and u is None) else 0)) << l
                        if u is not None: v |= 1 << u
                    self._f11 = v.to_bytes(8, 'big')
                bus.send(0x11000022, self._f11)
        if self.n % 10 == 0:
            idv = self.nodeconf if self.n % 20 == 0 else (~self.nodeconf) & 0xFFFF
            bus.send(0x10A2407C, bytes([0x01, 0, 0, 0, 0, 0, idv >> 8, idv & 0xFF]))
        if self.n % 10 == 4:
            # Fuel levels (CEM, 0x11220028 on 50GPHJ; descriptors 0x368 / 0x376 / 0x384 / 0x392):
            # TFST2 b0-7 (update b53), TFST b8-15, QF_TFST2 b34-35 = 3, QF_TFST b36-37 = 3 (0x58CD0:
            # B_CIKP.0 / .1 only with QF 3; otherwise SFPFST type 2 stores at ~95 s).
            # Without it TFST / TFST2 stay 0xFF, B_FSTTVAL is never set, SFPFST (3403) stores
            # at ~95 s and the evap leak test (DM-TL) is never requested at key-off.
            if 0x11220028 in self.listening():
                bus.send(0x11220028, self.frame({0: (8, self.FUEL), 8: (8, self.FUEL), 53: (1, 1), 34: (2, 3), 36: (2, 3)}))

    def step_n3t(self):
        """2003-2004 builds (40LRHJ, 20NCHJ, ...): frames and bits from the Bosch ME7.0.1 N3T CAN
        signal list (project file "Volvo ME7.0.1 CAN.pdf"); bit b0 = LSB of the last byte."""
        bus = self.car.bus
        v = max(0, min(0xFFFF, int(self.car.speed * 100)))
        # BCM_HS_02: VehicleSpeedABS b0-15 (0.01 km/h), QF b52-53 = 01, update b59
        bus.send(0x00A24026, bytes([0x08, 0x10, 0, 0, 0, 0, v >> 8, v & 0xFF]))
        # BCM_HS_05: ABS/AYC mode 0 (update b11 / b15), booster update b31, brake pedal sensor
        # b40-47 = 0 (update b48, QF b54-55 = 3), MechSensorCheckStat b56 = 1, update b59/b61/b63
        bus.send(0x00224024, bytes([0xA9, 0xC1, 0, 0, 0x80, 0, 0x88, 0]))
        if self.n % 2: return
        # CEM_HS_05F: cruise buttons b0-4 = 0, sequence b5-7, check b8-12 = ~buttons, update b13
        btn = 0; seq = (self.n >> 1) & 7
        bus.send(0x00E00024, bytes([0, 0, 0, 0, 0, 0, 0x20 | ((~btn) & 0x1F), (seq << 5) | btn]))
        # CEM_HS_02: IgnitionKeyPosition b32-34 = 6 (II), update b35, QF b30-31 = 01
        bus.send(0x01E2402C, bytes([0, 0, 0, 0x0E, 0x40, 0, 0, 0]))
        # Automatic builds (40LRHJ XC90 ...) listen for the gearbox too; without it the ECM sets
        # SFPMFB (530B, MIL external request line). TCM_HS_02: TorqueControl b0-9 = 0x1FF (no
        # control, u55), gear b10-12 = 3 (u13), speed b16-23 (u27, frame flag b24), lever b32-35
        # = D (u31), engaged b36 (u37), QF b38-39 / b50-51 = 01, torque limit b40-49 = 0x1FF.
        # TCM_HS_03: max torque b0-9 = 0x1FF (u42), oil 85 C b16-23 (u37), QF b32-33 = 01, MIL
        # request b36 = 0 (u41), gearbox mode b43-44 = 0 (u45).
        F = self.frame; kmh = max(0, min(255, int(self.car.speed)))
        bus.send(0x0080402A, F({0: (10, 0x1FF), 55: (1, 1), 10: (3, 3), 13: (1, 1), 16: (8, kmh), 27: (1, 1),
                                24: (1, 1), 32: (4, 7), 31: (1, 1), 36: (1, 1), 37: (1, 1), 38: (2, 1),
                                40: (10, 0x1FF), 50: (2, 1), 54: (1, 1)}))
        bus.send(0x02A00022, F({0: (10, 0x1FF), 42: (1, 1), 16: (8, 85 + 60), 37: (1, 1), 32: (2, 1),
                                41: (1, 1), 45: (1, 1)}))
        if self.n % 10 == 0:
            # CEM_HS_04F GlobalParametersHS: block 1 = SignalConfigID (and its complement in turn),
            # block 2 = outdoor temperature b32-41 (0.25 C, 20 C), QF b42-43 = 01
            idv = self.nodeconf if self.n % 20 == 0 else (~self.nodeconf) & 0xFFFF
            bus.send(0x0242C07C, bytes([0x01, 0, 0, 0, 0, 0, idv >> 8, idv & 0xFF]))
        if self.n % 10 == 4:              # block 2 in its own step: one receive object holds one frame
            t = int(20 / 0.25)
            bus.send(0x0242C07C, bytes([0x02, 0, 0x04 | (t >> 8), t & 0xFF, 0, 0, 0, 0]))
            # CEM_HS_03: fuel levels 48 l (b0-7 / b8-15), QF 3 = valid (b28-29, b30-31; QF 01 left
            # the 2003-04 fuel level counter 0x301816 running: ECM-4050), transponder ID correct
            # b32 (update b33, byte 3: unchanged)
            bus.send(0x02620028, bytes([0, 0, 0, 0x03, 0xF0, 0, 0x60, 0x60]))
        if self._alive is not None and 0x0162402A in self.listening_ids():
            # 0x0162402A (2003-04): byte 1 = ~(sum of bytes 2..7), alive counter b44-47 checked
            # against the ECU's own expected counter (50QFHJ 0x53530: off by more than 1 for 4
            # runs -> ECM-550A). Our frame period is not the ECU's task period, so the counter
            # follows the ECU's expected value + 1, sent when that changes. All signals 0.
            b2 = ((B(self.car.e, self._alive) + 1) & 15) << 4
            if b2 != self._alive_b2:
                self._alive_b2 = b2
                bus.send(0x0162402A, bytes([0, (~b2) & 0xFF, b2, 0, 0, 0, 0, 0]))

    @staticmethod
    def frame(fields):
        """8 data bytes from {lsb: (width, value)} in Volvo bit numbering (b0 = LSB of byte 7)."""
        v = 0
        for lsb, (w, x) in fields.items(): v |= (x & ((1 << w) - 1)) << lsb
        return v.to_bytes(8, 'big')

    def step_early(self):
        """1999-2002 builds (20FWHJ, 10ERHJ, 10J0MG, 30EUHJ, 10MMHJ, ...): one CAN bus. No signal
        list in the project; the layout is read from the ECU's own Volcano receive descriptors
        (page 4: type 0x15/0x11, bit offset, top pad, bytes, last byte in the frame buffer,
        update mask / byte) and matched to the N3T signals by position and size (40LRHJ decodes to
        exactly the Bosch N3T list the same way). Every update bit is set."""
        bus = self.car.bus; F = self.frame
        v = max(0, min(0xFFFF, int(self.car.speed * 100)))
        # ABS: speed b0-15 (u56), torque request b16-25 (0x1FF = none), QF b26-27 = 01, brake
        # pedal sensor b32-39 = 0 (u55), mode flags b40/42/44/46/50 = 0 with their update bits,
        # sensor check b54 = 1
        bus.send(0x00300036, F({0: (16, v), 56: (1, 1), 16: (10, 0x1FF), 26: (2, 1), 32: (8, 0), 55: (1, 1),
                                41: (1, 1), 43: (1, 1), 45: (1, 1), 47: (1, 1), 51: (1, 1), 54: (1, 1)}))
        if self.n % 2: return
        btn = 0; seq = (self.n >> 1) & 7
        # cruise buttons b0-4 (u5), sequence b8-10, check b16-20 = ~buttons
        bus.send(0x00C00024, F({0: (5, btn), 5: (1, 1), 8: (3, seq), 16: (5, (~btn) & 0x1F)}))
        # CEM: immobilizer data b0-14 (u15), key position b32-34 = 6 (u35), QF b30-31 = 01, b40 (u41)
        bus.send(0x0050003C, F({15: (1, 1), 30: (2, 1), 32: (3, 6), 35: (1, 1), 41: (1, 1)}))
        if self.n % 10 == 0:
            idv = self.nodeconf if self.n % 20 == 0 else (~self.nodeconf) & 0xFFFF
            bus.send(0x00D0007C, bytes([0x01, 0, 0, 0, 0, 0, idv >> 8, idv & 0xFF]))
        if self.n % 10 == 4:              # block 2 in its own step: one receive object holds one frame
            t = int(20 / 0.25)
            bus.send(0x00D0007C, bytes([0x02, 0, 0x04 | (t >> 8), t & 0xFF, 0, 0, 0, 0]))
            # fuel levels 48 l (b0-7 u39, b8-15), QF b28-29 / b30-31 = 01, b32-33 = 1 (u35), b36 (u37)
            bus.send(0x0100002A, F({0: (8, 0x60), 39: (1, 1), 8: (8, 0x60), 28: (2, 1), 30: (2, 1),
                                    32: (2, 1), 35: (1, 1), 37: (1, 1), 51: (1, 1)}))


_OC = {}
def outdoor_curve(f):
    """(axis, values) of the outdoor-temperature curve (WTUM byte -> TUMLIN), from the code
    MOV R12,#ofs / MOV R13,#seg / MOVBZ R14,WTUM / CALLS that reads it, or None. Only where
    this software's PID table names WTUM and TUMLIN and the curve has 8..30 points."""
    import re
    k = hash(f[0x20000:0x28000])
    if k in _OC: return _OC[k]
    out = None
    sw = addrs.software_name(f)
    p = addrs._pid(sw) if sw else {}
    wt = p.get('WTUM')
    if isinstance(wt, int) and isinstance(p.get('TUMLIN'), int):
        for m in re.finditer(rb'\xe6\xfc(..)\xe6\xfd(.)\x00\xc2\xfe(..)\xda', f, re.S):
            if int.from_bytes(m.group(3), 'little') & 0x3FFF == wt & 0x3FFF:
                a = m.group(2)[0] * 0x4000 + (int.from_bytes(m.group(1), 'little') & 0x3FFF)
                n = f[a]
                if 8 <= n <= 30:
                    out = (list(f[a + 1:a + 1 + n]), list(f[a + 1 + n:a + 1 + 2 * n]))
                break
    _OC[k] = out
    return out


def coolant_inverse(f, cc):
    """[cold, hot] tables: TMOTLIN byte (0-255) -> raw ADC 0-1023, from the eight byte curves
    (n, n axis bytes on raw & 0xFF, n values; curve q for raw >> 8 = q), interpolated as the
    ECU's lookup (0x40F9A on 40LRHJ) does. Each target gets the raw whose reading is closest,
    nearest the middle of its quarter on a tie."""
    def val(base, x):
        n = f[base]; ax = f[base + 1:base + 1 + n]; vs = f[base + 1 + n:base + 1 + 2 * n]
        if x <= ax[0]: return vs[0]
        if x >= ax[-1]: return vs[-1]
        for i in range(n - 1):
            if ax[i] <= x <= ax[i + 1]:
                return vs[i] + (vs[i + 1] - vs[i]) * (x - ax[i]) / max(1, ax[i + 1] - ax[i])
        return vs[-1]
    out = []
    for key in ('cold', 'hot'):
        reading = [val(cc[key][r >> 8], r & 0xFF) for r in range(1024)]
        inv = []
        for t in range(256):
            inv.append(min(range(1024), key=lambda r: (abs(reading[r] - t), abs((r & 0xFF) - 128))))
        out.append(inv)
    return out


def nodeconf_id(f):
    """The ECM's own nodeconfID (Volcano constant compared with the CEM's SignalConfigID): found
    by the check that loads it (MOV R12, #handle; CALLS lookup; MOV [mem], R4; NEG R4; SUB R4, #1)
    and read the way the lookup reads it (descriptor at page 4 + handle, type 2: the two bytes
    in front of / at its pointer). 0x010A on the 2005+ builds, 0x0107 on 40LRHJ / 20NCHJ,
    0x0103 on 10MMHJ / 20FWHJ."""
    import re
    ph = lambda p: 0x10000 + p if p < 0x4000 else 0x14000 + (p & 0x3FFF) if p < 0x8000 else None
    for m in re.finditer(re.escape(bytes.fromhex('81402841')), f):
        i = m.start()
        if f[i - 4:i - 2] == b'\xf6\xf4' and f[i - 12:i - 10] == b'\xe6\xfc' and f[i - 8] == 0xDA:
            d = ph(f[i - 10] | f[i - 9] << 8)
            if d is None or f[d + 3] != 2: continue
            a = ph(f[d + 4] | f[d + 5] << 8)
            if a is None: continue
            sh, b1 = f[d + 2], f[d + 1]
            return ((((f[a - 1] << 8) | f[a]) << sh) & 0xFFFF) >> (b1 + sh)
    return None

class KnockIC:
    """Knock evaluation IC: integrator output on on-chip ADC channel 15, read by injection
    (0x3FDA8, R12 = 15) at window start (0x7A772 -> IKRMA) and window end (0x7A602 -> 0x3026B4).
    The window is P8.0, set and cleared by the CC16 ISR at 0x7A70A (length TMFLN_W). Checks:
      offset:    IKRMA within 37 +- 12 (>>2 units)                       -> SFPKROF
      sensor:    RKRN_W per cylinder within rpm limits (cylinders 1-2 sensor 1, 3-5 sensor 2) -> SFPKS1/2
      zero test: rise over a window / TMFLN_W (IGOD_W) above curve 0x162A0 -> SFPKROF
      test pulse (P3.5 set for the window): rise >= 189                    -> SFPKRTP
      zero test (P3.6 set for the window, B_DNT FD42.0: the IC input is grounded): the rise over
        the window / TMFLN_W (IGOD_W, 0x7A592) must stay BELOW curve 0x162A0 (0x7C1B6) -> SFPKRNT.
        With engine noise in that window too, SFPKRNT stored once rpm passed DKROKU (16 Dec).
    A constant ch15 gave SFPKROF -> knock safety mode (B_KRDWS, FD42.14) -> nmax 6000 and a
    torque cut at ~5900 rpm. The value is set on the P8.0 edges, so the reads see it exactly."""
    BASE = 148                     # raw at window start (IKRMA 37, as in the real-car dumps)
    # Engine noise as the ECU's normalised reference RKRN_W (= RKR << (6 - VKR)) at 3000 rpm,
    # rising with rpm^2. The knock-sensor check (0x7C50A) wants RKRN_W between the rpm limits
    # 0x3028DE (low) and 0x3028DC (high): about 24..3700 at 3000 rpm, 200..7000 at 6000.
    RKRN_3000 = 300.0
    CYL_OFS = 1                    # 0x301518 already points at the next cylinder at window end
    PULSE = 1200.0                 # raw counts per ms extra while the test pulse is on
    ZERO_RISE = 4                  # raw rise in a zero-test window (input grounded: offset only)
    # Knock events (16 Dec): knock = None or (prob, size[, cyl]): in a measurement window of
    # cylinder cyl (ECU index 0..4, None = any) the noise rise is multiplied by 1 + size with
    # chance prob. Set by Engine.spark_knock from the spark advance, or by hand.
    knock = None
    knocks = 0
    spark = None                   # callable(cyl) -> (prob, size) or None: Engine.spark_knock
    def __init__(self, e, A=None):
        self.e = e; self.t0 = None; self.pulse = False; self.A = A or addrs.REF
        self.ms = 1 / 40000.0          # e.states counts 40 MHz clocks (see engine.STEP_S)
        cpu = e.cpu
        for pa, f in list(cpu.write_hooks.items()):
            if pa in (0xFFC4, 0xFFD4): cpu.write_hooks[pa] = self._wrap(f)
        e.adc(15, self.BASE)
    def _wrap(self, f):
        def w(a, v, m):
            cpu = self.e.cpu
            old = cpu._r16i(a); f(a, v, m); new = cpu._r16i(a)
            if a == 0xFFD4 and (old ^ new) & 1:
                if new & 1:
                    self.t0, self.pulse = self.e.states, bool(cpu._r16i(0xFFC4) & 0x20)
                    self.zero = bool(cpu._r16i(0xFFC4) & 0x40)
                    self.e.adc(15, self.BASE)
                elif self.t0 is not None:
                    # the IC gain follows the ECU's gain stage VKR (0x301530 + cylinder 0x301518):
                    # one stage doubles the signal, so RKR settles where the ECU expects it
                    dt = (self.e.states - self.t0) * self.ms
                    A = self.A
                    n = max(600.0, cpu._r16i(A['NMOT_W']) * 0.25)
                    cyl = (self.e.cpu.phys_read8(A['KR_CYL']) + self.CYL_OFS) % 5 if A.get('KR_CYL') else 0
                    vkr = self.e.cpu.phys_read8(A['VKR_1'] + cyl) if A.get('VKR_1') else 6
                    rise = 4 * self.RKRN_3000 * (n / 3000.0) ** 2 * 2.0 ** (vkr - 6)
                    kn = self.knock
                    if kn is None and self.spark is not None and not getattr(self, 'zero', False):
                        kn = self.spark(cyl)                 # Engine.spark_knock: knock from the spark advance
                    if kn and not getattr(self, 'zero', False):
                        pk, sz = kn[0], kn[1]
                        kc = kn[2] if len(kn) > 2 else None
                        if (kc is None or kc == cyl) and random.random() < pk:
                            rise *= 1.0 + sz; self.knocks += 1
                    if getattr(self, 'zero', False): rise = self.ZERO_RISE
                    if self.pulse: rise += dt * self.PULSE
                    self.e.adc(15, min(1023, int(self.BASE + rise)))
            if a == 0xFFC4 and new & 0x20 and self.t0 is not None and cpu._r16i(0xFFD4) & 1:
                self.pulse = True
            if a == 0xFFC4 and new & 0x40 and self.t0 is not None and cpu._r16i(0xFFD4) & 1:
                self.zero = True
        return w

class CJ125:
    """Bosch CJ125 wideband lambda interface on SSC, chip select P2.7 (16-bit frames, PEC0/PEC4).
    The ECU's parser (0x6EAC8) expects the command byte echoed in the high byte of the answer:
    0x48 IDENT -> 0x63, 0x78 DIAG -> 0xFF (no fault), 0x56/0x5A write INIT1/INIT2 (echo),
    0x6C/0x7E read INIT1/INIT2 back."""
    def __init__(self): self.init1 = 0; self.init2 = 0
    def select(self, on): pass
    def xfer(self, v):
        cmd, data = (v >> 8) & 0xFF, v & 0xFF
        if cmd == 0x48: return 0x4863
        if cmd == 0x78: return 0x78FF
        if cmd == 0x56: self.init1 = data; return v
        if cmd == 0x5A: self.init2 = data; return v
        if cmd == 0x6C: return 0x6C00 | self.init1
        if cmd == 0x7E: return 0x7E00 | self.init2
        return v

class Coolant:
    """Dual-range coolant NTC. The ECU (0x93FDA) linearises ch13 with curve 0x23CD4 and,
    above a threshold, sets 0x301636.0 / FD8E.2 (switches the pull-up) and uses curve
    0x23C82 instead. Each curve: 20 raw-ADC axis words, then 20 words of TMOT x256."""
    def __init__(self, flash, A=None):
        import struct
        A = A or addrs.REF
        self.curves = []
        for base in (A.get('TMOT_CURVE') or addrs.REF['TMOT_CURVE'], A.get('TMOT_CURVE2') or A.get('TMOT_CURVE') or addrs.REF['TMOT_CURVE2']):
            n = struct.unpack_from('<H', flash, base)[0] & 0xFF
            if not 2 <= n <= 40: n = 20
            ax = struct.unpack_from('<%dH' % n, flash, base + 2)
            val = [v / 256.0 for v in struct.unpack_from('<%dH' % n, flash, base + 2 + 2 * n)]
            self.curves.append((ax, val))
    def raw(self, temp_c, hot_range):
        ax, val = self.curves[1 if hot_range else 0]
        t = (temp_c + 48) / 0.75
        for i in range(len(ax) - 1):
            a, b = val[i], val[i + 1]
            if min(a, b) <= t <= max(a, b):
                return int(round(ax[i] + (t - a) / (b - a) * (ax[i + 1] - ax[i]))) if b != a else ax[i]
        return ax[0] if t > val[0] else ax[-1]

class Throttle:
    """Throttle body plant: the ECU's position controller output (0xF440 = duty magnitude,
    0..0xFFFF; direction FD68.3, also on P7.2 / P7.7 via the H-bridge) drives the blade against a spring that pulls it to the limp-home position (NLP).
    Pot 1 on ch1 and ch2, pot 2 = 1023 - pot 1. Raw 158 = lower stop with the default
    EEPROM learn values; NLP is about raw 256."""
    START = 1_000_000
    STOP, NLP, TOP = 158.0, 256.0, 945.0    # TOP: tunes ask up to F446 4092 (raw ~930); 900 left a
    # permanent deviation 0x302C98 > 60 -> SFPDVER 3203 and limp mode (HiltonStage1 etc.)
    FULL = 900.0                             # raw where the engine model's blade is fully open
    SIGN = 1
    def __init__(self, e, A=None, kduty=40.0, kspring=0.05):
        self.e, self.kd, self.ks = e, kduty, kspring; self.A = A or addrs.REF
        self.pos = self.NLP; self.set()
    AMP0, AMPG = 657.0, 4.16    # amplified pot-1 channel (ch2) near the stop: learned gain 1065/256
    def set(self):
        p = int(round(self.pos)); self.e.adc(1, p); self.e.adc(3, 1023 - p)
        self.e.adc(2, int(max(0, min(1023, self.AMP0 + self.AMPG * (self.pos - self.STOP)))))
    MODE = 'motor'   # 'servo': blade follows the DLR setpoint F446 exactly; 'plant': motor + spring
                     # from the RAM duty; 'motor': motor + spring from the H-bridge pins (below)
    # 'motor': the blade driven by what the ECU puts on the pins, the same on every build seen:
    # duty = PWM channel 2 (PW2 FE34 / (PP2 F03C + 1)), direction P7.2 high = open / P7.7 high =
    # close, P2.11 high = bridge disabled. Second order (raw counts, seconds):
    #   vel' = (VMAX * u - KSV * (pos - NLP) - PRE * sign(pos - NLP) - vel) / TAU
    # VMAX = speed at full duty with no spring, TAU = motor + blade time constant, KSV = return
    # spring, PRE = limp-home spring preload (both sides of NLP).
    VMAX, TAU, KSV, PRE = 15000.0, 0.015, 8.0, 800.0
    SUB = 2500                                   # instructions between steps in 'motor' mode
    vel = 0.0
    def motor(self, dt):
        cpu = self.e.cpu
        if cpu.icount < self.START: return
        u = 0.0
        if not R(self.e, 0xFFC0) & 0x0800 and cpu.phys_read16(0xFF30) & 4:
            pp = cpu.phys_read16(0xF03C)
            d = min(1.0, cpu.phys_read16(0xFE34) / (pp + 1.0)) if pp else 0.0
            p7 = cpu.phys_read16(0xFFD0)
            o, c_ = p7 >> 2 & 1, p7 >> 7 & 1
            u = d if (o and not c_) else -d if (c_ and not o) else 0.0
        x = self.pos - self.NLP
        pre = self.PRE * (1 if x > 0.5 else -1 if x < -0.5 else x / 0.5)
        n = max(1, int(dt / 2e-5))
        h = dt / n
        for _ in range(n):
            x = self.pos - self.NLP
            self.vel += (self.VMAX * u - self.KSV * x - pre - self.vel) / self.TAU * h
            self.pos += self.vel * h
            if self.pos <= self.STOP: self.pos, self.vel = self.STOP, max(0.0, self.vel)
            if self.pos >= self.TOP: self.pos, self.vel = self.TOP, min(0.0, self.vel)
        self.set()

    def step(self):
        if self.MODE == 'motor': return              # stepped from Car.step in pieces
        if self.MODE == 'servo':
            if self.e.cpu.icount < self.START: return
            if R(self.e, 0xFFC0) & 0x0800:             # P2.11 high = H-bridge DISABLE (FD66.12, set with F440 = 0 at 0xC73F6): spring to NLP
                self.pos += 0.35 * (self.NLP - self.pos); self.set(); return
            if not (self.A.get('DVE_SOLL') and self.A.get('WDKBA_W')):
                return                                  # this software's throttle variables not known: blade stays
            err = S16(R(self.e, self.A['DVE_SOLL'])) - S16(R(self.e, self.A['WDKBA_W']))
            self.pos = max(self.STOP, min(self.TOP, self.pos + 0.5 * err / 5.36)); self.set(); return
        dw, db = self.A['DVE_DIR']
        duty = R(self.e, self.A['DVE_DUTY']) / 65535.0 * (self.SIGN if (R(self.e, dw) >> db) & 1 else -self.SIGN)
        self.pos += self.kd * duty - self.ks * (self.pos - self.NLP)
        self.pos = max(self.STOP, min(self.TOP, self.pos)); self.set()

class Etm:
    """Electronic throttle module of the 1999-2002 ME7.0 builds (20FWHJ, 10E*, 1X*, 0X*, 30EUHJ ...).
    On these the ECM does not drive the blade: the ETM is its own CAN node (ETMS 0x3006BF = ETM
    state, ECMS 0x300218 = ECM state, 'VOLCANO message' in the PID table) and the ECM only sends it
    a desired angle and reads the actual one back (20FWHJ code, proven):
      TX 0x0010001C b0-12 (handle 0x250): 0x300C70 = WDKS_W x 5000 / 65536 + 750 (calc_TRQ 0x31DA0)
      RX 0x00B00020 (frame buffer 0xFC7C, read at 0x322D4 / 0x327E2):
        b16-28 (u55, handle 0x2EA) actual angle, same 750..5750 code -> 0x300C92 -> 0x300CBA =
               (x - 750) x 65536 / 5000 (0x32374) -> WDKBA 0x3006CE = high byte
        b32-39 (u54, 0x27A)  accelerator pedal (APU) PWM duty as the ETM reads it -> PWMAPT_W
               0x300CA2 = byte << 8, compared with the ECM's own analog pedal UAP_W 0x300A3C =
               ch8 << 6 (SFPAP12T, 'APU Analog/PWM (via ETM) comparison'): byte = ch8 / 4
        b0-15 (u60, 0x306) SFTH1_W ETM fault flags, b29-31 (0x314) SFTH2_W, b44-48 (u61, 0x322)
               ETM fault number 0x3006BD (non-zero reports an ETM fault path, 0x80458), b40-43
               (0x330) fault data, b49-53 (u59, 0x2F8): all 0
        b56-58 (u62, 0x34C)  ETMS: 3 = running (0x813B8 -> FD92.4), as in the real-car PID table
      RX 0x00F00022 b32-47 (u56, 0x33E) -> 0x300C94: the ETM's monitoring echo, must equal 0xAAAA
        (0x15162; the ECM's own TX 0x00E00010 carries 0xAAAA), else WDKPLEI error count (0x743AE).
    The blade follows the request with a first-order lag. `pos` is the angle in % of the 750..5750
    range (the ECM's WDKBA scale), which the engine model reads through angle_pct()."""
    MODE = 'etm'
    TAU = 0.03                      # s, blade time constant
    RX_ETM, RX_MON, TX_ECM = 0x00B00020, 0x00F00022, 0x0010001C
    def __init__(self, car):
        self.c = car; self.pos = 1.7; self.want = 1.7; self.t = None
    @staticmethod
    def present(f):
        import re
        return re.search(rb'\x46\xf4\xee\x02.{2,24}?\x46\xf4\x76\x16', f, re.S) is not None
    def angle_pct(self):
        return self.pos
    def step(self):
        e = self.c.e; now = e.states / e.clock_hz()
        dt = 0.0 if self.t is None else now - self.t; self.t = now
        d = self.c.bus.sent.get(self.TX_ECM)
        if d and len(d) == 8:
            x = int.from_bytes(d, 'big') & 0x1FFF
            self.want = max(0.0, min(100.0, (x - 750) / 50.0))
        self.pos += (self.want - self.pos) * min(1.0, dt / self.TAU)
    def code(self):
        return int(round(750 + 50.0 * max(0.0, min(100.0, self.pos))))
    def pedal_pwm(self):
        return max(0, min(255, int(round(self.c.e.adc(8) / 4.0))))


def status(c):
    e = c.e
    return ('FD6C %04x FD70 %04x FD80 %04x FD08 %04x wdks %3d wdkba %3d wped %5.1f rl %5.1f nmot %4d resets %d'
            % (R(e, 0xFD6C), R(e, 0xFD70), R(e, 0xFD80), R(e, 0xFD08), B(e, 0x30172A), B(e, 0x301792),
               R(e, 0x301902) * 0.001526, R(e, 0xF47A) * 0.0234, B(e, 0xF40E) * 40, len(e.srst_reasons())))
