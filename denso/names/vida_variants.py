"""Antler's Denso engine ECU variant table (Antler/Antler/src/DensoVariants.inc) from VIDA CarCom.

    python denso/names/vida_variants.py [OUT.inc]

Every T100 ECU variant whose T101 ECU is a Denso engine ECM ("ECM Denso ..."): its identifier
(the Volvo part number the ECU reports, e.g. 30785013 AA) and the engine family the T101 name
gives (CV8, SI6T, SI6NA/PZEV, I5T, VEP/I4T, VED/I4D, PEV, or plain "ECM Denso" for the earlier
cars). Read-only on the VIDA export.
"""
import csv, os, sys
CC = r'D:/Foundation/vida/vida_export/carcom'
OUT = sys.argv[1] if len(sys.argv) > 1 else r'D:/Foundation/Antler/Antler/src/DensoVariants.inc'
FAMILY = {'ECM Denso CV8': 'V8 (CV8)', 'ECM Denso SI6T': 'SI6T (3.0 T6)', 'ECM Denso SI6NA/PZEV': 'SI6 (3.2, SI6NA / PZEV)',
          'ECM Denso I5T': 'I5T (5-cyl. turbo)', 'ECM Denso VEP/I4T': 'VEP / I4T (4-cyl. petrol)',
          'ECM Denso VED/I4D': 'VED / I4D (4-cyl. diesel)', 'ECM Denso PEV': 'PEV', 'ECM Denso': 'earlier Denso engine'}
ecu = {r['id']: r['identifier'] for r in csv.DictReader(open(os.path.join(CC, 'T101_Ecu.csv'), encoding='latin-1'))}
rows = {}
for r in csv.DictReader(open(os.path.join(CC, 'T100_EcuVariant.csv'), encoding='latin-1')):
    fam = FAMILY.get(ecu.get(r['fkT101_Ecu'], ''))
    if not fam: continue
    part = ''.join(r['identifier'].split())
    rows[part] = fam
lines = ['// DensoVariants.inc - made by emulators/denso/names/vida_variants.py from VIDA CarCom',
         '// (T100_EcuVariant / T101_Ecu): every Denso engine ECU variant VIDA knows, by the Volvo part',
         '// number the ECU reports (spaces removed), and its engine family. %d entries. Do not edit by hand.' % len(rows),
         'struct DensoVariant { const char* part; const char* family; };',
         'const DensoVariant kDensoVariants[] = {']
for p in sorted(rows): lines.append('    {"%s", "%s"},' % (p, rows[p]))
lines.append('};')
open(OUT, 'w', newline='\n').write('\n'.join(lines) + '\n')
print(OUT, len(rows))
