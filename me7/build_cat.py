"""Build logging XMLs for softwares from catalog.py.  python build_cat.py SW [SW ...]"""
import sys, re
from collections import Counter
import catalog
from build_xml import build
T=lambda k:(catalog.B(k), catalog.X(k)+'_Params.xml', catalog.X(k)+'_PID_RAM.csv')
JOBS={
 '50GRHJ':['50GPHJ','50GSHJ','50GMHJ'],
 '40LISC':['40LNHJ','40LPHJ','40LRHJ'], '40LKMA':['40LNHJ','40LPHJ','40LRHJ'],
 '20NDMA':['20NHHJ','20NKHJ','20NCHJ'], '20NGHJ':['20NHHJ','20NKHJ','20NCHJ'],
 '20FKTH':['20FWHJ','20FMFP'], '20FVHJ':['20FWHJ','20FMFP'],
 '20L0MH':['10J0MG','10R1HJ'], '20R1HJ':['10J0MG','10R1HJ'], '20N0MH':['10J0MG','10R1HJ'],
 '1XEBMH':['10ERHJ','10EVHJ'], '1XEIMH':['10ERHJ','10EVHJ'], '1XEKMH':['10ERHJ','10EVHJ'],
 # six-cylinders: no library XML of a six with a bin exists, so these rest on 4-cyl templates
 '00ENFP':['10ERHJ','10EVHJ'], '00EPFP':['10ERHJ','10EVHJ'], '00EVHJ':['10ERHJ','10EVHJ'],
 '0XEKMH':['10ERHJ','10EVHJ'], '30EUHJ':['10ERHJ','10EVHJ'],
 '30NESC':['20NHHJ','20NKHJ','40LNHJ'],
 '60LPHJ':['40LNHJ','40LPHJ','40LRHJ'], '60LRHJ':['40LNHJ','40LPHJ','40LRHJ'],
 '60GPHJ':['50GPHJ','50GSHJ','40GPHJ','40GSHJ'], '60GSHJ':['50GPHJ','50GSHJ','40GPHJ','40GSHJ'],
}
for name in sys.argv[1:] or JOBS:
    try:
        rows=build(catalog.B(name), catalog.X(name)+'_PID_RAM.csv', [T(t) for t in JOBS[name]],
                   'out/%s_Params.xml'%name, 'out/%s_Params_build_report.csv'%name, name)
        c=Counter(r[2] for r in rows)
        d={m.group(2):m.group(1) for m in re.finditer(r'<address>(0x[0-9A-F]+)</address>.*?<name>([^<]+)</name>',open('out/%s_Params.xml'%name).read(),re.S)}
        print(name, sum(v for k,v in c.items() if k.startswith('kept')), dict(c), {k:d.get(k) for k in ('nmot_w','rl_w','ub','te_w','tevfakge_w','zwout')}, flush=True)
        for r in rows:
            if 'disagree' in r[2] or 'PID over' in r[2]: print('    ',r[:3], r[3][:100], flush=True)
    except Exception as ex:
        import traceback; print(name,'ERROR',ex, flush=True); traceback.print_exc()
