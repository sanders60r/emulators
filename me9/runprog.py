"""
Run one ME9 program on the C core for N simulated seconds (key-on, idle: no engine, no
sensors) and write emulated RAM dumps plus a RAM write map.

    python me9/runprog.py BIN NAME [--seconds 10] [--keyon 1.0] [--dumps DIR] [--out DIR]

Dumps: <NAME>_EMU_RAM_keyon.bin at --keyon seconds and <NAME>_EMU_RAM_idle.bin at the end,
each = CALRAM 0x7F8000-0x7FFFFF followed by CS1 0x800000-0x83FFFF (0x48000 bytes).
Write map (--out/<NAME>_wmap.bin): two phases (A = reset .. key-on, B = key-on .. end), each
three little-endian u32 arrays of 0x48000 (write count, first writer PC, last writer PC),
then the read map over the whole run (read count, last reader PC),
index 0..0x7FFF = CALRAM, 0x8000.. = CS1. Snapshots every simulated second: <NAME>_snaps.bin.
Status JSON: --out/<NAME>_status.json.
"""
import sys, os, time, json, argparse, struct, collections, ctypes
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boot, me9hw


def fatal_handler(flash):
    """The reset-block word at 0 is 'ba handler' (unused vectors, fatal halt)."""
    w = struct.unpack_from('>I', flash, 0)[0]
    if w >> 26 == 18 and w & 2:
        li = w & 0x03FFFFFC
        return li - 0x04000000 if li & 0x02000000 else li
    return None


def valid_markers(flash):
    """Boot block application check (P010BB00 0x910F8): words at [0x90038], [0x9003C] and 0x20000
    must read 0x5A5A5A5A, or the boot block stays in its CAN download loop. Returns the
    addresses holding 0xFFFFFFFF where 0x5A5A5A5A is expected."""
    a, b = struct.unpack_from('>II', flash, 0x90038)
    out = []
    if struct.unpack_from('>I', flash, 0x20000)[0] == 0x5A5A5A5A:
        for x in (a, b):
            if x < len(flash) - 4 and x % 4 == 0 and struct.unpack_from('>I', flash, x)[0] == 0xFFFFFFFF:
                out.append(x)
    return out


def dump(b):
    return bytes(b.calram) + bytes(b.cs1)


def run(path, name, seconds=10.0, keyon=1.0, dumps=None, out=None):
    """Write map in two phases: A = reset .. key-on (start-up), B = key-on .. end (running).
    A RAM snapshot is kept every simulated second (for 'does it change')."""
    cpu, regs, b, hw = boot.build(path, core='c')
    patched = valid_markers(b.flash)
    for x in patched:                      # emulator copy only; the bin is not changed
        cpu._flash[x:x + 4] = b'\x5A\x5A\x5A\x5A'
    cnt, first, last = cpu.write_map()
    rcnt, rlast = cpu.read_map()
    fh = fatal_handler(b.flash)
    if fh is not None: cpu.stop_at([fh])
    hw.on_reset = lambda reason, pc: setattr(cpu, 'stop_req', 1)
    st = {'program': name, 'bin': path, 'fatal_handler': fh, 'patched_markers': patched}
    t0 = time.time(); status = 'ok'; files = []; snaps = []; phase_a = None
    marks = sorted(set([keyon] + [float(k) for k in range(1, int(seconds) + 1)] + [seconds]))
    for until in marks:
        target = int(until * me9hw.CPU_HZ)
        while cpu.icount < target:
            rc = cpu.run(min(target - cpu.icount, 28_000_000))
            if rc == 2: status = 'fatal halt at 0x%X' % cpu.pc; break
            if hw.reset_requests:
                r = hw.reset_requests[0]; status = 'reset request 0x%X at %.3f s' % (r[0], r[2] / me9hw.CPU_HZ); break
        if status != 'ok': break
        if until == keyon:
            phase_a = tuple(bytes(x) for x in (cnt, first, last))
            for arr in (cnt, first, last): ctypes.memset(arr, 0, ctypes.sizeof(arr))
        if until == int(until): snaps.append(dump(b))
        for label, at in (('keyon', keyon), ('idle', seconds)):
            if until == at and dumps:
                os.makedirs(dumps, exist_ok=True)
                fn = os.path.join(dumps, '%s_EMU_RAM_%s.bin' % (name, label))
                open(fn, 'wb').write(dump(b)); files.append(fn)
    wall = time.time() - t0
    m = hw.monitor
    st.update(status=status, simulated_s=round(cpu.icount / me9hw.CPU_HZ, 3), wall_s=round(wall, 1),
              mips=round(cpu.icount / wall / 1e6, 1), tb_ticks=cpu.tb_ticks, ext_irqs=cpu.taken,
              monitor=dict(right=m.right, wrong=m.wrong, ec=m.ec, table=m.table is not None,
                           table_off=m.tab_off, adj_off=m.adj_off),
              dptram_record=hw.dptram.rec[0] if hw.dptram.rec else None,
              qspi=dict(sorted(hw.qspi.traffic.items())), eeprom=dict(reads=hw.eeprom.reads, writes=hw.eeprom.writes),
              resets=hw.reset_requests[:4], pc=cpu.pc, dumps=files, keyon_s=keyon,
              unknown_regs=len(regs.unknown))
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name + '_wmap.bin'), 'wb') as f:
            for arr in (phase_a or (b'',) * 3): f.write(arr)
            for arr in (cnt, first, last): f.write(bytes(arr))
            for arr in (rcnt, rlast): f.write(bytes(arr))
        with open(os.path.join(out, name + '_snaps.bin'), 'wb') as f:
            for x in snaps: f.write(x)
        json.dump(st, open(os.path.join(out, name + '_status.json'), 'w'), indent=1, default=str)
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('bin'); ap.add_argument('name')
    ap.add_argument('--seconds', type=float, default=10.0)
    ap.add_argument('--keyon', type=float, default=1.0)
    ap.add_argument('--dumps'); ap.add_argument('--out')
    a = ap.parse_args()
    st = run(a.bin, a.name, a.seconds, a.keyon, a.dumps, a.out)
    print(json.dumps(st, indent=1, default=str))


if __name__ == '__main__':
    main()
