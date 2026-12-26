"""upndm_w -> kPa: the ECU's own conversion (round 5, part D).
KLPND ('Characteristic for switchover of sensor voltage into fuel pressure', Ford A2L: CURVE at
0x1C73DA in PS50F100, layout KlAUwSstUwWUw, axis upndm_w spg_q0p000305, values p_q0p1 kPa) is the
curve the program uses to turn upndm_w into the fuel pressure. Its address in the other programs
is carried by code match (the three PS50F100 code sites that address it, xport.py windows), the
curve is read and the linear segment through its points is compared with the logging file's
conversion (raw x 0.072479248 - 69 kPa).    python upndm_klpnd.py"""
import sys, struct, collections
sys.path.insert(0, r'D:\Foundation\emulators\me9\round5\D')
import carry, xport

REF, REFA = 'PS50F100', 0x5C73DA
FILE = (0.072479248, -69.0)


def curve(f, a):
    n = struct.unpack_from('>H', f, a)[0]
    if not 2 <= n <= 16: return None
    ax = struct.unpack_from('>%dH' % n, f, a + 2); v = struct.unpack_from('>%dH' % n, f, a + 2 + 2 * n)
    return ax, v


def main(progs=None):
    rf = carry.img(REF); r2 = carry.r2of(rf)
    pcs = xport.sites(rf, r2, carry.R13, {REFA})[REFA]
    out = {}
    for p in progs or ['PS50F100', 'P020G200', 'P010C900', 'P010E500', 'P010BB00']:
        f = carry.img(p); tr2 = carry.r2of(f); tidx = carry.idx(p)
        votes = collections.Counter()
        if p == REF: votes[REFA] = len(pcs)
        else:
            for pc in pcs:
                w = xport.window(rf, pc); h = xport.find(tidx, w) if w else []
                if len(h) == 1:
                    ta = xport.ea_at(f, h[0], tr2, carry.R13)
                    if ta is not None: votes[ta] += 1
        if not votes: out[p] = None; print(p, 'KLPND not found by code', file=sys.stderr); continue
        a = votes.most_common(1)[0][0]; c = curve(f, a - 0x400000)
        ax, v = c
        segs = []
        for i in range(1, len(ax)):
            if ax[i] > ax[i - 1]:
                k = (v[i] - v[i - 1]) * 0.1 / (ax[i] - ax[i - 1]); o = v[i - 1] * 0.1 - k * ax[i - 1]
                segs.append((ax[i - 1], ax[i], k, o))
        main_seg = max(segs, key=lambda s: s[1] - s[0])
        dev = max(abs(x * FILE[0] + FILE[1] - (x * main_seg[2] + main_seg[3])) for x in (main_seg[0], main_seg[1]))
        out[p] = dict(addr=a - 0x400000, votes=votes[a], of=len(pcs), axis=ax, kpa=[x * 0.1 for x in v], seg=main_seg, dev=dev)
        print(file=sys.stderr, *['%s KLPND 0x%X (code votes %d/%d): axis raw %s (V %s) -> kPa %s; main segment %.3f..%.3f V: kPa = raw x %.9f %+.3f; file x %.9f %+.2f, max deviation in segment %.3f kPa'
              % (p, a - 0x400000, votes[a], len(pcs), ax, ['%.3f' % (x * 0.000305176) for x in ax], [x * 0.1 for x in v],
                 main_seg[0] * 0.000305176, main_seg[1] * 0.000305176, main_seg[2], main_seg[3], FILE[0], FILE[1], dev)])
    return out



def input_ram(progs=('PS50F100', 'P020G200', 'P010C900', 'P010BB00')):
    """RAM word handed to the KLPND lookup as its input (r4) at the code site matching PS50F100
    0x12A100 ('addi r3,r2,KLPND / lhz r4,upndm_w(r13) / bl lookup')."""
    rf = carry.img(REF); w = xport.window(rf, 0x12A100); res = {}
    for p in progs:
        f = carry.img(p); h = xport.find(carry.idx(p), w)
        if len(h) != 1: res[p] = None; continue
        ins = struct.unpack_from('>I', f, h[0] + 4)[0]
        res[p] = (h[0], (carry.R13 + xport.s16(ins & 0xFFFF)) & 0xFFFFFFFF if (ins >> 16) & 31 == 13 else None)
        print('%s: KLPND lookup at 0x%X takes r4 = word at 0x%X' % (p, h[0], res[p][1]), file=sys.stderr)
    return res


if __name__ == '__main__':
    main(sys.argv[1:] or None)
