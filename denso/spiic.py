"""The peripheral IC on RSPI channel B of the 2 MB Denso ECUs (13A200, 3E10, 13T300), as far as the
program uses it. Opt-in: spiic.attach(car) (ecu2a.Ecu(..., plant=True) does it). Worked out from the
program's own driver (13A200: transfer 0x2FF28, device word 0x2B1EA, register access 0x26718 /
0x26720 / 0x26732, multiplexer select 0x2669A, multiplexed A/D read 0x2208C), not from a data sheet.

Frame (16 bits, one per chip select, answered in the same frame):
- sent: command byte, data byte. Command = register << 3 | read << 2 | parity << 1. The parity bit
  makes the command byte's bits 7-2 plus it odd (the program's writes and reads all follow it).
- answer: status byte 0xE8 | p << 1, then the data byte; p makes the data byte plus p odd. The
  program's check (0x26732): status & ~2 == 0xE8, and bit 1 == its own odd-parity table (0x31368)
  of the data byte. Anything else counts as a failed transfer. Writes are answered with the data
  written, reads with the register's contents.
- registers: what the program writes is kept and read back (it writes its set-up registers, then
  reads them back and writes again on a mismatch: registers 4, 5, 6, 7, 14 and others). Registers
  it only reads (status) answer 0: no fault reported.

Analog multiplexer: register 17 (command 0x8A) selects one of 8 inputs, k in both nibbles (the
program writes 0x00, 0x11 .. 0x77 in turn). The selected input drives the ECU's A/D input AN26
(the program reads AN26 after each select into its table at FFF86754 + 2 k on 13A200). The inputs
are given by the plant models through board.mux_in[k] (volts, or a function returning volts);
an input nobody gives reads 0 V. Inputs known so far (13A200 code):
- 4, 5: the A/F sensor's terminal voltages (read at 0x6FCEE / 0x6FD04, kept next to the program's
  own 2.6 V / 2.2 V values; the sensor-circuit monitor at 0x97E0E reports a circuit fault, P0131,
  outside 0.4 .. 4.7 V). Given by afsensor.py.
- 0, 1: read at 0x8D07E / 0x8D0B6 (FFF8BDAC / FFF8BDB4), used by the heater monitor; not given yet.
- 2, 3, 6, 7: not read while the engine runs.
"""

AN_MUX = 26
MUX_REG = 17


def odd_par(x):
    """the parity bit that makes the bits of x plus it odd"""
    return 1 - (bin(x).count('1') & 1)


class RSPIB_IC:
    def __init__(self, board):
        self.board = board; self.reg = {}; self.sel = None
        self.frames = 0; self.bad_cmd = 0; self.reads = {}
        if not hasattr(board, 'mux_in'): board.mux_in = {}

    def mux_volts(self, k):
        v = self.board.mux_in.get(k, 0.0)
        return v() if callable(v) else v

    def drive_mux(self):
        """the selected input on AN26 (12-bit counts, 5 V full scale)"""
        if self.sel is None: return
        v = max(0.0, min(5.0, self.mux_volts(self.sel)))
        self.board.analog[AN_MUX] = int(round(v / 5.0 * 4095))

    def __call__(self, w):
        self.frames += 1
        cmd, d = w >> 8 & 0xFF, w & 0xFF
        if (cmd >> 1 & 1) != odd_par(cmd >> 2): self.bad_cmd += 1
        reg, rd = cmd >> 3, cmd >> 2 & 1
        if rd:
            d = self.reg.get(reg, 0); self.reads[reg] = self.reads.get(reg, 0) + 1
        else:
            self.reg[reg] = d
            if reg == MUX_REG: self.sel = d & 7; self.drive_mux()
        return (0xE8 | odd_par(d) << 1) << 8 | d

    def tick(self):
        self.drive_mux()                  # inputs that change while one stays selected


def attach(car):
    """car: dcar2a.DensoCar2A. Puts the IC on RSPI channel B; returns it."""
    b = car.board
    if not hasattr(b, 'spi_dev'): b.spi_dev = {}
    ic = RSPIB_IC(b); b.spi_dev[1] = ic
    return ic
