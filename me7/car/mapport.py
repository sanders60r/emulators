"""Automatic map finding (list item 4): place a reference definition's objects in another
software by what the running code reads, not by byte patterns in the calibration.

1. Both bins run the same stimulus script (key-on, crank, an rpm/airflow sweep) with the C
   core's flash read map on (see mapcensus.py). Checksum-style bulk readers are left out.
2. Every calibration byte gets a "site": the code that wanted it. For reads made inside a
   shared lookup routine (interpolation) that is the caller (return address on the system
   stack); otherwise the reading instruction itself.
3. Sites are matched between the two bins by the code around them (40 bytes, byte-equal
   score; operands such as RAM and map addresses differ between softwares, opcodes don't).
4. An object of the reference is placed where the matched site reads in the target, at the
   same offset from the first byte that site reads. It is accepted only if the inline record
   header (point counts) and the read pattern agree.

    python car/mapport.py REF.bin REF.xdf TARGET.bin [--truth TARGET.xdf] [--out report.txt]
"""
import sys, os, argparse, collections, ctypes
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('ME7_SPI', '3')
import mapcensus as MC          # also puts the emulator folder on sys.path
import fastemu, behave, catalog, c167dis

WIN_B, WIN_A = 24, 16          # code bytes before / after a site used for matching


def plain_census(flash, ignore=(), phase=4_000_000, log=lambda *a: None):
    L = MC._lib()
    e = fastemu.make(flash); e.set_ignore_srst(True); e.pin_in(*behave.kl15_pin(flash))
    for ch in range(16): e.adc(ch, behave.BASE.get(ch, 0x200))
    L.cpu_rmap_ignore(e.cpu.h, 0, 0)
    for pc in ignore: L.cpu_rmap_ignore(e.cpu.h, pc - 0x40, pc + 0x40)
    L.cpu_rmap(e.cpu.h, 2)
    e.run(20_000_000)
    e.crank(250, cc=(15,), bits=(15,)); e.run(3_000_000)
    for rpm, maf, tps in ((800, 0x0C0, 0x060), (1500, 0x120, 0x0A0), (2500, 0x1A0, 0x140), (3500, 0x220, 0x1C0),
                          (5000, 0x2C0, 0x280), (6000, 0x320, 0x300), (2000, 0x100, 0x090), (900, 0x0B0, 0x060)):
        e.adc(0, maf); e.adc(1, tps); e.crank(rpm, cc=(15,), bits=(15,)); e.run(phase)
    L.cpu_rmap(e.cpu.h, 0)
    n = 0x100000
    cnt = bytes(ctypes.cast(L.cpu_rmap_cnt(e.cpu.h), ctypes.POINTER(ctypes.c_uint8 * n)).contents)
    pcs = list(ctypes.cast(L.cpu_rmap_pc(e.cpu.h), ctypes.POINTER(ctypes.c_uint32 * (3 * n))).contents)
    return cnt, pcs


def census2(flash):
    cnt, pcs = plain_census(flash)
    bulk = MC.bulk_readers(cnt, pcs)
    if bulk: cnt, pcs = plain_census(flash, ignore=bulk)
    return cnt, pcs


def lin(v):
    """system-stack (CSP << 16 | IP) -> linear code address"""
    return ((v >> 16) & 0xFF) * 0x10000 + (v & 0xFFFF) if v else 0


def sites(cnt, pcs):
    """byte -> site, and site -> sorted list of bytes"""
    blocks = collections.defaultdict(set)
    for lo, hi in MC.CAL:
        for k in range(lo, hi):
            if cnt[k]: blocks[pcs[3 * k]].add(k >> 8)
    shared = {pc for pc, b in blocks.items() if len(b) > 6}
    site_of = {}; reads = collections.defaultdict(list)
    for lo, hi in MC.CAL:
        for k in range(lo, hi):
            if not cnt[k]: continue
            pc = pcs[3 * k]
            s = lin(pcs[3 * k + 1]) if pc in shared else pc
            if not s: continue
            site_of[k] = s; reads[s].append(k)
    return site_of, reads, shared


def window(flash, a):
    lo = a - WIN_B
    if lo < 0 or a + WIN_A > len(flash): return None
    return np.frombuffer(flash[lo:a + WIN_A], dtype=np.uint8)


NOPS = 10      # opcodes before and after a site in its signature


def opsig(f, s):
    """Opcodes of the NOPS instructions before and after code address s (operands left out:
    RAM and calibration addresses differ between softwares, the instruction sequence much less)."""
    SZ = c167dis.INSN_SIZE
    if s < 4 * NOPS or s + 4 * NOPS >= len(f): return None
    for start in range(s - 4 * NOPS, s - 2 * NOPS, 2):
        a = start; before = []
        while a < s:
            before.append(f[a]); a += SZ[f[a]]
        if a == s: break
    else:
        return None
    after = []; a = s
    for _ in range(NOPS):
        if a >= len(f): return None
        after.append(f[a]); a += SZ[f[a]]
    before = ([-1] * NOPS + before)[-NOPS:]
    return np.array(before + after, dtype=np.int16)


def match_sites(fa, sa, fb, sb, min_score=14):
    """A site -> (B site, score): opcode signature first, byte window as tie-break."""
    bl = [s for s in sb if opsig(fb, s) is not None and window(fb, s) is not None]
    if not bl: return {}
    M = np.stack([opsig(fb, s) for s in bl]); W = np.stack([window(fb, s) for s in bl])
    out = {}
    for s in sa:
        o = opsig(fa, s); w = window(fa, s)
        if o is None or w is None: continue
        sc = (M == o).sum(1) * 100 + (W == w).sum(1)
        i = int(sc.argmax()); best = int(sc[i])
        sc[i] = -1; second = int(sc.max())
        if best // 100 >= min_score and best - second >= 100: out[s] = (bl[i], best)
    return out


def port(fa, xa, fb, ca, cb, log=print):
    """[(title, kind, a_addr, b_addr, rows, cols, elem, evidence)]"""
    site_a, reads_a, _ = sites(*ca)
    site_b, reads_b, _ = sites(*cb)
    m = match_sites(fa, reads_a.keys(), fb, reads_b.keys())
    log('sites: ref %d, target %d, matched %d' % (len(reads_a), len(reads_b), len(m)))
    objs = MC.read_xdf(xa); res = []
    for title, kind, a, b, rows, cols, eb, axes in objs:
        if not MC.in_cal(a): continue
        votes = collections.Counter()
        for k in range(a, b):
            s = site_a.get(k)
            if s is None or s not in m: continue
            sb_, score = m[s]
            ra, rb = reads_a[s], reads_b[sb_]
            # same position within the site's read run: offsets from the run start
            votes[rb[0] + (k - ra[0]) - (k - a)] += 1
            if len(ra) == len(rb):              # exact read-run shape: byte k <-> rb[index]
                votes[rb[ra.index(k)] - (k - a)] += 2
        if not votes: continue
        tot = sum(votes.values())
        res.append([title, kind, a, b - a, rows, cols, eb, axes, votes, tot])
    # second pass: candidates = this object's top votes + the shifts placed objects near it got;
    # pick by votes and by how many bytes (record header, axes, data) agree between the bins
    first = sorted((r[2], r[8].most_common(1)[0][0] - r[2]) for r in res)
    out = []
    for title, kind, a, n, rows, cols, eb, axes, votes, tot in res:
        cands = {d for d, _ in votes.most_common(3)}
        near = [sh for aa, sh in first if abs(aa - a) <= 0x100]
        cands |= {a + sh for sh, _ in collections.Counter(near).most_common(3)}
        def score(bb):
            if bb < 8 or bb + n + 8 > len(fb): return None
            ctx = 6 if n < 8 else 2                       # small objects: judge by their neighbours too
            span = fa[a - ctx:a + n + ctx]; tspan = fb[bb - ctx:bb + n + ctx]
            same = sum(1 for x, y in zip(span, tspan) if x == y) / max(1, len(span))
            return votes.get(bb, 0) / tot + same, bb, same
        best = max((x for x in map(score, cands) if x), default=None)
        if best and best[2] < 0.6:                        # weak: look a few bytes either side
            near_best = max((x for x in (score(best[1] + d) for d in range(-6, 7)) if x), key=lambda x: x[2])
            if near_best[2] >= best[2] + 0.25: best = near_best
        if best is None: continue
        sc, bb, same = best
        rd = sum(1 for k in range(bb, bb + n) if cb[0][k]) / n          # does the target code read it?
        conf = sc / 2 * (0.5 + 0.5 * (rd > 0))
        need = 0.5 if n <= 2 else 0.25            # constants must also look alike; tables may be retuned
        mono = lambda f, x, y: y - x <= 2 or all(f[i] <= f[i + 1] for i in range(x, y - 1)) or \
            all(f[i] >= f[i + 1] for i in range(x, y - 1))
        axes_ok = all(mono(fb, s0 + bb - a, s1 + bb - a) for _, s0, s1 in axes if mono(fa, s0, s1))
        if rd >= 0.5 and conf >= 0.5 and same >= need and axes_ok and header_ok(fa, a, fb, bb, kind, rows, cols):
            level = 'strong'
        elif rd > 0 and conf >= 0.4: level = 'weak'
        else: level = 'reject'
        out.append((title, kind, a, bb, rows, cols, eb, '%d/%d votes, %.0f%% bytes, %.0f%% read'
                    % (votes.get(bb, 0), tot, same * 100, rd * 100), conf, level))
    res = out
    return res


def header_ok(fa, a, fb, b, kind, rows, cols):
    """same inline point counts in front of a table (ME7 Volvo: 1 byte per axis count)"""
    if kind != 'table': return True
    for back in (1, 2):
        if fa[a - back] in (rows, cols) and fb[b - back] != fa[a - back]: return False
    return True


def write_addendum(refxdf, placements, out, ref_name, tgt_name):
    """XDF holding copies of the reference objects at their placed addresses (all embedded
    addresses of an object shift by the same amount: ME7 records keep axes next to data)."""
    import copy, xml.etree.ElementTree as ET
    tree = ET.parse(refxdf); root = tree.getroot()
    want = {(p[0], p[2]): p for p in placements}
    keep = []; uid = 0x1000
    for t in list(root):
        if t.tag not in ('XDFTABLE', 'XDFCONSTANT'): continue
        root.remove(t)
        title = (t.findtext('title') or '').strip()
        ed = t.find('EMBEDDEDDATA') if t.tag == 'XDFCONSTANT' else next(
            (ax.find('EMBEDDEDDATA') for ax in t.findall('XDFAXIS') if ax.get('id') == 'z'), None)
        if ed is None: continue
        a = MC._int(ed.get('mmedaddress', ''))
        p = want.get((title, a))
        if not p: continue
        delta = p[3] - a
        n = copy.deepcopy(t)
        for e in n.iter('EMBEDDEDDATA'):
            if e.get('mmedaddress'): e.set('mmedaddress', '0x%X' % (MC._int(e.get('mmedaddress')) + delta))
        d = n.find('description')
        note = '[EMU-PORT %s 0x%05X -> %s 0x%05X: %s]' % (ref_name, a, tgt_name, p[3], p[7])
        if d is None: d = ET.SubElement(n, 'description'); d.text = note
        else: d.text = ((d.text or '') + ' ' + note).strip()
        n.set('uniqueid', '0x%X' % uid); uid += 1
        keep.append(n); want.pop((title, a))
    for n in keep: root.append(n)
    h = root.find('XDFHEADER')
    if h is not None and h.find('description') is not None:
        h.find('description').text = ('%s: objects placed by the emulator map port from %s (strong only). '
                                      'Not checked on a car.' % (tgt_name, ref_name))
    tree.write(out, encoding='utf-8', xml_declaration=False)
    return len(keep)


def load_truth(xdf):
    return {(t[0]): t[2] for t in MC.read_xdf(xdf)}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('ref'); ap.add_argument('refxdf'); ap.add_argument('target')
    ap.add_argument('--truth'); ap.add_argument('--out')
    ap.add_argument('--addendum', help='write an XDF with the strong placements that the --truth XDF lacks (or all strong ones)')
    ap.add_argument('--name', default='target')
    a = ap.parse_args()
    fa = open(a.ref, 'rb').read(); fb = open(a.target, 'rb').read()
    print('census ref'); ca = census2(fa)
    print('census target'); cb = census2(fb)
    res = port(fa, a.refxdf, fb, ca, cb)
    truth = load_truth(a.truth) if a.truth else {}
    lines = []; tally = collections.Counter()
    for title, kind, aa, bb, rows, cols, eb, ev, conf, level in sorted(res, key=lambda r: (r[9] != 'strong', r[3])):
        t = truth.get(title)
        mark = ''
        if truth:
            mark = 'NEW' if t is None else 'same' if t == bb else 'DIFF (xdf 0x%05X %s)' % (
                t, 'read' if 0 <= t < len(cb[0]) and cb[0][t] else 'not read')
            tally[(level, mark.split()[0])] += 1
        lines.append('%-6s 0x%05X -> 0x%05X  %-5s %3dx%-3d conf %.2f  %-36s %-18s %s'
                     % (level, aa, bb, kind, rows, cols, conf, ev, mark, title))
    lv = collections.Counter(r[9] for r in res)
    head = ['Map port %s -> %s: %d strong, %d weak, %d rejected' % (os.path.basename(a.ref), os.path.basename(a.target),
                                                                  lv['strong'], lv['weak'], lv['reject'])]
    if truth:
        for level in ('strong', 'weak'):
            head.append('  %-6s vs %s: same %d, different %d, not in it %d' % (level, os.path.basename(a.truth),
                        tally[(level, 'same')], tally[(level, 'DIFF')], tally[(level, 'NEW')]))
    txt = '\n'.join(head + [''] + lines)
    print('\n'.join(head))
    if a.out: open(a.out, 'w').write(txt + '\n')
    if a.addendum:
        pick = [r for r in res if r[9] == 'strong' and (not truth or r[0] not in truth)]
        k = write_addendum(a.refxdf, pick, a.addendum, os.path.splitext(os.path.basename(a.refxdf))[0], a.name)
        print('addendum: %d objects -> %s' % (k, a.addendum))
