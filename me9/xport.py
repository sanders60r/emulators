"""Carry logging-channel RAM addresses from the P1 programs to another ME9 program (3X25T00)
by matching code: every instruction in a P1 program that reads or writes a channel's address is
looked up, with the 6 instructions before and 4 after (16-bit displacements and branch targets
masked, as logcheck.py does), in the target image; where the same code is found once, the
address that instruction uses in the target is a vote. Votes from all 8 programs are pooled.

  python xport.py <target image> [out.csv]
The target's r2 / r13 come from booting it in the emulator.
"""
import collections
import csv
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import logcheck, enginerun

MEM = set(range(32, 56))                      # D-form loads and stores
BEFORE, AFTER = 6, 4


def bases(path):
    import boot, me9hw
    cpu, regs, b, hw = boot.build(path, core='c')
    cpu.run(me9hw.CPU_HZ // 20)
    return cpu.r[2], cpu.r[13]


def s16(x): return x - 0x10000 if x & 0x8000 else x


def ea_at(f, pc, r2, r13, back=8):
    """Effective address of the D-form access at pc, or None."""
    w, = struct.unpack_from('>I', f, pc)
    op, ra, d = w >> 26, (w >> 16) & 31, s16(w & 0xFFFF)
    if op not in MEM and op != 14: return None
    if ra == 13: return (r13 + d) & 0xFFFFFFFF
    if ra == 2: return (r2 + d) & 0xFFFFFFFF
    if ra == 0: return None
    for k in range(1, back + 1):                # lis ra,hi earlier in the block
        p = pc - 4 * k
        if p < 0: break
        u, = struct.unpack_from('>I', f, p)
        if u >> 26 == 15 and (u >> 21) & 31 == ra and (u >> 16) & 31 == 0:
            return ((u & 0xFFFF) << 16) + d & 0xFFFFFFFF
        if (u >> 21) & 31 == ra and u >> 26 not in (36, 37, 38, 39, 44, 45, 47, 54, 55): break   # ra rewritten
    return None


def sites(f, r2, r13, addrs):
    """{address: [pc]} for every access to one of addrs."""
    out = collections.defaultdict(list)
    for pc in range(0, min(len(f), 0x200000), 4):
        a = ea_at(f, pc, r2, r13)
        if a in addrs: out[a].append(pc)
    return out


def window(f, pc):
    if pc - 4 * BEFORE < 0 or pc + 4 * (AFTER + 1) > len(f): return None
    return tuple(logcheck.norm(struct.unpack_from('>I', f, pc + 4 * k)[0]) for k in range(-BEFORE, AFTER + 1))


def index(f):
    """{window: [pc]} for every instruction of f (the window around it, normalised)."""
    n = min(len(f), 0x200000) // 4
    w = [logcheck.norm(x) for x in struct.unpack_from('>%dI' % n, f, 0)]
    out = collections.defaultdict(list)
    L = BEFORE + AFTER + 1
    for i in range(BEFORE, n - AFTER):
        out[tuple(w[i - BEFORE:i + AFTER + 1])].append(4 * i)
    return out


def find(idx, win):
    return idx.get(win, [])


def main():
    target = sys.argv[1]; out = sys.argv[2] if len(sys.argv) > 2 else None
    tf = open(target, 'rb').read(); tr2, tr13 = bases(target); tidx = index(tf)
    print('target r2 %X r13 %X' % (tr2, tr13))
    P = dict(enginerun.programs())
    votes = collections.defaultdict(lambda: collections.defaultdict(set))   # name -> addr -> {(prog, pc)}
    meta = {}
    for prog, (pid, folder) in logcheck.PROGS.items():
        f = open(P[prog], 'rb').read(); r2, r13 = bases(P[prog])
        _, ch = logcheck.load_xml(folder)
        by = collections.defaultdict(list)
        for c in ch: by[c['address']].append(c); meta.setdefault(c['name'], c)
        st = sites(f, r2, r13, set(by))
        for a, pcs in st.items():
            for pc in pcs:
                w = window(f, pc)
                if w is None: continue
                h = find(tidx, w)
                if len(h) != 1: continue
                ta = ea_at(tf, h[0], tr2, tr13)
                if ta is None: continue
                for c in by[a]: votes[c['name']][ta].add((prog, pc))
        print(prog, 'done', len(st), 'addresses with code', flush=True)
    rows = []
    for name, c in meta.items():
        v = votes.get(name, {})
        ranked = sorted(v.items(), key=lambda x: -len(x[1]))
        best = ranked[0] if ranked else None
        total = sum(len(s) for s in v.values())
        rows.append(dict(name=name, desc=c['desc'], word=c['word'],
                         address='0x%X' % best[0] if best else '',
                         votes=len(best[1]) if best else 0, total=total,
                         programs=len({p for p, _ in best[1]}) if best else 0,
                         others=' '.join('0x%X:%d' % (a, len(s)) for a, s in ranked[1:4])))
    for r in rows: print('%-12s %-10s votes %3d/%-3d progs %d  %s' % (r['name'], r['address'], r['votes'], r['total'], r['programs'], r['others']))
    if out:
        with open(out, 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


if __name__ == '__main__':
    main()
