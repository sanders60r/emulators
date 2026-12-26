"""On-chip CAN for the virtual car, polled once per bench chunk. The C167CS has two modules:
CAN1 at 0xEF00 (50GPHJ: the ECM's transmit frames) and CAN2 at 0xEE00 (its receive frames).

The C core gives the message control registers (MCR) their 2-bit field semantics; this
module does what the CAN controller itself does on the bus:
  TX: an object with MSGVAL and TXRQ set is sent: TXRQ and NEWDAT cleared, INTPND set when
      TXIE is on, CSR TXOK set. The frame is logged (id, data, time).
  RX: frames queued with send() are delivered into the matching valid receive object:
      data copied, NEWDAT set (MSGLST if it was still set), INTPND when RXIE, CSR RXOK.
CAN interrupts (XP0IC 0xF186) are raised when the firmware has enabled them (CSR.IE)."""
import ctypes
SET, RESET = 2, 1
MODULES = ((0xEF00, 0xF186), (0xEE00, 0xF18E))     # (register base, XPnIC)


class CanBus:
    def __init__(self, e, log_tx=True):
        self.e = e; self.rxq = []; self.tx = []; self.log_tx = log_tx; self.sent = {}
    r8 = lambda self, a: self.e.cpu.phys_read8(a)
    def w8(self, a, v): self.e.cpu.iram[a] = v & 0xFF        # direct: no field semantics

    def field(self, b, k):      # k = 0 INTPND, 1 RXIE, 2 TXIE, 3 MSGVAL, 4 NEWDAT, 5 MSGLST/CPUUPD, 6 TXRQ, 7 RMTPND
        return (self.r8(b + (k >> 2)) >> (2 * (k & 3))) & 3
    def setf(self, b, k, v):
        a = b + (k >> 2); sh = 2 * (k & 3)
        self.w8(a, (self.r8(a) & ~(3 << sh)) | (v << sh))

    def obj_id(self, b):
        u0, u1, l0, l1, cfg = (self.r8(b + i) for i in (2, 3, 4, 5, 6))
        if cfg & 4: return (u0 << 21) | (u1 << 13) | (l0 << 5) | (l1 >> 3), True
        return (u0 << 3) | (u1 >> 5), False

    def send(self, ident, data, xtd=True):
        self.rxq.append((ident, bytes(data), xtd))

    def _irq(self, mod, intid):
        base, ic = mod
        if self.r8(base) & 2:                     # CSR.IE
            self.w8(base + 2, intid)
            self.e.cpu._w16i(ic, self.e.cpu._r16i(ic) | 0x80)

    def step(self):
        for mod in MODULES:
            if not self.r8(mod[0]) & 1: self._tx(mod)      # CSR.INIT clear: on the bus
        while self.rxq:
            ident, data, xtd = self.rxq.pop(0)
            for mod in MODULES:
                if not self.r8(mod[0]) & 1 and self._rx(mod, ident, data, xtd): break

    def _tx(self, mod):
        e = self.e; CSR = mod[0]
        # Fast path: one read of the module's 256 register bytes; only objects with MSGVAL set
        # (byte 0 bits 6-7 = SET), DIR = transmit and TXRQ set (byte 1 bits 4-5) go the slow way.
        blk = ctypes.string_at(ctypes.addressof(e.cpu.iram) + CSR, 256)
        for n in range(1, 16):
            b = CSR + 16 * n; o = 16 * n
            if (blk[o] >> 6) != SET or not blk[o + 6] & 8 or ((blk[o + 1] >> 4) & 3) != SET: continue
            if self.field(b, 3) != SET: continue
            cfg = self.r8(b + 6)
            if cfg & 8 and self.field(b, 6) == SET:          # transmit
                ident, xtd = self.obj_id(b)
                data = bytes(self.r8(b + 7 + i) for i in range(min(8, cfg >> 4)))
                self.setf(b, 6, RESET); self.setf(b, 4, RESET)
                if self.field(b, 2) == SET: self.setf(b, 0, SET); self._irq(mod, n + 2)
                self.w8(CSR + 1, (self.r8(CSR + 1) & ~7) | 0x08)
                self.sent[ident] = data
                if self.log_tx: self.tx.append((e.states, ident, data))

    def _rx(self, mod, ident, data, xtd):
        CSR = mod[0]
        for n in range(1, 16):
            b = CSR + 16 * n
            cfg = self.r8(b + 6)
            if self.field(b, 3) != SET or cfg & 8: continue
            oid, oxtd = self.obj_id(b)
            if oxtd != xtd or oid != ident: continue
            for i, v in enumerate(data[:8]): self.w8(b + 7 + i, v)
            self.w8(b + 6, (cfg & 0x0F) | (len(data) << 4))
            if self.field(b, 4) == SET: self.setf(b, 5, SET)     # MSGLST
            self.setf(b, 4, SET)
            if self.field(b, 1) == SET: self.setf(b, 0, SET); self._irq(mod, n + 2 if n < 15 else 2)
            self.w8(CSR + 1, (self.r8(CSR + 1) & ~7) | 0x10)
            return True
        return False

    def objects(self):
        """[(module base, object number, id, 'TX'/'RX', MCR)] of the valid message objects."""
        out = []
        for base, _ in MODULES:
            for n in range(1, 16):
                b = base + 16 * n
                if self.field(b, 3) != SET: continue
                ident, xtd = self.obj_id(b)
                out.append((base, n, ident, 'TX' if self.r8(b + 6) & 8 else 'RX', self.r8(b) | self.r8(b + 1) << 8))
        return out
