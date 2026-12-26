"""Add VIDA variants to the scratch VIDA data (vida/denso_vida.pkl): the 1E10 and BH10 own
variants 1503 and 1699 (T144 block tree, T141 blocks, T150 values). Run from the scratch folder."""
import pickle, csv, sys
CC = r'D:/Foundation/vida/vida_export/carcom'
kids, blk, vals, txt, sc = pickle.load(open('vida/denso_vida.pkl', 'rb'))
W = {'1503', '1699'}
for v in W: kids[int(v)] = []
with open(CC + '/T144_BlockChild.csv', encoding='latin-1') as f:
    next(f)
    for l in f:
        p = l.rstrip('\r\n').split(',')
        if p[0] in W: kids[int(p[0])].append((int(p[2]), int(p[1]), p[3]))
need = {c for v in W for p, c, so in kids[int(v)]} | {p for v in W for p, c, so in kids[int(v)]}
miss = need - set(blk)
print('kids', {v: len(kids[int(v)]) for v in W}, 'blocks needed', len(need), 'missing', len(miss))
if miss:
    for r in csv.reader(open(CC + '/T141_Block.csv', encoding='latin-1')):
        if r[0].isdigit() and int(r[0]) in miss: blk[int(r[0])] = r
    vm = set(miss)
    with open(CC + '/T150_BlockValue.csv', encoding='latin-1') as f:
        hdr = next(f)
        for r in csv.reader(f):
            if r[1].isdigit() and int(r[1]) in vm: vals.setdefault(int(r[1]), []).append(r)
pickle.dump((kids, blk, vals, txt, sc), open('vida/denso_vida.pkl', 'wb'))
print('ok')
