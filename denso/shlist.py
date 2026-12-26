"""shlist.py IMAGE START END: SH-2E listing (capstone text, one halfword at a time; literals shown)."""
import sys, struct, capstone as C
md = C.Cs(C.CS_ARCH_SH, C.CS_MODE_BIG_ENDIAN | C.CS_MODE_SH2 | C.CS_MODE_SHFPU)
sys.path.insert(0, __import__('os').path.dirname(__file__)); import sh2
def listing(b, a, e):
    out = []
    while a < e:
        w = struct.unpack('>H', b[a:a + 2])[0]
        r = list(md.disasm(b[a:a + 2], a)) if sh2.name_of(w) else []
        if not r: out.append('%06x  %04x     .word' % (a, w)); a += 2; continue
        i = r[0]; x = ''
        if i.mnemonic in ('mov.w', 'mov.l') and i.op_str.startswith('0x'):
            p = int(i.op_str.split(',')[0], 16); sz = 2 if i.mnemonic == 'mov.w' else 4
            x = ' ; =%X' % (struct.unpack('>h' if sz == 2 else '>I', b[p:p + sz])[0] & 0xFFFFFFFF)
        out.append('%06x  %04x  %-8s %s%s' % (a, w, i.mnemonic, i.op_str, x)); a += 2
    return out
if __name__ == '__main__':
    b = open(sys.argv[1], 'rb').read()
    print('\n'.join(listing(b, int(sys.argv[2], 16), int(sys.argv[3], 16))))
