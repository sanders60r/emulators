"""Round 6 F: same-name duplicates of named objects in the ME9 Volvo XDFs, settled by code.

For every group of XDF objects with the same name O in one XDF (program T):
  forward  the reference images whose XDF has O once (Focus RS: at its focus.a2l place) -> their
           code forming O's parts is matched into T (codeid.forward); the T address it forms is a vote.
  reverse  T's code forming each instance's addresses is matched back into the references
           (codeid.reverse); the names formed there (Focus: focus.a2l + Focus XDF) identify the place.
Per instance: O by Focus (forward vote on its address or reverse name O in FOCUS) > O by >= 2
Volvo programs. The instance(s) so identified are kept; for each other instance:
  identical parts (address, size, sign, equation) to the kept one -> remove (stale copy)
  its code is another object Q (Focus, or >= 2 Volvo programs) and Q is not O -> rename to Q
  otherwise -> flag_suspect (with what the code shows: no code forms it / not matched).
No decision for O (no instance identified): no_evidence, except identical copies (remove, keep the
first uid) and instances whose code is clearly another object (rename / flag).
    python dupres.py XDF [XDF ...] --out CSV
"""
import os, sys, csv, re, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codeid as C
import objs as OB
import xdfcheck as X

FIELDS = ['xdf', 'uniqueid', 'title', 'action', 'part', 'old', 'new', 'evidence']


def title_of(name):
    for k in [C.FOCUS] + [k for k in C.IM if k != C.FOCUS]:
        for uid, n, t, kind, info, d in C.OBJS[k]:
            if n == name and not re.search(r'\(byte \d+ of \d+\)', t): return t[:255]
    for uid, n, t, kind, info, d in C.OBJS[C.FOCUS]:
        if n == name: return t[:255]
    return name


def a2l_ok(name, info, why=False):
    """True when every stored part agrees with focus.a2l (xdfcheck.compare)."""
    import a2lconv
    cm, rl, ap, ch = X.a2l(a2lconv.A2LS[0])
    c = ch.get(name)
    if c is None: return 'not in A2L' if why else False
    lay = rl.get(c['layout'], {}); msgs = []
    if 'z' in info:
        w, n = X.compare('z', info['z'], lay.get('FNC_VALUES'), c['conv'], cm)
        if w: msgs.append('value: ' + w)
    for k, ix in (('x', 0), ('y', 1)):
        if k in info and ix < len(c['axes']):
            ax = c['axes'][ix]
            if ax['kind'] == 'COM_AXIS' and ax['ref'] in ap:
                p = ap[ax['ref']]; dt, cv = rl.get(p['layout'], {}).get('AXIS_PTS_X'), p['conv']
            else:
                dt, cv = lay.get('AXIS_PTS_X' if ix == 0 else 'AXIS_PTS_Y'), ax['conv']
            w, n = X.compare(k, info[k], dt, cv, cm)
            if w: msgs.append('%s: %s' % (k, w))
    if why: return '; '.join(msgs) or 'agrees'
    return not msgs


def ntitle(t): return re.sub(r'\s+', ' ', re.sub(r'\(byte \d+ of \d+\)', '', t)).strip().lower()


def strong(progs): return 'FOCUS' in progs or len(progs) >= 2


def settle(xdf, group, tk):
    O = group[0][1]
    T = C.IM[tk]
    fwd = C.forward(tk, O, parts=sorted({p for o in group for p in o[4]}))
    tnames = collections.defaultdict(list)
    for o in C.OBJS[tk]: tnames[o[1]].append(o)
    inst = []
    for uid, n, t, kind, info, desc in group:
        lo = min(v['addr'] for v in info.values()) if len(info) > 1 else None
        fprog, vprog, rev, sites, ev = set(), set(), collections.defaultdict(set), [], []
        prev = {}
        for p, v in info.items():
            votes, weak = fwd.get(p, ({}, []))
            vpart = 'z' if 'z' in info else p
            for a, rs in votes.items():
                if a == v['addr'] and p == vpart:   # the value part decides (axes are often shared)
                    for r in rs:
                        (fprog if r[0] == C.FOCUS else vprog).add(r[0].replace('P010', ''))
            f, s = C.reverse(tk, v['addr'], lo)
            sites += [(p, pc, acc) for pc, acc, off in s]
            f = {nm: rs for nm, rs in f.items() if not nm.lower().startswith('unk_') and ' ' not in nm}
            prev[p] = f
            for nm, rs in f.items(): rev[nm] |= rs
        zrev = prev.get('z' if 'z' in info else (list(prev)[0] if prev else 'z'), {})
        if 'FOCUS' in zrev.get(O, ()): fprog.add('FOCUS(rev)')
        vprog |= {r for r in zrev.get(O, ()) if r != 'FOCUS'}
        fother = [nm for nm, rs in zrev.items() if nm != O and 'FOCUS' in rs and '(+' not in nm]
        # another object Q: strong reverse name of the value part (z), or of the only part
        main = prev.get('z') if 'z' in prev else (list(prev.values())[0] if prev else {})
        others = {nm: rs for nm, rs in main.items() if nm != O and strong(rs) and '(+' not in nm}
        if len(info) > 1:   # a table: Q must also name a majority of its parts (not one shared axis)
            others = {nm: rs for nm, rs in others.items() if sum(nm in f_ for f_ in prev.values()) * 2 > len(info) or
                      not any(n2 == nm for n2 in sum((list(f_) for p_, f_ in prev.items() if p_ != 'z'), []))}
        inst.append(dict(uid=uid, title=t, info=info, fprog=fprog, vprog=vprog, rev=dict(rev), others=others, sites=sites, fother=fother))
    allvotes = '; '.join('%s votes %s' % (p, C.fmt_votes(v)) for p, (v, w) in fwd.items() if v) or 'no accepted forward match'
    keep = [i for i in inst if i['fprog']]
    vz = fwd.get('z' if any('z' in i['info'] for i in inst) else 'x', ({}, []))[0]
    focus_z = {a for a, rs in vz.items() if any(r[0] == C.FOCUS for r in rs)}
    contradicted = ''
    if not keep:
        keep = [i for i in inst if len(i['vprog']) >= 2]
        # a Volvo-only decision is dropped when the Focus RS contradicts it (round5 C rule)
        bad = [i for i in keep if i['fother'] or (focus_z and not any(v['addr'] in focus_z for v in i['info'].values()))]
        if bad:
            contradicted = 'Volvo donors (%s) name uid %s, but the Focus RS code %s; ' % (
                ','.join(sorted(bad[0]['vprog'])), bad[0]['uid'],
                ('there is %s' % '/'.join(bad[0]['fother'])) if bad[0]['fother'] else 'reads %s at %s' % (O, ','.join('%X' % a for a in sorted(focus_z))))
            keep = [i for i in keep if i not in bad]
    rows = []
    def sig(i): return OB.fmt(i['info'])
    def desc(i):
        return ('%s; code sites %s; O by Focus %s, by Volvo %s; reverse %s' % (
            sig(i), ' '.join('%s:%X:%s' % s for s in i['sites'][:6]) or 'none',
            ','.join(sorted(i['fprog'])) or '-', ','.join(sorted(i['vprog'])) or '-',
            '/'.join('%s(%s)' % (n, ','.join(sorted(r))) for n, r in i['rev'].items()) or '-'))
    if len({sig(i) for i in inst}) == 1:
        k0 = (keep or inst)[0]
        for i in inst:
            if i is k0: rows.append((i, 'keep', '', '', '', 'identical copies (same address, size, sign, equation); this one kept. ' + desc(i)))
            else: rows.append((i, 'remove', '', '', '', 'stale identical copy of uid %s (same parts %s)' % (k0['uid'], sig(i))))
        return rows, allvotes
    addrsig = {tuple(sorted((p, v['addr']) for p, v in i['info'].items())) for i in inst}
    if len(addrsig) == 1:
        # same places, different conversion: the one agreeing with the A2L conversion (xdfcheck) is kept
        good = [i for i in inst if a2l_ok(O, i['info'])]
        if len(good) == 1:
            for i in inst:
                if i is good[0]: rows.append((i, 'keep', '', '', '', 'same address as uid(s) %s; this one has the focus.a2l size/sign/conversion. ' % ','.join(j['uid'] for j in inst if j is not i) + desc(i)))
                else: rows.append((i, 'remove', '', '', '', 'same address as uid %s but conversion differs from focus.a2l (%s): stale copy. ' % (good[0]['uid'], a2l_ok(O, i['info'], why=True)) + desc(i)))
            return rows, allvotes
    for i in inst:
        isk = i in keep
        if isk and len(keep) > 1 and keep.index(i) > 0 and sig(i) == sig(keep[0]):
            rows.append((i, 'remove', '', '', '', 'stale identical copy of uid %s. ' % keep[0]['uid'] + desc(i))); continue
        if isk and len(keep) > 1 and len({sig(k) for k in keep}) > 1:
            rows.append((i, 'flag_suspect', '', '', '', 'two instances both read as %s by the code (%s): check. ' % (O, allvotes) + desc(i))); continue
        if isk:
            rows.append((i, 'keep', '', '', '', 'the code reads %s here (%s). ' % (O, allvotes) + desc(i))); continue
        if keep and any(sig(i) == sig(k) for k in keep):
            rows.append((i, 'remove', '', '', '', 'stale identical copy. ' + desc(i))); continue
        if i['others'] and len(i['others']) == 1:
            Q = list(i['others'])[0]
            same = [o for o in tnames.get(Q, []) if o[0] != i['uid'] and
                    {v['addr'] for v in o[4].values()} >= {v['addr'] for v in i['info'].values()}]
            if same:
                rows.append((i, 'remove', '', '', '', 'not %s: the code here is %s (%s), which the XDF already defines on this address (uid %s %s): redundant overlay. ' % (
                    O, Q, ','.join(sorted(i['others'][Q])), same[0][0], OB.fmt(same[0][4])) + desc(i)))
            elif Q in tnames and not any(o[0] == i['uid'] for o in tnames[Q]):
                ex = ', '.join('%s %s' % (o[0], OB.fmt(o[4])) for o in tnames[Q])
                rows.append((i, 'flag_suspect', '', '', '', 'Suspect / do not use: the code here is %s (%s), but the XDF has %s already (%s). ' % (Q, ','.join(sorted(i['others'][Q])), Q, ex) + desc(i)))
            else:
                rows.append((i, 'rename', '', i['title'], title_of(Q), 'the code forming this address is %s in %s; %s is read at %s. ' % (
                    Q, ','.join(sorted(i['others'][Q])), O, allvotes) + desc(i)))
            continue
        why = ('no code forms this address' if not i['sites'] else
               'the code here matches %s' % '/'.join(i['others']) if i['others'] else 'its code is not matched to a named reference object')
        if keep and not i['sites'] and len(i['info']) == 1 and re.search(r'\(byte \d+ of \d+\)', i['title']):
            rows.append((i, 'remove', '', '', '', 'not %s (the code reads %s at uid %s); no code forms this byte: stale half of a byte split. ' % (O, O, keep[0]['uid']) + desc(i)))
        elif keep: rows.append((i, 'flag_suspect', '', '', '', 'Suspect / do not use: not %s (the code reads %s at uid %s); %s. ' % (O, O, keep[0]['uid'], why) + desc(i)))
        else: rows.append((i, 'no_evidence', '', '', '', contradicted + 'no instance identified as %s by code (%s); %s. ' % (O, allvotes, why) + desc(i)))
    if not keep:
        # no instance is at O's place, but the Focus RS code gives O's place for every part: move one
        fpl = {}
        for p, (v, w) in fwd.items():
            fa = [a for a, rs in v.items() if any(r[0] == C.FOCUS for r in rs)]
            if len(fa) == 1: fpl[p] = fa[0]
        for k, (i, act, *_r) in enumerate(rows):
            if act == 'no_evidence' and set(i['info']) <= set(fpl):
                new = []
                for p, v in sorted(i['info'].items()):
                    if v['addr'] != fpl[p]:
                        occ = [o for o in C.OBJS[tk] if o[0] != i['uid'] and any(w['addr'] == fpl[p] for w in o[4].values())]
                        note = ('NOTE 0x%X is now also used by %s. ' % (fpl[p], ', '.join('%s %s' % (o[0], o[1]) for o in occ[:3]))) if occ else ''
                        new.append((i, 'set_address', p, '0x%X' % v['addr'], '0x%X' % fpl[p], note +
                                    'no instance is at %s\'s place; the Focus RS code reading %s (focus.a2l) matches the code forming 0x%X here (%s). ' % (O, O, fpl[p], allvotes) + desc(i)))
                rows[k:k + 1] = new or [(i, 'keep', '', '', '', 'Focus RS code places %s here. ' % O + desc(i))]
                break
    return rows, allvotes


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('xdf', nargs='+'); ap.add_argument('--out', required=True); ap.add_argument('--only')
    a = ap.parse_args()
    out = []
    for x in a.xdf:
        tk = C.PROG_OF[x]
        d = OB.dups(os.path.join(X.XDFDIR, x))
        for O, g0 in d.items():
            if a.only and O not in a.only.split(','): continue
            sub = collections.defaultdict(list)
            for o in g0: sub[ntitle(o[2])].append(o)
            todo = [(g, False) for g in sub.values() if len(g) > 1]
            single = [g[0] for g in sub.values() if len(g) == 1]
            if len(single) > 1: todo.append((single, True))
            for g, mixed in todo:
                rows, av = settle(x, g, tk)
                for i, act, part, old, new, ev in rows:
                    if mixed:
                        # distinct titles sharing a prefix (group / function name, e.g. 'DSM - DSM_EFrzFDfp_AC'):
                        # not a same-name duplicate; reported only when the Focus code names the place
                        if act != 'rename' or 'FOCUS' not in ev.split(';')[0]: continue
                        ev = 'title prefix %s is not this object\'s name (%d objects share it with distinct titles); ' % (O, len(g)) + ev
                    out.append(dict(xdf=x, uniqueid=i['uid'], title=i['title'], action=act, part=part, old=old, new=new, evidence=ev))
                    print(x, O, i['uid'], act, new, '|', ev[:300], flush=True)
    with open(a.out, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator='\n'); w.writeheader(); w.writerows(out)


if __name__ == '__main__':
    main()
