"""Add the channels proven on 17 Dec 2026 for P010G210 (S27442) from the real-car log check (out/live K.csv, P.csv)
to the S27442 logging files; sharpen the descriptions of ps_w, pvd_w, gangi. python me9/live/addchan.py LIBDIR"""
import os, re, sys
D = sys.argv[1]
def v(name, addr, desc, factor, units, signed=False, word=False, prec=2):
    return dict(name=name, address='0x%X' % addr, desc=desc, factor=repr(factor) if not isinstance(factor, str) else factor, units=units, signed=signed, word=word, prec=prec)
KN = '17 Dec 2026, code-matched to the Focus RS: '
cur = [v('ldimx_w', 0x80330E, 'Boost control I-part maximum (limit of lditv_w); ' + KN + 'boost I-part routine aligned 720/732', '0.005', '%', True, True)]
cur += [v('wkr_%d' % i, 0x80463D + i, 'Knock retard, knock-control cylinder index %d (zzylkr order, probably firing order); ' % i + KN + 'routine 0x12B2C4', '-0.75', 'Deg') for i in range(5)]
cur += [v('dwkrz_%d' % i, 0x7FB22B + i, 'Retard actually applied incl. safety retard, index %d (negative = retard); ' % i + KN + 'routine 0x12B2C4', '0.75', 'Deg', True) for i in range(5)]
full = list(cur)
full += [v('wkrv_%d' % i, 0x7FB249 + i, 'Signed knock retard (source of wkr_%d), index %d; ' % (i, i) + KN, '0.75', 'Deg', True) for i in range(5)]
full += [v('wkrmv', 0x7FB248, 'Signed mean knock retard (source of wkrm); ' + KN, '0.75', 'Deg', True),
         v('wkrmav', 0x7FB247, 'Signed mean knock retard incl. safety (source of wkrma); ' + KN, '0.75', 'Deg', True),
         v('krdwsw', 0x7FB233, 'Knock control safety retard value; ' + KN, '0.75', 'Deg', True),
         v('B_kl', 0x7FA5EE, 'Knock detected on the current cylinder (0/1, transient); ' + KN, '1', ''),
         v('zzylkr', 0x7FB1FA, 'Knock control cylinder counter (index of wkr/dwkrz); ' + KN, '1', ''),
         v('lkr_w', 0x7FB380, 'Load threshold for knock control; ' + KN, '0.0234375', '%', False, True)]
full += [v('rkr_w_%d' % i, 0x7FB414 + 2 * i, 'Knock reference level (sensor noise), index %d; ' % i + KN + 'read sites', '7.62939453125e-05', 'V', False, True, 4) for i in range(5)]
full += [v('ikr_w_%d' % i, 0x7FB3F2 + 2 * i, 'Knock integrator, index %d; ' % i + KN + 'read sites', '7.62939453125e-05', 'V', False, True, 4) for i in range(5)]
full += [v('ke_%d' % i, 0x7FB203 + i, 'Knock detection threshold, index %d; ' % i + KN, '0.0625', '') for i in range(5)]
full += [v('ldimn_w', 0x803306, 'Boost control I-part minimum (lower clamp of lditv_w); ' + KN, '0.005', '%', True, True),
         v('pbrint_w', 0x7FA86A, 'Residual gas partial pressure (ps_w = rl_w / fupsrl_w + pbrint_w); ' + KN, '0.0390625', 'hPa', False, True),
         v('fupsrl_w', 0x803356, 'Factor manifold pressure -> relative load; ' + KN, '4.57763671875e-06', '%/hPa', False, True, 6),
         v('B_gangr_byte', 0x7FB158, 'Reverse gear engaged = bit 4 (mask 0x10) of this byte, from CAN; ' + KN, '1', '')]
DESC = {'ps_w': 'Intake manifold pressure, MODELLED from the air-flow meter (no manifold sensor in this program; can read above pvd_w at WOT)',
        'pvd_w': 'Pressure upstream throttle (boost sensor; pvdkds_w is the same reading x2)',
        'gangi': 'Engaged gear (0 = none / standstill / clutch, 1-6, 7 = reverse)'}
def xml(e):
    return ('    <ECUVariable>\n      <address>%(address)s</address>\n      <desc>%(desc)s</desc>\n      <factor>%(factor)s</factor>\n'
            '      <name>%(name)s</name>\n      <offset>0</offset>\n      <precision>%(prec)d</precision>\n      <signed>%(s)s</signed>\n'
            '      <units>%(units)s</units>\n      <word>%(w)s</word>\n    </ECUVariable>\n') % dict(e, s=str(e['signed']).lower(), w=str(e['word']).lower())
for fn, lst in (('S27442_Params.xml', cur), ('S27442_Full_Params.xml', full)):
    p = os.path.join(D, fn); x = open(p, encoding='utf-8', newline='').read(); nl = '\r\n' if '\r\n' in x else '\n'
    have = set(n.lower() for n in re.findall(r'<name>([^<]+)</name>', x))  # Antler compares names case-insensitively
    add = ''.join(xml(e) for e in lst if e['name'].lower() not in have).replace('\n', nl)
    for n, d in DESC.items():
        x = re.sub(r'(<desc>)[^<]*(</desc>\s*<factor>[^<]*</factor>\s*<name>%s</name>)' % re.escape(n), lambda m: m.group(1) + d + m.group(2), x)
    i = x.rindex('  </ECUVariables>'); x = x[:i] + add + x[i:]
    open(p, 'w', encoding='utf-8', newline='').write(x)
    print(fn, 'added', sum(e['name'].lower() not in have for e in lst), 'total', x.count('<ECUVariable>'))
c = os.path.join(D, 'S27442_Full_Params.csv'); s = open(c, encoding='utf-8', newline='').read(); nl = '\r\n' if '\r\n' in s else '\n'
have = set(l.split(',')[0].lower() for l in s.splitlines())
s += ''.join('%s,%s,code (17 Dec 2026),"%s"%s' % (e['name'], e['address'], e['desc'].replace('"', "'"), nl) for e in full if e['name'].lower() not in have)
open(c, 'w', encoding='utf-8', newline='').write(s)
