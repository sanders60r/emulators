"""The ME9 bench in the shape vj2534/server.py's Device expects of a car (car/carsim.Car), so the
ME7 virtual cable carries Antler to an emulated ME9:

    python vj2534/server.py --ecu me9 IMAGE [--engine --rpm 800] [--port 34535]

What Device uses, and where it comes from here:
  c.e.states / c.e.clock_hz() / c.e.run(n)   the CPU's instruction count at 56 MHz (cpu.run)
  c.e.cpu.code_phys()                         the program counter (status lines only)
  c.bus.send(id, data, ext)                   the frame goes to every TouCAN module (A, B, C) with a
                                              buffer armed for it: all three sit on the one bus
  c.bus.tx                                    [(states, id, data)] of every frame any module sent
  c.step(chunk, hook, sub=(n, fn))            runs the CPU; CAN frames move in CrankModel's 1 ms event
  c.quiet, c.real_resets()                    as on the ME7 car (resets are only logged here)

The car around the ECU is the one enginerun.py uses: idle sensor voltages (plus the program's
own channels), the crank model (stopped, or turning at --rpm), the immobiliser held as coded off
and, on P1, the CEM's CAN immobiliser answer held as matched and the other modules' frames from
canfeed.py (every update bit set, standing car). 3X25T00 gets its module frames from p2can.py
(its own receive tables, 0x70 left out) and the Focus RS PS50F100 from fordcan.py (0x46 left out).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot, me9hw, engine, enginerun, toucan


def program_of(flash):
    """'P010E500' / 'P020G200' ... from the identity string, or None."""
    m = re.search(rb'[0-9]{2}/[0-9]/ME9[0-9A-Z]*/[0-9]+/([0-9A-Z]+)//([0-9A-Z]+)/', flash[:0x200000])
    return m.group(2).decode() if m else None


class _E:
    def __init__(self, cpu):
        self.cpu = cpu
        cpu.code_phys = lambda: cpu.pc
        cpu.phys_read16 = lambda a: 0            # the ME7 CAN bit-timing read; Device's rate is set apart

    @property
    def states(self):
        return self.cpu.icount

    def clock_hz(self):
        return me9hw.CPU_HZ

    def run(self, n):
        self.cpu.run(int(n))


ID_TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         'ME9_Logging_Library')


def identifier_ram(program):
    """{identifier: (RAM address, bytes, kind)} from the program's identifier table read out of its
    flash (ME9_Logging_Library/ME9_*_<program>_PID_RAM.csv). kind '' is plain RAM, 'bit<n>' one bit
    of the byte (the answer is 0 / 1), 'derived' anything else the ECU works out from RAM. Empty
    when there is no table."""
    import csv, glob
    out = {}
    for p in glob.glob(os.path.join(ID_TABLES, 'ME9_*_%s_PID_RAM.csv' % program)):
        for r in csv.DictReader(open(p, encoding='utf-8-sig')):
            n = {'byte': 1, 'word': 2, 'long': 4}.get(r.get('RAM access', ''))
            src = r.get('Source in ECU', '')
            if src.startswith('RAM') and n and r.get('RAM address'):
                kind = '' if src == 'RAM' and not r.get('Bit') else 'bit' + r['Bit'] if r.get('Bit') else 'derived'
                out[int(r['PID'], 16)] = (int(r['RAM address'], 16), n, kind)
    if not out:                    # no table: identifiers carried from the P1 tables by code (xport/<program>_ids.csv)
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'xport', '%s_ids.csv' % program)
        if os.path.exists(p):
            for r in csv.DictReader(open(p, encoding='utf-8-sig')):
                if r['RAM address']:
                    out[int(r['PID'], 16)] = (int(r['RAM address'], 16), int(r['bytes']), r['kind'])
    return out


class Tap:
    """Records every diagnostic answer the ECU sends together with the RAM it reports on, read at
    the moment the answer's first frame goes out (the ECU has built the answer by then), so a
    test can check the answer against RAM and the host's log against the answer, byte for byte.

    Requests are followed at frame level: UDS on 0x7E0 / 0x7DF (ISO 15765), D2 on 0x000FFFFE.
    What each answer is checked against:
      62 F2xx/F3xx  the blocks of each DID (2C 02 defines, 2C 03 clears, 10 01 / 11 drop all)
      63            the range of the 23 request
      D2 FB         the range of the BB request
      D2 E6 F0      the record's blocks (AA 50 addr size appends, AA 20 identifier appends the
                    identifier's RAM from the program's identifier table when one is given, AA 00 clears)
    One JSON line per answer: {"t": ECU seconds, "req": hex, "ans": hex, "ram": [[addr, hex] ...]},
    plus "ram_later_frames": the same blocks again as each later frame of the answer went out, for
    62 answers "ram_since_request": the blocks as the 22 reached the ECU and at each 1 ms tick up
    to the answer, and
    for memory reads "ram_at_request": the range as the request reached the ECU, for D2 records
    "ram_last_40ms": the blocks at each 1 ms tick of the 40 ms before the first frame, and for
    memory reads "ram_between": the range at each 1 ms tick from the request to the answer."""
    def __init__(self, path, read, ids=None):
        self.f = open(path, 'w', buffering=1); self.read = read
        self.ids = ids or {}              # identifier -> (RAM address, bytes), for AA 20   # line by line: a test reads it while the server runs
        self.dids = {}; self.d2 = []; self.d2kind = []; self.d2ids = []; self.req = b''; self.range = None
        self.hin = None; self.ein = None; self.snap = None; self.n = 0
        import collections
        self.hist = collections.deque(maxlen=40)

    # host -> ECU
    def host(self, ident, data):
        if ident in (0x7E0, 0x7DF):
            k = data[0] >> 4
            if k == 0: self._hreq(bytes(data[1:1 + (data[0] & 15)]))
            elif k == 1: self.hin = [((data[0] & 15) << 8) | data[1], bytearray(data[2:8])]
            elif k == 2 and self.hin:
                self.hin[1] += bytes(data[1:8])
                if len(self.hin[1]) >= self.hin[0]: self._hreq(bytes(self.hin[1][:self.hin[0]])); self.hin = None
        elif ident == 0x000FFFFE and len(data) > 1 and data[1] == 0x7A:
            if data[0] & 0x80:
                n = (data[0] & 7) - 1 if data[0] & 0x40 else 6
                self.d2in = bytearray(data[2:2 + n])
            else:
                self.d2in += bytes(data[1:1 + ((data[0] & 7) if data[0] & 0x40 else 7)])
            if data[0] & 0x40: self._hreq(bytes(self.d2in), d2=True)

    def _hreq(self, m, d2=False):
        self.req = (b'D2 ' if d2 else b'') + m
        if d2:
            if m[:2] == b'\xaa\x00': self.d2 = []; self.d2kind = []; self.d2ids = []
            elif m[:2] == b'\xaa\x50' and len(m) >= 6:
                self.d2.append((int.from_bytes(m[2:5], 'big'), m[5])); self.d2kind.append(''); self.d2ids.append(None)
            elif m[:2] == b'\xaa\x20' and len(m) >= 4:
                ident = int.from_bytes(m[2:4], 'big')
                a, n, kind = self.ids.get(ident, (0, 0, 'unknown'))
                if len(m) > 4 and self.d2ids and self.d2ids[-1] == ident:
                    return                       # the same identifier again with its length: a retry
                self.d2.append((a, n)); self.d2kind.append(kind); self.d2ids.append(ident)
            elif m[:1] == b'\xbb' and len(m) >= 5: self.range = (int.from_bytes(m[1:4], 'big'), m[4]); self._pre()
            return
        if m[:2] == b'\x2c\x02' and len(m) >= 5 and m[4] == 0x24:
            did = int.from_bytes(m[2:4], 'big')
            for o in range(5, len(m) - 5, 6):
                self.dids.setdefault(did, []).append((int.from_bytes(m[o:o + 4], 'big'), int.from_bytes(m[o + 4:o + 6], 'big')))
        elif m[:2] == b'\x2c\x03' and len(m) >= 4: self.dids.pop(int.from_bytes(m[2:4], 'big'), None)
        elif m[:2] == b'\x10\x01' or m[:1] == b'\x11': self.dids = {}
        elif m[:1] == b'\x22': self._pre22()
        elif m[:1] == b'\x23' and len(m) >= 8 and m[1] == 0x24:
            self.range = (int.from_bytes(m[2:6], 'big'), int.from_bytes(m[6:8], 'big')); self._pre()

    # ECU -> host
    def ecu(self, t, ident, data):
        if ident == 0x7E8:
            k = data[0] >> 4
            if k == 0: self._snap(bytes(data[1:2])); self._emit(t, bytes(data[1:1 + (data[0] & 15)]))
            elif k == 1:
                self._snap(bytes(data[2:3])); self.ein = [((data[0] & 15) << 8) | data[1], bytearray(data[2:8])]
            elif k == 2 and self.ein:
                self._again()
                self.ein[1] += bytes(data[1:8])
                if len(self.ein[1]) >= self.ein[0]: self._emit(t, bytes(self.ein[1][:self.ein[0]])); self.ein = None
        elif ident == 0x00400021 and len(data) > 1:
            if data[0] & 0x80:
                if data[1] != 0x7A: return
                n = (data[0] & 7) - 1 if data[0] & 0x40 else 6
                self.d2e = bytearray(data[2:2 + n]); self._snap(b'D2' + bytes(self.d2e[:1]))
            elif getattr(self, 'd2e', None) is not None:
                self._again()
                self.d2e += bytes(data[1:1 + ((data[0] & 7) if data[0] & 0x40 else 7)])
            if data[0] & 0x40 and getattr(self, 'd2e', None) is not None:
                self._emit(t, b'D2 ' + bytes(self.d2e)); self.d2e = None

    def _pre(self):
        """A memory read: RAM as the request reaches the ECU too. The ECU copies the bytes some
        time between this and its first answer frame, so a byte that changes in between must
        equal one of the two."""
        self.pre = [[self.range[0], self.read(*self.range).hex()]]
        self.between = []

    def _blocks22(self):
        q = self.req[1:] if self.req[:1] == b'\x22' else b''
        ask = [int.from_bytes(q[i:i + 2], 'big') for i in range(0, len(q) - 1, 2)]
        return [b for d in ask for b in self.dids.get(d, [])]

    def _pre22(self):
        """A 22 of defined identifiers: their blocks as the request reaches the ECU, then at each
        1 ms tick until the answer (the ECU copies the data somewhere in that span)."""
        b = self._blocks22()
        self.since = [[self.read(a, n).hex() for a, n in b]] if b else None

    def tick(self):
        """Every 1 ms (the crank model's housekeeping event): RAM of the D2 record's blocks, the
        last 40 kept. A streamed record is copied some time before its first frame goes out.
        For a memory read waiting for its answer: the range at each tick in between."""
        if self.d2:
            self.hist.append([self.read(a, n).hex() for a, n in self.d2])
        if getattr(self, 'since', None) is not None and len(self.since) < 100:
            self.since.append([self.read(a, n).hex() for a, n in self._blocks22()])
        if self.range and getattr(self, 'between', None) is not None and len(self.between) < 100:
            self.between.append(self.read(*self.range).hex())

    def _snap(self, sid):
        if sid == b'\x62':                 # the blocks of the DIDs this 22 asked for, in its order
            q = self.req[1:] if self.req[:1] == b'\x22' else b''
            ask = [int.from_bytes(q[i:i + 2], 'big') for i in range(0, len(q) - 1, 2)]
            blocks = [b for d in ask for b in self.dids.get(d, [])] if ask else \
                     [b for v in self.dids.values() for b in v]
        elif sid in (b'\x63', b'D2\xfb'): blocks = [self.range] if self.range else []
        elif sid == b'D2\xe6':
            blocks = list(self.d2); self.before = list(self.hist)
        else: blocks = []
        self.blocks = blocks
        self.snap = [[a, self.read(a, n).hex()] for a, n in blocks]
        self.later = []

    def _again(self):
        """RAM of the same blocks as a later frame of the answer goes out: an ECU may copy the
        data frame by frame rather than all at once."""
        if getattr(self, 'blocks', None):
            self.later.append([self.read(a, n).hex() for a, n in self.blocks])

    def _emit(self, t, ans):
        import json
        rec = {'t': round(t, 4), 'req': self.req.hex(' '), 'ans': ans.hex(' '), 'ram': self.snap or []}
        if getattr(self, 'later', None): rec['ram_later_frames'] = self.later
        if ans[:1] == b'\x62' and getattr(self, 'since', None):
            rec['ram_since_request'] = self.since; self.since = None
        if ans[:5] == b'D2 \xe6\xf0' and any(self.d2kind):
            rec['kinds'] = list(self.d2kind)         # per block: '' RAM, bitN, derived, unknown
        if ans[:5] == b'D2 \xe6\xf0' and getattr(self, 'before', None):
            rec['ram_last_40ms'] = self.before; self.before = None
        self.later = []
        if ans[:1] == b'\x63' or ans[:4] == b'D2 \xfb':
            rec['ram_at_request'] = getattr(self, 'pre', None) or []
            rec['ram_between'] = getattr(self, 'between', None) or []
            self.between = None
        self.f.write(json.dumps(rec) + '\n')
        self.snap = None


class _Bus:
    def __init__(self, can, tap=None):
        self.can = can; self.tx = []; self.log_tx = True; self.dropped = 0; self.tap = tap
        for mod in can.m.values():
            mod.on_tx.append(self._sent)

    def _sent(self, m, i, e, d):
        self.tx.append((m.cpu.icount, i, bytes(d)))
        if self.tap: self.tap.ecu(m.cpu.icount / me9hw.CPU_HZ, i, bytes(d))

    def send(self, ident, data, ext):
        if self.tap: self.tap.host(ident, bytes(data))
        hit = [m.inject(ident, data, ext) for m in self.can.m.values()]
        if all(k is None for k in hit): self.dropped += 1

    def step(self):
        pass                                     # periodic frames move in the 1 ms event


class Me9Car:
    quiet = False

    def __init__(self, path, rpm=0, feed=True, log=print, tap=None, throttle=True, air=True,
                 pedal=True, boost=True):
        self.path = path
        self.f = open(path, 'rb').read()
        self.program = program_of(self.f) or os.path.basename(path)
        self.cpu, self.regs, self.b, self.hw = boot.build(path, core='c')
        self.qadc = engine.Qadc(self.regs, {**enginerun.IDLE_VOLTS, **enginerun.VOLTS_BY_PROGRAM.get(self.program, {})})
        self.mios = engine.Mios(self.cpu, self.regs)
        self.eng = engine.CrankModel(self.cpu, self.regs, self.hw, rpm=0)
        cams = engine.CamPhasers(self.b, self.f, self.cpu)
        if cams.duty_off: self.eng.cams = cams; self.eng.ticks.append(cams.tick)
        self.can = toucan.CanBus(self.cpu, self.regs, self.hw)
        self.feeding = False
        if feed and self.program in ('P020G200', 'PS50F100'):   # p2can.py / fordcan.py frames
            import p2can, fordcan
            (p2can if self.program == 'P020G200' else fordcan).attach(self.program)(self.can)
            self.feeding = True
        elif feed and self.program.startswith('P010'):
            import canfeed
            try:
                canfeed.attach(self.program, pedal=(lambda: self.mios.pedal_duty) if pedal else None)(self.can)
                if pedal:
                    cl = canfeed.driver_clutch(lambda: self.eng.rpm)
                    self.can.clutch = lambda t: cl(); canfeed.clutch_switch(self.regs, cl, self.cpu)
                self.feeding = True
            except KeyError:
                log('no CAN layout for %s: no module frames' % self.program)
        self.eng.ticks.append(self.can.step)
        self.throttle = self.air = None
        if throttle:                       # dve.py: motor drive -> pots; air.py: the HFM follows the
            import dve                     # throttle (without it the moving throttle made 3 programs
            self.throttle = dve.attach(self)   # set "monitoring of the function")
            if air:
                import air as air_
                try:
                    self.air = air_.attach(self, boost=boost)
                except KeyError:           # no logging-file layout for the air model (P020G200)
                    log('no air model for %s: HFM and boost not simulated' % self.program)
        self.tap = Tap(tap, lambda a, n: bytes(self.b.rd8(a + i) for i in range(n)),
                       identifier_ram(self.program)) if tap else None
        if self.tap: self.eng.ticks.append(self.tap.tick)
        self.e = _E(self.cpu); self.bus = _Bus(self.can, self.tap)
        self.log = log; self._resets = 0
        self.cpu.run(me9hw.CPU_HZ // 20)        # r13 / r2 are set up
        r13 = self.cpu.r[13]
        im = enginerun.find_immo(self.f)
        if im is not None: self.eng.overrides.append(((r13 + im) & 0xFFFFFFFF, 1, 6))
        ci = enginerun.find_can_immo(self.f)
        if ci is not None:
            ca = (r13 + ci) & 0xFFFFFFFF
            self.eng.ticks.append(lambda: self.b.wr8(ca, self.b.rd8(ca) | 0x60))
        if rpm: self.eng.set_rpm(rpm)

    def run(self, n):
        self.cpu.run(int(n)); self.check_reset()

    def step(self, chunk=20000, hook=None, sub=None):
        if sub:
            for _ in range(chunk // sub[0]):
                self.cpu.run(sub[0]); sub[1]()
        else:
            self.cpu.run(chunk)
        self.check_reset()

    def check_reset(self):
        if len(self.hw.reset_requests) > self._resets:
            for r in self.hw.reset_requests[self._resets:]:
                self.log('ECU asked for a reset: r31 0x%X pc 0x%X at %.2f s' % (r[0], r[1], r[2] / me9hw.CPU_HZ))
            self._resets = len(self.hw.reset_requests)

    def real_resets(self, on=True):
        pass

    def set_rpm(self, rpm):
        self.eng.set_rpm(rpm)
