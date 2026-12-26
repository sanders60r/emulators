"""Write me9/out/live/K.csv from kcarry.json (code-match votes) and kbench.json (bench run) plus the
static reading of the P010G210 output routine 0x12B2C4 (see K.md).
    python kreport.py
"""
import os, json, csv
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'out', 'live', 'K.csv')
V = json.load(open(os.path.join(HERE, 'kcarry.json')))
B = json.load(open(os.path.join(HERE, 'kbench.json')))


def votes(n):
    v = V[n]['votes']
    if not v: return 'no unique code match (%d Focus sites)' % V[n]['sites']
    t = v[0]
    s = ['Focus %s -> G210 %s %s' % (x['focus_pc'], x['g_pc'], x['ins']) for x in t['writes'] + t['reads']]
    other = len(v) - 1
    return '%s: %d write + %d read site(s) carried by unique window match%s [%s]' % (
        t['g210'], len(t['writes']), len(t['reads']), ', %d minority vote(s)' % other if other else '', '; '.join(s))


def bench(k):
    r = B['ram'][k]
    return 'bench: %d writes, last writer %s, values %s' % (r['writes'], r['last_writer'], B['distinct'][k])


ex = B['exec_counts']
ROWS = [
    ('wkrm', '0x804643', 'UBYTE', 'x*-0.75 degCrank', 'proven',
     votes('wkrm') + '. G210 0x12B2C4: wkrm = wkrmv<0 ? min(-wkrmv,127) : 0 (stb 0x12B2DC/0x12B2F0); wkrmv 0x7FB248 '
     '(stb 0x12B0A0) = mean of wkrv[0..4] over non-masked cylinders. So wkrm is 0 unless knock control is retarding. '
     'Bench: routine ran %d x, zero path %d x, negative path %d x; %s. Live log: 0 in all samples, and zwout = zwbas in '
     '238/245 samples above 80 %% load (no retard seen in ignition either).' % (
         ex['out_routine_entry'], ex['stb_wkrm_zero'], ex['stb_wkrm_neg'], bench('wkrm'))),
    ('wkrma', '0x804644', 'UBYTE', 'x*-0.75 degCrank', 'proven',
     votes('wkrma') + '. G210: wkrma = -wkrmav clamped (stb 0x12B30C/0x12B320); wkrmav 0x7FB247 (stb 0x12B2B8) = 0 if '
     'B_kr (0x7FA5C4) = 0, else min(0, wkrmv + mean of the 5-byte cal table 0x5C806E, all 0 in G210) - so wkrma = wkrm '
     'in this calibration unless safety retard is active. %s' % bench('wkrma')),
]
for i in range(5):
    ROWS.append(('wkr[%d]' % i, '0x%X' % (0x80463D + i), 'UBYTE', 'x*-0.75 degCrank', 'add',
                 'per-cylinder knock retard (index = knock-control cylinder counter zzylkr 0x7FB1FA, not necessarily '
                 'cylinder number). ' + votes('wkr') + '; G210 0x12B328-0x12B360: wkr[zzylkr] = -wkrv[zzylkr] clamped '
                 '(stbx r13+0x464D); 5 entries end where wkrdy 0x804642 starts, as in the Focus layout (0x804549+5 = '
                 '0x80454E). %s' % bench('wkr%d' % i)))
ROWS += [
    ('wkrdy', '0x804642', 'UBYTE', 'x*-0.75 degCrank', 'add',
     'knock-control dynamic (tip-in) retard. ' + votes('wkrdy') + '. ' + bench('wkrdy')),
    ('wkrv[0..4]', '0x7FB249-0x7FB24D', 'SBYTE', 'x*0.75 degCrank (negative = retard)', 'add',
     'internal signed per-cylinder retard, the source of wkr (optional, redundant with wkr). ' + votes('wkrv') +
     '; G210 writers 0x11ECF8, 0x12B1E8 (bench). %s' % bench('wkrv0')),
    ('dwkrz[0..4]', '0x7FB22B-0x7FB22F', 'SBYTE', 'x*0.75 degCrank (negative = retard)', 'add',
     'per-cylinder retard actually applied (wkrv + cal offset, or krdwsw under safety retard; 0 when B_kr = 0): '
     'G210 0x12B2AC/0x12B2B0 stbx r8 at r13-0x4DC5. ' + votes('dwkrz') + '; Focus->G210 offset 0x2DF matches '
     'wkrv/wkrk/zkrvf/ke. %s' % bench('dwkrz4')),
    ('wkrmv', '0x7FB248', 'SBYTE', 'x*0.75 degCrank (negative = retard)', 'add',
     'signed mean retard (source of wkrm). No unique window match (Focus sites differ), but G210 0x12B040-0x12B0A0 '
     'averages wkrv[0..4] and stores here; 0x12B2C4 negates it into wkrm, exactly as Focus 0x11D7F8 negates A2L wkrmv (lbz -0x4AC9(r13) = 0x7FB527) into wkrm; Focus 0x7FB527 - 0x2DF = 0x7FB248. '
     + bench('wkrmv')),
    ('wkrmav', '0x7FB247', 'SBYTE', 'x*0.75 degCrank (negative = retard)', 'add',
     'signed mean retard incl. safety (source of wkrma). ' + votes('wkrmav') + '; writer 0x12B2B8. ' + bench('wkrmav')),
    ('B_kr', '0x7FA5C4', 'UBYTE', 'flag (0/1)', 'add',
     'knock control active; gates dwkrz/wkrmav at G210 0x12B238 (lbz r13-0x5A2C). ' + votes('B_kr') + '. ' + bench('B_kr')),
    ('B_krdws', '0x7FA5C7', 'UBYTE', 'flag (0/1)', 'add',
     'knock-control safety retard active (krdwsw used instead of wkrv, G210 0x12B244). ' + votes('B_krdws') + '. ' + bench('B_krdws')),
    ('krdwsw', '0x7FB233', 'SBYTE', 'x*0.75 degCrank', 'add', 'safety retard value. ' + votes('krdwsw')),
    ('B_kl', '0x7FA5EE', 'UBYTE', 'flag (0/1)', 'add',
     'knock detected on the current cylinder (transient, may be missed at 0.11 s sampling). ' + votes('B_kl') + '. ' + bench('B_kl')),
    ('rkr_w[0..4]', '0x7FB414-0x7FB41D', 'UWORD', 'x*7.62939e-05 V', 'add',
     'per-cylinder knock reference level (sensor noise). ' + votes('rkr_w')),
    ('ikr_w[0..4]', '0x7FB3F2-0x7FB3FB', 'UWORD', 'x*7.62939e-05 V', 'add',
     'per-cylinder knock integrator (offset-corrected). ' + votes('ikr_w')),
    ('ke[0..4]', '0x7FB203-0x7FB207', 'UBYTE', 'x*0.0625', 'add', 'knock detection threshold. ' + votes('ke')),
    ('zzylkr', '0x7FB1FA', 'UBYTE', 'x*1', 'add', 'knock-control cylinder counter (index of wkr/wkrv/dwkrz). ' + votes('zzylkr')),
    ('lkr_w', '0x7FB380', 'UWORD', 'x*0.0234375 %', 'add', 'load threshold for knock control. ' + votes('lkr_w')),
]


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['name', 'address_G210', 'dtype', 'conversion', 'verdict', 'evidence'])
        for r in ROWS: w.writerow(r)
    print('wrote', OUT, len(ROWS), 'rows')


if __name__ == '__main__':
    main()
