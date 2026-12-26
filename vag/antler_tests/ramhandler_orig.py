"""Own KWP2000 services, run from ECU RAM (360101 / diag code 05.xx). Nothing is written to flash or EEPROM;
everything is gone at ignition off.

How it hooks in (360101 boot block, dispatcher 0x802D70):
  index = (SID & 0x3F) | ((SID >> 1) & 0x40); if the enabled-bitmap bit (0xE210) is clear, or the SID->index table
  (pointer 0xE22C) gives 0, the dispatcher calls entry 0 of the function table (pointer 0xE228: offset, page).
  Entry 0 is the "service not supported" handler. Our services use SIDs whose index is 0, so they all land on entry 0.
We copy the 38-entry function table into RAM, put our own small dispatcher in entry 0 (it handles our SIDs and jumps
on to the original entry 0 for everything else), then point 0xE228 at the copy. The SID table and the bitmap are
not touched.

Handler calling convention (from the 0x23 / 0x3E handlers): called far (CALLS), R12 = response buffer (0xE0A8),
request = [SID, data...] at the pointer in 0xE1CE, request length (incl. SID) byte at 0xE1CA. Return RL4 = response
length, response = [SID+0x40, ...] in the buffer. Negative response: R12 = SID, R13 = NRC, R14 = buffer, CALLS 0x4724.
Scratch registers used: R1-R5, R10, R11, R13, R14 (the stock handlers save R6-R9 themselves).

Our services
  0xBA define log list   BA n {a2 a1 a0 len}*n  -> FA n          (len 1..0xFD each, sum <= 0xFD)
  0xBB read log list     BB                     -> FB data...     (all list entries, one reply)
  0xBC read any memory   BC a2 a1 a0 n          -> FC data...     (no range check: SFR/ESFR/IRAM/flash; n 1..0xFD)
"""
import struct

SID_DEFINE, SID_READLIST, SID_READANY = 0xBA, 0xBB, 0xBC
MAX_ENTRIES = 40
TABLE_ENTRIES = 38                      # 360101: 0x1AD3E .. 0x1ADD5
NEG_RESPONSE = (0x0000, 0x4724)         # seg, offset of the firmware's negative-response builder
POINTERS_360101 = bytes.fromhex('3e2d0602d62d0602')   # 0xE228..0xE22F stock: func table 0x206:2D3E, SID table 0x206:2DD6


# ---------------------------------------------------------------- tiny C166 assembler (only the forms we use)
RW = {f'R{i}': i for i in range(16)}
RB = {f'RL{i}': 2 * i for i in range(8)} | {f'RH{i}': 2 * i + 1 for i in range(8)}
CC = {'UC': 0, 'Z': 2, 'NZ': 3, 'C': 8, 'ULT': 8, 'NC': 9, 'UGE': 9, 'UGT': 0xE, 'ULE': 0xF}


class Asm:
    def __init__(self, base):
        self.base, self.code, self.labels, self.fix = base, bytearray(), {}, []

    def here(self):
        return self.base + len(self.code)

    def label(self, n):
        self.labels[n] = self.here()

    def b(self, *x):
        self.code += bytes(x)

    def w(self, v):
        self.code += struct.pack('<H', v & 0xFFFF)

    # data moves
    def mov_ri(self, r, v): self.b(0xE6, 0xF0 | RW[r]); self.w(v)            # MOV Rw, #imm16
    def movb_ri(self, r, v): self.b(0xE7, 0xF0 | RB[r], v & 0xFF, 0)         # MOVB Rb, #imm8
    def mov_rm(self, r, m): self.b(0xF2, 0xF0 | RW[r]); self.w(m)            # MOV Rw, mem
    def movb_rm(self, r, m): self.b(0xF3, 0xF0 | RB[r]); self.w(m)           # MOVB Rb, mem
    def mov_rr(self, d, s): self.b(0xF0, RW[d] << 4 | RW[s])                  # MOV Rw, Rw
    def movbz(self, d, s): self.b(0xC0, RB[s] << 4 | RW[d])                   # MOVBZ Rw, Rb
    def movb_ind_st(self, p, s): self.b(0xB9, RB[s] << 4 | RW[p])             # MOVB [Rw], Rb
    def movb_ld_inc(self, d, p): self.b(0x99, RB[d] << 4 | RW[p])             # MOVB Rb, [Rw+]
    def movb_ld_off(self, d, p, o): self.b(0xF4, RB[d] << 4 | RW[p]); self.w(o)   # MOVB Rb, [Rw+#d16]
    def mov_ld_inc(self, d, p): self.b(0x98, RW[d] << 4 | RW[p])              # MOV Rw, [Rw+]
    def mov_st_off(self, p, o, s): self.b(0xC4, RW[s] << 4 | RW[p]); self.w(o)    # MOV [Rw+#d16], Rw
    def mov_st(self, p, s): self.b(0xB8, RW[s] << 4 | RW[p])                  # MOV [Rw], Rw
    # arithmetic
    def add_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x08, RW[r] << 4 | v)   # ADD Rw, #data3
    def sub_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x28, RW[r] << 4 | v)   # SUB Rw, #data3
    def cmp_ri3(self, r, v): assert 0 <= v <= 7; self.b(0x48, RW[r] << 4 | v)   # CMP Rw, #data3
    def add_ri(self, r, v): self.b(0x06, 0xF0 | RW[r]); self.w(v)             # ADD Rw, #imm16
    def cmp_ri(self, r, v): self.b(0x46, 0xF0 | RW[r]); self.w(v)             # CMP Rw, #imm16
    def add_rr(self, d, s): self.b(0x00, RW[d] << 4 | RW[s])                  # ADD Rw, Rw
    def cmp_rr(self, d, s): self.b(0x40, RW[d] << 4 | RW[s])                  # CMP Rw, Rw
    def cmpb_ri(self, r, v): self.b(0x47, 0xF0 | RB[r], v & 0xFF, 0)         # CMPB Rb, #imm8
    # extension prefixes
    def exts_i(self, seg, n): self.b(0xD7, (n - 1) << 4, seg & 0xFF, 0)       # EXTS #seg, #n
    def exts_r(self, r, n): self.b(0xDC, (n - 1) << 4 | RW[r])                # EXTS Rw, #n
    # flow
    def jmpr(self, cc, lab):
        self.fix.append((len(self.code), lab)); self.b(CC[cc] << 4 | 0x0D, 0)

    def jmps(self, seg, off): self.b(0xFA, seg & 0xFF); self.w(off)          # JMPS seg, off
    def calls(self, seg, off): self.b(0xDA, seg & 0xFF); self.w(off)         # CALLS seg, off
    def rets(self): self.b(0xDB, 0x00)

    def done(self):
        for at, lab in self.fix:
            rel = (self.labels[lab] - (self.base + at + 2)) // 2
            assert -128 <= rel <= 127, lab
            self.code[at + 1] = rel & 0xFF
        return bytes(self.code)


def build(at, orig_table):
    """blob for RAM address `at` (even, inside segment 0x38): returns (blob, table_addr, code_addr, list_addr).
    Layout: function table copy (38 x 4) | code | list (count word + 40 x 6-byte entries)"""
    assert at % 2 == 0 and 0x380000 <= at and at + 0x2C0 <= 0x388000
    assert len(orig_table) == TABLE_ENTRIES * 4
    seg = at >> 16
    t_addr = at
    code_at = at + TABLE_ENTRIES * 4
    o0, s0 = struct.unpack_from('<HH', orig_table, 0)
    list_at = code_at + 0x100                  # first pass: placeholder (an imm16, so the code size does not change)
    for _ in range(2):
        a = Asm(code_at)
        L = list_at & 0xFFFF
        # ---- dispatcher (entry 0)
        a.label('disp')
        a.movb_rm('RL4', 0xE1D0)
        a.cmpb_ri('RL4', SID_READLIST); a.jmpr('Z', 'rd')
        a.cmpb_ri('RL4', SID_DEFINE); a.jmpr('Z', 'def')
        a.cmpb_ri('RL4', SID_READANY); a.jmpr('Z', 'any')
        a.jmps(s0, o0)                                  # not ours: original "not supported" handler
        # ---- BB: read the list
        a.label('rd')
        a.mov_rr('R13', 'R12')
        a.movb_ri('RL4', SID_READLIST + 0x40); a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1)
        a.mov_ri('R14', 1)
        a.mov_ri('R10', L)
        a.exts_i(seg, 1); a.mov_ld_inc('R11', 'R10')
        a.label('rd_next')
        a.cmp_ri3('R11', 0); a.jmpr('Z', 'rd_end')
        a.exts_i(seg, 3); a.mov_ld_inc('R1', 'R10'); a.mov_ld_inc('R5', 'R10'); a.mov_ld_inc('R3', 'R10')
        a.label('rd_byte')
        a.exts_r('R5', 1); a.movb_ld_inc('RL4', 'R1')
        a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1); a.add_ri3('R14', 1)
        a.sub_ri3('R3', 1); a.jmpr('NZ', 'rd_byte')
        a.sub_ri3('R11', 1); a.jmpr('UC', 'rd_next')
        a.label('rd_end')
        a.mov_rr('R4', 'R14'); a.rets()
        # ---- BA: define the list
        a.label('def')
        a.mov_rm('R4', 0xE1CE)
        a.movb_ld_off('RL5', 'R4', 1); a.movbz('R11', 'RL5')
        a.cmp_ri('R11', MAX_ENTRIES); a.jmpr('UGT', 'bad')
        a.mov_rr('R2', 'R11'); a.add_rr('R2', 'R2'); a.add_rr('R2', 'R2'); a.add_ri3('R2', 2)   # 2 + 4n
        a.movb_rm('RL3', 0xE1CA); a.movbz('R3', 'RL3'); a.mov_rr('R10', 'R2')
        a.cmp_rr('R3', 'R10')
        a.jmpr('NZ', 'bad')
        a.mov_ri('R10', L)
        a.exts_i(seg, 1); a.mov_st('R10', 'R11'); a.add_ri3('R10', 2)
        a.add_ri3('R4', 2)
        a.label('def_next')
        a.cmp_ri3('R11', 0); a.jmpr('Z', 'def_end')
        a.movb_ld_inc('RL5', 'R4'); a.movbz('R5', 'RL5')
        a.movb_ld_inc('RH1', 'R4'); a.movb_ld_inc('RL1', 'R4')
        a.movb_ld_inc('RL3', 'R4'); a.movbz('R3', 'RL3')
        a.exts_i(seg, 3); a.mov_st_off('R10', 0, 'R1'); a.mov_st_off('R10', 2, 'R5'); a.mov_st_off('R10', 4, 'R3')
        a.add_ri3('R10', 6)
        a.sub_ri3('R11', 1); a.jmpr('UC', 'def_next')
        a.label('def_end')
        a.movb_ri('RL4', SID_DEFINE + 0x40); a.movb_ind_st('R12', 'RL4')
        a.mov_ri('R4', 1); a.rets()
        # ---- BC: read any memory
        a.label('any')
        a.movb_rm('RL3', 0xE1CA); a.cmpb_ri('RL3', 5); a.jmpr('NZ', 'bad')
        a.mov_rm('R4', 0xE1CE)
        a.movb_ld_off('RL5', 'R4', 1); a.movbz('R5', 'RL5')
        a.movb_ld_off('RH1', 'R4', 2); a.movb_ld_off('RL1', 'R4', 3)
        a.movb_ld_off('RL3', 'R4', 4); a.movbz('R3', 'RL3')
        a.cmp_ri3('R3', 0); a.jmpr('Z', 'bad')
        a.cmp_ri('R3', 0xFD); a.jmpr('UGT', 'bad')
        a.mov_rr('R13', 'R12')
        a.movb_ri('RL4', SID_READANY + 0x40); a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1)
        a.mov_rr('R14', 'R3'); a.add_ri3('R14', 1)
        a.label('any_byte')
        a.exts_r('R5', 1); a.movb_ld_inc('RL4', 'R1')
        a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1)
        a.sub_ri3('R3', 1); a.jmpr('NZ', 'any_byte')
        a.mov_rr('R4', 'R14'); a.rets()
        # ---- negative response 0x12 (format), via the firmware's own builder
        a.label('bad')
        a.mov_rr('R14', 'R12')
        a.movb_rm('RL4', 0xE1D0); a.movbz('R12', 'RL4')
        a.mov_ri('R13', 0x12)
        a.calls(*NEG_RESPONSE)
        a.rets()
        code = a.done()
        list_at = (code_at + len(code) + 1) & ~1
    table = bytearray(orig_table)
    struct.pack_into('<HH', table, 0, code_at & 0xFFFF, seg)          # entry 0 -> our dispatcher (offset, segment)
    blob = bytes(table) + code + bytes(list_at - code_at - len(code)) + bytes(2 + MAX_ENTRIES * 6)
    return blob, t_addr, code_at, list_at


def pointer_bytes(table_addr, sid_table_ptr=POINTERS_360101[4:]):
    """new 0xE228..0xE22F: function table (offset & 0x3FFF, page), SID table unchanged"""
    return struct.pack('<HH', table_addr & 0x3FFF, table_addr >> 14) + bytes(sid_table_ptr)


# 360101 stock function table (bin 0x1AD3E, 38 x offset/segment). Identical in the car's tune (Brandon v5 cs);
# install checks it on the ECU (read back with our own 0xBC) and undoes the redirect if it differs.
TABLE_360101 = bytes.fromhex(
    '663b00000a320000663200 00ac3200001aa58300b23600001c9b83003ca883001ea883001e3800000acc8300d4cc8300'
    '7ecc8300663b0000663b00001c3b0000c89b83009cb4830072bb8300fcb5830058b5830064bc830078bf830016d28300'
    '0ccd830096d183001acf8300aa668400e46684001a6784005a678400206884003c6884007c688400b46884007a698400'
    '663b0000da698400'.replace(' ', ''))
DEFAULT_AT = 0x385000      # outside the firmware's RAM: 360101 init clears/uses 0x380000-0x384FFF only (fast-core boot with a
                           # marker fill, 2026-11-27); on the car 0x385000-0x387FFF keeps its power-on noise in every state
FREE_LO, FREE_HI = 0x385000, 0x388000
