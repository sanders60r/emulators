import json, struct, csv, sys, html, re, os
import spec
from ecu import Ecu
import ecu2a
import lookup_channels
STK = (0xFFFF0B00, 0xFFFF1700)
TWO_MB = ('a2', 'e3', 't3')   # SH72543R builds: ecu2a (RAM 0xFFF80000-0xFFF9FFFF, its own stacks)
def is_stack(w, a): return ecu2a.is_stack(a) if w in TWO_MB else STK[0] <= a < STK[1]
META = {'si6': ('DENSO_SI6T_1E10', 'SI6T_1E10_034_10w48_EU_AUT (1E10, P3, 7E0)', spec.SI6, 2848),
        'v8': ('DENSO_V8_BH10', 'BH10_001_07w33_US_BASE (Denso V8, P2_UDS 18DA10F1)', spec.V8, 2435),
        'b1': ('DENSO_SI6T_1B10', 'V_E6T30_50_1B10 (SI6T, P3, 7E0; image from the WinOLS export, see denso/convert_1b10.py)', None, 2848),
        'a2': ('DENSO_SI6T_13A200', 'SI6T_13A200_030_Y283_352_US_PS (SI6T 2 MB, SH72543R, P3, 7E0; emulator: denso/dcar2a.py)', None, 2848),
        'e3': ('DENSO_SI6T_3E10', '3E10_036_Y283_352_US_AUT_PS (SI6T 2 MB, SH72543R, P3, 7E0; emulator: denso/dcar2a.py)', None, 2848),
        't3': ('DENSO_SI6T_13T300', 'SI6T_13T300_Y283_352_EU_350H (SI6T 2 MB, SH72543R, P3, 7E0; emulator: denso/dcar2a.py)', None, 2848)}
CARRY = {'b1': 'si6', 'a2': 'si6', 'e3': 'si6', 't3': 'si6'}     # builds whose curated channels are carried from another build's, DID by DID
O2LIVE = {'a2': {'O2Current_B1S1': 0xFFF93718}, 'e3': {'O2Current_B1S1': 0xFFF94A30}, 't3': {'O2Current_B1S1': 0xFFF93810}}
O2LIVE_EV = ('live test (denso/afsensor.py + spiic.py plant, front A/F sensor active in the emulator, engine turning at 1500 rpm): '
             'plant lambda swept 0.85-1.30, OBD mode 01 PID 34 bytes C-D = trunc(this float x 256) + 0x8000 at all 5 points '
             '(-0.374..+0.324 mA), the encoding the 1E10 gives 0xFFFF9AC0 (A/D sweep there); this is the float the PID 34 '
             'handler reads; DID D967 copies it too (sentinel test)')
# evidence of a 1E10 channel rechecked since spec.py was written
EV_SI6 = {'O2Current_B1S1': 'OBD mode 01 PID 34 handler reads it (bytes C-D = trunc(mA x 256) + 0x8000); rechecked 17 Dec 2026 by an A/D sweep '
          'of the pump-current input (AN0, 7 points): the answer follows this RAM float at every point. It is rewritten '
          'from the raw current 0xFFFF3C20 x correction 0xFFFF9AC8 (1.0) on every A/D cycle, so a value held here alone '
          'does not stay'}


def carry(src, dst):
    """The source build's curated channels that a DID proves, moved to the address the same DID
    copies on the destination build (both sentinel tests). OBD-only channels are left out."""
    S = json.load(open('didsent_%s.json' % src)); D = json.load(open('didsent_%s.json' % dst))
    out, missed = [], []
    for c in META[src][2]:
        name, a, bits = c[:3]; got = None
        for d in re.findall(r'DID ([0-9A-F]{4})', c[9]):
            s1, s2 = S.get(d, {}), D.get(d, {})
            if not s1.get('len') or not s2.get('len') or s1['len'] != s2['len']: continue
            f1 = [(int(o), int(ad, 16), n) for o, ad, n in s1['fields']]
            f2 = {int(o): (int(ad, 16), n) for o, ad, n in s2['fields']}
            for o, ad, n in f1:
                if ad <= a < ad + n and o in f2 and f2[o][1] == n:
                    got = (f2[o][0] + a - ad, d); break
            if got: break
        if not got: missed.append(name); continue
        na, d = got
        ev = 'carried from %s: DID %s copies this address on both builds (sentinel test on each); there: %s' % (META[src][0], d, c[9])
        out.append((name, na, bits) + tuple(c[3:9]) + (ev[:400], 1))
    return out, missed
def xml(chs, title):
    L = ['<?xml version="1.0" encoding="utf-8"?>', '<!-- %s. Denso RAM logging file: 2C 02 F3xx dynamic identifiers. -->' % html.escape(title),
         '<ECUParameters xmlns="http://www.volvotuners.com" xmlns:i="http://www.w3.org/2001/XMLSchema-instance">', '  <ECUVariables>']
    for c in chs:
        name, a, bits, typ, f, o, u, p, desc, ev, chk = c
        d = desc + (' [check]' if chk else '')
        L.append('    <ECUVariable><address>0x%08X</address><name>%s</name><desc>%s</desc><bitlength>%d</bitlength><factor>%r</factor>'
                 '<offset>%r</offset><precision>%d</precision><type>%s</type><units>%s</units></ECUVariable>'
                 % (a, html.escape(name), html.escape(d), bits, float(f), float(o), p, typ, html.escape(u)))
    L += ['  </ECUVariables>', '</ECUParameters>', '']
    return '\n'.join(L)
def full_extra(w, v, have, names=()):
    S = json.load(open('didsent_%s.json' % w)); U = json.load(open('uniq_%s.json' % CARRY.get(w, w)))
    N2 = json.load(open('vs_named_own.json' if os.path.exists('vs_named_own.json') else 'vs_named2.json')).get(CARRY.get(w, w), {})
    out = []; seen = set(have); used = set(names)
    for d, s in sorted(S.items()):
        if not s.get('len') or s['cover'] != s['len']: continue
        ans = bytes.fromhex(s['ans']); cnt = [0]
        allparts = sum(1 if n in (1, 2, 4) else max(1, n // 4 if n % 4 == 0 else n // 2) for _, _, n in s['fields'])
        for off, ad, n in s['fields']:
            ad = int(ad, 16)
            if is_stack(w, ad): continue
            parts = [(ad, n, off)] if n in (1, 2, 4) else ([(ad + k, 4, off + k) for k in range(0, n, 4)] if n % 4 == 0 else [(ad + k, 2, off + k) for k in range(0, n, 2)] if n % 2 == 0 else [])
            if w in TWO_MB:   # the SH72543R refuses (7F 2C 31) a 4-byte read that is not 4-aligned: 2-byte parts there
                parts = [q for a, m, o in parts for q in ([(a, 2, o), (a + 2, 2, o + 2)] if m == 4 and a % 4 else [(a, m, o)])]
            for k, (a, m, o) in enumerate(parts):
                if a in seen: continue
                seen.add(a)
                raw = ans[o:o + m]; typ = 'unsig'
                if m == 4:
                    fv = struct.unpack('>f', raw)[0]; e = (raw[0] >> 3 & 0xF) | 0
                    if raw == b'\0\0\0\0' or (fv == fv and 1e-6 < abs(fv) < 1e7): typ = 'float'
                nm = 'DID_%s' % d + ('_%d' % cnt[0] if allparts > 1 else ''); cnt[0] += 1
                # a DID VIDA names with one Denso identifier per part: use it as the channel name
                if d in U:
                    syms = {tuple(c[1]) for c in U[d]['cands']}
                    if len(syms) == 1:
                        sy = list(syms)[0]
                        if len(sy) == allparts and cnt[0] - 1 < len(sy):
                            cand = re.sub(r'\((\d+)\)$', r'_\1', sy[cnt[0] - 1]).replace('(s)', '')
                            if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', cand):
                                nm = cand if cand not in used else cand + '_' + d
                used.add(nm)
                hint = ''
                if d in U: hint = 'VIDA: ' + ' / '.join(c[0] + ' = ' + ','.join(c[1]) for c in U[d]['cands'][:2])
                elif d in N2: hint = 'script name: ' + '; '.join(N2[d]['script_names'][:2])
                desc = ('DID %s RAM source' % d) + ((' - ' + hint) if hint else '')
                ev = 'sentinel test: DID %s answer bytes %d-%d = these RAM bytes; type %s guessed from the value' % (d, o, o + m - 1, typ) + ('; name: VIDA %s' % U[d].get('src', 'later variant') if nm[:4] != 'DID_' else '')
                out.append((nm, a, 8 * m, typ, 1, 0, '', 3 if typ == 'float' else 0, desc[:200], ev, 1))
    return out
for w in sys.argv[1:]:
    base, title, chs, v = META[w]
    if w == 'si6': chs = [c[:9] + (EV_SI6[c[0]],) + c[10:] if c[0] in EV_SI6 else c for c in chs]
    if w in CARRY:
        chs, missed = carry(CARRY[w], w)
        print('carried', len(chs), 'left out (no DID proves them on both):', ', '.join(missed))
        if w in TWO_MB:
            # OBD mode 01 proof (obd2a.py): the same answers as the 1E10 for the same held values
            src = {c[0]: c for c in META[CARRY[w]][2]}
            ev = 'OBD mode 01 PID %s answer here = on 1E10 for the same value held (3 values, each answer different; obd2a.py)'
            P = json.load(open('obd2a_%s_at.json' % w)) if os.path.exists('obd2a_%s_at.json' % w) else {}
            chs = [c[:9] + (c[9] + '; ' + ev % P[c[0]]['pid'], 0) if c[0] in P else c for c in chs]
            F = json.load(open('obd2a_%s.json' % w)) if os.path.exists('obd2a_%s.json' % w) else {}
            have = {c[0] for c in chs}
            for nm, x in F.items():
                if nm in have: continue
                c = src[nm]
                chs.append((nm, int(x['addr'], 16), c[2]) + tuple(c[3:9]) + ((ev % x['pid']) + '; address: the RAM this PID handler reads', 0))
            # prove2a.py: channels whose 2 MB handler answers from a copy (no direct read): the RAM word that, held at the
            # 1E10's three test values, gives the 1E10's three answers; integer channels may be floats here (physical units)
            Q = json.load(open('prove2a_%s.json' % w)) if os.path.exists('prove2a_%s.json' % w) else {}
            have = {c[0] for c in chs}
            for nm, x in Q.items():
                if nm in have or nm not in src: continue
                c = src[nm]; rq = x['req'].upper()
                what = 'OBD mode 01 PID %s' % rq[2:] if rq.startswith('01') else 'DID %s' % rq[2:]
                ev2 = ('held-value test (prove2a.py): three values held here (%s) and the equal values in the 1E10 form held at the 1E10 address 0x%08X give the same '
                       '%s answers on both, a different one for each; found among the RAM words the code reads, engine turning at %d rpm '
                       'in the emulator' % (', '.join('%g' % v for v, _ in x['answers']), c[1], what, x['rpm']))
                if 'compared_bytes' in x:    # the later runs: warm-running sensor inputs, the answer's own field compared
                    ev2 += ('; inputs of a warm running engine (prove2a.RUN_BOARD); answer bytes %s compared'
                            % ','.join(str(i) for i in x['compared_bytes']))
                    if x.get('companion'): ev2 += '; %s held at %g on both ECUs (the PID answers the difference)' % tuple(x['companion'])
                typ = x['type']
                chs.append((nm, int(x['addr'], 16), x['bits'], typ, x['factor'], x['offset'], c[6], 3 if typ == 'float' else c[7], c[8], ev2, 0))
            # o2live2a.py: proven with the A/F sensor active in the plant (the held-value test cannot pass for it)
            have = {c[0] for c in chs}
            for nm, a in O2LIVE.get(w, {}).items():
                if nm not in have: c = src[nm]; chs.append((nm, a, c[2]) + tuple(c[3:9]) + (O2LIVE_EV, 0))
        if w == 'b1':
            chs = [c[:9] + (c[9] + '; ' + spec.B1O % (spec.B1_OBD_PROVEN[c[0]], 'too'), 0) if c[0] in spec.B1_OBD_PROVEN else c for c in chs]
            src = {c[0]: c for c in META[CARRY[w]][2]}
            for nm, (a, pid) in spec.B1_OBD.items():
                c = src[nm]
                chs.append((nm, a, c[2]) + tuple(c[3:9]) + (spec.B1O % (pid, '0x%08X' % c[1]), 0))
    if w in CARRY:   # the source build's order, so the curated files of one family read alike
        order = {c[0]: i for i, c in enumerate(META[CARRY[w]][2])}
        chs = sorted(chs, key=lambda c: order.get(c[0], len(order)))
    ex = full_extra(w, v, [c[1] for c in chs], [c[0] for c in chs])
    lcur, lfull = lookup_channels.channels(w, [c[1] for c in list(chs) + ex], [c[0] for c in list(chs) + ex], w in TWO_MB,
                                         {c[1]: c[0] for c in list(chs) + ex if not c[0].startswith('DID_')})
    chs = list(chs) + lcur; ex = ex + [c for c in lfull if c not in lcur]
    print('lookup outputs: %d curated, %d in all' % (len(lcur), len(lfull)))
    e = ecu2a.Ecu(w) if w in TWO_MB else Ecu(w); e.run_ms(3000)
    print('==', w, len(chs))
    for c in chs:
        name, a, bits, typ, f, o, u, p = c[:8]; n = bits // 8; b = e.ram(a, n)
        x = struct.unpack('>f', b)[0] if typ == 'float' else int.from_bytes(b, 'big', signed=typ == 'sig')
        print('   %-22s %08X %-5s %10.4g %s' % (name, a, typ, x * f + o, u))
    open('out/%s_Params.xml' % base, 'w', encoding='utf-8').write(xml(chs, title + ', curated'))
    lim = '; this ECU takes at most 30 logging identifiers (F300-F31D) at once, about 260 channels: tick fewer than that' if w in TWO_MB else ''
    open('out/%s_Full_Params.xml' % base, 'w', encoding='utf-8').write(xml(list(chs) + ex, title + ', all proven channels' + lim))
    for nm, rows in (('%s_Params_evidence.csv' % base, chs), ('%s_Full_Params_evidence.csv' % base, list(chs) + ex)):
        with open('out/' + nm, 'w', newline='', encoding='utf-8') as fh:
            wr = csv.writer(fh); wr.writerow(['name', 'address', 'bits', 'type', 'factor', 'offset', 'unit', 'check', 'evidence'])
            for c in rows: wr.writerow([c[0], '0x%08X' % c[1], c[2], c[3], c[4], c[5], c[6], 'check' if c[10] else '', c[9]])
    print('full', len(chs) + len(ex))
