"""Spin up 50GPHJ in the emulator and print key running variables."""
import sys, fastemu
f=open(sys.argv[1] if len(sys.argv)>1 else 'gphj.bin','rb').read()
e=fastemu.make(f); e.set_ignore_srst(True)
e.pin_in('P2', 1 << 10)          # KL15 (ignition on) = P2.10
# key-on values (raw 10-bit ADC)
e.adc(5, 716)     # battery ~12.6 V
e.adc(13, 0x0C0)  # coolant warm
e.adc(1, 0x060); e.adc(3, 0x3A0)   # throttle pots near closed
e.run(20_000_000)
e.crank(800, cc=(15,), bits=(15,))
r16=lambda a:e.cpu.phys_read16(a); r8=lambda a:e.cpu.phys_read8(a)
def show(tag):
    print('%-12s nmot=%5.0f rl_w=%5.1f%% mshfm=%6.1f kg/h zwout=%5.1f TMOT=%4.0f ub=%4.1f wdkba=%4.1f srst=%d' % (
        tag, r16(0xF410)*0.25, r16(0xF47A)*0.0234375, r16(0xF388)*0.1, r8(0xF33A)*0.75 if r8(0xF33A)<128 else (r8(0xF33A)-256)*0.75,
        r8(0x30163A)*0.75-48, r8(0x301839)*0.07, r8(0x301792)*0.392157, e.srst_log()[1]))
e.run(6_000_000); show('800 idle')
for rpm, maf in ((1500, 0x140), (2500, 0x1C0), (4000, 0x260), (6000, 0x300)):
    e.crank(rpm, cc=(15,), bits=(15,)); e.adc(0, maf)
    e.run(6_000_000); show('%d rpm'%rpm)
