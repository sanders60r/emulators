"""Fleet smoke test: every VAG ME7.5 variant in the registry that has a firmware
image boots and reaches a running idle on its family wiring (crank + cam + sensors).

Skips ECUs whose (unshipped) firmware image is absent. One known straggler,
4Z7907551R (1037366370), boots but does not sync on the shared tester EEPROM, so
it is allowed to not-run without failing the suite.
"""
import os
import sys

_CAR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'car')
sys.path.insert(0, _CAR)
import registry
import vagcar

KNOWN_NO_SYNC = {'1037366370'}  # 4Z7907551R: boots, no sync on shared EEPROM (needs its own immo image)


def main():
    ran, skipped, nosync, failed = [], [], [], []
    for sw in sorted(registry.ECUS, key=lambda s: (registry.ECUS[s]['family'], registry.ECUS[s]['part'])):
        e = registry.ECUS[sw]
        tag = '%s/%s' % (e['part'], sw)
        if not vagcar.find_bin(sw, e['part']):
            skipped.append(tag)
            continue
        try:
            car = vagcar.VagCar(sw)
            car.start()
            car.run(4.0)
            nmot = car.read('nmot_w') if car.has('nmot_w') else 0
            ti = car.read('ti_b1') if car.has('ti_b1') else 0
            maf = car.read('mshfm_w') if car.has('mshfm_w') else 0
            if nmot > 700 and ti > 0.5 and maf > 0.5:
                ran.append('%-26s %s  %4.0frpm ti=%.1f maf=%.1f' % (tag, e['family'], nmot, ti, maf))
            elif sw in KNOWN_NO_SYNC:
                nosync.append(tag)
            else:
                failed.append('%s  nmot=%.0f ti=%.2f maf=%.2f' % (tag, nmot, ti, maf))
        except Exception as ex:
            if sw in KNOWN_NO_SYNC:
                nosync.append(tag)
            else:
                failed.append('%s  ERR %r' % (tag, ex))

    print('RUNNING (%d):' % len(ran))
    for r in ran:
        print('  ', r)
    if nosync:
        print('KNOWN NO-SYNC (allowed):', ', '.join(nosync))
    if skipped:
        print('SKIPPED (no firmware image): %d -> %s' % (len(skipped), ', '.join(skipped)))
    if failed:
        print('FAILED:')
        for f in failed:
            print('  ', f)
        return 1
    if not ran:
        print('SKIP: no firmware images available')
        return 0
    assert len(ran) >= 10, 'expected >=10 variants to idle, got %d' % len(ran)
    print('\nPASS: %d VAG ME7.5 variants reach a running idle on shared family wiring' % len(ran))
    return 0


if __name__ == '__main__':
    sys.exit(main())
