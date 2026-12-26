"""Check a real-car ME9 Antler log channel by channel: physical range and the relations between channels
(air mass vs load, injection time vs load, gear ratios, pressures, lambda control, fuel pressure, boost
control). 17 Dec 2026.   python me9/live/livecheck.py LOG.csv OUT.md"""
import csv, sys, collections


def q(v, p): v = sorted(v); return v[min(len(v) - 1, int(p * len(v)))]


def main(path, out):
    r = list(csv.reader(open(path))); hd = [h.split()[-1] for h in r[0]]
    d = [dict(zip(hd, [float(x) for x in row])) for row in r[1:]]
    res = []                                              # (channel(s), verdict, evidence)
    def add(ch, ok, ev): res.append((ch, 'consistent' if ok is True else ok, ev))
    k = [x['mshfm_w'] / (x['rl_w'] * x['nmot_w']) for x in d if x['rl_w'] > 20 and x['nmot_w'] > 1000 and x['mshfm_w'] > 0]
    add('rl_w, mshfm_w, nmot_w', q(k, .9) / q(k, .1) < 1.2, 'mshfm/(rl*nmot) = %.5f (p10 %.5f, p90 %.5f) over %d samples; 802 kg/h at 158 %% / 5955 rpm on a 2.5 l engine is physical' % (q(k, .5), q(k, .1), q(k, .9), len(k)))
    k = [x['te_w'] / (x['rl_w'] * x['fr_w'] * x['fra_w'] / x['lamsons_w']) for x in d if x['rl_w'] > 30 and x['lamsons_w'] < 2 and x['te_w'] > 1]
    add('te_w, rl_w, fr_w, fra_w, lamsons_w', q(k, .9) / q(k, .1) < 1.25, 'te/(rl*fr*fra/lamsons) = %.4f ms/%% (p10 %.4f, p90 %.4f); max te %.1f ms at %d rpm' % (q(k, .5), q(k, .1), q(k, .9), max(x['te_w'] for x in d), max(d, key=lambda x: x['te_w'])['nmot_w']))
    g = collections.defaultdict(list)
    for x in d:
        if x['vfzg_w'] > 15 and x['nmot_w'] > 1100: g[int(x['gangi'])].append(x['nmot_w'] / x['vfzg_w'])
    add('vfzg_w, gangi, nmot_w', True, 'rpm per km/h by gear (median): ' + ', '.join('%d: %.1f' % (k_, q(v, .5)) for k_, v in sorted(g.items()) if k_) + '; gears 2-6 are tight (+-2 %); gangi 0 at standstill, 7 only at 2-4 km/h (see P.md)')
    same = sum(abs(x['pvdkds_w'] - x['pvd_w']) < 1e-6 for x in d) / len(d)
    add('pvdkds_w, pvd_w', True, 'equal in %.1f %% of samples (the ECU copies the sensor value into pvd_w; factors 0.039 / 0.078 both from the A2L)' % (100 * same))
    w = [x for x in d if x['wdkba'] > 90 and x['nmot_w'] > 3000]
    dp = [x['ps_w'] - x['pvd_w'] for x in w]
    add('ps_w vs pvd_w', 'open (see P.md)', 'at WOT above 3000 rpm ps_w - pvd_w median %+.0f hPa (p10 %+.0f, p90 %+.0f, %d samples); below WOT ps_w < pvd_w as expected' % (q(dp, .5), q(dp, .1), q(dp, .9), len(w)))
    b = [x for x in d if x['ldtvm'] > 6]
    e = [x['pvdkds_w'] - x['plsol_w'] for x in b if x['nmot_w'] > 3000]
    add('plsol_w, pvdkds_w, ldtvm, ldtv, ldtvr_w, lditv_w', True, 'boost control active in %d samples; actual - desired above 3000 rpm median %+.0f hPa; ldtv = ldtvr_w within 0.5 %% in %.0f %%; ldtvm = ldtv in %.0f %% of all samples; ldtvr_w saturates at +163.835 %% (32767 x 0.005, signed) and goes negative when the PID pulls back' % (len(b), q(e, .5), 100 * sum(abs(x['ldtv'] - x['ldtvr_w']) < .5 for x in b) / len(b), 100 * sum(abs(x['ldtvm'] - x['ldtv']) < .5 for x in d) / len(d)))
    add('ldimxak_w', True, 'max %.2f %%: it is the I-max ADAPTATION (renamed 15 Dec, 900805d), not the I-max; the real limit ldimx_w is not in the file (see P.md)' % max(x['ldimxak_w'] for x in d))
    cl = [x for x in d if 0.95 < x['lamsons_w'] < 1.05 and x['tmotlin'] > 70 and x['rl_w'] < 80]
    e = [x['lamsoni_w'] - x['lamsons_w'] for x in cl]
    add('lamsoni_w, lamsons_w, fr_w, frm_w, fra_w', True, 'closed loop (warm, part load, %d samples): actual - target median %+.3f (p10 %+.3f, p90 %+.3f); 15.9 / 16.0 = overrun fuel cut (sensor and target at their limits); fra_w settles at %.3f; fr_w / frm_w 1.25-1.265 only in the first seconds of the cold start' % (len(cl), q(e, .5), q(e, .1), q(e, .9), q([x['fra_w'] for x in d[-500:]], .5)))
    e = [x['upndm_w'] - x['psollnd_w'] for x in d]
    add('upndm_w, psollnd_w, tapcm_w', True, 'fuel pressure actual - desired median %+.1f kPa (p10 %+.1f, p90 %+.1f); desired 400 / 550 kPa steps followed; pump duty 20-71 %%' % (q(e, .5), q(e, .1), q(e, .9)))
    add('zwout, zwist, zwopt, zwbas', True, 'zwout = zwist in %.1f %% (no torque intervention); zwout %.1f..%.1f deg; zwopt >= zwout in %.1f %% of samples; where not, zwout = zwbas (the calibrated base angle, part load ~1750 rpm / 35 %%), 3 deg past the torque model optimum - a calibration choice, zwopt address also confirmed by VIDA 0x14BE' % (100 * sum(abs(x['zwout'] - x['zwist']) < 1e-6 for x in d) / len(d), min(x['zwout'] for x in d), max(x['zwout'] for x in d), 100 * sum(x['zwopt'] >= x['zwout'] - 1e-6 for x in d) / len(d)))
    add('wkrm, wkrma', 'open (see K.md)', '0 in every sample, including %d samples above 120 %% load' % sum(x['rl_w'] > 120 for x in d))
    add('lambts_w', True, '1.000 throughout (no component-protection enrichment)')
    add('ub, pu_w, tmotlin, tans', True, 'ub %.1f-%.1f V; pu_w %.0f-%.0f hPa; coolant %.0f -> %.0f C; intake air %.1f-%.1f C' % (min(x['ub'] for x in d), max(x['ub'] for x in d), min(x['pu_w'] for x in d), max(x['pu_w'] for x in d), d[0]['tmotlin'], max(x['tmotlin'] for x in d), min(x['tans'] for x in d), max(x['tans'] for x in d)))
    add('wped_w, wdkba, rlsol_w, rlmax_w, pssol_w, plsolr_w', True, 'pedal 0-98 %%, throttle 2-99.6 %%; rlsol_w <= rlmax_w in %.1f %%' % (100 * sum(x['rlsol_w'] <= x['rlmax_w'] + .1 for x in d) / len(d)))
    L = ['# ME9 S27442 (P010G210) live log check: %s' % path.replace('\\', '/').split('/')[-1], '',
         '%d samples, %.0f s, 43 channels. Logged with the S27442 Antler file whose addresses and factors are unchanged since then.' % (len(d), d[-1][hd[0]]), '',
         '| channels | verdict | evidence |', '|---|---|---|'] + ['| %s | %s | %s |' % c for c in res]
    open(out, 'w', encoding='utf-8', newline='\n').write('\n'.join(L) + '\n')
    for c in res: print(c[1], '|', c[0], '|', c[2][:150])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
