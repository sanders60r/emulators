"""Instruction / SPR counts: stats.py code.pkl"""
import pickle, sys, collections, re
code = pickle.load(open(sys.argv[1], 'rb'))
blk = collections.Counter(a >> 16 for a in code)
print('code per 64K block:', ' '.join('%02X:%d' % (k, v) for k, v in sorted(blk.items())))
mn = collections.Counter(m for m, o in code.values())
print(len(mn), 'mnemonics')
print(' '.join('%s:%d' % kv for kv in mn.most_common()))
spr = collections.Counter()
for m, o in code.values():
    if m in ('mtspr', 'mfspr'): spr[(m, o.split(',')[0 if m == 'mtspr' else 1].strip())] += 1
    elif m.startswith(('mt', 'mf')) and m not in ('mtcrf', 'mfcr', 'mtocrf'): spr[(m, '')] += 1
print('SPR:', sorted(spr.items()))
