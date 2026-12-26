"""regmap.py: SH7058 register names by address, taken from the hardware manual's register-address
appendix (lines "H'FFFFEC10 TCSR ..."), into denso/docs/regs.json (beside the manual; not in git).
Names only, for readable logs: reset values come from each model, checked by hand against the
register's own description (the PDF's tables lose their column order in text form).

    python denso/regmap.py      (needs denso/docs/sh7058.txt: pdftotext -layout of REJ09B0046)
"""
import re, json, os
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'docs', 'sh7058.txt'); OUT = os.path.join(HERE, 'docs', 'regs.json')
ROW = re.compile(r"^H'(FFFF[0-9A-F]{4})\s+([A-Z][A-Z0-9_]{1,11})\*?(?:\s|$)")
def build():
    regs = {}
    for line in open(SRC, encoding='latin-1'):
        m = ROW.match(line.strip())
        if m and int(m.group(1), 16) >= 0xFFFFE400:
            regs.setdefault(m.group(1), m.group(2))
    json.dump(regs, open(OUT, 'w'), indent=0, sort_keys=True)
    return regs
def names():
    try: return {int(k, 16): v for k, v in json.load(open(OUT)).items()}
    except OSError: return {}
if __name__ == '__main__':
    r = build(); print(len(r), 'registers ->', OUT)
    for a in ('FFFFED18', 'FFFFF014', 'FFFFF726', 'FFFFEC20', 'FFFFECCC', 'FFFFF818', 'FFFFF480', 'FFFFEC10'):
        print(a, r.get(a))
