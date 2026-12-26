"""check_me9_tap.py's log / read checks for a test logging file of RAM addresses with <bitlength>
(check_me9_tap reads <bitlength> files as ModUnlock identifier files). <type>float</type>: a 4-byte
IEEE float, as Antler logs it."""
import sys, re
src = open(__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..', '..', 'vj2534', 'check_me9_tap.py'), encoding='utf-8').read()
src = src[:src.rindex("if sys.argv[1] == 'log'")]
# a <type>float</type> channel is a 4-byte IEEE float in RAM (the Denso logging files)
src = src.replace("        v = int.from_bytes(b, 'big')\n", "        v = int.from_bytes(b, 'big')\n"
                  "        if p.get('float'): v = __import__('struct').unpack('>f', b)[0]\n", 1)   # then factor, offset and the Deg F / MPH display units as for integers
ns = {'__name__': 'check_denso'}; exec(compile(src, 'check_me9_tap.py', 'exec'), ns)
def params(xmlp):
    P = []
    for e in re.findall(r'<ECUVariable>(.*?)</ECUVariable>', open(xmlp, encoding='utf-8').read(), re.S):
        g = lambda k, d=None: (re.search(r'<%s>(.*?)</%s>' % (k, k), e, re.S) or [None, d])[1]
        P.append(dict(name=g('name'), addr=int(g('address'), 16), size=int(g('bitlength')) // 8, factor=float(g('factor', '1')),
                      offset=float(g('offset', '0')), signed=g('type', '') == 'sig', unit=g('units', '') or '', mask=0,
                      float=g('type', '') == 'float'))
    return P
ns['params'] = params
if sys.argv[1] == 'log': ns['log'](*sys.argv[2:5])
else: ns['read'](*sys.argv[2:5])
