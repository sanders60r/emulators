"""Compact C166/C167 disassembler (for tracing)."""
from c167_exec import INSN_SIZE

ALU = ['ADD', 'ADDC', 'SUB', 'SUBC', 'CMP', 'XOR', 'AND', 'OR']
CC = ['UC', 'NET', 'Z', 'NZ', 'V', 'NV', 'N', 'NN', 'C', 'NC', 'SGT', 'SLE', 'SLT', 'SGE', 'UGT', 'ULE']

SFR = {0x00: 'DPP0', 0x01: 'DPP1', 0x02: 'DPP2', 0x03: 'DPP3', 0x04: 'CSP', 0x06: 'MDH', 0x07: 'MDL',
       0x08: 'CP', 0x09: 'SP', 0x0A: 'STKOV', 0x0B: 'STKUN', 0x0C: 'ADDRSEL1', 0x0D: 'ADDRSEL2',
       0x0E: 'ADDRSEL3', 0x0F: 'ADDRSEL4', 0x86: 'PSW', 0x88: 'PSW', 0x89: 'SYSCON', 0x87: 'MDC',
       0x86 + 0x80: '?', 0x8A: 'BUSCON1', 0x8B: 'BUSCON2', 0x8C: 'BUSCON3', 0x8D: 'BUSCON4',
       0x8E: 'ZEROS', 0x8F: 'ONES', 0x86: 'BUSCON0', 0xD7: 'WDTCON', 0x57: 'WDT', 0xD6: 'TFR',
       0x50: 'ADDAT', 0xD0: 'ADCON'}
SFR[0x88] = 'PSW'
SFR[0x87] = 'MDC'


def regname(r, byte=False):
    if r >= 0xF0:
        n = r & 0xF
        if byte:
            return ('RL%d' if n % 2 == 0 else 'RH%d') % (n // 2)
        return 'R%d' % n
    return SFR.get(r, 'SFR_%04X' % (0xFE00 + 2 * r))


def bitoff(b):
    if b < 0x80:
        return '%04X' % (0xFD00 + 2 * b)
    if b < 0xF0:
        return SFR.get(b, '%04X' % (0xFF00 + 2 * (b & 0x7F))) if False else '%04X' % (0xFF00 + 2 * (b & 0x7F))
    return 'R%d' % (b & 0xF)


def rb(n):
    return ('RL%d' if n % 2 == 0 else 'RH%d') % (n // 2)


def dis(rd8, pc):
    """rd8(addr)->byte. Returns (text, size)."""
    op = rd8(pc)
    b1 = rd8(pc + 1)
    size = INSN_SIZE[op]
    w2 = rd8(pc + 2) | (rd8(pc + 3) << 8) if size == 4 else 0
    hi, lo = op >> 4, op & 0xF
    n, m = b1 >> 4, b1 & 0xF

    def rel(r):
        r = r - 256 if r & 0x80 else r
        return '%04X' % ((pc + size + 2 * r) & 0xFFFF)
    if op < 0x80 and lo <= 9 and not (hi == 4 and lo in (4, 5)):
        name = ALU[hi] + ('B' if lo & 1 else '')
        byte = lo & 1
        R = rb if byte else (lambda x: 'R%d' % x)
        if lo in (0, 1): return '%s %s, %s' % (name, R(n), R(m)), size
        if lo in (2, 3): return '%s %s, [%04X]' % (name, regname(b1, byte), w2), size
        if lo in (4, 5): return '%s [%04X], %s' % (name, w2, regname(b1, byte)), size
        if lo in (6, 7): return '%s %s, #%X' % (name, regname(b1, byte), w2 & (0xFF if byte else 0xFFFF)), size
        if m & 8:
            return '%s %s, [R%d%s]' % (name, R(n), m & 3, '+' if m & 4 else ''), size
        return '%s %s, #%d' % (name, R(n), m & 7), size
    if lo == 0xD: return 'JMPR cc_%s, %s' % (CC[hi], rel(b1)), size
    if lo == 0xE: return 'BCLR %s.%d' % (bitoff(b1), hi), size
    if lo == 0xF: return 'BSET %s.%d' % (bitoff(b1), hi), size
    T = {
        0x0A: lambda: 'BFLDL %s, #%02X, #%02X' % (bitoff(b1), w2 & 0xFF, w2 >> 8),
        0x1A: lambda: 'BFLDH %s, #%02X, #%02X' % (bitoff(b1), w2 >> 8, w2 & 0xFF),
        0x0B: lambda: 'MUL R%d, R%d' % (n, m), 0x1B: lambda: 'MULU R%d, R%d' % (n, m),
        0x2B: lambda: 'PRIOR R%d, R%d' % (n, m),
        0x4B: lambda: 'DIV R%d' % m, 0x5B: lambda: 'DIVU R%d' % m, 0x6B: lambda: 'DIVL R%d' % m, 0x7B: lambda: 'DIVLU R%d' % m,
        0x0C: lambda: 'ROL R%d, R%d' % (n, m), 0x1C: lambda: 'ROL R%d, #%d' % (m, n),
        0x2C: lambda: 'ROR R%d, R%d' % (n, m), 0x3C: lambda: 'ROR R%d, #%d' % (m, n),
        0x4C: lambda: 'SHL R%d, R%d' % (n, m), 0x5C: lambda: 'SHL R%d, #%d' % (m, n),
        0x6C: lambda: 'SHR R%d, R%d' % (n, m), 0x7C: lambda: 'SHR R%d, #%d' % (m, n),
        0xAC: lambda: 'ASHR R%d, R%d' % (n, m), 0xBC: lambda: 'ASHR R%d, #%d' % (m, n),
        0x80: lambda: 'CMPI1 R%d, #%d' % (m, n), 0x90: lambda: 'CMPI2 R%d, #%d' % (m, n),
        0xA0: lambda: 'CMPD1 R%d, #%d' % (m, n), 0xB0: lambda: 'CMPD2 R%d, #%d' % (m, n),
        0x86: lambda: 'CMPI1 R%d, #%X' % (m, w2), 0x96: lambda: 'CMPI2 R%d, #%X' % (m, w2),
        0xA6: lambda: 'CMPD1 R%d, #%X' % (m, w2), 0xB6: lambda: 'CMPD2 R%d, #%X' % (m, w2),
        0x82: lambda: 'CMPI1 R%d, [%04X]' % (m, w2), 0x92: lambda: 'CMPI2 R%d, [%04X]' % (m, w2),
        0xA2: lambda: 'CMPD1 R%d, [%04X]' % (m, w2), 0xB2: lambda: 'CMPD2 R%d, [%04X]' % (m, w2),
        0x81: lambda: 'NEG R%d' % n, 0x91: lambda: 'CPL R%d' % n, 0xA1: lambda: 'NEGB %s' % rb(n), 0xB1: lambda: 'CPLB %s' % rb(n),
        0x2A: lambda: 'BCMP %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x3A: lambda: 'BMOVN %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x4A: lambda: 'BMOV %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x5A: lambda: 'BOR %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x6A: lambda: 'BAND %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x7A: lambda: 'BXOR %s.%d, %s.%d' % (bitoff(w2 & 0xFF), w2 >> 8 & 0xF, bitoff(b1), w2 >> 12),
        0x8A: lambda: 'JB %s.%d, %s' % (bitoff(b1), w2 >> 12, rel(w2 & 0xFF)),
        0x9A: lambda: 'JNB %s.%d, %s' % (bitoff(b1), w2 >> 12, rel(w2 & 0xFF)),
        0xAA: lambda: 'JBC %s.%d, %s' % (bitoff(b1), w2 >> 12, rel(w2 & 0xFF)),
        0xBA: lambda: 'JNBS %s.%d, %s' % (bitoff(b1), w2 >> 12, rel(w2 & 0xFF)),
        0xF0: lambda: 'MOV R%d, R%d' % (n, m), 0xF1: lambda: 'MOVB %s, %s' % (rb(n), rb(m)),
        0xE0: lambda: 'MOV R%d, #%d' % (m, n), 0xE1: lambda: 'MOVB %s, #%d' % (rb(m), n),
        0xE6: lambda: 'MOV %s, #%X' % (regname(b1), w2), 0xE7: lambda: 'MOVB %s, #%X' % (regname(b1, 1), w2 & 0xFF),
        0xA8: lambda: 'MOV R%d, [R%d]' % (n, m), 0xA9: lambda: 'MOVB %s, [R%d]' % (rb(n), m),
        0x98: lambda: 'MOV R%d, [R%d+]' % (n, m), 0x99: lambda: 'MOVB %s, [R%d+]' % (rb(n), m),
        0xB8: lambda: 'MOV [R%d], R%d' % (m, n), 0xB9: lambda: 'MOVB [R%d], %s' % (m, rb(n)),
        0x88: lambda: 'MOV [-R%d], R%d' % (m, n), 0x89: lambda: 'MOVB [-R%d], %s' % (m, rb(n)),
        0xC8: lambda: 'MOV [R%d], [R%d]' % (n, m), 0xC9: lambda: 'MOVB [R%d], [R%d]' % (n, m),
        0xD8: lambda: 'MOV [R%d+], [R%d]' % (n, m), 0xD9: lambda: 'MOVB [R%d+], [R%d]' % (n, m),
        0xE8: lambda: 'MOV [R%d], [R%d+]' % (n, m), 0xE9: lambda: 'MOVB [R%d], [R%d+]' % (n, m),
        0xD4: lambda: 'MOV R%d, [R%d+#%X]' % (n, m, w2), 0xF4: lambda: 'MOVB %s, [R%d+#%X]' % (rb(n), m, w2),
        0xC4: lambda: 'MOV [R%d+#%X], R%d' % (m, w2, n), 0xE4: lambda: 'MOVB [R%d+#%X], %s' % (m, w2, rb(n)),
        0x84: lambda: 'MOV [R%d], [%04X]' % (m, w2), 0xA4: lambda: 'MOVB [R%d], [%04X]' % (m, w2),
        0x94: lambda: 'MOV [%04X], [R%d]' % (w2, m), 0xB4: lambda: 'MOVB [%04X], [R%d]' % (w2, m),
        0xF2: lambda: 'MOV %s, [%04X]' % (regname(b1), w2), 0xF3: lambda: 'MOVB %s, [%04X]' % (regname(b1, 1), w2),
        0xF6: lambda: 'MOV [%04X], %s' % (w2, regname(b1)), 0xF7: lambda: 'MOVB [%04X], %s' % (w2, regname(b1, 1)),
        0xC0: lambda: 'MOVBZ R%d, %s' % (m, rb(n)), 0xD0: lambda: 'MOVBS R%d, %s' % (m, rb(n)),
        0xC2: lambda: 'MOVBZ %s, [%04X]' % (regname(b1), w2), 0xD2: lambda: 'MOVBS %s, [%04X]' % (regname(b1), w2),
        0xC5: lambda: 'MOVBZ [%04X], %s' % (w2, regname(b1, 1)), 0xD5: lambda: 'MOVBS [%04X], %s' % (w2, regname(b1, 1)),
        0xEA: lambda: 'JMPA cc_%s, %04X' % (CC[n], w2), 0x9C: lambda: 'JMPI cc_%s, [R%d]' % (CC[n], m),
        0xFA: lambda: 'JMPS %02X:%04X' % (b1, w2), 0xCA: lambda: 'CALLA cc_%s, %04X' % (CC[n], w2),
        0xAB: lambda: 'CALLI cc_%s, [R%d]' % (CC[n], m), 0xBB: lambda: 'CALLR %s' % rel(b1),
        0xDA: lambda: 'CALLS %02X:%04X' % (b1, w2), 0xE2: lambda: 'PCALL %s, %04X' % (regname(b1), w2),
        0x9B: lambda: 'TRAP #%02X' % (b1 >> 1), 0xCB: lambda: 'RET', 0xDB: lambda: 'RETS',
        0xEB: lambda: 'RETP %s' % regname(b1), 0xFB: lambda: 'RETI',
        0xEC: lambda: 'PUSH %s' % regname(b1), 0xFC: lambda: 'POP %s' % regname(b1),
        0xC6: lambda: 'SCXT %s, #%X' % (regname(b1), w2), 0xD6: lambda: 'SCXT %s, [%04X]' % (regname(b1), w2),
        0xCC: lambda: 'NOP', 0xA5: lambda: 'DISWDT', 0xB5: lambda: 'EINIT', 0xA7: lambda: 'SRVWDT',
        0xB7: lambda: 'SRST', 0x87: lambda: 'IDLE', 0x97: lambda: 'PWRDN',
        0xD1: lambda: ('EXTR' if b1 & 0x80 else 'ATOMIC') + ' #%d' % (((b1 >> 4) & 3) + 1),
        0xDC: lambda: ['EXTS', 'EXTP', 'EXTSR', 'EXTPR'][b1 >> 6] + ' R%d, #%d' % (m, ((b1 >> 4) & 3) + 1),
        0xD7: lambda: ['EXTS', 'EXTP', 'EXTSR', 'EXTPR'][b1 >> 6] + ' #%X, #%d' % (w2 & 0x3FF, ((b1 >> 4) & 3) + 1),
    }
    f = T.get(op)
    if f:
        return f(), size
    return 'DB %02X %02X' % (op, b1), 2


def listing(rd8, start, count):
    out = []
    pc = start
    for _ in range(count):
        t, s = dis(rd8, pc)
        out.append('%06X  %s' % (pc, t))
        pc += s
    return '\n'.join(out)
