"""End-to-end test of the virtual CEM's Car Config read/unlock/write against the exact D2 wire
protocol Antler speaks. The request framing is a byte-for-byte port of D2Message::generateCanFrames
and the response parsing of D2Request::receive (Antler/Common/src/protocols/), so this drives the
REAL emulator CEM code (Device._cem / _cem_dispatch / _queue_d2 in server.py) over the same frames
Antler puts on the bus. The key generator is validated against the C++ separately.

    python -I vj2534/test_cem_write.py

Exit 0 and "ALL PASS" if every step holds.
"""
import os, sys, types, collections, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('vjserver', os.path.join(HERE, 'server.py'))
vj = importlib.util.module_from_spec(spec)
# server.py imports carsim at module load; it is only needed for running a car, not for the CEM
# helpers and methods we exercise. Stub the car import so loading the module never starts an ECU.
sys.modules.setdefault('carsim', types.ModuleType('carsim'))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'car'))
spec.loader.exec_module(vj)

CEM = vj.CEM


# ---- client side: port of D2Message::generateCanFrames ------------------------------------------
def gen_can_frames(ecu, request_id, params=b''):
    stream = bytes([ecu]) + bytes(request_id) + bytes(params)
    size = len(stream)
    frames, sc, i = [], 0, 0
    while i < size:
        payload = min(size - i, 7)
        first = (i == 0); last = (i + payload >= size)
        prefix = 8 + (0x80 if first else 0) + (0x40 if last else sc) + (payload if (first or last) else 0)
        cp = bytearray(8); cp[0] = prefix; cp[1:1 + payload] = stream[i:i + payload]
        frames.append(bytes(cp))
        sc = (sc + 1) % 8; i += payload
    return frames


# ---- client side: port of D2Request::receive ----------------------------------------------------
class D2Error(Exception):
    def __init__(self, nrc): self.nrc = nrc; super().__init__('D2 negative 0x%02X' % nrc)


def d2_receive(frames, ecu, request_id):
    req0 = request_id[0]; req_size = len(request_id)
    state = 'first'; is_error = False; echo_region = 0; echo_complete = False
    series_base = 0x08; expected = 1; result = bytearray()
    for data in frames:
        if not data: continue
        h = data[0]; has_series = (h & 0x10) != 0; end_series = False; fds = 0
        if state == 'first':
            if not (h & 0x80) or len(data) < 3 or data[1] != ecu or \
               (data[2] != 0x7F and data[2] != (req0 + 0x40) & 0xFF):
                continue
            if ((h & 0x0F) > 0x07) if has_series else ((h & 0x0F) < 0x08):
                raise ValueError('invalid first-frame header 0x%02X' % h)
            is_error = (data[2] == 0x7F)
            echo_region = 3 if is_error else req_size + 1
            series_base = 0x10 if has_series else 0x08
            expected = 1; state = 'series'
            end_series = (h & 0x40) != 0 and not has_series
            fds = len(data) - 1
        elif (h & 0x80) != 0:
            continue
        elif h & 0x40:
            if has_series:
                fds = h & 0x0F
            else:
                if h < 0x48 or h > 0x4F: raise ValueError('wrong length in series 0x%02X' % h)
                fds = h - 0x48; end_series = True
            if len(data) < 1 + fds: raise ValueError('wrong length in series')
        elif ((h < 0x08 or h > 0x0F) if series_base == 0x08 else (h < 0x10 or h > 0x17)):
            continue
        else:
            if h != (series_base | expected): raise ValueError('unexpected seriesId 0x%02X' % h)
            expected = (expected + 1) & 0x07; fds = len(data) - 1
        before = len(result); result += data[1:1 + fds]
        if not echo_complete and not is_error:
            end = min(len(result), echo_region); pos = before
            while pos < end:
                exp = ecu if pos == 0 else (req0 + 0x40) & 0xFF if pos == 1 else request_id[pos - 1]
                if result[pos] != exp: break
                pos += 1
            if pos < end:
                state = 'first'; result = bytearray(); continue
            if len(result) >= echo_region: echo_complete = True
        if is_error and len(result) >= echo_region:
            raise D2Error(result[echo_region] if len(result) > echo_region else 0)
        if end_series:
            if not echo_complete: raise ValueError('ended before echo complete')
            return bytes(result[echo_region:])
    # The frames ran out before a complete response: the real D2Request::receive would keep waiting for
    # a valid first frame and time out. Model that as a timeout so wrong framing cannot silently "pass".
    raise TimeoutError('no complete D2 response (the real client would wait for the rest and time out)')


# ---- a fake device that runs the REAL CEM methods -----------------------------------------------
def make_cem():
    f = types.SimpleNamespace()
    f.c = types.SimpleNamespace(quiet=False)
    f.e = types.SimpleNamespace(states=0.0)
    f.clk = 1.0; f.frame_s = 1.0
    f.modules = collections.deque()
    f.vin = 'YV1RH527X5EMU0000'
    f.cem_cfg = vj.default_car_config()
    f.cem_pin = vj.CEM_PIN_DEFAULT
    f.cem_seed = vj.CEM_SEED
    f.cem_unlocked = False
    f.cem_brick_pin = False
    f._cem_rx = None
    f._cem = types.MethodType(vj.Device._cem, f)
    f._cem_dispatch = types.MethodType(vj.Device._cem_dispatch, f)
    f._queue_d2 = types.MethodType(vj.Device._queue_d2, f)
    return f


def request(f, request_id, params=b''):
    """Put a D2 request on the CEM as Antler would, return the parsed response (or raise D2Error)."""
    f.modules.clear()
    for cp in gen_can_frames(CEM, request_id, params):
        f.e.states += 1.0
        f._cem(cp)
    resp = [d for (_t, _id, d) in sorted(f.modules, key=lambda x: x[0])]
    return d2_receive(resp, CEM, bytes(request_id)), len(resp)


# ---- the test -----------------------------------------------------------------------------------
PASS = True


def check(name, cond):
    global PASS
    print(('PASS ' if cond else 'FAIL ') + name)
    PASS = PASS and cond


def main():
    f = make_cem()
    orig = bytes(f.cem_cfg)

    # 1) read config (B9 FC): the 142-byte block comes back intact over the multi-frame D2 read.
    blk, nframes = request(f, [0xB9, 0xFC])
    check('read B9 FC returns the 142-byte block', blk == orig and len(blk) == 142)
    check('read came back as a multi-frame answer', nframes >= 20)

    # 2) seed (A3 01): 3-byte seed.
    seed, _ = request(f, [0xA3, 0x01])
    check('A3 01 returns the 3-byte seed', seed[:3] == vj.CEM_SEED)

    # 3) wrong key is rejected (nothing unlocked). The key is the A3 02 "Code" (request data, not echoed),
    #    so it goes in params, matching the client's D2Message(cem, {A3,02}, key).
    try:
        request(f, [0xA3, 0x02], bytes([0x00, 0x00, 0x00])); rejected = False
    except D2Error as e:
        rejected = (e.nrc == 0x35)
    check('A3 02 with a wrong key is rejected (D2Error 0x35)', rejected and not f.cem_unlocked)

    # 3b) regression (isolated CEM): putting the key in the request id - as the first draft did - makes the
    #     client wait for a key echo the CEM never sends, so it times out. This is the bug the live demo
    #     caught; the real Antler showed "Failed to receive response". Guard against it coming back.
    g = make_cem()
    request(g, [0xA3, 0x01])
    keyg = vj.generate_key_volvo_ford(g.cem_pin, g.cem_seed)
    kbg = [(keyg >> 16) & 0xFF, (keyg >> 8) & 0xFF, keyg & 0xFF]
    timed_out = False
    try:
        request(g, [0xA3, 0x02] + kbg)   # WRONG framing: key in the request id
    except TimeoutError:
        timed_out = True
    check('A3 02 with the key in the request id times out (wrong framing - the live-demo bug)', timed_out)

    # 4) a write while locked is denied (security), config untouched.
    newblk = bytearray(orig); newblk[89] = 0x01; newblk[1] = sum(newblk[2:142]) & 0xFF  # Four-C delete
    try:
        request(f, [0xB8, 0xFC], bytes(newblk)); denied = False
    except D2Error as e:
        denied = (e.nrc == 0x33)
    check('B8 FC while locked is denied (D2Error 0x33)', denied and bytes(f.cem_cfg) == orig)

    # 5) correct key unlocks (seed must be fetched first, as the real sequence does).
    request(f, [0xA3, 0x01])
    key = vj.generate_key_volvo_ford(f.cem_pin, f.cem_seed)
    kb = [(key >> 16) & 0xFF, (key >> 8) & 0xFF, key & 0xFF]
    try:
        request(f, [0xA3, 0x02], bytes(kb)); unlocked = True
    except D2Error:
        unlocked = False
    check('A3 02 with the right key unlocks', unlocked and f.cem_unlocked)

    # 6) write the edited block (B8 FC), then relock.
    try:
        request(f, [0xB8, 0xFC], bytes(newblk)); wrote = True
    except D2Error:
        wrote = False
    request(f, [0xA3, 0x00])
    check('B8 FC after unlock is accepted', wrote and not f.cem_unlocked)

    # 7) re-read: the CEM now holds exactly the edited block.
    back, _ = request(f, [0xB9, 0xFC])
    check('re-read B9 FC returns the written block', back == bytes(newblk))
    check('only parameter 88 (Four-C) and the checksum changed',
          sum(1 for i in range(2, 142) if back[i] != orig[i]) == 1 and back[89] == 0x01)

    # 8) a corrupt block (bad checksum) after unlock is refused, config kept.
    request(f, [0xA3, 0x01]); request(f, [0xA3, 0x02], bytes(kb))
    bad = bytearray(back); bad[9] ^= 0xFF  # change a byte without fixing the checksum
    try:
        request(f, [0xB8, 0xFC], bytes(bad)); refused = False
    except D2Error as e:
        refused = (e.nrc == 0x31)
    check('B8 FC with a bad checksum is refused (D2Error 0x31)', refused and bytes(f.cem_cfg) == bytes(newblk))
    request(f, [0xA3, 0x00])

    # 8b) brick-PIN simulation: with cem_brick_pin on, a -04 brick exposes its PIN on B9 block 01, and
    #     Antler's "Read PIN from brick" sweep flags it. Off by default (an 05+ exposes nothing).
    try:
        request(f, [0xB9, 0x01]); off_answered = True
    except TimeoutError:
        off_answered = False
    check('B9 01 gives no answer by default (05+ CEM exposes no PIN)', not off_answered)
    f.cem_brick_pin = True
    on01, _ = request(f, [0xB9, 0x01])
    check('B9 01 on a simulated brick carries the PIN as a 5-byte BCD run',
          len(on01) >= 6 and on01[1:6] == f.cem_pin and (on01[0] & 0x0F) > 9)
    f.cem_brick_pin = False

    # 9) the immobiliser A3 modes are not modelled: the CEM gives no answer at all.
    f.modules.clear()
    for cp in gen_can_frames(CEM, [0xA3, 0x30]):
        f._cem(cp)
    check('A3 30 (immobiliser) is ignored - no CEM answer', len(f.modules) == 0)

    print('\n' + ('ALL PASS' if PASS else 'SOME FAILED'))
    return 0 if PASS else 1


if __name__ == '__main__':
    sys.exit(main())
