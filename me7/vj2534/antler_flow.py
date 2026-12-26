"""Self-test of the virtual J2534 device: loads the driver (libme7emu_j2534.so / .dll) with ctypes
and makes the same PassThru calls Antler makes for a P2 ME7 flash, in the same order and with the
same batching (Common/src/Util.cpp openChannel, D2ProtocolCommonSteps.cpp). The device runs in
this process (server.Device on a thread), so the result can be checked inside the emulated ECU.

    python vj2534/antler_flow.py NEW.bin [--from RUNNING.bin] [--driver path] [--read-only]

On Windows the driver is 32-bit, so this needs a 32-bit Python there; the real test on Windows is
Antler itself. On Linux build the driver with:  gcc -O2 -shared -fPIC -o vj2534/libme7emu_j2534.so vj2534/me7emu_j2534.c
"""
import os, sys, time, ctypes, threading, socket, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import server
from server import catalog, Car

CAN, CAN_XON_XOFF, CAN_29BIT_ID, PHYSICAL_CHANNEL = 5, 0x10000001, 0x100, 0x20000000
PASS_FILTER, SET_CONFIG, CLEAR_RX = 1, 2, 8
DATA_RATE, LOOPBACK, BIT_SAMPLE_POINT = 1, 3, 0x17
D2_ID, ECM = 0x000FFFFE, 0x7A


class MSG(ctypes.Structure):
    _fields_ = [('ProtocolID', ctypes.c_ulong), ('RxStatus', ctypes.c_ulong), ('TxFlags', ctypes.c_ulong),
                ('Timestamp', ctypes.c_ulong), ('DataSize', ctypes.c_ulong), ('ExtraDataIndex', ctypes.c_ulong),
                ('Data', ctypes.c_ubyte * 4128)]
class SCONFIG(ctypes.Structure):
    _fields_ = [('Parameter', ctypes.c_ulong), ('Value', ctypes.c_ulong)]
class SCONFIG_LIST(ctypes.Structure):
    _fields_ = [('NumOfParams', ctypes.c_ulong), ('ConfigPtr', ctypes.POINTER(SCONFIG))]


def msg(data, proto=CAN, flags=CAN_29BIT_ID):
    m = MSG(); m.ProtocolID = proto; m.TxFlags = flags; m.DataSize = len(data)
    for i, v in enumerate(data): m.Data[i] = v
    return m


class J2534:
    def __init__(self, path):
        self.L = (ctypes.WinDLL if os.name == 'nt' else ctypes.CDLL)(path)
        self.dev = ctypes.c_ulong(); self.err = ctypes.create_string_buffer(512)
    def chk(self, rc, what):
        if rc:
            self.L.PassThruGetLastError(self.err)
            raise RuntimeError('%s: rc %d (%s)' % (what, rc, self.err.value.decode()))
    def open(self): self.chk(self.L.PassThruOpen(None, ctypes.byref(self.dev)), 'PassThruOpen')
    def close(self): self.L.PassThruClose(self.dev)


class Channel:
    """Antler's J2534Channel + J2534ChannelAdapter for a raw CAN channel."""
    def __init__(self, j, proto, flags, baud, txflags):
        self.j, self.L = j, j.L; self.proto, self.txflags = proto, txflags
        self.id = ctypes.c_ulong()
        j.chk(self.L.PassThruConnect(j.dev, proto, flags, baud, ctypes.byref(self.id)), 'PassThruConnect')
        cfg = (SCONFIG * 3)((DATA_RATE, baud), (LOOPBACK, 0), (BIT_SAMPLE_POINT, 80 if baud == 500000 else 68))
        lst = SCONFIG_LIST(3, cfg)
        j.chk(self.L.PassThruIoctl(self.id, SET_CONFIG, ctypes.byref(lst), None), 'SET_CONFIG')
        for pat in ([0, 0, 0, 1], [0x18, 0xDA, 0, 0]):
            m = msg(pat, proto, txflags); fid = ctypes.c_ulong()
            j.chk(self.L.PassThruStartMsgFilter(self.id, PASS_FILTER, ctypes.byref(m), ctypes.byref(m), None,
                                                ctypes.byref(fid)), 'StartMsgFilter')
    def frame(self, ident, data):
        d = list(ident.to_bytes(4, 'big')) + list(data) + [0] * (8 - len(data))
        return msg(d, self.proto, self.txflags | CAN_29BIT_ID)
    def send(self, frames, timeout=0):
        arr = (MSG * len(frames))(*frames); n = ctypes.c_ulong(len(frames))
        return self.L.PassThruWriteMsgs(self.id, arr, ctypes.byref(n), timeout) == 0
    def receive(self, timeout):
        m = (MSG * 1)(); n = ctypes.c_ulong(1)
        rc = self.L.PassThruReadMsgs(self.id, m, ctypes.byref(n), timeout)
        if rc or n.value == 0: return None
        return bytes(m[0].Data[:m[0].DataSize])
    def clear_rx(self): self.L.PassThruIoctl(self.id, CLEAR_RX, None, None)
    def periodic(self, frame, ms):
        pid = ctypes.c_ulong()
        self.j.chk(self.L.PassThruStartPeriodicMsg(self.id, ctypes.byref(frame), ctypes.byref(pid), ms), 'StartPeriodicMsg')
        return pid
    def stop_periodic(self, pid): self.L.PassThruStopPeriodicMsg(self.id, pid)


def d2_checksum(data):
    s = sum(data)
    while s >> 8: s = ((s >> 24) & 0xFF) + ((s >> 16) & 0xFF) + ((s >> 8) & 0xFF) + (s & 0xFF)
    return s


class AntlerD2:
    """D2ProtocolCommonSteps, call for call."""
    def __init__(self, ch, log): self.ch, self.log = ch, log
    def boot(self, data): return self.ch.frame(D2_ID, [ECM] + list(data))
    def check(self, frame, checks, count=1):
        if not self.ch.send([frame]): raise RuntimeError('write msgs error')
        for _ in range(count):
            r = self.ch.receive(10000)
            if r is None: continue
            for c in checks:
                if len(r) >= 5 + len(c) and list(r[5:5 + len(c)]) == list(c): return True
        return False
    def move_to(self, addr):
        a = list(addr.to_bytes(4, 'big'))
        for _ in range(3):
            if self.check(self.boot([0x9C] + a), [[0x9C] + a]): return
            time.sleep(1)
        raise RuntimeError("CM didn't response with correct answer (9C %08X)" % addr)
    def checksum(self, end, want):
        self.ch.clear_rx()
        if not self.ch.send([self.boot([0xB4] + list(end.to_bytes(4, 'big')))]): raise RuntimeError('write msgs error')
        dl = time.time() + 30
        while time.time() < dl:
            r = self.ch.receive(1000)
            if r is not None and len(r) >= 7 and r[5] == 0xB1: return r[6] == want
        return False
    def fall_asleep(self):
        pid = self.ch.periodic(self.ch.frame(D2_ID, [0xFF, 0x86]), 5); time.sleep(2); self.ch.stop_periodic(pid)
    def start_pbl(self):
        if not self.check(self.boot([0xC0]), [[0xC6]]): raise RuntimeError("Can't start PBL")
    def transfer(self, data, addr, progress=None):
        frames = [self.boot([0xA8 + len(data[i:i + 6])] + list(data[i:i + 6])) for i in range(0, len(data), 6)]
        self.move_to(addr)
        for k in range(0, len(frames), 5):
            self.ch.clear_rx()
            if not self.ch.send(frames[k:k + 5], 50000): raise RuntimeError('write msgs error')
            if progress and k % 5000 == 0: progress(min(len(data), 6 * (k + 5)), len(data))
        self.move_to(addr)
        if not self.checksum(addr + len(data), d2_checksum(data)): raise RuntimeError('Failed. Checksums are not equal.')
    def start_routine(self, addr):
        self.move_to(addr)
        if not self.check(self.boot([0xA0]), [[0xA0]]): raise RuntimeError("Can't start routine")
    def erase(self, addr):
        self.move_to(addr)
        if not self.check(self.boot([0xF8]), [[0xF9, 0], [0xF9, 2]], 30): raise RuntimeError("Can't erase memory")
    def wake_up(self): self.ch.send([self.ch.frame(D2_ID, [0xFF, 0xC8])])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('bin'); ap.add_argument('--from', dest='running')
    ap.add_argument('--driver', default=os.path.join(HERE, 'me7emu_j2534.dll' if os.name == 'nt' else 'libme7emu_j2534.so'))
    ap.add_argument('--port', type=int, default=34599)
    a = ap.parse_args()
    new = open(a.bin, 'rb').read()
    running = open(a.running or catalog.B('50GPHJ'), 'rb').read()
    sbl = open(os.path.join(os.path.dirname(HERE), 'car', 'p2_me7_sbl.bin'), 'rb').read()
    os.environ['ME7EMU_PORT'] = str(a.port)

    c = Car(running); c.e.flash_commands(True); c.run(40_000_000)
    lines = []
    dev = server.Device(c, log=lambda s: lines.append(s)); dev.name = 'test'
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', a.port)); srv.listen(1)
    def accept():
        while True:
            conn, _ = srv.accept(); threading.Thread(target=server.serve_client, args=(dev, conn), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    stop = [False]
    th = threading.Thread(target=dev.loop, kwargs=dict(stop=lambda: stop[0]), daemon=True); th.start()

    rep = []; t00 = time.time()
    def step(name, fn):
        t = time.time()
        try: fn(); r = 'OK'
        except Exception as ex: r = 'FAIL: %s' % ex
        rep.append((name, r, time.time() - t)); print('%-34s %-40s %6.1f s' % (name, r, time.time() - t), flush=True)
        return r == 'OK'

    j = J2534(a.driver); j.open()
    hs = Channel(j, CAN, CAN_29BIT_ID, 500000, CAN_29BIT_ID)
    ls = Channel(j, CAN_XON_XOFF, CAN_29BIT_ID | PHYSICAL_CHANNEL, 125000, CAN_29BIT_ID)   # body bus: silent
    d2 = AntlerD2(hs, print)
    ok = (step('fall asleep (periodic FF 86)', d2.fall_asleep) and
          step('start PBL (C0 -> C6)', d2.start_pbl) and
          step('load SBL (%d bytes, batches of 5)' % len(sbl), lambda: d2.transfer(sbl, 0x31C000)) and
          step('start SBL (A0)', lambda: d2.start_routine(0x31C000)) and
          step('erase 0x8000 (F8 -> F9)', lambda: d2.erase(0x8000)))
    for lo, hi in ((0x8000, 0xE000), (0x10000, len(new))):
        ok = ok and step('write 0x%06X-0x%06X' % (lo, hi - 1),
                         lambda lo=lo, hi=hi: d2.transfer(new[lo:hi], lo, lambda d, n: print('   %d / %d' % (d, n), flush=True)))
    if ok:
        f0 = dev.ids[0x0062401E]; step('wake up (FF C8)', d2.wake_up); time.sleep(2.5)
        img = c.e.flash_image()[:len(new)]
        bad = sum(1 for lo, hi in ((0x8000, 0xE000), (0x10000, len(new))) for k in range(lo, hi) if img[k] != new[k])
        app = dev.ids[0x0062401E] - f0
        print('flash = file: %s; ECU pc %05X; application frames 0x0062401E since wake-up: %d' % (
            'yes' if not bad else '%d bytes differ' % bad, c.e.cpu.code_phys(), app))
    print('silent body-bus channel received: %r' % ls.receive(0))
    j.close(); stop[0] = True
    print('total %.0f s; device log:' % (time.time() - t00)); [print('  ' + s) for s in lines[-12:]]


if __name__ == '__main__':
    main()
