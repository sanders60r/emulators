"""CAN receive layouts read from the ECU itself, and frame transfer between frame sets.

Every ECM receive signal has a Volcano descriptor in page 4 (type 0x15/0x11: bit offset, top pad,
bytes, last byte in the frame buffer, update-bit mask / byte, frame-received byte). Which frame
buffer belongs to which CAN ID is found by sending each listened-for ID a marker frame and looking
for the marker in RAM (one throw-away boot with no other frames, ~2 s, cached per file).

A signal is (lsb, width, update_lsb) in Volvo bit numbering (b0 = LSB of the last byte).

Transfer: the bench knows how to fill the 2003-2004 frames (40LRHJ, Bosch N3T list) and the
1999-2002 frames (20FWHJ). A frame of another set (20K*, 20FEMH ...) is matched to the known frame
with the most signals in common (same lsb and width), and filled signal by signal: a common signal
gets the known frame's value, a 2-bit field with no update bit of its own (quality flag) gets 01,
everything else 0, and every update bit is set. Known frames go through the same fill against the
file's own layout, which adds update bits a build has and the reference build lacks (10MMHJ)."""
import os, json, hashlib, collections

# Reference layouts: what the bench's frame generators were written against.
REF = {
    # 40LRHJ (N3T, 2003-2004)
    0x00224024: [(10, 1, 11), (14, 1, 15), (16, 10, None), (28, 1, 31), (32, 8, 59), (40, 8, 48), (54, 2, None), (56, 1, None), (60, 1, 61), (62, 1, 63)],
    0x0080402A: [(0, 10, 55), (10, 3, 13), (14, 2, None), (16, 8, 27), (32, 4, 31), (36, 1, 37), (38, 2, None), (40, 10, 24), (50, 2, None), (52, 1, None), (53, 1, 54)],
    0x00A24026: [(0, 16, 59), (52, 2, None)],
    0x00E00024: [(0, 5, 13), (5, 3, None), (8, 5, None)],
    0x01E2402C: [(0, 15, 15), (17, 2, 21), (19, 1, 20), (24, 1, 25), (26, 1, 27), (30, 2, None), (32, 3, 35), (40, 10, 16)],
    0x02620028: [(0, 8, 39), (8, 8, None), (28, 2, None), (30, 2, None), (32, 1, 33), (35, 3, 38), (56, 1, 57), (58, 1, 59)],
    0x02A00022: [(0, 10, 42), (16, 8, 37), (32, 2, None), (36, 1, 41), (43, 2, 45)],
    # 20FWHJ (P2, 1999-2002)
    0x00300036: [(0, 16, 56), (16, 10, None), (26, 2, None), (32, 8, 55), (40, 1, 41), (42, 1, 43), (44, 1, 45), (46, 1, 47), (50, 1, 51), (54, 1, None)],
    0x0050003C: [(0, 15, 15), (30, 2, None), (32, 3, 35), (40, 1, 41)],
    0x00C00024: [(0, 5, 5), (8, 3, None), (16, 5, None)],
    0x0100002A: [(0, 8, 39), (8, 8, None), (24, 3, 27), (28, 2, None), (30, 2, None), (32, 2, 35), (36, 1, 37), (50, 1, 51)],
}
GLOBAL = (0x0242C07C, 0x00D0007C, 0x10A2407C)     # block-numbered frames: never refilled

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, 'addrcache')
_V = 1


def descs(f):
    out = {}
    for d in range(0x10000, min(len(f), 0x14000) - 12, 2):
        if f[d] not in (0x11, 0x15): continue
        p = f[d + 4] | f[d + 5] << 8; u = f[d + 8] | f[d + 9] << 8; fr = f[d + 10] | f[d + 11] << 8
        if not (0xE000 <= p < 0xFE00 and 0xE000 <= u < 0xFE00 and 0xE000 <= fr < 0xFE00): continue
        if f[d + 3] not in (1, 2, 3, 4) or f[d + 1] > 7: continue
        out[d - 0x10000] = dict(bit=f[d + 1], pad=f[d + 2], n=f[d + 3], last=p, umask=f[d + 6], ubyte=u)
    return out


def _buffers(f):
    """{can id: frame buffer address} from a throw-away boot with marker frames."""
    from carsim import Car
    c = Car(f); c.quiet = True; c.run(25_000_000)
    e = c.e; out = {}
    for i, ident in enumerate(sorted(c.frames.listening())):
        if ident == 0x000FFFFE: continue
        mark = bytes([0xC3, 0x5A, i, 0xA5, 0x3C, i, 0x96, 0x69])
        for _ in range(12):
            c.bus.send(ident, mark); c.step()
            ir = bytes(e.cpu.iram[0xE000:0xFE00]); k = ir.find(mark[1:7]); hit = None
            while k >= 0:
                a = 0xE000 + k - 1
                if not (0xEE00 <= a < 0xF000): hit = a; break
                k = ir.find(mark[1:7], k + 1)
            if hit: out[ident] = hit; break
    return out


def layout(f):
    """{can id: [(lsb, width, update_lsb), ...]} for this file, cached."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, hashlib.md5(f).hexdigest() + '_can.json')
    try:
        j = json.load(open(p))
        if j.get('_v') == _V:
            return {int(k, 16): [tuple(s) for s in v] for k, v in j['layout'].items()}
    except Exception:
        pass
    D = descs(f); out = collections.defaultdict(set)
    for ident, b in _buffers(f).items():
        for d in D.values():
            if b <= d['last'] < b + 8:
                byte = d['last'] - b; w = 8 * d['n'] - d['bit'] - d['pad']; lsb = (7 - byte) * 8 + d['bit']
                u = None
                if b <= d['ubyte'] < b + 8 and d['umask']:
                    u = (7 - (d['ubyte'] - b)) * 8 + (d['umask'].bit_length() - 1)
                out[ident].add((lsb, w, u))
    out = {k: sorted(v, key=lambda s: (s[0], s[1], -1 if s[2] is None else s[2])) for k, v in out.items()}
    try:
        json.dump({'_v': _V, 'layout': {'%08X' % k: v for k, v in out.items()}}, open(p, 'w'))
    except Exception:
        pass
    return out


def jaccard(a, b):
    a = set(a); b = set(b)
    return len(a & b) / max(1, len(a | b))


def plan(lay, own=()):
    """{target id: reference id}: a frame the bench sends itself (own) maps to itself; any other
    listened-for frame to the reference frame with most signals in common (Jaccard >= 0.25)."""
    out = {}
    for t, sigs in lay.items():
        if t in GLOBAL: continue
        if t in own: out[t] = t; continue
        best = max(REF, key=lambda r: jaccard(sigs, REF[r]))
        if jaccard(sigs, REF[best]) >= 0.25: out[t] = best; continue
        # no close match: signal positions and sizes only (update bits moved), at least 0.2
        lw = lambda s: {(l, w) for l, w, _ in s}
        best = max(REF, key=lambda r: jaccard(lw(sigs), lw(REF[r])))
        if jaccard(lw(sigs), lw(REF[best])) >= 0.2: out[t] = best
    return out


def fill(payload, ref_sigs, tgt_sigs, same=False):
    """Refill an 8-byte payload written for ref_sigs into the tgt_sigs layout (see module doc).
    same: the frame is the bench's own; keep it whole and only add the file's update bits."""
    v = int.from_bytes(payload, 'big')
    out = v if same else 0
    have = {(l, w) for l, w, _ in ref_sigs}
    for l, w, u in tgt_sigs:
        m = ((1 << w) - 1) << l
        if not same:
            if (l, w) in have: out |= v & m
            elif w == 2: out |= 1 << l
        elif (l, w) not in have and w == 2 and not out & m:
            out |= 1 << l                          # a quality flag the reference build lacks
        if u is not None: out |= 1 << u
    return out.to_bytes(8, 'big')


def clear_updates(payload, sigs):
    """The payload with every update bit of the layout cleared."""
    v = int.from_bytes(payload, 'big')
    for _, _, u in sigs:
        if u is not None: v &= ~(1 << u)
    return v.to_bytes(8, 'big')
