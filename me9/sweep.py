"""Run every 2 MB ME9 image in the archive for 10 s key-on (no engine) and report how far each gets.

    python me9/sweep.py [--root DIR] [--seconds 10] [--jobs N] [--md OUT.md] [--json OUT.json]

For each file of exactly 2 MB under ECU_File_Archive\\Flash Bins\\ME9 (recursive, any extension):
  - program id from the identity string (`54/1/ME90C/19/1X25T07//P010E500/...`, vcar.program_of),
    software folder and Bosch string;
  - the run: C core, monitoring module, DPTRAM, KL15 held high (runprog's bench), missing boot
    markers patched in the emulator copy only (runprog.valid_markers);
  - result: ok (10 s, no reset request, no halt, OS tick running), reset (the first reset request:
    reason r31 and time), halt (the fatal handler), or stall (the OS tick stops: fewer than half
    the TB-reference ticks of a running program, or every PC sample in the last 2 s within 256
    bytes: the PC is reported);
  - fault paths at the end that are not 0 / 0x2002 (enginerun.find_faults: base and count found
    by code; '-' where the routine is not found);
  - identical images (same SHA-1) are run once and listed together.
No immobiliser state, CAN or engine model is involved: key-on only.
"""
import argparse
import collections
import hashlib
import json
import multiprocessing
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9'
SIZE = 0x200000
TB_OK = 11000 // 2          # P1 programs: ~11,900 TB-ref ticks in 10 s


def ident(f):
    import vcar
    prog = vcar.program_of(f)
    m = re.search(rb'[0-9]{2}/[0-9]/(ME9[0-9A-Z]*)/[0-9]+/([0-9A-Z]+)//', f)
    return prog, (m.group(2).decode() if m else None), (m.group(1).decode() if m else None)


def run_one(path, seconds=10.0):
    import boot, me9hw, runprog, enginerun
    f = open(path, 'rb').read()
    prog, sw, fam = ident(f)
    out = dict(program=prog, sw=sw, family=fam)
    t0 = time.time()
    try:
        cpu, regs, b, hw = boot.build(path, core='c')
    except Exception as e:
        out.update(result='no boot', detail=repr(e)[:120]); return out
    patched = runprog.valid_markers(b.flash)
    for x in patched: cpu._flash[x:x + 4] = b'\x5A\x5A\x5A\x5A'
    fh = runprog.fatal_handler(b.flash)
    if fh is not None: cpu.stop_at([fh])
    hw.on_reset = lambda reason, pc: setattr(cpu, 'stop_req', 1)
    result, detail = 'ok', ''
    pcs = []
    step = me9hw.CPU_HZ // 10
    target = int(seconds * me9hw.CPU_HZ)
    while cpu.icount < target:
        rc = cpu.run(min(step, target - cpu.icount))
        if rc == 2:
            result, detail = 'halt', 'fatal handler 0x%X at %.2f s' % (cpu.pc, cpu.icount / me9hw.CPU_HZ); break
        if hw.reset_requests:
            r = hw.reset_requests[0]
            result, detail = 'reset', 'reason 0x%X pc 0x%X at %.2f s' % (r[0], r[1], r[2] / me9hw.CPU_HZ); break
        pcs.append(cpu.pc)
    if result == 'ok':
        last = pcs[-20:]
        if cpu.tb_ticks < TB_OK * seconds / 10:
            result, detail = 'stall', 'TB ticks %d, pc 0x%X' % (cpu.tb_ticks, cpu.pc)
        elif last and max(last) - min(last) < 256:
            result, detail = 'stall', 'pc 0x%X-0x%X' % (min(last), max(last))
    out.update(result=result, detail=detail, patched=['0x%X' % x for x in patched],
               simulated_s=round(cpu.icount / me9hw.CPU_HZ, 2), tb_ticks=cpu.tb_ticks,
               monitor='%d/%d ec %d' % (hw.monitor.right, hw.monitor.wrong, hw.monitor.ec),
               wall_s=round(time.time() - t0, 1))
    fb, nf = enginerun.find_faults(f)
    if fb is not None and cpu.r[13]:
        lo = (cpu.r[13] + fb + 2) & 0xFFFFFFFF
        out['fault_base'] = '0x%X' % lo; out['fault_paths'] = nf
        out['faults'] = {'0x%X' % a: '0x%04X' % b.rd16(a) for a in range(lo, lo + 2 * nf, 2)
                         if b.rd16(a) not in (0, 0x2002)}
    return out


def _job(a):
    path, seconds = a
    try:
        return path, run_one(path, seconds)
    except Exception as e:
        return path, dict(result='error', detail=repr(e)[:160])


def images(root):
    out = []
    for d, ds, fs in os.walk(root):
        for n in fs:
            p = os.path.join(d, n)
            try:
                if os.path.getsize(p) == SIZE: out.append(p)
            except OSError:
                pass
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=ROOT)
    ap.add_argument('--seconds', type=float, default=10.0)
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument('--md'); ap.add_argument('--json')
    a = ap.parse_args()
    files = images(a.root)
    by_hash = collections.OrderedDict()
    for p in files:
        h = hashlib.sha1(open(p, 'rb').read()).hexdigest()
        by_hash.setdefault(h, []).append(p)
    print('%d images of 2 MB, %d distinct; %d jobs' % (len(files), len(by_hash), a.jobs), flush=True)
    t0 = time.time()
    res = {}
    with multiprocessing.Pool(a.jobs) as pool:
        for path, r in pool.imap_unordered(_job, [(ps[0], a.seconds) for ps in by_hash.values()]):
            res[path] = r
            print('%-10s %-6s %s  %s' % (r.get('program'), r['result'], r.get('detail', ''), os.path.relpath(path, a.root)), flush=True)
    wall = time.time() - t0
    rows = []
    for h, ps in by_hash.items():
        r = res[ps[0]]
        rows.append(dict(r, files=[os.path.relpath(p, a.root) for p in ps], sha1=h[:12]))
    rows.sort(key=lambda r: (r.get('program') or '~', r['files'][0]))
    if a.json:
        json.dump(rows, open(a.json, 'w'), indent=1)
    if a.md:
        c = collections.Counter(r['result'] for r in rows)
        L = ['# ME9 archive sweep, %s' % time.strftime('%Y-%m-%d'), '',
             '`python me9/sweep.py --md ...` (%s): every 2 MB file under `ECU_File_Archive\\Flash Bins\\ME9`, '
             '%g s key-on on the C core (no engine, no CAN, no immobiliser model), %d jobs in parallel, '
             '%.0f s wall.' % (os.path.basename(__file__), a.seconds, a.jobs, wall), '',
             '%d files, %d distinct images: %s.' % (len(files), len(rows), ', '.join('%d %s' % (n, k) for k, n in c.most_common())), '',
             'Result: ok = 10 s with no reset request, no halt, OS tick running; reset = first reset request '
             '(reason in r31); stall = OS tick stopped or the PC parked; halt = fatal handler. '
             'Faults = fault-path words not 0 / 0x2002 at the end (the bench has no sensors beyond '
             'key-on defaults, so these are not car faults).', '',
             '| Program | SW | Result | Detail | Monitor | Faults | Image(s) |', '|---|---|---|---|---|---|---|']
        for r in rows:
            fl = r.get('faults')
            fs = '-' if fl is None else '%d: %s' % (len(fl), ' '.join(sorted(fl))) if len(fl) <= 6 else '%d' % len(fl)
            L.append('| %s | %s | %s | %s | %s | %s | %s |' % (
                r.get('program') or '?', r.get('sw') or '?', r['result'], r.get('detail', '') or '',
                r.get('monitor', ''), fs, '<br>'.join(r['files'])))
        os.makedirs(os.path.dirname(os.path.abspath(a.md)), exist_ok=True)
        open(a.md, 'w', encoding='utf-8').write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
