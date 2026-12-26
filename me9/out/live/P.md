# P: ps_w, ldimx_w and gangi in P010G210 (S27442)

Inputs: the P010G210 image, the Focus RS image (focus.a2l addresses), and the real-car log
`liveS27442.csv` (6063 samples, 671 s). Scripts are in `me9/live/P/`:

| script | what it does |
|---|---|
| `pc.py` | helpers: images, accesses (r13 = 0x7FFFF0, r2 from the code), disassembly, xport-window carry Focus -> G210, masked context, routine alignment with register-insensitive shapes |
| `carry_names.py` | xport-window carry (round5/D/carry.py rules) of focus.a2l RAM names into G210 |
| `ldimx.py` | aligns the Focus boost I-part routine with the G210 routine and lists each Focus access with the G210 address it maps to |
| `align_report.py` | the same alignment for the intake-model, ps_w and gear routines |
| `logp.py` | log checks: ps_w against rl_w and pvdkds_w, the WOT gap, gangi episodes, lditv_w |
| `bench.py` | P010G210 bench with no immobiliser override and no CAN except the pedal frame 0x0110483C: key-on, a profile, a perturbation of each of the 32 QADC channels with the plant frozen, and an HFM sweep with the boost sensor held |

Results table: `out/live/P.csv`.

## 1. ps_w (0x7FB954) is the modelled manifold pressure

**Address.** 19 Focus accesses carry to 0x7FB954 and none go anywhere else. The writers match the
Focus ones one for one:

| G210 | Focus | what it stores |
|---|---|---|
| 0x11B8C4 (routine 0x11B898) | 0x10E450 (0x10E424) | `ps_w := pslm_w`. The routines align 78/78 (ratio 1.000); masked context 321 words |
| 0xB0AC0, 0xCF634, 0xD23B4 | 0xAFC1C, 0xCC0C8, 0xCE830 | `ps_w := pu_w` (initialisation / engine stopped) |

**What pslm_w is.** pslm_w is at 0x7FA91A (Focus 0x7FADA2, "calculated manifold pressure"). Its
writer, G210 0x11B6AC, aligns 123/123 with Focus 0x10E238. That routine is the HFM-based
intake-manifold integrator:
`dpsfglm_w = (rlfgroh_w - rl) x fisrm`, then `psfglm_w += dpsfglm_w`, limited to psmx_w (2560 hPa),
then `pslm_w = psfglm_w`. The load back from pressure is
`rl = fupsrl_w x (ps - pbrint_w)`, called through 0x109A1C / 0x119B90. rlfgroh_w (0x7FA8BA) is the
fresh air from the HFM.

**No manifold-pressure sensor.** B_dssv ("intake-manifold pressure sensor is mounted") is at
0x7FA6EC. Its only access in G210 is `li r11,0 / stb` at 0xF94EC, the same as Focus 0xF3AD0
(214-word masked match), and nothing ever reads it. No code path puts an ADC value into ps_w.

**Bench check.** The bench had no immobiliser override and no CAN except the pedal frame.
- At key-on, ps_w = pu_w = 1010.5 hPa (writer 0xB0AC0). When running, the last writer is 0x11B8C4 in every sample.
- With the HFM and boost voltages frozen, each of the 32 QADC channels was raised by 0.4 V:
  - HFM 0x16: ps_w +234 hPa.
  - Boost sensor 0x1E: pvdkds_w +260 hPa, but ps_w only shows a transient (533 -> 424 hPa, back to 531 within 0.3 s; a mirror transient on the way back).
  - Every other channel: |Δps_w| < 1 hPa, including ambient 0x00.
- HFM sweep with the boost sensor held at 1037 hPa: ps_w rises 560 -> 941 -> 1516 -> 2338 hPa and clips at psmx_w = 2560 hPa, far above pvdkds_w. In every step `rl_w / fupsrl_w + pbrint_w` gives ps_w to within 1-15 hPa.
- Limit: without the immobiliser release the program keeps the throttle near 13 % and the pedal at 0, so the bench cannot reach WOT. The plant's physical pressure is pvdk only (air.Boost); the bench has no manifold pressure. So the WOT comparison with the plant could not be made. The HFM sweep stands in for it.

**Log check.**
- ps_w is linear in rl_w at fixed speed: R² is 0.997-0.9999 in every 500-rpm band. The slope (1/fupsrl) is 14.2 hPa/% at idle and 11.5 hPa/% at 5500 rpm. The intercept (pbrint) is 80-140 hPa.
- At 3000-3500 rpm the log slope is 13.6 hPa/%. The bench's fupsrl_w at 3000 rpm gives 13.7 hPa/%.
- Against pvdkds_w, R² is only 0.06-0.91 per band.
- At idle pvdkds_w reads about 985 hPa while ps_w is about 320 hPa. So the one intake pressure sensor (QADC 0x1E) is upstream of the throttle.

**pvd_w and pvdkds_w** are the same sensor reading. At 0x11A924 the value goes into pvd_w (×0.078); at 0x11A93C it is shifted left one bit, saturated, and stored into pvdkds_w (×0.039). That explains the 99.9 % equality in the log.

**Why ps_w > pvd_w at WOT: a model error, not a wrong variable.**
ps_w is `rl_w / fupsrl_w + pbrint_w`, and rl_w comes from the measured HFM air. At WOT the logged
ps_w is above pvd_w by:

| rpm | 3000 | 3500 | 4000 | 4500 | 5000 | 5500 |
|---|---|---|---|---|---|---|
| ps_w - pvd_w (median, hPa) | +28 | +39 | +116 | +172 | +175 | +157 |

The real manifold pressure cannot be above the pressure upstream of the throttle. Taking
(ps - pbrint) / (pvd - pbrint), the HFM air is above what the calibrated filling model
(KFURL -> fupsrl, residual gas -> pbrint) gives for ps = pvd by:

| rpm | 3000 | 3500 | 4000 | 4500 | 5000 | 5500 |
|---|---|---|---|---|---|---|
| excess air | +1.7 % | +2.4 % | +7 % | +10.4 % | +10.9 % | +10.8 % |

This amount assumes no pressure drop across the throttle, so it is a lower bound. Either the
engine breathes better at high speed than the calibration assumes, or the HFM reads high at high
flow (for example a changed intake or HFM housing, exhaust, cams or tune). There is nothing in
P010G210 that pulls ps_w towards the sensor (B_dssv = 0), so the gap stays. pssol_w / plsol_w are
targets and are not affected. **No measured manifold pressure exists to add.** For a physical
manifold-side pressure, pvdkds_w is the closest at WOT, minus the throttle drop.

## 2. ldimx_w = 0x80330E (SWORD ×0.005 %)

The xport window finds no unique hit for ldimx_w or lditv_w: the routine was compiled with
different register numbers. So `ldimx.py` aligns the whole Focus routine 0x1369F8, which holds all
21 accesses to ldimn/ldimxak/ldimxrk/ldimxr/ldimx/lditv, with G210 0x147E38. The match is 720 of
732 instructions on shape, ratio 0.965. Every Focus access lands on one consistent G210 address:

| name | Focus | G210 | aligned accesses |
|---|---|---|---|
| ldimn_w | 0x8034F2 | 0x803306 | 2/2 |
| ldimxak_w | 0x8034F4 | 0x803308 | 4/4 (= logged address) |
| ldimxrk_w | 0x8034F6 | 0x80330A | 5/5 |
| ldimxr_w | 0x8034F8 | 0x80330C | 2/2 |
| **ldimx_w** | **0x8034FA** | **0x80330E** | **2/2**: store 0x1487F4 `sth r3,0x331E(r13)`, load 0x148930 |
| lditv_w | 0x8034FC | 0x803310 | 6/6 (= logged address) |

**lditv_w is bounded by ldimx_w in the code.** lditv_w has one store, at 0x148968.
- 0x148918: r31 = max(I, ldimn_w).
- 0x148930: r30 = min(ldimx_w, r31). That value is stored as lditv_w.
- The other path is 0x1488D8 -> 0x14894C, which sets lditv_w = 0 when the controller is off.

So lditv_w <= ldimx_w always, except in the impossible case ldimx_w < 0 together with a controller
reset.
- Bench: 583/583 samples with lditv_w <= ldimx_w (ldimx_w 17.5-100 %). This check is weak, because boost control never became active on the bench.
- Log: lditv_w reaches 67.2 %, so ldimx_w was at least that at the time. ldimx_w is not logged; logging 0x80330E would show it.

## 3. gangi (0x80481E): 0 and 7

gangi has 39 carry votes. It is written only in routine 0x13D60C; Focus 0xB83D4 has the same
logic, restructured. The decision order is:

1. B_autget (0x7FA6DB, 7 votes) set: gangi = gangauti (CAN, automatic gearbox). This car is manual.
2. B_vnull (0x7FA6C1, vehicle at standstill) set: **gangi = 0**.
3. Otherwise ratio = nmot_w × 4096 / vfzg_w. If the current gear is still inside its band, it is kept.
4. Otherwise, if codeword bit r2-0x2CDA bit 0 (Focus CWBBGANG; = 1 in G210) **and** B_gangr (0x7FB158 bit 0x10, "reverse gear engaged") are set: **gangi = 7 = reverse**.
5. Otherwise gangi is the first band 1..6 that contains the ratio.
6. If no band matches and nmot_w < NGANGMIN (2000 raw = 500 rpm, the same in Focus): gangi = 3 (substitute). Otherwise **gangi = 0**: no gear can be found, which covers clutch open, neutral and mid-shift without telling them apart.

B_gangr is set at 0x128F7C from CAN signal descriptor 0x1E0CDC: frame 0x0110483C, byte 0, bit 2.

**Log.** There is one gangi = 7 episode, at 20.2-26.5 s: 2-7 km/h, about 780 rpm, nmot/vfzg about
150 (1st gear is 113.6). gangi was 0 before it and 1 after it: the car backs out, then pulls away
in 1st. gangi = 0 also appears in 254 moving samples: shifts and coasting with the clutch open.

## Doubts
- The bench cannot be taken to WOT without the immobiliser release, which was not allowed. The WOT argument therefore rests on the code, the log and the HFM sweep.
- The +7-11 % excess air is a lower bound: it assumes no throttle drop and pbrint equal to the per-band fit intercept. Its cause (calibration against HFM against modifications) cannot be settled from the log.
- The gear routine is restructured relative to Focus (alignment ratio 0.26). Its flags are named from xport carries; B_vnull and gangauti have one vote each.
- The CWBBGANG name for r2-0x2CDA is taken from the Focus counterpart: same position in the logic, same value 1. It is not taken from an XDF.
