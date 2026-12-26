"""The emulated 3X25T00 (P2 ME9, V70 2.5T) as a UDS server on CAN C, 0x7E0 -> 0x7E8, with
ISO 15765-2 framing done here, so a tester can send and receive whole UDS messages.

  bench = UdsBench(path)          boots the image (key on, engine stopped) for warmup seconds
  bench.request(b'\\x22\\xF3\\x00')  -> the answer bytes (None: no answer); the CPU runs while waiting
  python udsbench.py serve [port [rpm]]  a TCP server: 4-byte big-endian length + UDS message, both ways
                                   (length 0 = no answer within the time limit). Used by Antler's
                                   UDS logger harness (Antler\\tests\\uds_logger_cli.cpp).
  python udsbench.py probe         the session / security / limit checks in ME9_CAN.md

Requests go to 0x7E0 as a real tester sends them: single frame, or first frame + consecutive
frames after the ECU's flow control. Answers are reassembled from 0x7E8 (flow control 30 00 00).
"""
import os
import socket
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boot, me9hw, engine, enginerun, toucan

ARCHIVE = r'D:\Foundation\ECU_File_Archive\Flash Bins\ME9\S27438 - 3X25T00'
IMAGE = os.path.join(ARCHIVE, '0261209108_xRom v70.bin')
REQ, RESP = 0x7E0, 0x7E8


class UdsBench:
    def __init__(self, path=IMAGE, warmup=2.0, rpm=0):
        self.cpu, self.regs, self.b, self.hw = boot.build(path, core='c')
        engine.Qadc(self.regs, enginerun.IDLE_VOLTS); engine.Mios(self.cpu, self.regs)
        self.eng = engine.CrankModel(self.cpu, self.regs, self.hw, rpm=0)
        self.bus = toucan.CanBus(self.cpu, self.regs, self.hw); self.eng.ticks.append(self.bus.step)
        self.rx = []
        self.bus.m['C'].on_tx.append(lambda m, i, e, d: self.rx.append((i, bytes(d))))
        self.bus.m['C'].on_tx.append(self._first_frame)
        self.snap_blocks = None          # [(address, size)]: RAM to copy when an answer starts
        self.snap = None
        self.run(0.05)
        if rpm:                          # engine turning: immobiliser held as coded off
            flash = open(path, 'rb').read(); im = enginerun.find_immo(flash)
            if im is not None:
                self.eng.overrides.append(((self.cpu.r[13] + im) & 0xFFFFFFFF, 1, 6))
            self.eng.set_rpm(rpm)
        self.run(warmup)

    def _first_frame(self, m, i, e, d):
        if i == RESP and self.snap_blocks is not None and self.snap is None and d[0] >> 4 in (0, 1):
            self.snap = [(a, bytes(self.b.rd8(a + k) for k in range(n))) for a, n in self.snap_blocks]

    def run(self, seconds):
        self.cpu.run(max(1, int(me9hw.CPU_HZ * seconds)))

    @property
    def t(self):
        return self.cpu.icount / me9hw.CPU_HZ

    def _wait(self, timeout, step=0.001):
        """Next frame from the ECU on 0x7E8, or None after timeout seconds."""
        end = self.t + timeout
        while True:
            for k, (i, d) in enumerate(self.rx):
                if i == RESP:
                    del self.rx[:k + 1]; return d
            self.rx.clear()
            if self.t >= end: return None
            self.run(step)

    def send(self, msg, ident=REQ):
        c = self.bus.m['C']; n = len(msg); self.rx.clear()
        if n <= 7:
            c.inject(ident, bytes([n]) + msg + bytes(7 - n), False); return True
        c.inject(ident, bytes([0x10 | (n >> 8), n & 0xFF]) + msg[:6], False)
        fc = self._wait(0.2)
        if fc is None or fc[0] >> 4 != 3: return False
        st = fc[2] / 1000.0 if fc[2] <= 0x7F else 0.0001
        rest, sn = msg[6:], 1
        while rest:
            part = rest[:7]; rest = rest[7:]
            c.inject(ident, bytes([0x20 | sn]) + part + bytes(7 - len(part)), False)
            sn = (sn + 1) & 15
            self.run(st * 1.2 + 0.001)   # just over STmin: at exactly STmin the ECU's 10 ms
                                          # receive poll can miss a frame (one buffer)
        return True

    def receive(self, timeout=1.0):
        d = self._wait(timeout)
        if d is None: return None
        kind = d[0] >> 4
        if kind == 0: return d[1:1 + (d[0] & 15)]
        if kind != 1: return None
        n = ((d[0] & 15) << 8) | d[1]; out = bytearray(d[2:8])
        self.bus.m['C'].inject(REQ, bytes([0x30, 0, 0, 0, 0, 0, 0, 0]), False)
        while len(out) < n:
            d = self._wait(0.2)
            if d is None or d[0] >> 4 != 2: return None
            out += d[1:8]
        return bytes(out[:n])

    def request(self, msg, timeout=1.0):
        """Whole answer; 0x78 (response pending) is waited out like a tester does."""
        if not self.send(bytes(msg)): return None
        while True:
            r = self.receive(timeout)
            if r is not None and len(r) >= 3 and r[0] == 0x7F and r[2] == 0x78: continue
            return r


def serve(port=34600, path=IMAGE, rpm=0):
    """Besides UDS messages, three requests for a harness (length word only):
      0xFFFFFFFF + address (4) + size (2): RAM bytes now
      0xFFFFFFFE: the ECU's time, seconds as 8-byte double
      0xFFFFFFFD: the log kept for every 22 F3xx answered, one text line each:
                  "<ECU time> <same> <address>:<hex> ..." where the blocks are the defined ones,
                  copied from RAM when the ECU started sending its answer, and same is 1 when
                  the answer's data (identifier bytes taken out) equals those RAM bytes."""
    import json
    bench = UdsBench(path, rpm=rpm)
    defs = {}                          # did -> [(address, size)] as the tester defined them
    log = []
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port)); srv.listen(1)
    print('3X25T00 UDS bench on 127.0.0.1:%d (ECU time %.2f s)' % (port, bench.t), flush=True)
    while True:
        conn, _ = srv.accept()
        try:
            while True:
                h = _recvall(conn, 4)
                if h is None: break
                n, = struct.unpack('>I', h)
                if n == 0xFFFFFFFF:            # the harness asks for RAM: 4-byte address, 2-byte size
                    a, s = struct.unpack('>IH', _recvall(conn, 6))
                    data = bytes(bench.b.rd8(a + k) for k in range(s))
                    conn.sendall(struct.pack('>I', len(data)) + data); continue
                if n == 0xFFFFFFFE:
                    conn.sendall(struct.pack('>Id', 8, bench.t)); continue
                if n == 0xFFFFFFFD:
                    out = '\n'.join(log).encode(); log.clear()
                    conn.sendall(struct.pack('>I', len(out)) + out); continue
                msg = _recvall(conn, n)
                reads = None
                if msg[:1] == b'\x22' and len(msg) >= 3 and all(msg[k] in (0xF2, 0xF3) for k in range(1, len(msg), 2)):
                    reads = [(msg[k] << 8) | msg[k + 1] for k in range(1, len(msg) - 1, 2)]
                    bench.snap_blocks = [blk for d in reads for blk in defs.get(d, [])]; bench.snap = None
                r = bench.request(msg) or b''
                bench.snap_blocks = None
                if reads is not None and r[:1] == b'\x62':
                    snap = bench.snap or []
                    data, at = b'', 1
                    for d in reads:
                        n = sum(sz for _, sz in defs.get(d, []))
                        data += r[at + 2:at + 2 + n]; at += 2 + n
                    same = int(data == b''.join(v for _, v in snap) and at == len(r))
                    log.append('%.6f %d %s' % (bench.t, same, ' '.join('%X:%s' % (a, v.hex()) for a, v in snap)))
                if r[:2] == b'\x6C\x03' and len(msg) >= 4: defs.pop((msg[2] << 8) | msg[3], None)
                if r[:2] == b'\x6C\x02' and len(msg) >= 5 and msg[4] == 0x24:
                    d = (msg[2] << 8) | msg[3]
                    defs.setdefault(d, []).extend(struct.unpack_from('>IH', msg, k) for k in range(5, len(msg) - 5, 6))
                if r[:2] == b'\x50\x01': defs.clear()
                conn.sendall(struct.pack('>I', len(r)) + r)
        finally:
            conn.close()


def _recvall(conn, n):
    out = b''
    while len(out) < n:
        d = conn.recv(n - len(out))
        if not d: return None
        out += d
    return out


def probe():
    bench = UdsBench()
    h = lambda r: r.hex(' ') if r is not None else '-'
    def q(msg, note=''):
        r = bench.request(bytes(msg)); print('%-44s -> %s %s' % (bytes(msg).hex(' '), h(r)[:60], note)); return r
    print('# default session, no security access')
    q([0x22, 0xF1, 0x90])
    q([0x2C, 0x03, 0xF3, 0x00], 'clear, nothing defined')
    q([0x2C, 0x02, 0xF3, 0x00, 0x24, 0x00, 0x7F, 0xB0, 0x00, 0x00, 0x04])
    q([0x22, 0xF3, 0x00])
    q([0x23, 0x24, 0x00, 0x7F, 0xB0, 0x00, 0x00, 0x04])
    print('# extended session (10 03), no security access')
    q([0x10, 0x03])
    q([0x2C, 0x03, 0xF3, 0x00])
    q([0x2C, 0x02, 0xF3, 0x00, 0x24, 0x00, 0x7F, 0xB0, 0x00, 0x00, 0x04])
    q([0x22, 0xF3, 0x00])
    print('# limits')
    for did in (0xF301, 0xF310, 0xF3FF, 0xF200, 0xF400):
        q([0x2C, 0x02, did >> 8, did & 0xFF, 0x24, 0x00, 0x7F, 0xB0, 0x00, 0x00, 0x02])
    for n in (8, 16, 20, 30, 40, 60):
        msg = [0x2C, 0x02, 0xF3, 0x20, 0x24]
        for k in range(n): msg += [0x00, 0x7F, 0xB0, 2 * k, 0x00, 0x02]
        q([0x2C, 0x03, 0xF3, 0x20]); r = q(msg, '%d entries of 2 bytes' % n)
        r = bench.request(bytes([0x22, 0xF3, 0x20])); print('   22 F3 20 ->', len(r) if r else r, 'bytes')
    for size in (0x40, 0x80, 0xC0, 0xFC, 0x100, 0x200):
        q([0x2C, 0x03, 0xF3, 0x21]); q([0x2C, 0x02, 0xF3, 0x21, 0x24, 0x00, 0x7F, 0xB0, 0x00, size >> 8, size & 0xFF], 'one block of 0x%X' % size)
        r = bench.request(bytes([0x22, 0xF3, 0x21])); print('   22 F3 21 ->', len(r) if r else h(r), 'bytes')
    print('# session timeout: 6 s quiet, then 22 F3 00')
    bench.run(6.0); q([0x22, 0xF3, 0x00])


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'serve':
        rpm = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 34600, rpm=rpm)
    elif cmd == 'probe': probe()
    else: sys.exit(__doc__)
