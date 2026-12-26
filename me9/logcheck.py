"""
Check the ME9 P1 logging files against the emulator (runprog.py output).

For every channel of a program's logging XML:
  a  the address is identifier-backed (the program's PID_RAM table reads it) and running code
     writes it in the emulator;
  b  the address is not identifier-backed (placed by code matching). It is checked against the
     code that writes it: in a reference program where the same channel is identifier-backed,
     the writing instruction and the 10 around it (displacements masked) are taken; the same
     pattern is looked up in this program and the RAM it writes in the emulator is compared
     with the file's address. Result: confirmed / corrected (address differs, evidence given) /
     unverified (no unique writer pattern);
  c  nothing writes the address in the emulator (no engine or sensors are modelled, so this is
     only a flag).

    python me9/logcheck.py RUNDIR [--json OUT.json] [--md OUT.md] [--d600 OUT.xml]

RUNDIR holds <program>_wmap.bin, _snaps.bin and _status.json from runprog.py.
"""
import sys, os, csv, json, struct, re, argparse, collections
import xml.etree.ElementTree as ET

LIB = r'D:\Foundation\ME9_Logging_Library'
PEERS = {}
PROGS = {   # program -> (PID table, logging file folder)
    'P010BB00': ('ME9_20201_P010BB00', 'S04318'),
    'P010C900': ('ME9_1X25T05_P010C900', 'P010C900'),
    'P010CA10': ('ME9_1X25T05_P010CA10', 'S11857'),
    'P010D500': ('ME9_1X25T06_P010D500', 'S13190'),
    'P010D600': ('ME9_1X25T06_P010D600', 'P010D600'),
    'P010E300': ('ME9_1X25T07_P010E300', 'S17576'),
    'P010E500': ('ME9_1X25T07_P010E500', '31286244'),
    'P010G210': ('ME9_1X25T09_P010G210', 'S27442'),
}
N = 0x48000
BULK = 2048         # a PC that is the last writer of more bytes than this is a block clear / copy


def idx(a):
    if 0x7F8000 <= a < 0x800000: return a - 0x7F8000
    if 0x800000 <= a < 0x840000: return 0x8000 + a - 0x800000
    return None


def addr(i):
    return 0x7F8000 + i if i < 0x8000 else 0x800000 + i - 0x8000


class Run:
    def __init__(self, d, prog):
        self.prog = prog
        st = json.load(open(os.path.join(d, prog + '_status.json')))
        self.status = st
        self.flash = open(st['bin'], 'rb').read()
        raw = open(os.path.join(d, prog + '_wmap.bin'), 'rb').read()
        arr = [struct.unpack_from('<%dI' % N, raw, k * N * 4) for k in range(8)]
        self.cA, self.fA, self.lA, self.cB, self.fB, self.lB, self.rc, self.rl = arr
        s = open(os.path.join(d, prog + '_snaps.bin'), 'rb').read()
        self.snaps = [s[k:k + N] for k in range(0, len(s), N)]
        self.bulk = set()
        for a_ in (self.lA, self.fA, self.lB, self.fB, self.rl):
            self.bulk |= {pc for pc, n in collections.Counter(a_).items() if n > BULK and pc}
        # writer PC -> RAM indices it writes (first or last, either phase)
        self.by_pc = collections.defaultdict(set)
        for arrs in ((self.cA, self.fA, self.lA), (self.cB, self.fB, self.lB)):
            c, f, l = arrs
            for i in range(N):
                if c[i]:
                    if f[i] not in self.bulk: self.by_pc[f[i]].add(i)
                    if l[i] not in self.bulk: self.by_pc[l[i]].add(i)
        for i in range(N):
            if self.rc[i] and self.rl[i] not in self.bulk: self.by_pc[self.rl[i]].add(i)

    def written(self, a, n):
        """('run' | 'start' | 'clear' | None, writer pc): written by specific code after key-on,
        only by start-up code, only by block clears/copies, or never."""
        i = idx(a)
        if i is None: return None, None
        rng = range(i, i + n)
        for c, f, l, tag in ((self.cB, self.fB, self.lB, 'run'), (self.cA, self.fA, self.lA, 'start')):
            for k in rng:
                if c[k] and l[k] not in self.bulk: return tag, l[k]
                if c[k] and f[k] not in self.bulk: return tag, f[k]
        if any(self.cA[k] or self.cB[k] for k in rng): return 'clear', None
        return None, None

    def reader(self, a, n):
        i = idx(a)
        if i is None: return None
        for k in range(i, i + n):
            if self.rc[k] and self.rl[k] not in self.bulk: return self.rl[k]
        return None

    def values(self, a, n):
        i = idx(a)
        return [int.from_bytes(s[i:i + n], 'big') for s in self.snaps]

    def word(self, pc):
        return struct.unpack_from('>I', self.flash, pc & 0x1FFFFF)[0]


DFORM = set(range(7, 16)) | set(range(24, 30)) | set(range(32, 56))


def norm(w):
    op = w >> 26
    if op in DFORM or op == 16: return w & 0xFFFF0000
    if op == 18: return w & 0xFC000003
    return w


def window(r, pc, before=6, after=4):
    if pc is None or pc >= 0x200000: return None
    out = []
    for k in range(-before, after + 1):
        p = pc + 4 * k
        if p < 0 or p + 4 > len(r.flash): return None
        out.append(norm(r.word(p)))
    return tuple(out)


_wcache = {}


def find_window(r, win, before=6):
    key = (r.prog, win)
    if key in _wcache: return _wcache[key]
    f = r.flash; hits = []
    first = win[0]
    for p in range(0, len(f) - 4 * len(win), 4):
        if norm(struct.unpack_from('>I', f, p)[0]) != first: continue
        if all(norm(struct.unpack_from('>I', f, p + 4 * k)[0]) == win[k] for k in range(1, len(win))):
            hits.append(p + 4 * before)
            if len(hits) > 3: break
    _wcache[key] = hits
    return hits


def load_pid(name):
    rows = list(csv.DictReader(open(os.path.join(LIB, name + '_PID_RAM.csv'), encoding='utf-8-sig')))
    by_addr = collections.defaultdict(list); by_pid = {}
    for x in rows:
        by_pid[x['PID']] = x
        if x['RAM address'].startswith('0x'):
            by_addr[int(x['RAM address'], 16)].append(x)
    return by_addr, by_pid


def load_xml(folder):
    p = os.path.join(LIB, 'ME9 P1', folder, folder + '_Params.xml')
    ns = '{http://www.volvotuners.com}'
    root = ET.parse(p).getroot()
    out = []
    for v in root.iter(ns + 'ECUVariable'):
        g = lambda k: (v.find(ns + k).text or '') if v.find(ns + k) is not None else ''
        out.append(dict(name=g('name'), desc=g('desc'), address=int(g('address'), 16),
                        word=g('word') == 'true'))
    return p, out


def ident(by_addr, a, n):
    """PID rows that read this address (same start; a byte channel inside a word row counts)."""
    rows = list(by_addr.get(a, []))
    if not rows and n == 1:
        rows = [x for x in by_addr.get(a - 1, []) if x['RAM access'] == 'word']
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rundir'); ap.add_argument('--json'); ap.add_argument('--md')
    a = ap.parse_args()
    runs = {p: Run(a.rundir, p) for p in PROGS}
    pids = {p: load_pid(PROGS[p][0]) for p in PROGS}
    xmls = {p: load_xml(PROGS[p][1]) for p in PROGS if PROGS[p][1]}

    # reference writers: channel name -> [(program, address, writer pc, window)]
    # peers: the same channel in the other programs' files, written there in the emulator
    refs = collections.defaultdict(list); peers = collections.defaultdict(list)
    for p, (path, chans) in xmls.items():
        r = runs[p]; by_addr = pids[p][0]
        for ch in chans:
            n = 2 if ch['word'] else 1
            w, pc = r.written(ch['address'], n)
            if w not in ('run', 'start'): pc = r.reader(ch['address'], n)
            win = window(r, pc) if pc else None
            if not win: continue
            (refs if ident(by_addr, ch['address'], n) else peers)[ch['name']].append((p, ch['address'], pc, win))
    global PEERS
    PEERS = peers

    result = {}
    for p, (path, chans) in xmls.items():
        r = runs[p]; by_addr = pids[p][0]; rows = []
        for ch in chans:
            n = 2 if ch['word'] else 1; A = ch['address']
            w, pc = r.written(A, n)
            rd = r.reader(A, n)
            vals = r.values(A, n); nv = len(set(vals))
            idr = ident(by_addr, A, n)
            rec = dict(name=ch['name'], desc=ch['desc'], address='0x%06X' % A, size=n,
                       written=w, writer='0x%X' % pc if pc else None, reader='0x%X' % rd if rd else None,
                       distinct_values=nv, value_idle=vals[-1] if vals else None,
                       pid=','.join(x['PID'] for x in idr) or None)
            if w not in ('run', 'start'):
                rec['status'] = 'c'
                rec['note'] = ('identifier-backed; ' if idr else '') + (
                    'only block clears write it' if w == 'clear' else 'never written') + \
                    ' in the emulator (key-on idle)' + ('; read by 0x%X' % rd if rd else '; no reader either')
                if not idr:
                    rec.update(check_b(r, runs, ch, A, n, rd, refs, p, kind='reader'))
            elif idr:
                rec['status'] = 'a'
            else:
                rec['status'] = 'b'
                rec.update(check_b(r, runs, ch, A, n, pc, refs, p))
            rows.append(rec)
        result[p] = dict(file=path, channels=rows)
    # P010D500-family identifier-only check is shared with the D600 builder
    if a.json: json.dump(result, open(a.json, 'w'), indent=1)
    if a.md: open(a.md, 'w', encoding='utf-8').write(report(result, runs))
    for p, v in result.items():
        c = collections.Counter(x['status'] for x in v['channels'])
        sub = collections.Counter((x['status'], x.get('verdict')) for x in v['channels'] if x['status'] != 'a')
        print(p, PROGS[p][1], len(v['channels']), dict(c), dict(sub))
        for x in v['channels']:
            if x['status'] != 'a' and x.get('verdict') != 'confirmed':
                print('   ', x['status'], x['name'], x['address'], x.get('pid'), x.get('verdict'), x.get('new_address', ''), (x.get('note') or '') + ' || ' + (x.get('evidence') or ''))


def check_b(r, runs, ch, A, n, pc, refs, p, kind='writer'):
    """Verify a code-matched address through the writer in programs where it is identifier-backed."""
    cands = [x for x in refs.get(ch['name'], []) if x[0] != p]
    basis = 'identifier-backed'
    if not cands:
        # no program reads this channel by identifier: check against the same channel's writer in
        # the other programs (code-matched there too; S27442 / P010G210 and S11857 / P010CA10 have
        # logged on cars)
        cands = [x for x in PEERS.get(ch['name'], []) if x[0] != p]
        basis = 'peer'
    if not cands:
        return dict(verdict='unverified', evidence='no other program has this channel')
    mine = window(r, pc) if pc else None
    ev = ['this program: %s 0x%X' % (kind, pc) if pc else 'this program: no specific %s' % kind]
    votes = collections.Counter()
    for (q, qa, qpc, _) in cands:
        rq = runs[q]; done = False
        for (bf, af) in ((6, 4), (4, 3), (3, 2), (2, 1)):
            win = window(rq, qpc, bf, af)
            if not win: continue
            if mine and window(r, pc, bf, af) == win:
                votes[A] += 1; done = True
                ev.append('%s code 0x%X (0x%06X there) = this code 0x%X [%d+1+%d]' % (q, qpc, qa, pc, bf, af)); break
            hits = find_window(r, win, bf)
            if len(hits) != 1: continue
            h = hits[0]
            if pc and abs(h - pc) <= 8 and A in {addr(i) for i in r.by_pc.get(pc, ())}:
                votes[A] += 1; done = True
                ev.append('%s code 0x%X (0x%06X there) -> 0x%X here, next to this code 0x%X [%d+1+%d]' % (q, qpc, qa, h, pc, bf, af)); break
            addrs = sorted({addr(i) for i in r.by_pc.get(h, set())})
            if A in addrs or (n == 2 and A + 1 in addrs):
                votes[A] += 1; done = True
                ev.append('%s code 0x%X (0x%06X there) -> 0x%X here, which accesses 0x%06X [%d+1+%d]' % (q, qpc, qa, h, A, bf, af)); break
            starts = [x for x in addrs if (x - 1) not in addrs] if n == 1 else \
                     [x for x in addrs if x % 2 == 0 and (x - 2) not in addrs]
            if len(starts) == 1:
                votes[starts[0]] += 1; done = True
                ev.append('%s code 0x%X (0x%06X there) -> same code at 0x%X here, which accesses 0x%06X [%d+1+%d]' % (q, qpc, qa, h, starts[0], bf, af)); break
            ev.append('%s code 0x%X -> 0x%X here, accesses %s' % (q, qpc, h, ' '.join('%06X' % x for x in addrs[:6]) or 'nothing'))
            done = True; break
        if not done:
            ev.append('%s code 0x%X: no unique match here' % (q, qpc))
    ev.insert(0, 'basis: ' + basis)
    ev = [e.replace(' writer ', ' code ') for e in ev]
    if not votes:
        return dict(verdict='unverified', evidence='; '.join(ev))
    best, k = votes.most_common(1)[0]
    if len(votes) > 1:
        return dict(verdict='unverified', evidence='conflicting: ' + '; '.join(ev), votes={('0x%06X' % a): v for a, v in votes.items()})
    if best == A:
        return dict(verdict='confirmed', evidence='; '.join(ev))
    return dict(verdict='corrected', new_address='0x%06X' % best, evidence='; '.join(ev))


def report(result, runs):
    L = []
    for p, v in result.items():
        c = collections.Counter(x['status'] for x in v['channels'])
        L.append('## %s (%s)\n' % (p, os.path.basename(v['file'])))
        L.append('a %d, b %d, c %d\n' % (c['a'], c['b'], c['c']))
        L.append('| name | address | id | status | written | values (1-10 s) | note |')
        L.append('|---|---|---|---|---|---|---|')
        for x in v['channels']:
            st = x['status'] + ('/' + x['verdict'] if x.get('verdict') else '')
            note = x.get('new_address', '') + (' ' if x.get('new_address') else '') + (x.get('evidence') or x.get('note') or '')
            L.append('| %s | %s | %s | %s | %s %s | %d distinct, idle %s | %s |' % (
                x['name'], x['address'], x['pid'] or '', st, x['written'] or 'no', x['writer'] or '',
                x['distinct_values'], x['value_idle'], note.replace('|', '/')))
        L.append('')
    return '\n'.join(L)


if __name__ == '__main__':
    main()


LAYOUT = {'wkrm': ('wkrma', -1), 'zwsol': ('zwopt', -16)}


def build_xml(rundir, template='P010D500', target='P010D600'):
    """New logging file for `target` from `template`'s file: identifier-backed channels through
    the identifier (template address -> PID -> target table); the others through the code that
    accesses them in the other programs, matched in the target and checked in its emulator run.
    Returns (xml text, rows)."""
    progs = [p for p in PROGS if PROGS[p][1]] + [target]
    runs = {p: Run(rundir, p) for p in progs}
    pids = {p: load_pid(PROGS[p][0]) for p in progs}
    xmls = {p: load_xml(PROGS[p][1]) for p in progs if PROGS[p][1]}
    refs = collections.defaultdict(list); peers = collections.defaultdict(list)
    for p, (path, chans) in xmls.items():
        r = runs[p]; by_addr = pids[p][0]
        for ch in chans:
            n = 2 if ch['word'] else 1
            w, pc = r.written(ch['address'], n)
            if w not in ('run', 'start'): pc = r.reader(ch['address'], n)
            win = window(r, pc) if pc else None
            if win: (refs if ident(by_addr, ch['address'], n) else peers)[ch['name']].append((p, ch['address'], pc, win))
    global PEERS
    PEERS = peers
    path, chans = xmls[template]
    text = open(path, encoding='utf-8').read()
    tr = runs[target]; t_by_pid = pids[target][1]; tmpl_by_addr = pids[template][0]
    rows = []; out = text
    blocks = re.findall(r'    <ECUVariable>.*?</ECUVariable>\n', text, re.S)
    assert len(blocks) == len(chans)
    by_ident = {}
    for ch in chans:
        idr = ident(tmpl_by_addr, ch['address'], 2 if ch['word'] else 1)
        t = t_by_pid.get(idr[0]['PID']) if idr else None
        if t and t['RAM address'].startswith('0x'):
            by_ident[ch['name']] = int(t['RAM address'], 16) + ch['address'] - int(idr[0]['RAM address'], 16)
    for ch, blk in zip(chans, blocks):
        n = 2 if ch['word'] else 1
        idr = ident(tmpl_by_addr, ch['address'], n)
        rec = dict(name=ch['name'], template_address='0x%06X' % ch['address'])
        new = None
        if idr:
            pid = idr[0]['PID']; t = t_by_pid.get(pid)
            off = ch['address'] - int(idr[0]['RAM address'], 16)
            if t and t['RAM address'].startswith('0x'):
                new = int(t['RAM address'], 16) + off
                rec.update(how='identifier %s' % pid)
            else:
                rec.update(how='identifier %s: not a RAM address in %s' % (pid, target))
        if new is None:
            res = check_b(tr, runs, ch, -1, n, None, refs, target, kind='code')
            if res.get('verdict') == 'corrected':
                new = int(res['new_address'], 16); rec.update(how='code: ' + res['evidence'])
            else:
                rec.update(how=(rec.get('how', '') + '; ' if rec.get('how') else '') + 'code: ' + res.get('evidence', ''))
        if new is None and ch['name'] in LAYOUT:
            # layout rule that holds in every program whose file has the channel
            base, off = LAYOUT[ch['name']]
            if base in by_ident:
                new = by_ident[base] + off
                rec['how'] += '; placed by layout: %s %+d (true in every file that has both)' % (base, off)
        if new is not None:
            w, pc = tr.written(new, n)
            rec.update(address='0x%06X' % new, written=w, writer='0x%X' % pc if pc else None,
                       distinct_values=len(set(tr.values(new, n))))
            out = out.replace(blk, re.sub(r'<address>0x[0-9A-Fa-f]+</address>', '<address>0x%06X</address>' % new, blk), 1)
        else:
            rec.update(address=None)
            out = out.replace(blk, '', 1)
        rows.append(rec)
    return out, rows


def id_check(rundir):
    """Every identifier whose table row is a RAM address: is it written by running code, only by
    start-up code, only by block clears, or never; and does it change over 1-10 s."""
    out = {}
    for p, (t, _) in PROGS.items():
        r = Run(rundir, p); by_addr, by_pid = load_pid(t)
        c = collections.Counter(); never = []
        for pid, x in by_pid.items():
            if not x['RAM address'].startswith('0x'): continue
            a = int(x['RAM address'], 16); n = 2 if x['RAM access'] == 'word' else 1
            if idx(a) is None: c['outside CALRAM/CS1'] += 1; continue
            w, _ = r.written(a, n)
            c[w or 'never'] += 1
            if len(set(r.values(a, n))) > 1: c['changing'] += 1
            if not w: never.append('%s %s 0x%06X' % (pid, x['Bosch name'] or x['VIDA description'][:30], a))
        c['total'] = sum(c[k] for k in ('run', 'start', 'clear', 'never', 'outside CALRAM/CS1'))
        out[p] = dict(counts=dict(c), never=never)
    return out
