"""ramhandler2: the Flash Suite RAM handler (ramhandler.py, 360101) plus Antler's 0xBD fast read.

0xBD read any memory, sent at line speed   BD a2 a1 a0 n  ->  FD data...   (n 1..0xFE)
  Same data as 0xBC, but the handler sends the whole KWP frame itself and returns length 0, so the firmware sends
  nothing. The firmware's own sender waits for the echo of every byte before the next one (receive handler 0x29A6,
  collision check), which caps answers at about 4 KB/s at any speed. Here: the response is built in the firmware's
  buffer (0xE0A8), framed with the firmware's own header builder ([E1BA]) and the KWP byte-sum checksum, then sent
  by polling S0TIR with the ASC0 transmit interrupt and the receiver off (so the firmware never sees the echo),
  every wait bounded. The UART is put back as found (S0TIC / S0RIC enable bits, REN, error flags cleared).
"""
import struct, sys
sys.path.insert(0, '/home/claude/fastread')
from ramhandler_orig import TABLE_ENTRIES, MAX_ENTRIES, NEG_RESPONSE, SID_DEFINE, SID_READLIST, SID_READANY, TABLE_360101
from asmext import Asm2

SID_READFAST = 0xBD
FAST_MAX = 0xFB          # frame <= 255 bytes: PEC count <= 254 (COUNT 0xFF would mean "no count, run on")
FAST_TICKS = 200         # calls to wait for the frame before finishing anyway
S0TIC, S0RIC, S0CON, S0TBUF = 0xFF6C, 0xFF6E, 0xFFB0, 0xFEB0


def build(at, orig_table):
    assert at % 2 == 0 and 0x380000 <= at and at + 0x400 <= 0x388000
    assert len(orig_table) == TABLE_ENTRIES * 4
    seg = at >> 16
    code_at = at + TABLE_ENTRIES * 4
    o0, s0 = struct.unpack_from('<HH', orig_table, 0)
    list_at = code_at + 0x300
    state_at = list_at + 2 + MAX_ENTRIES * 6
    for _ in range(2):
        a = Asm2(code_at)
        L = list_at & 0xFFFF
        # ---- dispatcher (entry 0)
        a.label('disp')
        a.movb_rm('RL4', 0xE1D0)
        a.cmpb_ri('RL4', SID_READLIST); a.jmpr('Z', 'rd')
        a.cmpb_ri('RL4', SID_DEFINE); a.jmpr('Z', 'def')
        a.cmpb_ri('RL4', SID_READANY); a.jmpr('Z', 'any')
        a.cmpb_ri('RL4', SID_READFAST); a.jmpa('Z', 'fast')
        a.jmps(s0, o0)
        # ---- BB (unchanged)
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
        # ---- BA (unchanged)
        a.label('def')
        a.mov_rm('R4', 0xE1CE)
        a.movb_ld_off('RL5', 'R4', 1); a.movbz('R11', 'RL5')
        a.cmp_ri('R11', MAX_ENTRIES); a.jmpr('UGT', 'bad')
        a.mov_rr('R2', 'R11'); a.add_rr('R2', 'R2'); a.add_rr('R2', 'R2'); a.add_ri3('R2', 2)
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
        # ---- BC (unchanged)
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
        # ---- negative response 0x12 (unchanged)
        a.label('bad')
        a.mov_rr('R14', 'R12')
        a.movb_rm('RL4', 0xE1D0); a.movbz('R12', 'RL4')
        a.mov_ri('R13', 0x12)
        a.calls(*NEG_RESPONSE)
        a.rets()
        # ---- BD: read any memory, sent at line speed by PEC channel 7, without blocking.
        # The firmware's KWP state machine runs in its fastest task; holding it for more than ~2 ms makes the
        # watchdog routine (0x223B6) see a task overrun and reset the ECU (reason 2). So the first call only starts
        # the frame: receiver off, PEC 7 on the transmit interrupt (ILVL 15 / GLVL 3, free on 360101) moves bytes
        # 2..N to S0TBUF, E074 bit 4 set so the interrupt after the last byte takes the harmless exit of the
        # firmware's own S0TINT routine (0x823B76: bit 4 set -> clear it, RETI). It returns 0: the state machine
        # stays in 0x26 and calls again next tick. Those calls return 0 until bit 4 is clear (frame out), then put
        # ASC0 back and end the transaction the firmware's way (0x2FE6, receive PEC 6 into 0xE0A4, state 0x22).
        ST = state_at & 0xFFFF                                   # state: busy, ticks, saved S0TIC (segment `seg`)
        a.label('fast')
        a.mov_ri('R10', ST); a.exts_i(seg, 1); a.mov_ld_inc('R4', 'R10')
        a.cmp_ri3('R4', 0); a.jmpa('NZ', 'fast_poll')
        a.movb_rm('RL3', 0xE1CA); a.cmpb_ri('RL3', 5); a.jmpa('NZ', 'bad')
        a.mov_rm('R4', 0xE1CE)
        a.movb_ld_off('RL5', 'R4', 1); a.movbz('R5', 'RL5')
        a.movb_ld_off('RH1', 'R4', 2); a.movb_ld_off('RL1', 'R4', 3)
        a.movb_ld_off('RL3', 'R4', 4); a.movbz('R3', 'RL3')
        a.cmp_ri3('R3', 0); a.jmpa('Z', 'bad')
        a.cmp_ri('R3', FAST_MAX); a.jmpa('UGT', 'bad')
        a.push('R6'); a.push('R7'); a.push('R8'); a.push('R9')
        a.mov_rr('R9', 'R12')
        a.mov_rr('R13', 'R12')
        a.movb_ri('RL4', SID_READFAST + 0x40); a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1)
        a.mov_rr('R6', 'R3'); a.add_ri3('R6', 1)
        a.label('fast_byte')
        a.exts_r('R5', 1); a.movb_ld_inc('RL4', 'R1')
        a.movb_ind_st('R13', 'RL4'); a.add_ri3('R13', 1)
        a.sub_ri3('R3', 1); a.jmpr('NZ', 'fast_byte')
        a.mov_rr('R12', 'R6')
        a.mov_rm('R4', 0xE1BA); a.mov_rm('R5', 0xE1BC); a.calls(0, 0x1342)     # header (firmware's builder)
        a.movbz('R4', 'RL4')
        a.mov_rr('R7', 'R9'); a.b(0x20, 0x74)                   # R7 = frame start
        a.mov_rr('R8', 'R4'); a.add_rr('R8', 'R6')
        a.mov_rr('R10', 'R7'); a.mov_rr('R11', 'R8'); a.movb_ri('RL4', 0)
        a.label('cs')
        a.movb_ld_inc('RL5', 'R10'); a.b(0x01, 0x8A)
        a.sub_ri3('R11', 1); a.jmpr('NZ', 'cs')
        a.movb_ind_st('R10', 'RL4'); a.add_ri3('R8', 1)        # R8 = frame length (<= 256)
        a.bclr(S0CON, 4)                                        # receiver off: the echo is not taken as a request
        a.mov_rm('R12', 0xE1C6); a.b(0xC2, 0xFD); a.w(0xE1C4); a.calls(0, 0x2FE6)   # session speed, as 0x2B32
        a.mov_rm('R4', S0TIC); a.mov_ri('R10', ST + 4); a.exts_i(seg, 1); a.mov_st('R10', 'R4')   # save S0TIC
        a.mov_rr('R4', 'R7'); a.add_ri3('R4', 1); a.mov_mr(0xFCFC, 'R4')         # SRCP7 = frame + 1
        a.mov_ri('R4', S0TBUF); a.mov_mr(0xFCFE, 'R4')                           # DSTP7 = S0TBUF
        a.mov_rr('R4', 'R8'); a.sub_ri3('R4', 1); a.b(0x76, 0xF4); a.w(0x0500)   # OR R4,#0500: byte, source ++
        a.mov_mr(0xFECE, 'R4')                                                   # PECC7 = count
        a.mov_ri('R4', 0x0010); a.b(0x74, 0xF4); a.w(0xE074)                     # OR [E074], R4: bit 4
        a.bclr(S0TIC, 7)
        a.mov_ri('R4', 0x007F); a.mov_mr(S0TIC, 'R4')           # IE, ILVL 15, GLVL 3 -> PEC channel 7
        a.movb_ind_ld('RL4', 'R7'); a.movbz('R4', 'RL4'); a.mov_mr(S0TBUF, 'R4')  # first byte; PEC does the rest
        a.mov_ri('R10', ST); a.mov_ri('R4', 1); a.mov_ri('R5', 0)
        a.exts_i(seg, 2); a.mov_st_off('R10', 0, 'R4'); a.mov_st_off('R10', 2, 'R5')   # busy = 1, ticks = 0
        a.pop('R9'); a.pop('R8'); a.pop('R7'); a.pop('R6')
        a.movb_ri('RL4', 0); a.rets()
        # ---- later calls: still sending, or finish
        a.label('fast_poll')
        # The frame is out when S0TIE is off again: PEC 7 ends with two transmit interrupts on the C167 (UM table
        # 5-5: COUNT 01->00 leaves the request set, then the last byte's own). The first takes the bit-4 exit of
        # 0x823B76; the second runs its other branch, which clears S0TIE (and re-arms receive for the 9-bit mode,
        # which fast_done puts back to the KWP set-up).
        a.jb(S0TIC, 6, 'fast_wait')
        a.jmpa('UC', 'fast_done')
        a.label('fast_wait')
        a.mov_ri('R10', ST + 2); a.exts_i(seg, 1); a.mov_ld_inc('R4', 'R10')
        a.add_ri3('R4', 1); a.mov_ri('R10', ST + 2); a.exts_i(seg, 1); a.mov_st('R10', 'R4')
        a.cmp_ri('R4', FAST_TICKS); a.jmpa('UGE', 'fast_done')   # stuck: finish anyway
        a.movb_ri('RL4', 0); a.rets()
        a.label('fast_done')
        a.mov_ri('R4', 0); a.mov_mr(0xFECE, 'R4')               # PEC 7 off
        a.mov_ri('R10', ST + 4); a.exts_i(seg, 1); a.mov_ld_inc('R4', 'R10')
        a.and_ri('R4', 0xFF7F); a.mov_mr(S0TIC, 'R4')           # S0TIC as found (request flag clear)
        a.mov_ri('R4', 0xFFEF); a.b(0x64, 0xF4); a.w(0xE074)   # bit 4 off (if forced)
        a.bclr(S0RIC, 7)
        a.bclr(S0CON, 8); a.bclr(S0CON, 9); a.bclr(S0CON, 10)
        a.mov_rm('R12', 0xE1C6); a.b(0xC2, 0xFD); a.w(0xE1C4); a.calls(0, 0x2FE6)
        a.bset(S0CON, 4)
        a.mov_ri('R4', 0xFFF7); a.b(0x64, 0xF4); a.w(0xE074)   # AND [E074], R4
        a.mov_ri('R4', 0xE0A4); a.mov_mr(0xFCFA, 'R4')          # receive PEC 6 into 0xE0A4
        a.b(0xE6, 0x66); a.w(0x03FF)                            # PECC6 = 3FF
        a.b(0xF6, 0x8E); a.w(0xE090)                            # MOV [E090], ZEROS
        a.movb_ri('RL4', 0x22); a.movb_mr(0xE07C, 'RL4')        # state 0x22: waiting for a request
        a.mov_ri('R10', ST); a.mov_ri('R4', 0); a.exts_i(seg, 1); a.mov_st('R10', 'R4')   # busy = 0
        a.movb_ri('RL4', 0); a.rets()
        code = a.done()
        list_at = (code_at + len(code) + 1) & ~1
        state_at = list_at + 2 + MAX_ENTRIES * 6
    table = bytearray(orig_table)
    struct.pack_into('<HH', table, 0, code_at & 0xFFFF, seg)
    blob = bytes(table) + code + bytes(list_at - code_at - len(code)) + bytes(2 + MAX_ENTRIES * 6) + bytes(8)
    return blob, at, code_at, list_at, len(table) + len(code)


if __name__ == '__main__':
    import hashlib
    blob, t, c, l, n = build(0x385000, TABLE_360101)
    print(len(blob), hex(c), hex(l), hashlib.md5(blob).hexdigest())
    sys.path.insert(0, '/home/claude/emu')
    import c167dis
    rd8 = lambda x: blob[x - 0x385000] if 0 <= x - 0x385000 < len(blob) else 0
    print(c167dis.listing(rd8, 0x385098, 200))
