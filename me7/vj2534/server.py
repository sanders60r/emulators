"""Virtual J2534 device: the emulated ECM on a CAN bus that real J2534 software (Antler) can use.

    python vj2534/server.py [BIN] [--engine] [--port 34534]

Runs the virtual car (car/carsim.py, the ECU emulator with its real firmware) in real time and
listens on 127.0.0.1:<port>. The J2534 driver me7emu_j2534.dll (vj2534/me7emu_j2534.c, registered
under HKLM\\SOFTWARE\\PassThruSupport.04.04 as "ME7 Emulator") forwards every PassThru call here,
so Antler sees one more cable and the emulated ECM behind it.

What the device does (J2534-1 v04.04):
  * CAN channels at the ECM's own bit rate (500 kbit/s on 2005+ P2 cars, 250 kbit/s on early
    ones, read from the firmware's CAN setup) are on the ECM's bus. Every other channel
    (125 kbit/s body bus, DiCE CAN_XON_XOFF, K-line bridge, ISO 15765) opens fine but stays
    silent, as a cable on a car where nothing answers on that bus.
  * Frames the host writes go on the bus one at a time, one frame time apart (0.25 ms at
    500 kbit/s), in emulated time; WriteMsgs returns when they are on the bus, as a real cable does.
  * Frames the ECM sends go to every open 500k channel through its PASS / BLOCK filters
    (no filter = nothing passes, as the standard says). RxStatus carries CAN_29BIT_ID.
  * Periodic messages run on emulated time. FF 86 (fall asleep) silences the virtual car's
    other modules, FF C8 (wake up) brings them back, as on a real car.
  * The emulator is paced to wall-clock time, so the host's timeouts mean what they say.
  * A virtual CEM (D2 0x50) answers the VIN request B9 FB with a dummy VIN (--vin), so Antler's
    detection runs its normal path ("CEM answered"). Nothing else of the CEM is modelled.
  * A virtual DIM on the body bus logs the clock it is set to (D2 51 B0 07 01 FF); it doesn't answer.

    python vj2534/server.py --ecu me9 ME9_IMAGE [--engine --rpm 800] --port 34535 [--tap answers.jsonl]

The same device in front of the ME9 bench (me9/vcar.py: the ECU's own code on the PowerPC core,
TouCAN, crank model, immobiliser held as matched). One server per family, each on its own port;
the private Antler reaches this one with ME7EMU_PORT=34535 (run_server_me9.bat, run_antler_me9.bat).
  * CAN at 500 kbit/s. P1 programs: D2 on 29-bit 0x000FFFFE -> 0x00400021, as on the car.
  * ISO 15765 channels are framed by the device (single / first / consecutive frames, flow
    control 30 00 00 to the ECU, its flow control honoured at 1.2 x STmin + 1 ms): the 3X25T00
    speaks UDS on 11-bit 0x7E0 -> 0x7E8, and Antler opens an ISO15765 channel for it.
  * --tap writes every diagnostic answer with the RAM it reports on (vj2534/check_me9_tap.py
    compares a log or a read Antler saved with it, byte for byte).

    python vj2534/server.py --ecu denso DENSO_IMAGE [--pin PF15=1 --pin-at PA13=1@1500000] --port 34536

A Denso SH7058 ECU (denso/dcar.py: the ECU's code on the SH-2E core with the SH7058 peripherals
and HCAN-II in C), key on, engine off, run_server_denso.bat. Both HCAN channels are on the cable's
500 kbit/s bus; ISO 15765 channels are framed by the device as for ME9. The code speaks UDS:
BH10 on 29-bit 0x18DA10F1 -> 0x18DAF110 (functional 0x18DB33F1), 1E10 on 11-bit 0x7E0 / 0x7DF ->
0x7E8. ReadMemoryByAddress (23, up to 4 bytes) and dynamically defined DIDs by address (2C 02,
read with 22 F300) answer from RAM in the extended session (10 03). No engine model.
"""
import os, sys, time, socket, struct, threading, argparse, collections
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'car'))
from carsim import *          # noqa: F401,F403  (Car, catalog, R, B)

# J2534 constants (J2534_v0404.h)
CAN, ISO15765 = 0x05, 0x06
CAN_29BIT_ID = 0x100
PASS_FILTER, BLOCK_FILTER, FLOW_CONTROL_FILTER = 1, 2, 3
(STATUS_NOERROR, ERR_NOT_SUPPORTED, ERR_INVALID_CHANNEL_ID, ERR_INVALID_PROTOCOL_ID, ERR_NULL_PARAMETER,
 ERR_INVALID_IOCTL_VALUE, ERR_INVALID_FLAGS, ERR_FAILED, ERR_DEVICE_NOT_CONNECTED, ERR_TIMEOUT,
 ERR_INVALID_MSG, ERR_INVALID_TIME_INTERVAL, ERR_EXCEEDED_LIMIT, ERR_INVALID_MSG_ID) = range(14)
ERR_DEVICE_IN_USE, ERR_INVALID_IOCTL_ID, ERR_BUFFER_EMPTY = 0x0E, 0x0F, 0x10
ERR_INVALID_FILTER_ID, ERR_INVALID_DEVICE_ID = 0x16, 0x1A
GET_CONFIG, SET_CONFIG, READ_VBATT, CLEAR_TX, CLEAR_RX, CLEAR_PERIODIC, CLEAR_FILTERS, READ_PROG_V = \
    0x01, 0x02, 0x03, 0x07, 0x08, 0x09, 0x0A, 0x0E
DATA_RATE, LOOPBACK = 0x01, 0x03

# wire protocol ops (me7emu_j2534.c)
OP_OPEN, OP_CLOSE, OP_CONNECT, OP_DISCONNECT, OP_READ, OP_WRITE, OP_START_PERIODIC, OP_STOP_PERIODIC, \
    OP_START_FILTER, OP_STOP_FILTER, OP_SET_PROG_V, OP_IOCTL, OP_INFO = range(1, 14)

ECM_BAUD = 500000
D2_ID, CEM, DIM, CEM_ANSWER_ID = 0x000FFFFE, 0x50, 0x51, 0x00800003
SUB = 2000                     # instructions per bus step while frames move (~0.14 ms)


def _keyimpl(h, inp):
    for _ in range(32):
        bit = (h ^ inp) & 1
        inp >>= 1; h >>= 1
        if bit: h = (h | 0x800000) ^ 0x109028
    return h & 0xFFFFFFFF


def generate_key_volvo_ford(pin, seed):
    """pin: 5 bytes, seed: 3 bytes -> 24-bit key. Byte-for-byte port of
    common::generateKeyVolvoFord (Common/src/KeyGenerators.cpp), validated against it."""
    high = (pin[4] << 24 | pin[3] << 16 | pin[2] << 8 | pin[1]) & 0xFFFFFFFF
    low = (pin[0] << 24 | seed[2] << 16 | seed[1] << 8 | seed[0]) & 0xFFFFFFFF
    h = 0xC541A9
    h = _keyimpl(h, low)
    h = _keyimpl(h, high)
    return (((h & 0xF00000) >> 12) | (h & 0xF000) | ((16 * h) & 0xFF) |
            ((h & 0xFF0) << 12) | ((h & 0xF0000) >> 16)) & 0xFFFFFFFF


def default_car_config():
    """A valid 142-byte P2 Car Config block (count + checksum + 140 params) for the virtual CEM:
    an AWD automatic with Four-C, so a manual-swap or Four-C-delete edit has something to change."""
    b = bytearray([0x01] * 142)
    b[0] = 0x8C                 # parameter count
    b[8] = 0x02                 # 7-DF  gear box type = Automatic
    b[9] = 0x12                 # 8-DB  gear box = AW50 AWD-ish code
    b[12] = 0x02                # 11-AJ power train = AWD
    b[15] = 0x01                # 14-RF ABS type
    b[89] = 0x02                # 88-RB active suspension = With Four-C
    b[1] = sum(b[2:142]) & 0xFF
    return b


CEM_PIN_DEFAULT = bytes([0x00, 0x12, 0x34, 0x56, 0x78])
CEM_SEED = bytes([0x4A, 0x1C, 0x3E])    # fixed test seed the virtual CEM returns for A3 01


def _find_config_block(raw):
    """A 142-byte P2 Car Config (count 0x8C + good checksum) from a block or a CEM dump. None if none."""
    def ok(b):
        return len(b) == 142 and b[0] == 0x8C and (sum(b[2:142]) & 0xFF) == b[1]
    if ok(raw):
        return bytearray(raw)
    for off in (0x8100, 0x4A100, 0x7A100):
        if off + 142 <= len(raw):
            b = bytearray(raw[off:off + 142])
            if ok(b):
                return b
            sw = bytearray(raw[(off ^ 1):(off ^ 1) + 142])   # byte-swapped brick dump
            if ok(sw):
                return sw
    return None


def apply_cem_opts(dev, a):
    """--cem-config / --cem-pin overrides for the virtual CEM."""
    cfg = getattr(a, 'cem_config', None)
    if cfg:
        with open(cfg, 'rb') as f:
            blk = _find_config_block(f.read())
        if blk is None:
            raise SystemExit('--cem-config: no valid 142-byte P2 Car Config in %s' % cfg)
        dev.cem_cfg = blk
        print('virtual CEM config: %s (%d-byte block)' % (os.path.basename(cfg), len(blk)))
    pin = getattr(a, 'cem_pin', None)
    if pin:
        hexs = ''.join(ch for ch in pin if ch not in ' \t-:.,')
        if len(hexs) % 2 or len(hexs) > 10 or not all(ch in '0123456789abcdefABCDEF' for ch in hexs):
            raise SystemExit('--cem-pin: give hex, up to 5 bytes')
        b = bytes.fromhex(hexs)
        dev.cem_pin = bytes(5 - len(b)) + b     # right-aligned into 5 bytes
        print('virtual CEM PIN set (%d bytes)' % len(b))
    if getattr(a, 'cem_brick_pin', False):
        dev.cem_brick_pin = True
        print('virtual CEM: simulating a -04 brick (PIN readable on B9 block 01)')


class Msg:
    __slots__ = ('proto', 'rx', 'tx', 'ts', 'data')
    def __init__(s, proto, rx, tx, ts, data): s.proto, s.rx, s.tx, s.ts, s.data = proto, rx, tx, ts, bytes(data)
    def pack(s):
        return struct.pack('<6I', s.proto, s.rx, s.tx, s.ts, len(s.data), 0) + s.data
    @staticmethod
    def unpack(b, o):
        proto, rx, tx, ts, n, _x = struct.unpack_from('<6I', b, o); o += 24
        return Msg(proto, rx, tx, ts, b[o:o + n]), o + n


class Channel:
    def __init__(s, cid, proto, flags, baud, ecm_baud=ECM_BAUD, isotp=False):
        s.id, s.proto, s.flags, s.baud = cid, proto, flags, baud
        s.iso = isotp and proto == ISO15765 and baud == ecm_baud   # ISO 15765 done by the device
        s.live = (proto == CAN and baud == ecm_baud) or s.iso
        s.rxjob = None                                              # (ident, length, data) being reassembled
        s.config = {DATA_RATE: baud, LOOPBACK: 0}
        s.filters = {}; s.periodic = {}; s.rxq = collections.deque(maxlen=20000); s.next_id = 1

    def passes(self, raw):
        """J2534 filtering on the message bytes (4 id bytes + data)."""
        ok = False
        for typ, mask, pat, _fc in self.filters.values():
            m = all((raw[i] & mask[i]) == (pat[i] & mask[i]) for i in range(min(len(mask), len(pat), len(raw))))
            if typ == BLOCK_FILTER and m: return False
            if typ in (PASS_FILTER, FLOW_CONTROL_FILTER) and m: ok = True
        return ok


class Device:
    controls = None
    isotp = False          # True: ISO 15765 channels segment and reassemble (ME9 P2 UDS, --ecu me9)
    cem = True             # the virtual CEM answers D2 (ME7 / ME9 cars); off for --ecu denso (P3: no D2)

    def __init__(self, car, log=print):
        self.c, self.e, self.bus, self.log = car, car.e, car.bus, log
        self.isojobs = collections.deque()      # ISO 15765 messages the host wrote, being sent
        self.bus.log_tx = True; self.seen = 0
        car.real_resets(True)
        self.lock = threading.Condition()
        self.channels = {}; self.next_ch = 1; self.opened = False
        self.txq = collections.deque()          # (channel, Msg, done-event or None)
        self.next_frame = 0; self.talk_until = 0
        self.stats = collections.Counter(); self.ids = collections.Counter()   # frames from the ECM per id
        self.modules = collections.deque()      # (due state count, id, data): answers of the virtual CEM
        self.vin = 'YV1RH527X5EMU0000'           # the virtual CEM's VIN (dummy, never a real car's)
        self.cem_cfg = default_car_config()      # the virtual CEM's 142-byte Car Config block
        self.cem_pin = CEM_PIN_DEFAULT           # PIN the virtual CEM's A3 security expects
        self.cem_seed = CEM_SEED                 # seed last handed out (A3 01)
        self.cem_unlocked = False                # A3 security state
        self.cem_brick_pin = False               # simulate a -04 brick that exposes its PIN on a B9 block
        self.cem_pin_l = bytes([0x29, 0x35, 0x69, 0x49, 0x82, 0x09])  # 2005+ CEM-L Car-Config PIN (6 BCD = 293569498209)
        self.cem_prog = False                    # CEM-L direct-PIN check only answers while in programming mode
        self.cem_vehinfo = bytearray(255)        # CEM-L 0xFFA000 vehicle-info block (VIN etc.) - must survive a config write
        self.cem_vehinfo[0:len(self.vin)] = self.vin.encode()
        self.cem_pbl = False                     # primary bootloader started (C0 -> C6)
        self.cem_wraddr = 0                      # current flash move-to-address (9C)
        self.cem_flash = None                    # live 0x2000 window at 0xFFA000 while a prog-mode flash write is in progress
        self._cem_rx = None                      # host D2 request being reassembled
        self.dim_clock = None                    # last time the virtual DIM was set to
        self.clk = self.e.clock_hz()
        # the ECM's own CAN bit rate (CAN1 bit timing): 500k on 2005+ P2, 250k on early cars
        btr = self.e.cpu.phys_read16(0xEF04)
        st = 2 * ((btr & 0x3F) + 1) * (3 + ((btr >> 8) & 15) + ((btr >> 12) & 7)) if btr else 80
        self.baud = int(round(self.clk / st / 125000.0)) * 125000 or ECM_BAUD
        self.frame_s = 125.0 / self.baud                 # ~125 bits per extended frame

    # --- emulator side (main thread) ---------------------------------------------------
    def now_us(self):
        return int(self.e.states / self.clk * 1e6) & 0xFFFFFFFF

    def _bus_step(self):
        """After every SUB instructions while talking: one host frame onto the bus when its
        time has come, the ECM's new frames to the channels."""
        e = self.e
        with self.lock:
            if self.txq and e.states >= self.next_frame:
                ch, m, done = self.txq.popleft()
                ident = int.from_bytes(m.data[:4], 'big'); payload = m.data[4:12]
                xtd = bool((m.tx | ch.flags) & CAN_29BIT_ID) or ident > 0x7FF
                self.bus.send(ident, payload + bytes(8 - len(payload)) if len(payload) < 8 else payload, xtd)
                self.next_frame = e.states + self.frame_s * self.clk
                self.stats['to ECM'] += 1
                if payload[:2] == b'\xff\x86': self.c.quiet = True; self.cem_prog = True
                elif payload[:2] == b'\xff\xc8': self.c.quiet = False; self.cem_prog = False; self._cem_commit_flash()
                elif ident == D2_ID and self.cem: self._cem(payload)
                if done is not None: done[0] -= 1
                self.lock.notify_all()
        if self.isojobs: self._iso_tx()
        self.bus.step()
        self._collect(); self._modules_out()

    # --- ISO 15765 (only with isotp) ------------------------------------------------------
    # A J2534 ISO15765 channel takes whole messages (4 id bytes + up to 4095 data bytes) and
    # does the framing: single frame, or first frame, the ECU's flow control, consecutive
    # frames. Frames from the ECU whose id passes a FLOW_CONTROL_FILTER are put back together
    # (the device sends the flow control 30 00 00 on the filter's flow-control id) and the host
    # reads the whole message. Consecutive frames go out at 1.2 x the ECU's STmin + 1 ms (at
    # exactly STmin the ME9's 10 ms receive poll can miss one: it has one receive buffer).
    def _iso_tx(self):
        e = self.e; t = e.states
        with self.lock:
            j = self.isojobs[0]
            if t < j['due'] or j['state'] == 'fc' and t < j['deadline'] and j['fc'] is None: return
            ch, ident, p = j['ch'], j['ident'], j['data']
            xtd = bool((j['flags'] | ch.flags) & CAN_29BIT_ID) or ident > 0x7FF
            pad = lambda f: f + bytes(8 - len(f))
            if j['state'] == 'start':
                if len(p) <= 7:
                    self.bus.send(ident, pad(bytes([len(p)]) + p), xtd); j['state'] = 'done'
                else:
                    self.bus.send(ident, bytes([0x10 | (len(p) >> 8), len(p) & 0xFF]) + p[:6], xtd)
                    j.update(state='fc', at=6, sn=1, fc=None, deadline=t + 1.0 * self.clk)
            elif j['state'] == 'fc':
                if j['fc'] is None:
                    j['state'] = 'fail'
                else:
                    st = j['fc'][2]; st = st / 1000.0 if st <= 0x7F else 0.0001
                    j.update(state='cf', gap=(st * 1.2 + 0.001) * self.clk)
            elif j['state'] == 'cf':
                part = p[j['at']:j['at'] + 7]
                self.bus.send(ident, pad(bytes([0x20 | j['sn']]) + part), xtd)
                j['at'] += 7; j['sn'] = (j['sn'] + 1) & 15; j['due'] = t + j['gap']
                if j['at'] >= len(p): j['state'] = 'done'
            self.stats['to ECM'] += 1
            if j['state'] in ('done', 'fail'):
                self.isojobs.popleft()
                if j['state'] == 'fail': self.log('ISO 15765: no flow control from the ECU for 0x%X' % ident)
                j['done'][0] -= 1; j['ok'][0] += j['state'] == 'done'
                self.lock.notify_all()

    def _iso_rx(self, ch, ident, data, ts):
        """One ECU frame on an ISO 15765 channel (lock held). Returns nothing; whole messages go to rxq."""
        fcid = None
        raw = ident.to_bytes(4, 'big')
        for typ, mask, pat, fc in ch.filters.values():
            if typ == FLOW_CONTROL_FILTER and all((raw[i] & mask[i]) == (pat[i] & mask[i]) for i in range(4)):
                fcid = fc
        if fcid is None or not data: return
        kind = data[0] >> 4
        flag = CAN_29BIT_ID if ident > 0x7FF else 0
        if kind == 0:
            n = data[0] & 15
            ch.rxq.append(Msg(ISO15765, flag, 0, ts, raw + bytes(data[1:1 + n])))
        elif kind == 1:
            n = ((data[0] & 15) << 8) | data[1]
            ch.rxjob = (ident, n, bytearray(data[2:8]))
            fid = int.from_bytes(fcid[:4], 'big')
            self.bus.send(fid, bytes([0x30, 0, 0, 0, 0, 0, 0, 0]), fid > 0x7FF)
        elif kind == 2 and ch.rxjob and ch.rxjob[0] == ident:
            _, n, buf = ch.rxjob
            buf += bytes(data[1:8])
            if len(buf) >= n:
                ch.rxq.append(Msg(ISO15765, flag, 0, ts, raw + bytes(buf[:n]))); ch.rxjob = None
        elif kind == 3:
            for j in self.isojobs:
                if j['ch'] is ch and j['state'] == 'fc': j['fc'] = bytes(data); break

    def _queue_d2(self, data):
        """Queue a D2 answer (payload = [CEM, service|0x40, id, ...]) as framed CAN frames on the
        CEM answer id, 5 ms after the request - the same framing a real P2 CEM uses (first 0x88..0x8F,
        series 0x09..0x0F,0x08, last 0x48..0x4F, single 0xC8..0xCF)."""
        frames, i, k = [], 0, 1
        while i < len(data) or not frames:
            chunk = data[i:i + 7]; first = i == 0; last = i + 7 >= len(data)
            hdr = (0xC0 + 8 + len(chunk)) if first and last else (0x88 + len(chunk)) if first else \
                  (0x48 + len(chunk)) if last else (0x08 | (k & 7))
            if not first and not last: k += 1
            frames.append(bytes([hdr]) + chunk + bytes(7 - len(chunk)))
            i += 7
        t = self.e.states + 0.005 * self.clk
        for n, f in enumerate(frames):
            self.modules.append((t + n * self.frame_s * self.clk, CEM_ANSWER_ID, f))

    def _cem(self, p):
        """Virtual CEM (D2 address 0x50). Reassembles the host's D2 request (first frame carries
        [ecuId, service, id, ...]; series/last frames carry continuation data) and answers the P2
        Car Config services: B9 FB (VIN), B9 FC (read config), A3 01/02 (seed/key security), B8 FC
        (write config), A3 00 (relock). The immobiliser A3 30/32 modes are not modelled and get no
        answer, as Antler never sends them."""
        if not p: return
        if len(p) >= 8 and p[0] == CEM and p[1] == 0xBE:   # 2005+ CEM-L raw direct-PIN (answered only in prog mode)
            if self.cem_prog: self._cem_direct_pin(bytes(p))   # a real CEM ignores it outside programming mode
            return
        if len(p) >= 2 and p[0] == CEM and p[1] == 0x88:   # prog-mode part-number handshake (service 0x88)
            if self.cem_prog: self._queue_raw(bytes([CEM, 0xC8, 0x00, 0x00, 0x30, 0x76, 0x51, 0x48]))  # 30765148 as 6 BCD
            return
        if self.cem_prog and len(p) >= 2 and p[0] == CEM and (p[1] in (0xC0, 0x9C, 0xF8, 0xB4, 0xBC) or 0xA8 <= p[1] <= 0xAE):
            self._cem_boot(bytes(p)); return       # CEM-L prog-mode flash bootloader (config write)
        if self.c.quiet: return
        h = p[0]
        if h & 0x80:                                 # first (or single) frame
            ln = (h & 0x0F) - 8
            if len(p) < 2 or p[1] != CEM: self._cem_rx = None; return
            self._cem_rx = bytearray(p[1:1 + ln])
            if h & 0x40: self._cem_dispatch(bytes(self._cem_rx)); self._cem_rx = None
        else:                                        # series / last continuation frame
            if self._cem_rx is None: return
            last = h & 0x40
            ln = (h & 0x0F) - 8 if last else 7
            self._cem_rx += p[1:1 + ln]
            if last: self._cem_dispatch(bytes(self._cem_rx)); self._cem_rx = None

    def _cem_mem(self, addr, n):
        """Bytes from the CEM address space for a 0xBB read: 0xFFA000 = vehicle-info/VIN block,
        0xFFA100 = car config. Anything else reads back erased (0xFF)."""
        BASE_V, BASE_C = 0xFFA000, 0xFFA100
        out = bytearray()
        for k in range(n):
            a = addr + k
            if BASE_V <= a < BASE_V + 255:
                out.append(self.cem_vehinfo[a - BASE_V])
            elif BASE_C <= a < BASE_C + len(self.cem_cfg):
                out.append(self.cem_cfg[a - BASE_C])
            else:
                out.append(0xFF)
        return bytes(out)

    def _cem_dispatch(self, msg):
        """A whole reassembled D2 request to the CEM: msg = [ecuId, service, id, ...data]."""
        if len(msg) < 3 or msg[0] != CEM: return
        svc, ident, data = msg[1], msg[2], msg[3:]
        if svc == 0xB9 and ident == 0xFB:
            self._queue_d2(bytes([CEM, 0xF9, 0xFB]) + self.vin.encode())
        elif svc == 0xB9 and ident == 0xF0:
            self._queue_d2(bytes([CEM, 0xF9, 0xF0]) + b'30765148')   # CEM diagnostic part no. (ident read)
        elif svc == 0xB9 and ident == 0xFC:
            self._queue_d2(bytes([CEM, 0xF9, 0xFC]) + bytes(self.cem_cfg))
        elif svc == 0xBB and len(msg) >= 6:
            # Read memory by address (unauthenticated), 0xBB a1 a2 a3 size. Antler's 05+ config write
            # uses this to read the 0xFFA000 vehicle-info (VIN) block live before erasing. Reply echoes
            # the request (0xFB a1 a2 a3 size) then the bytes - D2Request strips the echo.
            a1, a2, a3, n = msg[2], msg[3], msg[4], msg[5]
            addr = (a1 << 16) | (a2 << 8) | a3
            self._queue_d2(bytes([CEM, 0xFB, a1, a2, a3, n]) + self._cem_mem(addr, n))
        elif svc == 0xB9 and ident == 0x01 and self.cem_brick_pin:
            # -04 brick simulation: the immobiliser PIN sits in a data block with no security. Wrap it
            # in non-BCD guard bytes so Antler's BCD-run scan flags exactly the 5-byte PIN.
            self._queue_d2(bytes([CEM, 0xF9, 0x01, 0xAB]) + bytes(self.cem_pin) + bytes([0xCD]))
        elif svc == 0xA3 and ident == 0x01:
            self.cem_unlocked = False
            self._queue_d2(bytes([CEM, 0xE3, 0x01]) + self.cem_seed)
        elif svc == 0xA3 and ident == 0x02:
            want = generate_key_volvo_ford(self.cem_pin, self.cem_seed)
            got = (data[0] << 16 | data[1] << 8 | data[2]) if len(data) >= 3 else -1
            if got == want:
                self.cem_unlocked = True
                self._queue_d2(bytes([CEM, 0xE3, 0x02]))
            else:
                self._queue_d2(bytes([CEM, 0x7F, 0xA3, 0x35]))      # 0x35 invalidKey
        elif svc == 0xB8 and ident == 0xFC:
            if not self.cem_unlocked:
                self._queue_d2(bytes([CEM, 0x7F, 0xB8, 0x33]))      # 0x33 securityAccessDenied
            elif len(data) != 142 or data[0] != 0x8C or (sum(data[2:142]) & 0xFF) != data[1]:
                self._queue_d2(bytes([CEM, 0x7F, 0xB8, 0x31]))      # 0x31 requestOutOfRange
            else:
                self.cem_cfg = bytearray(data)
                self._queue_d2(bytes([CEM, 0xF8, 0xFC]))
        elif svc == 0xA3 and ident == 0x00:
            self.cem_unlocked = False
            self._queue_d2(bytes([CEM, 0xE3, 0x00]))

    def _cem_direct_pin(self, p):
        """2005+ P2 CEM-L Car-Config PIN check: raw frame { CEM, 0xBE, <6 wire bytes> }. Recover the
        logical PIN with the L/H byte order {3,1,5,0,2,4} and compare to the stored 6-BCD PIN, then
        answer a RAW frame { CEM, 0xB9, 00 } (accepted) or { CEM, 0xB9, 01 } (wrong) - no D2 framing,
        as a real CEM-L does. Writes/immobiliser are not involved: this only reports yes or no."""
        order = (3, 1, 5, 0, 2, 4)   # 2005+ L/H CEM byte order (shuffle index 1)
        wire = p[2:8]
        recovered = bytes(wire[order[i]] for i in range(6))
        self._queue_raw(bytes([CEM, 0xB9, 0x00 if recovered == self.cem_pin_l else 0x01]))

    def _cem_boot(self, p):
        """CEM-L programming-mode flash bootloader for the Car Config write (raw frames, as the real
        bootloader uses): C0 start PBL -> C6; 9C move-to-address -> echo; F8 erase the 0xFFA000 sector
        -> F9; A8+n write data (no answer); B4 request checksum of [chunk start, end) -> B1. A real
        0x2000 flash window is modelled at 0xFFA000 so that erasing it and failing to rewrite the
        vehicle-info block (0xFFA000) or the config (0xFFA100) shows up as 0xFF on the re-read."""
        BASE = 0xFFA000
        if self.cem_flash is None:
            self.cem_flash = bytearray(b'\xff' * 0x2000)
            self.cem_flash[0:len(self.cem_vehinfo)] = self.cem_vehinfo
            self.cem_flash[0x100:0x100 + len(self.cem_cfg)] = self.cem_cfg
        cmd = p[1]
        if cmd == 0xC0:                                   # start primary bootloader
            self.cem_pbl = True
            self._queue_raw(bytes([CEM, 0xC6]))
        elif cmd == 0x9C:                                 # move to address
            self.cem_wraddr = int.from_bytes(p[2:6], 'big')
            self._queue_raw(bytes([CEM, 0x9C]) + bytes(p[2:6]))
        elif cmd == 0xF8:                                 # erase the whole 0x2000 flash sector
            self.cem_flash = bytearray(b'\xff' * 0x2000)
            self._queue_raw(bytes([CEM, 0xF9, 0x02]))
        elif 0xA8 <= cmd <= 0xAE:                         # write data, payload size = cmd - 0xA8
            n = cmd - 0xA8
            off = self.cem_wraddr - BASE
            if 0 <= off <= len(self.cem_flash) - n:
                self.cem_flash[off:off + n] = p[2:2 + n]
            self.cem_wraddr += n
        elif cmd == 0xB4:                                 # checksum of [chunk start, end)
            end = int.from_bytes(p[2:6], 'big')
            lo, hi = self.cem_wraddr - BASE, end - BASE
            s = sum(self.cem_flash[lo:hi]) if 0 <= lo <= hi <= len(self.cem_flash) else 0
            while s >> 8:
                s = (s & 0xFF) + ((s >> 8) & 0xFF) + ((s >> 16) & 0xFF) + ((s >> 24) & 0xFF)
            self._queue_raw(bytes([CEM, 0xB1, s & 0xFF]))
        elif cmd == 0xBC:                                 # prog-mode read: 6 bytes at a 32-bit address
            addr = int.from_bytes(p[2:6], 'big')
            out = bytearray()
            for k in range(6):
                a = addr + k
                out.append(self.cem_flash[a - BASE] if BASE <= a < BASE + len(self.cem_flash) else 0xFF)
            self._queue_raw(bytes([CEM, 0xFC]) + bytes(out))

    def _cem_commit_flash(self):
        """At FF C8 (leave programming mode), commit the flash window to the served blocks so a later
        B9 FC read reflects the write - and a dropped vehicle-info block reads back as 0xFF."""
        if self.cem_flash is not None:
            self.cem_cfg = bytearray(self.cem_flash[0x100:0x100 + 142])
            self.cem_vehinfo = bytearray(self.cem_flash[0:255])
            self.cem_flash = None
        self.cem_pbl = False

    def _queue_raw(self, data):
        """Queue a RAW (un-framed) 8-byte CAN answer on the CEM answer id, 5 ms after the request. The
        CEM-L PIN check answers like this rather than with D2 framing."""
        self.modules.append((self.e.states + 0.005 * self.clk, CEM_ANSWER_ID, bytes(data) + bytes(8 - len(data))))

    def _dim(self, ch, d):
        """Virtual DIM on the body bus: shows the clock it is set to (D2 51 B0 07 01 FF hh*60+mm)."""
        if len(d) >= 12 and d[5] == DIM and bytes(d[6:10]) == b'\xb0\x07\x01\xff':
            v = (d[10] << 8) | d[11]
            self.dim_clock = '%02d:%02d' % (v // 60, v % 60)
            self.log('DIM: clock set to %s (channel %d, %d kbit/s)' % (self.dim_clock, ch.id, ch.baud // 1000))

    def _modules_out(self):
        """Frames of the virtual modules whose time has come, to the channels like ECM frames."""
        t = self.e.states
        while self.modules and self.modules[0][0] <= t:
            due, ident, data = self.modules.popleft()
            raw = ident.to_bytes(4, 'big') + data
            with self.lock:
                for ch in self.channels.values():
                    if ch.live and not ch.iso and ch.passes(raw):
                        ch.rxq.append(Msg(ch.proto, CAN_29BIT_ID, 0, int(due / self.clk * 1e6) & 0xFFFFFFFF, raw))
                self.lock.notify_all()

    def _collect(self):
        tx = self.bus.tx
        if len(tx) == self.seen: return
        new = tx[self.seen:]; self.seen = len(tx)
        if len(tx) > 100000: del tx[:]; self.seen = 0
        with self.lock:
            for states, ident, data in new:
                self.stats['from ECM'] += 1; self.ids[ident] += 1
                raw = ident.to_bytes(4, 'big') + bytes(data)
                ts = int(states / self.clk * 1e6) & 0xFFFFFFFF
                for ch in self.channels.values():
                    if ch.iso: self._iso_rx(ch, ident, bytes(data), ts)
                    elif ch.live and ch.passes(raw):
                        ch.rxq.append(Msg(ch.proto, CAN_29BIT_ID if ident > 0x7FF else 0, 0, ts, raw))
            self.lock.notify_all()

    def _periodic(self):
        t = self.e.states
        with self.lock:
            for ch in self.channels.values():
                if not ch.live: continue
                for pid, p in ch.periodic.items():
                    if t >= p['next']:
                        p['next'] = t + p['every'] * self.clk
                        if len(self.txq) < 64: self.txq.append((ch, p['msg'], None))

    def loop(self, hook=None, stop=lambda: False):
        e = self.e; t0 = time.monotonic(); s0 = e.states
        last_report = time.monotonic()
        self.hook = hook
        while not stop():
            if self.controls: self.controls.tick()
            hook = self.hook
            self._periodic()
            talking = bool(self.txq) or bool(self.modules) or bool(self.isojobs) or e.states < self.talk_until
            if talking:
                self.c.step(20000, hook, sub=(SUB, self._bus_step))
            else:
                self.c.step(20000, hook); self._collect(); self._modules_out()
            # pace to wall-clock time
            ahead = (e.states - s0) / self.clk - (time.monotonic() - t0)
            if ahead > 0.002: time.sleep(ahead)
            elif ahead < -0.5:                       # far behind (host stalled us): forget it
                t0 = time.monotonic(); s0 = e.states
            if time.monotonic() - last_report > 10:
                last_report = time.monotonic()
                self.log('[%7.1f s emulated] frames to ECM %d, from ECM %d, pc %05X%s' % (
                    e.states / self.clk, self.stats['to ECM'], self.stats['from ECM'], e.cpu.code_phys(),
                    ', bus asleep' if self.c.quiet else ''))

    # --- host side (socket threads) ------------------------------------------------------
    def _talk(self, seconds=0.2):
        self.talk_until = max(self.talk_until, self.e.states + seconds * self.clk)

    def release(self, who):
        """The host that opened the device closed it or went away: free the device."""
        with self.lock:
            if self.opened is who:
                self.channels.clear(); self.txq.clear(); self.opened = False; self.c.quiet = False; self.cem_prog = False
                return True
        return False

    def handle(self, op, b, who=None):
        """One request -> (status, reply bytes). who = the connection (only its opener may use it)."""
        u = lambda o, n=1: struct.unpack_from('<%dI' % n, b, o)
        if op == OP_OPEN:
            with self.lock:
                if self.opened: return ERR_DEVICE_IN_USE, b''
                self.opened = who if who is not None else True
            return STATUS_NOERROR, struct.pack('<I', 1)
        if op == OP_INFO:
            info = 'ME7 emulator: %s, %.1f s, pc %05X' % (self.name, self.e.states / self.clk, self.e.cpu.code_phys())
            return STATUS_NOERROR, info.encode()
        if who is not None and self.opened is not who: return ERR_DEVICE_NOT_CONNECTED, b''
        if op == OP_CLOSE:
            self.release(self.opened)
            return STATUS_NOERROR, b''
        if op == OP_CONNECT:
            _dev, proto, flags, baud = u(0, 4)
            with self.lock:
                cid = self.next_ch; self.next_ch += 1
                self.channels[cid] = Channel(cid, proto, flags, baud, self.baud, self.isotp)
            self.log('connect: channel %d protocol 0x%X flags 0x%X %d baud%s' % (
                cid, proto, flags, baud, '' if self.channels[cid].live else ' (silent bus)'))
            return STATUS_NOERROR, struct.pack('<I', cid)
        cid = u(0)[0]
        ch = self.channels.get(cid)
        if op == OP_SET_PROG_V: return STATUS_NOERROR, b''
        if ch is None: return ERR_INVALID_CHANNEL_ID, b''
        if op == OP_DISCONNECT:
            with self.lock:
                self.channels.pop(cid, None)
                for i in [x for x in self.txq if x[0] is ch]: self.txq.remove(i)
            return STATUS_NOERROR, b''
        if op == OP_READ:
            nmax, timeout = u(4, 2)
            end = time.monotonic() + timeout / 1000.0
            # ISO 15765 channels: the timeout also counts in emulated time, so an emulator slower than
            # real time (a 2 MB Denso with the engine turning, ~0.15x) gets the time the ECU would have
            s0 = self.e.states; lim = timeout / 1000.0 if ch.iso else 0.0; hard = time.monotonic() + 30
            out = []
            with self.lock:
                while True:
                    while ch.rxq and len(out) < nmax: out.append(ch.rxq.popleft())
                    left = max(end - time.monotonic(),
                               0.02 if (self.e.states - s0) / self.clk < lim and time.monotonic() < hard else 0)
                    if len(out) >= nmax or left <= 0 or (out and timeout == 0): break
                    self.lock.wait(min(left, 0.05))
                    if cid not in self.channels: break
            if not out: return (ERR_BUFFER_EMPTY if timeout == 0 else ERR_TIMEOUT), struct.pack('<I', 0)
            return STATUS_NOERROR, struct.pack('<I', len(out)) + b''.join(m.pack() for m in out)
        if op == OP_WRITE:
            timeout, n = u(4, 2); o = 12; msgs = []
            for _ in range(n):
                m, o = Msg.unpack(b, o); msgs.append(m)
            if not ch.live:
                for m in msgs: self._dim(ch, m.data)
                return STATUS_NOERROR, struct.pack('<I', n)         # a silent bus takes anything
            if any(len(m.data) < 4 for m in msgs): return ERR_INVALID_MSG, struct.pack('<I', 0)
            if ch.iso:
                if any(len(m.data) > 4 + 4095 for m in msgs): return ERR_INVALID_MSG, struct.pack('<I', 0)
                done, ok = [len(msgs)], [0]
                with self.lock:
                    for m in msgs:
                        self.isojobs.append(dict(ch=ch, ident=int.from_bytes(m.data[:4], 'big'), data=bytes(m.data[4:]),
                                                 flags=m.tx, state='start', due=0, done=done, ok=ok))
                    self._talk(1.0)
                    lim = max(timeout, 1) / 1000.0 + 2.0 + 0.02 * sum(len(m.data) // 7 for m in msgs)
                    end = time.monotonic() + lim; s0 = self.e.states; hard = time.monotonic() + 60
                    # the deadline counts in emulated time too: an emulator slower than real time (a 2 MB
                    # Denso with the engine turning runs at ~0.15x) takes longer on the wall clock
                    while done[0] > 0 and time.monotonic() < hard and (
                            time.monotonic() < end or (self.e.states - s0) / self.clk < lim):
                        self.lock.wait(0.05); self._talk(0.3)
                return (STATUS_NOERROR if ok[0] == len(msgs) else ERR_TIMEOUT), struct.pack('<I', ok[0])
            done = [len(msgs)]
            with self.lock:
                for m in msgs: self.txq.append((ch, m, done))
                self._talk(0.3 + self.frame_s * len(msgs))
                lim = max(timeout, 1) / 1000.0 + self.frame_s * len(msgs) * 4
                end = time.monotonic() + lim; s0 = self.e.states; hard = time.monotonic() + 60
                while done[0] > 0 and time.monotonic() < hard and (
                        time.monotonic() < end or (self.e.states - s0) / self.clk < lim):
                    self.lock.wait(0.05); self._talk(0.3)
                sent = len(msgs) - done[0]
            return (STATUS_NOERROR if sent == len(msgs) else ERR_TIMEOUT), struct.pack('<I', sent)
        if op == OP_START_PERIODIC:
            every = u(4)[0]; m, _ = Msg.unpack(b, 8)
            if not 5 <= every <= 65535: return ERR_INVALID_TIME_INTERVAL, b''
            with self.lock:
                pid = ch.next_id; ch.next_id += 1
                ch.periodic[pid] = dict(msg=m, every=every / 1000.0, next=self.e.states)
            self.log('periodic %d on channel %d every %d ms: %s' % (pid, cid, every, m.data.hex(' ')))
            return STATUS_NOERROR, struct.pack('<I', pid)
        if op == OP_STOP_PERIODIC:
            pid = u(4)[0]
            with self.lock:
                if ch.periodic.pop(pid, None) is None: return ERR_INVALID_MSG_ID, b''
            return STATUS_NOERROR, b''
        if op == OP_START_FILTER:
            typ, have = u(4, 2); o = 12; parts = []
            for k in range(3):
                if have & (1 << k):
                    m, o = Msg.unpack(b, o); parts.append(m.data)
                else: parts.append(None)
            mask, pat, fc = parts
            if mask is None or pat is None or len(mask) != len(pat): return ERR_NULL_PARAMETER, b''
            if typ == FLOW_CONTROL_FILTER and fc is None: return ERR_NULL_PARAMETER, b''
            if typ not in (PASS_FILTER, BLOCK_FILTER, FLOW_CONTROL_FILTER): return ERR_INVALID_FLAGS, b''
            with self.lock:
                fid = ch.next_id; ch.next_id += 1
                ch.filters[fid] = (typ, mask, pat, fc)
            return STATUS_NOERROR, struct.pack('<I', fid)
        if op == OP_STOP_FILTER:
            fid = u(4)[0]
            with self.lock:
                if ch.filters.pop(fid, None) is None: return ERR_INVALID_FILTER_ID, b''
            return STATUS_NOERROR, b''
        if op == OP_IOCTL:
            iid, n = u(4, 2)
            if iid == SET_CONFIG:
                for k in range(n):
                    p, v = u(12 + 8 * k, 2); ch.config[p] = v
                return STATUS_NOERROR, b''
            if iid == GET_CONFIG:
                vals = [ch.config.get(u(12 + 4 * k)[0], 0) for k in range(n)]
                return STATUS_NOERROR, struct.pack('<%dI' % n, *vals)
            if iid in (READ_VBATT, READ_PROG_V):
                return STATUS_NOERROR, struct.pack('<I', 13800 if iid == READ_VBATT else 0)
            with self.lock:
                if iid == CLEAR_RX: ch.rxq.clear(); ch.rxjob = None
                elif iid == CLEAR_TX:
                    for i in [x for x in self.txq if x[0] is ch and x[2] is None]: self.txq.remove(i)
                elif iid == CLEAR_PERIODIC: ch.periodic.clear()
                elif iid == CLEAR_FILTERS: ch.filters.clear()
            return STATUS_NOERROR, b''          # anything else (DiCE XON/XOFF filters ...): accepted
        return ERR_NOT_SUPPORTED, b''


def serve_client(dev, conn):
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    def recvn(n):
        buf = b''
        while len(buf) < n:
            k = conn.recv(n - len(buf))
            if not k: raise ConnectionError
            buf += k
        return buf
    try:
        while True:
            ln, op = struct.unpack('<II', recvn(8))
            body = recvn(ln - 4) if ln > 4 else b''
            try:
                st, rep = dev.handle(op, body, conn)
            except Exception as ex:                     # a bad request must not kill the device
                dev.log('request %d failed: %r' % (op, ex)); st, rep = ERR_FAILED, b''
            conn.sendall(struct.pack('<Ii', 4 + len(rep), st) + rep)
    except (ConnectionError, OSError):
        pass
    finally:
        conn.close()
        if dev.release(conn): dev.log('host disconnected')


class Controls:
    """Keys in the server window, acted on between emulator steps (so on emulated time):
      e      engine on / off (cranks for 0.4 s, then idles; off = crank signal stops)
      0-9 f  pedal 0 %, 10 % ... 90 %, f = 100 %
      + -    engine speed up / down 500 rpm (700-6800)
      w      full-throttle pull: pedal 100 %, 2000 -> 6500 rpm in 12 s, then back to idle
      h      this list
    The engine model is the bench's (car/engine.py): rpm is set, not driven by load."""
    HELP = ('keys: e engine on/off | 0-9 pedal 0-90 %, f 100 % | + - rpm | '
            'w full-throttle pull 2000-6500 | h help')

    def __init__(self, dev, running, rpm):
        import queue
        self.dev = dev; self.c = dev.c; self.e = dev.e; self.q = queue.Queue()
        self.running = running; self.rpm = rpm if running else 900; self.idle = max(700, rpm)
        self.pedal = 0.0; self.pull = None; self.at = None
        # Idle: the bench sets rpm, it does not come from torque. Held at a fixed 900 while the
        # ECU asks for more (40LRHJ after start: NSOL 113 = 1130 rpm), its idle controller opens
        # the throttle wide. So with the pedal released the engine follows the ECU's own idle
        # target NSOL (x10 rpm, byte), where this software's PID table names it.
        import addrs
        sw = self.c.A.get('_software') or addrs.software_name(self.c.f)
        v = addrs._pid(sw).get('NSOL') if sw else None
        self.nsol = v if isinstance(v, int) else None

    # The pedal input is a duty cycle: 0.08 released ... 0.60 floored (PEDAL_ETC_50GPHJ.md).
    REL, FULL = 0.08, 0.60
    def _pedal(self, p):
        self.pedal = p; self.c.set_pedal(self.REL + (self.FULL - self.REL) * p)

    def start_keys(self):
        print(self.HELP)
        def reader():
            try:
                import msvcrt
                while True:
                    ch = msvcrt.getwch(); self.q.put(ch)
            except ImportError:
                for line in sys.stdin:
                    for ch in line.strip(): self.q.put(ch)
        threading.Thread(target=reader, daemon=True).start()

    def _engine_hook(self):
        if self.dev.hook is None:
            from engine import Engine
            self.dev.hook = Engine(self.c)

    def _crank(self, rpm):
        self.e.crank(rpm, cc=(15,), bits=(15,))

    def _say(self, msg):
        self.dev.log('[keys] ' + msg)

    def tick(self):
        now = self.e.states / self.e.clock_hz()
        while not self.q.empty():
            k = self.q.get().lower()
            if k == 'h': print(self.HELP)
            elif k == 'e':
                self.pull = None
                if self.running:
                    self.running = False; self._crank(0); self._pedal(0.0)
                    self.c.speed = 0.0
                    self._say('engine off (key on)')
                else:
                    self._engine_hook(); self.running = True; self._crank(250)
                    self.rpm = self.idle; self.at = now + 0.4
                    self._say('cranking ...')
            elif k in '0123456789f':
                self._pedal(1.0 if k == 'f' else int(k) / 10.0); self._say('pedal %d %%' % round(self.pedal * 100))
            elif k in '+=-_' and self.running and not self.pull:
                if self.pedal == 0.0 and self.nsol is not None:
                    self._say('pedal released: rpm follows the ECU idle target (press 1-9 first)'); continue
                self.rpm = max(700, min(6800, self.rpm + (500 if k in '+=' else -500)))
                self._crank(self.rpm); self._say('%d rpm' % self.rpm)
            elif k == 'w':
                if not self.running: self._say('start the engine first (e)')
                else:
                    self.pull = now; self._pedal(1.0)
                    self._say('full-throttle pull 2000 -> 6500 rpm')
        if self.at is not None and now >= self.at:
            self.at = None; self._crank(self.rpm); self._say('engine running at %d rpm' % self.rpm)
        # idle rpm follows the ECU's idle target in the engine model (Engine.idle)
        if self.pull is not None:
            t = now - self.pull
            if t > 12.0:
                self.pull = None; self.rpm = self.idle; self._pedal(0.0)
                self._crank(self.rpm); self.c.speed = 0.0; self._say('pull done, back to idle')
            else:
                rpm = 2000 + 4500 * t / 12.0
                if abs(rpm - self.rpm) >= 50:
                    self.rpm = int(rpm); self._crank(self.rpm)
                self.c.speed = self.rpm / 1000.0 * 25.0          # 3rd gear, about 25 km/h per 1000 rpm


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('bin', nargs='?', help='ECU file (default: the 50GPHJ stock file from the archive)')
    ap.add_argument('--engine', action='store_true', help='start the engine and idle (default: key on, engine off)')
    ap.add_argument('--rpm', type=int, default=900)
    ap.add_argument('--port', type=int, default=int(os.environ.get('ME7EMU_PORT', 34534)))
    ap.add_argument('--vin', default='YV1RH527X5EMU0000', help='VIN the virtual CEM reports (17 characters)')
    ap.add_argument('--cem-config', help='a 142-byte P2 Car Config block (or a CEM dump containing one) the '
                    'virtual CEM serves on B9 FC and accepts on B8 FC (default: a built-in AWD automatic)')
    ap.add_argument('--cem-pin', help='the virtual CEM PIN its A3 security expects, hex up to 5 bytes '
                    '(default 00 12 34 56 78)')
    ap.add_argument('--cem-brick-pin', action='store_true', help='simulate a -04 brick CEM that exposes its '
                    'PIN on a readable B9 block (so Antler\'s "Read PIN from brick" finds it); off by default')
    ap.add_argument('--no-cem', action='store_true', help='no virtual CEM: nothing answers D2 for it (a P3 car whose CEM speaks UDS only)')
    ap.add_argument('--cpurom', help='give the emulated processor a 32 KB internal ROM from this file (off at reset, as on P2; '
                    'Antler\'s CPU ROM read switches it on). "FF" or "00": no ROM, segment 0 reads that byte with it on')
    ap.add_argument('--tap', help='--ecu me9 / denso: write every diagnostic answer with the RAM it reports on to this file '
                    '(JSON lines, me9/vcar.py Tap) for byte-for-byte checks')
    ap.add_argument('--profile', help='--ecu me9: engine schedule, repeated: rpm[@pedal %%]:seconds,... '
                    '(e.g. 800:3,3000@60:10,4000@60:10). Starts with a crank (250 rpm 1 s, 1200 rpm 1 s); '
                    'seconds are ECU time. Without it the engine holds --rpm')
    ap.add_argument('--pull-every', type=float, help='--ecu denso --engine, 2 MB: a full-throttle pull every this many '
                    'emulated seconds (DensoPull; key w in the window starts one too)')
    ap.add_argument('--pin', action='append', default=[], help='--ecu denso: a board input pin, e.g. PF15=1 (repeatable)')
    ap.add_argument('--an', action='append', default=[], help='--ecu denso: an analog input, e.g. AN5=2.5 (repeatable)')
    ap.add_argument('--pin-at', action='append', default=[], help='--ecu denso: a pin change at an instruction count, '
                    'e.g. PA13=1@1500000 (repeatable)')
    ap.add_argument('--ecu', choices=['me7', 'me9', 'denso'], default='me7',
                    help='me9: the ME9 bench (emulators/me9/vcar.py) behind the same cable; give the ME9 image. '
                         'Run it on its own port (--port 34535) next to an ME7 server, and point Antler\'s cable '
                         'at it with ME7EMU_PORT')
    a = ap.parse_args()
    if a.ecu == 'me9':
        return main_me9(a)
    if a.ecu == 'denso':
        return main_denso(a)
    path = a.bin or catalog.B('50GPHJ')
    flash = open(path, 'rb').read()
    print('ME7 emulator J2534 device: %s' % path)
    c = Car(flash); c.e.flash_commands(True)
    if a.cpurom:
        import ctypes
        L = c.e.cpu.L
        L.cpu_set_irom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        rom = bytes([int(a.cpurom, 16)]) * 0x8000 if len(a.cpurom) == 2 else open(a.cpurom, 'rb').read()[:0x8000]
        L.cpu_set_irom(None, rom, 2)     # 2: ROM present, EA low (ROMEN off at reset)
        print('processor ROM: %s (switched off at reset)' % a.cpurom)
    hook = None
    if a.engine:
        from engine import Engine
        hook = Engine(c); c.start(a.rpm, hook=hook)
        print('engine running at %d rpm' % a.rpm)
    else:
        c.run(40_000_000)
        print('key on, engine off')
    dev = Device(c); dev.name = os.path.basename(path); dev.vin = a.vin
    apply_cem_opts(dev, a)
    dev.controls = Controls(dev, a.engine, a.rpm)
    print('ECM CAN bus: %d kbit/s (open the high-speed bus at this rate)' % (dev.baud // 1000))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', a.port)); srv.listen(4)
    print('listening on 127.0.0.1:%d - pick "ME7 Emulator" as the cable in Antler. Ctrl+C stops.' % a.port)
    def accept():
        while True:
            conn, _ = srv.accept(); dev.log('host connected')
            threading.Thread(target=serve_client, args=(dev, conn), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    dev.controls.start_keys()
    try:
        dev.loop(hook)
    except KeyboardInterrupt:
        print('stopped')


ap_default_vin = 'YV1RH527X5EMU0000'


def attach_profile(c, spec):
    """Drive a Me9Car through rpm[@pedal]:seconds segments (ECU time), after a crank, repeating."""
    import me9hw
    segs = []
    for part in spec.split(','):
        what, secs = part.split(':')
        rpm, _, ped = what.partition('@')
        segs.append((float(rpm), float(ped) / 100 if ped else 0.10, float(secs)))
    crank = [(250.0, 0.10, 1.0), (1200.0, 0.10, 1.0)]
    period = sum(s[2] for s in segs)
    state = {'cur': None}
    def tick():
        t = c.cpu.icount / me9hw.CPU_HZ - 0.05
        if t < 0: return
        if t < 2.0: seg = crank[0 if t < 1.0 else 1]
        else:
            u = (t - 2.0) % period
            for seg in segs:
                if u < seg[2]: break
                u -= seg[2]
        if seg is not state['cur']:
            state['cur'] = seg
            c.set_rpm(seg[0]); c.mios.pedal_duty = seg[1]
            c.log('profile: %d rpm, pedal %d %% at %.1f s' % (seg[0], round(seg[1] * 100), t))
    c.eng.ticks.append(tick)


def main_me9(a):
    """The cable on the ME9 bench: CAN at 500 kbit/s (all ME9 programs set up the TouCAN modules
    for it), ISO 15765 channels framed by the device (P2 UDS, 3X25T00), no key controls."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'me9'))
    import vcar
    if not a.bin: sys.exit('--ecu me9 needs the ME9 image')
    print('ME9 emulator J2534 device: %s' % a.bin)
    if a.profile:
        c = vcar.Me9Car(a.bin, rpm=0, tap=a.tap)
        attach_profile(c, a.profile)
        a.engine = True
    else:
        c = vcar.Me9Car(a.bin, rpm=a.rpm if a.engine else 0, tap=a.tap)
    c.run(int(c.e.clock_hz() * 1.0))
    print('program %s, %s%s' % (c.program, 'engine at %d rpm' % a.rpm if a.engine else 'key on, engine off',
                                ', module frames on CAN' if c.feeding else ''))
    Device.isotp = True
    dev = Device(c); dev.name = os.path.basename(a.bin); dev.vin = a.vin
    apply_cem_opts(dev, a)
    if a.vin == ap_default_vin and c.program.startswith('P010'):
        dev.vin = 'YV1MW682X72EMU000'      # a 2007 V50 (P1): Detect then asks the ME9 at 7A, as on such a car
    if a.no_cem: Device.cem = False; print('no virtual CEM (--no-cem)')
    else: print('virtual CEM VIN: %s' % dev.vin)
    dev.baud = ECM_BAUD; dev.frame_s = 125.0 / dev.baud
    print('ECM CAN bus: %d kbit/s' % (dev.baud // 1000))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', a.port)); srv.listen(4)
    print('listening on 127.0.0.1:%d - pick "ME7 Emulator" as the cable in Antler. Ctrl+C stops.' % a.port, flush=True)
    def accept():
        while True:
            conn, _ = srv.accept(); dev.log('host connected')
            threading.Thread(target=serve_client, args=(dev, conn), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    try:
        dev.loop(None)
    except KeyboardInterrupt:
        print('stopped')


def _interp(pts, x):
    """piecewise-linear y(x) through pts [(x, y)], x ascending, clamped at the ends"""
    if x <= pts[0][0]: return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1: return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def _counts(tab, v):
    """the A/D count whose reading is v: tab [(count, reading)] from an A/D sweep, either slope"""
    return int(round(_interp(sorted((y, c) for c, y in tab), v)))


class DensoPull:
    """A full-throttle pull on a 2 MB Denso (3E10, 13A200, 13T300) idling with --engine: a plant model
    outside the ECU that sets the wheel speed and the sensor inputs, on emulated time.

      idle  rpm --rpm, MAP 35 kPa, throttle sensor following the ECU's own throttle target
      pull  1 s from idle to 2000 rpm, then 2000 -> 6500 rpm in 12 s at wide-open throttle; boost
            builds from 1800 rpm to ~95 kPa (gauge) by 3300 rpm and tapers above 4800; MAP = boost - 4;
            airflow from speed density (2.95 l, VE 0.9, charge-air temperature); charge air warms with
            boost. Then back to idle.

    Inputs (3E10 A/D sweep, 18 Dec 2026, scratch sweep3e10.py / sweep2.py; same layout assumed on
    13A200 / 13T300): AN0 throttle sensor (ThrottleRel), AN15 its second input (OBD absolute throttle,
    falling), AN2 intake air temperature, AN4 manifold pressure, AN5 air flow meter, AN23 boost
    pressure before the throttle, AN24 charge air after the intercooler, AN25 ambient temperature.
    The pedal (both sensors), baro and vehicle speed are driven too (see INPUTS). Injection and ignition are not
    modelled and the immobiliser's fuel cut is left as it is: the ECU does not fuel this engine.
    Keys (server window): w pull now. --pull-every S repeats it every S emulated seconds."""
    MAP = [(1000, 28.39), (1400, 61.85), (1800, 95.32), (2200, 128.8), (2600, 162.27), (3000, 195.73),
           (3400, 229.2), (3800, 253.3)]
    BOOST = [(400, 25.78), (1600, 122.3), (2800, 218.9), (3800, 299.4)]
    MAF = [(600, 0.41), (1000, 3.03), (1400, 10.68), (1800, 25.4), (2200, 53.44), (2600, 98.57), (3000, 160.69),
           (3400, 250.49), (3800, 363.42)]
    IAT = [(200, 110.0), (600, 67.5), (1000, 47.5), (1400, 34.4), (1800, 23.75), (2200, 13.75), (2600, 4.4),
           (3000, -5.6), (3400, -16.9), (3800, -33.1)]
    CAT = [(600, 103.1), (1000, 80.6), (1400, 65.0), (1800, 52.5), (2200, 40.6), (2600, 29.4), (3000, 17.5),
           (3400, 3.75), (3600, -5.0), (3800, -16.9)]   # settled readings (the ECU filters this input slowly)
    AMB = [(200, 87.5), (600, 76.5), (1000, 58.0), (1400, 45.5), (1800, 35.0), (2200, 25.5), (2600, 16.5),
           (3000, 7.0), (3400, -4.5), (3800, -22.0)]
    THR = [(600, 3.94), (1000, 18.46), (1400, 33.0), (1800, 47.52), (2200, 62.06), (2600, 76.6), (3000, 91.12),
           (3400, 105.66)]
    THR2 = [(600, 80.0), (1000, 47.84), (1400, 34.12), (1800, 26.67), (2200, 21.57), (2600, 18.43), (3000, 15.69)]
    TARGET = {'3E10': 0xFFF8F620, '13A200': 0xFFF8E308, '13T300': 0xFFF8E3A4}   # Sch_ThrOpenAngl (float, %)
    # Inputs found on the 3E10, 20 Dec 2026: baro on AN10; pedal sensor 1 a PWM input on ATU-III timer F
    # channel 9 (reading = low-time share); pedal sensor 2 from CAN 0x020 on channel A (bytes 2-3,
    # 10 bits, 0.1 %); vehicle speed from CAN 0x148 on channel B (bytes 6-7, 0.01 km/h).
    INPUTS = {'3E10', '13A200', '13T300'}    # the same inputs read right on all three (20 Dec 2026)
    # The CAN inputs (pedal 2, speed) are read only for the first ~10 s after power-on: then a
    # challenge-response check with another node (3E10 0xF94B0, likely the immobiliser) times out
    # and the ECU drops to a reduced CAN receive set. Left as it is: that check is off-limits.
    BARO_AN10 = 2976                         # 101 kPa
    PEDAL_IDLE = 15.0; PEDAL_WOT = 85.0; KMH_PER_RPM = 1 / 36.0   # third gear
    BARO = 100.0; IAT_C = 30.0; AMB_C = 20.0; DT = 0.01

    def __init__(self, dev, idle, every=None):
        self.dev = dev; self.c = dev.c; self.e = dev.e; self.A = self.c.board.analog
        self.idle = float(idle); self.every = every; self.pull = None; self.next_t = 0.0
        self.thr = 5.0; self.g = 0.0; self.rpm = self.idle; self.import_keys()
        code = next((k for k in self.TARGET if k in (self.c.program or '')), None)
        self.target = self.TARGET.get(code)
        self.last = None
        self.inputs = code in self.INPUTS; self.pedal = self.PEDAL_IDLE; self.kmh = 0.0
        if self.inputs: self.A[10] = self.BARO_AN10
        self.A[25] = _counts(self.AMB, self.AMB_C); self.A[2] = _counts(self.IAT, self.IAT_C)

    def import_keys(self):
        import queue
        self.q = queue.Queue()
        def reader():
            try:
                import msvcrt
                while True: self.q.put(msvcrt.getwch())
            except Exception:
                pass
        threading.Thread(target=reader, daemon=True).start()

    def _say(self, m): self.dev.log('[pull] ' + m)

    def _ecu_target(self):
        if self.target is None: return 15.0
        v = struct.unpack('>f', self.c.ram(self.target, 4))[0]
        return max(0.0, min(100.0, v)) if v == v else 15.0

    def tick(self):
        now = self.e.states / self.e.clock_hz()
        while not self.q.empty():
            if self.q.get().lower() == 'w' and self.pull is None: self.pull = now; self._say('pull started')
        if self.every and self.pull is None and now >= self.next_t:
            if self.next_t: self.pull = now; self._say('pull started (every %g s)' % self.every)
            self.next_t = now + self.every
        if self.last is not None and now - self.last < self.DT: return
        dt = 0.0 if self.last is None else now - self.last; self.last = now
        if self.pull is not None:
            t = now - self.pull
            if t < 1.0: rpm = self.idle + (2000 - self.idle) * t; wot = True
            elif t < 13.0: rpm = 2000 + 4500 * (t - 1.0) / 12.0; wot = True
            elif t < 14.0: rpm = 6500 - (6500 - self.idle) * (t - 13.0); wot = False
            else:
                rpm = self.idle; wot = False; self.pull = None; self._say('pull done, back to idle')
        else:
            rpm = self.idle; wot = False
        k = lambda tau: 1.0 if dt <= 0 else min(1.0, dt / tau)
        self.thr += ((100.0 if wot else self._ecu_target()) - self.thr) * k(0.08)
        s = lambda x: max(0.0, min(1.0, x))
        g_t = (95.0 * s((rpm - 1800) / 1500.0) - 12.0 * s((rpm - 4800) / 1700.0)) if wot else 0.0
        self.g += (g_t - self.g) * k(0.4 if g_t > self.g else 0.25)
        boost = self.BARO + self.g
        mp = 35.0 + (boost - 4.0 - 35.0) * s((self.thr - 5.0) / 35.0) if self.pull is not None else 35.0
        t_charge = 32.0 + 0.18 * self.g
        maf = 2.95e-3 * rpm / 120.0 * mp * 1000.0 / (287.0 * (t_charge + 273.15)) * 0.9 * 1000.0
        if abs(rpm - self.rpm) >= 10 or (rpm == self.idle and self.rpm != self.idle):
            self.rpm = rpm; self.c.chip.bus.engine.rpm(rpm)
        A = self.A
        A[0] = _counts(self.THR, max(3.94, self.thr)); A[15] = _counts(self.THR2, 15.0 + 0.7 * self.thr)
        A[4] = _counts(self.MAP, mp); A[23] = _counts(self.BOOST, boost); A[5] = _counts(self.MAF, maf)
        A[24] = _counts(self.CAT, t_charge)
        if self.inputs:
            self.pedal += ((self.PEDAL_WOT if wot else self.PEDAL_IDLE) - self.pedal) * k(0.1)
            self.kmh += ((rpm * self.KMH_PER_RPM if self.pull is not None else 0.0) - self.kmh) * k(0.5)
            bus = self.c.chip.bus; bus.atuf.pwm[9] = (100.0, 1.0 - self.pedal / 100.0)
            p = int(self.pedal * 10); v = int(self.kmh * 100)
            if len(bus.rcan.rx[0]) < 4: bus.rcan.rx[0].append((0x020, 0, bytes([0, 0, p >> 8 & 3, p & 0xFF, 0, 0, 0, 0])))
            if len(bus.rcan.rx[1]) < 4: bus.rcan.rx[1].append((0x148, 0, bytes([0, 0, 0, 0, 0, 0, v >> 8 & 0xFF, v & 0xFF])))


def main_denso(a):
    """The cable in front of a Denso SH7058 ECU (denso/dcar.py): CAN at 500 kbit/s, ISO 15765
    channels framed by the device (UDS: BH10 on 29-bit 18DA10F1 / 18DAF110, 1E10 on 7E0 / 7E8),
    key on, engine off, no key controls."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'denso'))
    import dcar
    if not a.bin: sys.exit('--ecu denso needs the Denso image')
    print('Denso emulator J2534 device: %s' % a.bin)
    argv = sum((['--pin', p] for p in a.pin), []) + sum((['--an', p] for p in a.an), []) + \
           sum((['--pin-at', p] for p in a.pin_at), [])
    if os.path.getsize(a.bin) > 0x100000:          # 2 MB: SH72543R (13A200, 3E10, 13T300), denso/dcar2a.py
        import dcar2a
        c = dcar2a.DensoCar2A(a.bin, argv, tap=a.tap)
        if a.engine:
            # A warm engine turning, from the plant models proven in denso/names/o2live2a.py: exhaust
            # sensors and their heaters (afsensor.py, spiic.py), warm A/D inputs (prove2a.RUN_BOARD,
            # battery 14 V on AN14, coolant 90 C on AN18) and the 60-2 wheel with prove2a.CAMS_2A.
            # The ECU's own immobiliser / fuel cut are left as they are: no injection or ignition.
            import spiic, afsensor
            c.spiic = spiic.attach(c); c.plant = afsensor.attach(c)
            c.board.analog.update({0: 600, 6: 1840, 10: 2048, 18: 560, 21: 500, 23: 1700, 14: int(14 / 20 * 4095),
                                   4: _counts(DensoPull.MAP, DensoPull.BARO), 2: _counts(DensoPull.IAT, DensoPull.IAT_C),
                                   25: _counts(DensoPull.AMB, DensoPull.AMB_C), 24: _counts(DensoPull.CAT, 32.0),
                                   15: _counts(DensoPull.THR2, 18.0)})
        c.run(int(dcar2a.CPU_HZ * 2.0))            # two emulated seconds: past start-up, CAN set up
        if a.engine:
            g = c.chip.bus.engine
            g.wheel.set(60, 2, [[0, 30, 240, 270, 360, 390, 600, 630], [90, 120, 270, 300, 450, 480, 630, 660]])
            g.rpm(a.rpm)
            print('program %s, engine turning at %d rpm (wheel and warm sensors; immobiliser untouched); %s'
                  % (c.program, a.rpm, c.status()))
        else:
            print('program %s, key on, engine off; %s' % (c.program, c.status()))
    else:
        c = dcar.DensoCar(a.bin, argv, tap=a.tap)
        c.run(int(dcar.CPU_HZ * 2.0))              # two emulated seconds: past start-up, CAN set up
        hw = c.cpu.hw
        print('program %s, key on, engine off; HCAN0 %s, HCAN1 %s' % (
            c.program, 'running' if not hw.mcr[0] & 1 else 'in reset', 'running' if not hw.mcr[1] & 1 else 'in reset'))
    Device.isotp = True; Device.cem = False         # a P3 car: no D2 CEM on the bus
    dev = Device(c); dev.name = os.path.basename(a.bin); dev.vin = a.vin
    dev.baud = ECM_BAUD; dev.frame_s = 125.0 / dev.baud
    if a.engine and os.path.getsize(a.bin) > 0x100000:
        dev.controls = DensoPull(dev, a.rpm, a.pull_every)
        print('pull: press w in this window%s (rpm %d -> 2000 -> 6500 at full throttle, 14 emulated s)'
              % (', and every %g emulated s' % a.pull_every if a.pull_every else '', a.rpm))
    print('ECM CAN bus: %d kbit/s' % (dev.baud // 1000))
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', a.port)); srv.listen(4)
    print('listening on 127.0.0.1:%d - pick "%s" as the cable. Ctrl+C stops.'
          % (a.port, 'Denso Emulator' if a.port == 34536 else 'ME7 Emulator'), flush=True)
    def accept():
        while True:
            conn, _ = srv.accept(); dev.log('host connected')
            threading.Thread(target=serve_client, args=(dev, conn), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    try:
        dev.loop(None)
    except KeyboardInterrupt:
        print('stopped')


if __name__ == '__main__':
    main()
