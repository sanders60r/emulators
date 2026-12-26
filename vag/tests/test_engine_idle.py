"""Smoke test: the Audi 360101 bench reaches a running idle.

Boots the stock firmware, spins the 60-2 crank (CC15) and intake cam (CC8), feeds
the idle sensor recipe and checks the ECU computes a sane idle operating point with
injection active. Skips cleanly when the (unshipped) firmware image is not present.
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'car'))
import carsim_360101 as cs


def main():
    try:
        cs._find_flash()
    except FileNotFoundError as e:
        print('SKIP (no firmware image):', e)
        return 0
    car = cs.VagCar()
    car.start()
    car.run(4.0)
    nmot = car.read('nmot_w')
    ti = car.read('ti_b1')
    rl = car.read('rl')
    maf = car.read('mshfm_w')
    lam = car.read('lamsoni_w')
    print('idle: nmot=%.0f rpm  ti=%.2f ms  rl=%.1f %%  maf=%.2f g/s  lambda=%.2f'
          % (nmot, ti, rl, maf, lam))
    assert nmot > 700, 'engine speed not tracking crank: %.0f' % nmot
    assert ti > 0.5, 'no injection: ti=%.2f' % ti
    assert 2.0 < rl < 60.0, 'load out of idle range: %.1f' % rl
    assert maf > 0.5, 'no air mass: %.2f' % maf
    assert 0.7 < lam < 1.3, 'lambda implausible: %.2f' % lam
    print('PASS: 360101 reaches a running idle (crank + cam + sensors, injection active)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
