"""Bench check of the P010G210 knock-retard output code (live, part K).

Runs enginerun.run on P010G210 with the immobiliser holds switched OFF (find_immo / find_can_immo
patched to None in this process only: no immobiliser, injection-enable or start-enable override,
no CAN model). Records:
  - execution counts of the wkrm/wkrma/wkr output routine (0x12B2C4) and of its stores,
  - RAM write counts / last writer / final value of wkrm, wkrma, wkr[5], wkrdy and their internal
    signed sources (wkrmv, wkrmav, wkrv[5], dwkrz[5]) and B_kr / B_tmkr / B_kl,
  - per-second samples of those bytes.
    python kbench.py [profile]      -> kbench.json next to this script
"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
ME9 = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ME9)
import enginerun, boot, logcheck, me9hw

PROG = 'P010G210'
# G210 addresses carried from focus.a2l by kcarry.py
ADDR = {'wkr0': 0x80463D, 'wkr1': 0x80463E, 'wkr2': 0x80463F, 'wkr3': 0x804640, 'wkr4': 0x804641,
        'wkrdy': 0x804642, 'wkrm': 0x804643, 'wkrma': 0x804644,
        'wkrmav': 0x7FB247, 'wkrmv': 0x7FB248, 'wkrv0': 0x7FB249, 'wkrv1': 0x7FB24A, 'wkrv2': 0x7FB24B,
        'wkrv3': 0x7FB24C, 'wkrv4': 0x7FB24D, 'dwkrz0': 0x7FB22B, 'dwkrz4': 0x7FB22F, 'wkrk': 0x7FB246,
        'zzylkr': 0x7FB1FA, 'B_kr': 0x7FA5C4, 'B_tmkr': 0x7FA5D3, 'B_kl': 0x7FA5EE, 'B_krldy': 0x7FA5CA,
        'B_krdws': 0x7FA5C7}
PCS = {'out_routine_entry': 0x12B2C4, 'stb_wkrm_neg': 0x12B2DC, 'stb_wkrm_zero': 0x12B2F0,
       'stb_wkrma_neg': 0x12B30C, 'stb_wkrma_zero': 0x12B320, 'stbx_wkr_neg': 0x12B348,
       'stbx_wkr_zero': 0x12B360, 'wkrmv_mean_store': 0x12B234}

CAP = {}
_build = boot.build


def build(*a, **k):
    cpu, regs, b, hw = _build(*a, **k)
    CAP.update(cpu=cpu, b=b, xmap=cpu.exec_map())
    samples = CAP.setdefault('samples', [])
    orig = cpu.run

    def run(n, stop=None):                      # sample after every 0.1 s chunk
        rc = orig(n, stop)
        if n == me9hw.CPU_HZ // 10:
            samples.append({k: b.rd8(v) for k, v in ADDR.items()})
        return rc
    cpu.run = run
    return cpu, regs, b, hw


def main():
    prof = sys.argv[1] if len(sys.argv) > 1 else '0/250/800/800/800/800/(2500,60)/(3000,90)/(3500,90)/(4000,90)/(4500,90)/(5000,90)/(3000,10)/800'
    profile = [eval(x) if x.startswith('(') else int(x) for x in prof.split('/')]
    enginerun.find_immo = lambda f: None          # no immobiliser holds (task constraint)
    enginerun.find_can_immo = lambda f: None
    boot.build = build
    path = dict(enginerun.programs())[PROG]
    res = enginerun.run(path, PROG, profile, ['wkrm', 'wkrma', 'zwout', 'zwbas', 'rl_w', 'tmotlin'])
    cpu, b, xm = CAP['cpu'], CAP['b'], CAP['xmap']
    cnt, first, last = cpu.write_map()
    ram = {}
    for k, a in ADDR.items():
        i = logcheck.idx(a)
        ram[k] = dict(address='0x%X' % a, writes=cnt[i], last_writer='0x%X' % last[i], final=b.rd8(a))
    ex = {k: xm[(p & 0x1FFFFF) // 4] for k, p in PCS.items()}
    distinct = {k: sorted({s[k] for s in CAP['samples']}) for k in ADDR}
    out = dict(profile=prof, exec_counts=ex, ram=ram, distinct=distinct,
               seconds=[{k: r.get(k) for k in ('t', 'rpm_in', 'pedal', 'rpm_out', 'rl_w', 'tmotlin', 'wkrm', 'wkrma', 'zwout', 'zwbas')}
                        for r in res['seconds']], channels=res['channels'], resets=res['resets'],
               immo_state_r13=res.get('immo_state_r13'))
    json.dump(out, open(os.path.join(HERE, 'kbench.json'), 'w'), indent=1)
    print(json.dumps(dict(exec_counts=ex, ram=ram, distinct=distinct), indent=1))
    for r in out['seconds']: print(r)


if __name__ == '__main__':
    main()
