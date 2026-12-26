"""Update a sensorless flex v7.2 bin to v7.3 in place, keeping every setting (ethanol deltas, curve, response, cap...).

    python upgrade_v73.py <v7.2 bin> <out.bin>

v7.3 changes only the fuel-hook code and the version word, so this swaps exactly those: the code is
rebuilt for the file's software from its own unpatched base and every data zone is left as the file has it.
Refuses anything that is not a recognised v7.2 file. Checksums are not corrected: flash via openmoose or Antler.
"""
import sys, struct
import me7_flex_v7_build as B

def upgrade(f):
    f = bytes(f)
    base = B.unpatch(bytearray(f)); base = bytes(base[0] if isinstance(base, tuple) else base)
    ids = B.identify(base); assert len(ids) == 1, 'software not recognised (%s)' % ids
    P = B.PROFILES[ids[0]]; B.configure(P)
    v = struct.unpack_from('<H', f, B.CFG2 + 14)[0]
    assert v == 8, 'this file holds flex version word %d, not v7.2 (8): remove flex and apply v7.3 instead' % v
    assert f[B.FUEL_HOOK:B.FUEL_HOOK + 4] == B.HOOKS[0][2], 'flex fuel hook not found'
    new, _ = B.patch(base, profile=ids[0]); B.configure(P)
    out = bytearray(f)
    out[B.FUEL_CAVE:B.IGN_CAVE] = new[B.FUEL_CAVE:B.IGN_CAVE]
    out[B.CFG2 + 14:B.CFG2 + 16] = new[B.CFG2 + 14:B.CFG2 + 16]
    d = [i for i in range(len(f)) if f[i] != out[i]]
    assert d and min(d) >= 0x10000 and all(B.FUEL_CAVE <= i < B.IGN_CAVE or i in (B.CFG2 + 14, B.CFG2 + 15) for i in d)
    b2 = B.unpatch(bytearray(out)); b2 = bytes(b2[0] if isinstance(b2, tuple) else b2)
    assert b2 == base, 'removing flex from the result does not give the same base'
    return bytes(out), ids[0], len(d)

if __name__ == '__main__':
    out, pid, n = upgrade(open(sys.argv[1], 'rb').read())
    open(sys.argv[2], 'wb').write(out)
    print('%s: v7.2 -> v7.3, %d bytes changed (fuel code 0x%X-0x%X and the version word); settings kept' % (pid, n, B.FUEL_CAVE, B.IGN_CAVE - 1))
