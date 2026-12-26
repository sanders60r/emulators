"""Shared: boot a Denso image in the C core and talk ISO-TP to it, with optional access trace."""
import sys, collections
sys.path.insert(0, 'D:/Foundation/emulators/denso')
import sh7058, sh2fast, periph
IMG = {'v8': (r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/V_D8N44AU_41_BH10/BH10_001_07w33_US_BASE_RC6/64F7058 Flash Bench.bin', []),
       'b1': (r'D:/Foundation/emulators/denso/images/1B10_plain.bin', ['--pin', 'PF15=1', '--pin-at', 'PA13=1@1500000']),   # denso/convert_1b10.py
       'si6': (r'D:/Foundation/ECU_File_Archive/Flash Bins/Denso/V_E6T30_50_1E10/SI6T_1E10_034_10w48_EU_AUT/backup.bin', ['--pin', 'PF15=1', '--pin-at', 'PA13=1@1500000'])}
class Ecu:
    def __init__(self, which, extra=(), func=False):
        path, a = IMG[which]
        self.board = sh7058.parse_board(['x'] + a + list(extra))
        self.bus = sh7058.Bus(open(path, 'rb').read(), self.board)
        self.cpu = sh2fast.CSH2(self.bus, hw=True); self.bus.cpu = self.cpu; self.bus.poll_break = False; self.cpu.reset()
        self.pclk = sh7058.TICK * periph.PCLK // periph.ICLK
        if which == 'v8': self.req = (0, 0x18DB33F1 if func else 0x18DA10F1, 1); self.phys = (0, 0x18DA10F1, 1); self.rsp = {0x18DAF110}
        else: self.req = (1, 0x7DF if func else 0x7E0, 0); self.phys = (1, 0x7E0, 0); self.rsp = {0x7E8}
        self.flash = self.bus.flash
    def run_ms(self, ms):
        k = max(1, int(ms * 80_000 / sh7058.TICK))
        while k:
            s = min(k, 16384); k -= s; self.cpu.run_sys(s, sh7058.TICK, self.pclk)
    def drain(self):
        out = []
        for ch in range(2):
            while True:
                f = self.cpu.can_pop(ch)
                if f is None: break
                if f[0] in self.rsp: out.append(f)
        return out
    def ram(self, a, n=4):
        o = a - 0xFFFF0000; return bytes(self.bus.ram[o:o + n])
    def put(self, a, n, v, flt=False):
        import struct
        b = struct.pack('>f', v) if flt else (int(v) & ((1 << 8 * n) - 1)).to_bytes(n, 'big')
        o = a - 0xFFFF0000; self.bus.ram[o:o + n] = b
    def ask(self, t, phys=False, step=1, hold=()):
        rq = self.phys if phys else self.req
        for h in hold: self.put(*h)
        t = bytes([len(t)]) + bytes(t)
        self.cpu.can_push(rq[0], rq[1], rq[2], t.ljust(8, b'\x00'))
        total = None; data = b''
        for _ in range(int(300 / step)):
            if hold:
                for _ in range(int(step * 10)):
                    self.run_ms(0.1)
                    for h in hold: self.put(*h)
            else: self.run_ms(step)
            for f in self.drain():
                d = f[2]
                if not d: continue
                k = d[0] >> 4
                if k == 0:
                    data = d[1:1 + (d[0] & 15)]
                    if not (len(data) >= 3 and data[0] == 0x7F and data[2] == 0x78): total = len(data)
                elif k == 1:
                    total = ((d[0] & 15) << 8) | d[1]; data = d[2:]
                    self.cpu.can_push(self.phys[0], self.phys[1], self.phys[2], bytes.fromhex('3000000000000000'))
                elif k == 2: data += d[1:]
            if total is not None and len(data) >= total: return data[:total]
        return None
