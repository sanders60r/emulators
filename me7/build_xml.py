"""Build a logging Params XML for a target software from template XMLs.

For each template channel the target address is taken from, in order:
  1. the PID identifier tables (template address -> identifier -> target address)
  2. the emulator's behavioural match (only 'aligned' results)
A channel is kept when every source that answers agrees. Disagreements and
unresolved channels are left out and listed in the report."""
from paths import ARCHIVE, LIBRARY
import re, sys, csv
from behave import record
from matcher import match
from match_test_common import xml_channels
import pidport

# Channels whose inputs the emulator does not model (knock IC): their RAM can
# still move from side effects, so an emulator match there means nothing.
# Only the PID tables may place them.
UNMODELLED = re.compile(r'^(wkr|dwkrz|wkrm)')

def build(target_bin, target_pid, templates, out_xml, out_report, label):
    B, _ = record(open(target_bin, 'rb').read())
    PT = pidport.load(target_pid)
    votes = {}          # name -> list of (addr, source)
    blocks = {}         # name -> xml block text (from first template that has it)
    order = []
    for t_bin, t_xml, t_pid in templates:
        A, _ = record(open(t_bin, 'rb').read())
        PS = pidport.load(t_pid)
        chans = xml_channels(t_xml)
        txt = open(t_xml, encoding='utf-8', errors='ignore').read()
        for m in re.finditer(r'(\s*<ECUVariable>.*?</ECUVariable>)', txt, re.S):
            nm = re.search(r'<name>([^<]+)</name>', m.group(1)).group(1)
            if nm not in blocks: blocks[nm] = m.group(1); order.append(nm)
        beh = match(A, B, chans, pidport.anchors(PS, PT))
        tname = t_xml.split('/')[-1].replace('_Params.xml', '')
        for n, a, w in chans:
            p, _ = pidport.port(a, PS, PT)
            if p: votes.setdefault(n, []).append((p, 'PID via ' + tname))
            r = beh.get(n)
            if r and r[0] and r[2].startswith('aligned') and not UNMODELLED.match(n):
                votes.setdefault(n, []).append((r[0], 'emulator via %s (corr %.2f)' % (tname, r[1])))
    head = open(templates[0][1], encoding='utf-8', errors='ignore').read()
    pre = head[:head.index('<ECUVariable>')].rsplit('\n', 1)[0]
    post = head[head.rindex('</ECUVariable>') + len('</ECUVariable>'):]
    kept, rows = [], []
    for n in order:
        v = votes.get(n, [])
        addrs = set(a for a, _ in v)
        pid_addrs = set(a for a, src in v if src.startswith('PID'))
        emu_only = v and all(src.startswith('emulator') for _, src in v)
        if len(addrs) > 1 and len(pid_addrs) == 1:
            a = next(iter(pid_addrs))
            blk = re.sub(r'<address>[^<]*</address>', '<address>0x%X</address>' % a, blocks[n])
            kept.append(blk)
            others = sorted('0x%X' % x for x in addrs - pid_addrs)
            rows.append((n, '0x%X' % a, 'kept (PID over emulator %s)' % ' '.join(others), '; '.join(s for _, s in v), len(v)))
        elif len(addrs) == 1 and emu_only and len(v) < 2:
            rows.append((n, '0x%X' % next(iter(addrs)), 'left out: emulator only, single template', v[0][1], 1))
        elif len(addrs) == 1:
            a = addrs.pop()
            blk = re.sub(r'<address>[^<]*</address>', '<address>0x%X</address>' % a, blocks[n])
            kept.append(blk)
            srcs = sorted(set(s.split(' (')[0] for _, s in v))
            rows.append((n, '0x%X' % a, 'kept', '; '.join(srcs), len(v)))
        elif not addrs:
            rows.append((n, '', 'left out: no source', '', 0))
        else:
            rows.append((n, ' / '.join('0x%X' % a for a in sorted(addrs)), 'left out: sources disagree', '; '.join(s for _, s in v), len(v)))
    open(out_xml, 'w', encoding='utf-8').write(pre + ''.join(kept) + post)
    with open(out_report, 'w', newline='') as f:
        wr = csv.writer(f); wr.writerow(['channel', 'address', 'result', 'sources', 'votes'])
        wr.writerows(rows)
    return rows

if __name__ == '__main__':
    L = LIBRARY+'/-2004 identifiers/'
    U = ARCHIVE+'/Flash Bins/Stock/50-series/'
    T = [(U + '50QKHJ/CDQKG - B5254T4 25RT MAN AWD US/stockvolvo.bin', L + '50QKHJ/50QKHJ_Params.xml', L + '50QKHJ/50QKHJ_PID_RAM.csv'),
         (U + '50QHHJ/CBQHCVD0 - B5254T4 25RT MAN AWD EU/50QHHJ_Stock.bin', L + '50QHHJ/50QHHJ_Params.xml', L + '50QHHJ/50QHHJ_PID_RAM.csv')]
    for sw, b in (('50QGHJ', U + '50QGHJ/CBQGTVD0 - B5244T4 25RT MAN AWD EU/Probable (2 cars)/2004_S60R_stock.bin'),
                  ('50QFHJ', U + '50QFHJ/E2QFQVD0 - B5254LT AUT FWD US EVAP2/Probable (2 cars)/moose file read.bin')):
        rows = build(b, L + sw + '/' + sw + '_PID_RAM.csv', T, 'out/%s_Params.xml' % sw, 'out/%s_Params_build_report.csv' % sw, sw)
        from collections import Counter
        print(sw, Counter(r[2] for r in rows))
        for r in rows:
            if r[2] != 'kept': print('   ', r)
