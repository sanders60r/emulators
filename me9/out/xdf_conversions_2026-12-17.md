# ME9 XDFs: conversion proof (17 Dec 2026)

Made by `me9/xdfcheck.py` (method in its docstring). Every table / constant whose name is a
characteristic in the Ford ME9 A2Ls (focus.a2l = P050F100, Focus RS family; P040C600 for the
Focus ST XDF) is compared with the A2L: element size, sign, linear conversion of value and
stored axes. Where the Volvo XDF differs, the object is read in its Volvo image and in the
Focus RS image (Focus RS XDF): the physical values decide. Shared axes given different
equations in the same XDF are settled the same way.

| XDF | proven (A2L) | proven (data) | wrong (data) | wrong (shared axis) | wrong (A2L, same software) | unproven |
|---|---|---|---|---|---|---|
| ME9_C30_1X25T07_P010E500.xdf | 4788 | 32 | 146 | 5 | 0 | 126 |
| ME9_C30_S27442.xdf | 4618 | 28 | 125 | 6 | 0 | 131 |
| ME9_FORD_FOCUS_RS_S34255.xdf | 7316 | 0 | 0 | 0 | 10 | 0 |
| ME9_FORD_FOCUS_ST_PS40C600.xdf | 7706 | 0 | 0 | 0 | 0 | 0 |
| ME9_P1_1X25T05_P010C900.xdf | 5387 | 23 | 220 | 6 | 0 | 58 |
| ME9_P1_1X25T06_P010D600.xdf | 4957 | 24 | 143 | 3 | 0 | 122 |
| ME9_P1_25T_S11857.xdf | 5207 | 20 | 183 | 6 | 0 | 58 |
| ME9_P1_25T_S13190.xdf | 5079 | 28 | 202 | 9 | 0 | 130 |
| ME9_P1_25T_S17576.xdf | 4966 | 34 | 154 | 3 | 0 | 122 |
| ME9_V50_S04318.xdf | 5164 | 19 | 136 | 6 | 0 | 58 |
| ME9_V70_S27438.xdf | 6723 | 23 | 1 | 0 | 0 | 59 |

"unproven": the A2L's conversion differs and the Volvo values match the Focus RS with
neither the XDF's nor the A2L's conversion (different calibration or a different quantisation
in the Volvo software). Left as they are. Details per object: the csv next to this file.

## Wrong, with the proven fix (first 400)

| XDF | object | what is wrong | evidence |
|---|---|---|---|
| ME9_C30_1X25T07_P010E500 | TDFUBSTF | value: 'X' = x * 1 +0, A2L t10msxs_ub_b2p55 = x * 0.01 -0 | value: with the A2L conversion t10msxs_ub_b2p55 (x * 0.01 -0) the values equal the Focus RS (0.3 vs 0.3) |
| ME9_C30_1X25T07_P010E500 | EVTMODMNDK | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (5.25 vs 5.25) |
| ME9_C30_1X25T07_P010E500 | NMOTCVWDK | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_C30_1X25T07_P010E500 | DRLSOLMF | value: 'X' = x * 1 +0, A2L rel_uw_q0p0234 = x * 0.0234375 -0 | value: with the A2L conversion rel_uw_q0p0234 (x * 0.0234375 -0) the values equal the Focus RS (1.992 vs 1.992) |
| ME9_C30_1X25T07_P010E500 | DWDKUGD | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (3 vs 3) |
| ME9_C30_1X25T07_P010E500 | DWNWAMAX | value: 'X' = x * 1 +0, A2L kw_q0p0078 = x * 0.0078125 -0 | value: with the A2L conversion kw_q0p0078 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | LRSTPZA | value: 'X' = x * 1 +0, A2L t10msxs_uw_b655p35 = x * 0.01 -0 | value: with the A2L conversion t10msxs_uw_b655p35 (x * 0.01 -0) the values equal the Focus RS (0.75 vs 0.75) |
| ME9_C30_1X25T07_P010E500 | DUSRIH | value: 'X' = x * 1 +0, A2L spg_sw_q0p00488 = x * 0.0048828125 -0 | value: with the A2L conversion spg_sw_q0p00488 (x * 0.0048828125 -0) the values equal the Focus RS (0.02441 vs 0.02441) |
| ME9_C30_1X25T07_P010E500 | TWUPDLO | value: 'X' = x * 1 +0, A2L t_q0p01 = x * 0.01 -0 | value: with the A2L conversion t_q0p01 (x * 0.01 -0) the values equal the Focus RS (0.45 vs 0.45) |
| ME9_C30_1X25T07_P010E500 | TWUPKSO | value: 'X' = x * 1 +0, A2L t_q0p01 = x * 0.01 -0 | value: with the A2L conversion t_q0p01 (x * 0.01 -0) the values equal the Focus RS (0.12 vs 0.12) |
| ME9_C30_1X25T07_P010E500 | FKUKAU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (0.9375 vs 0.9375) |
| ME9_C30_1X25T07_P010E500 | FUKABAKI | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | FUKABAKU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (0.7969 vs 0.7969) |
| ME9_C30_1X25T07_P010E500 | FUKABAWU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | FUKAVAKO | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | FUKAVAKU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | TMUKAU | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-5.25 vs -5.25) |
| ME9_C30_1X25T07_P010E500 | FLAMRUKA | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | FRKWEH | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1.172 vs 1.172) |
| ME9_C30_1X25T07_P010E500 | FWEFG | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | RKWEAUF | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.1289 vs 0.1289) |
| ME9_C30_1X25T07_P010E500 | NKRFM1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_1X25T07_P010E500 | NKRFM2 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_1X25T07_P010E500 | NKRFM3 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_1X25T07_P010E500 | FKELDYA | value: 'X' = x * 1 +0, A2L fak_ub_b16 = x * 0.0625 -0 | value: with the A2L conversion fak_ub_b16 (x * 0.0625 -0) the values equal the Focus RS (1.25 vs 1.25) |
| ME9_C30_1X25T07_P010E500 | PZWKRA | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_1X25T07_P010E500 | BGAK87_TW | value: 'X' = x * 1 +0, A2L t_q0p01 = x * 0.01 -0 | value: with the A2L conversion t_q0p01 (x * 0.01 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | DYNMXNL | value: 'X' = x * 1 +0, A2L t5usxus_q5 = x * 5 -0 | value: with the A2L conversion t5usxus_q5 (x * 5 -0) the values equal the Focus RS (1e+04 vs 1e+04) |
| ME9_C30_1X25T07_P010E500 | TNLSYNMX | value: 'X' = x * 1 +0, A2L t_q0p04_ms = x * 0.04 -0 | value: with the A2L conversion t_q0p04_ms (x * 0.04 -0) the values equal the Focus RS (375 vs 375) |
| ME9_C30_1X25T07_P010E500 | FNLMI0 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (3 vs 3) |
| ME9_C30_1X25T07_P010E500 | FNLMI1 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | FNLMI2 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | NPHERKMN | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_C30_1X25T07_P010E500 | NPHERKMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_1X25T07_P010E500 | RLPHERKMN | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (39.75 vs 39.75) |
| ME9_C30_1X25T07_P010E500 | RLPHERKMX | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (60 vs 60) |
| ME9_C30_1X25T07_P010E500 | TPHERKMN | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (80.25 vs 80.25) |
| ME9_C30_1X25T07_P010E500 | DNABW | value: 'X' = x * 1 +0, A2L nmot_sw_q0p25 = x * 0.25 -0 | value: with the A2L conversion nmot_sw_q0p25 (x * 0.25 -0) the values equal the Focus RS (-75 vs -75) |
| ME9_C30_1X25T07_P010E500 | NMOTRDE | value: 'X' = x * 1 +0, A2L nmot_ub_q10 = x * 10 -0 | value: with the A2L conversion nmot_ub_q10 (x * 10 -0) the values equal the Focus RS (500 vs 500) |
| ME9_C30_1X25T07_P010E500 | UBDTRDE | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (1.4 vs 1.4) |
| ME9_C30_1X25T07_P010E500 | ZNWSP | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (7.031 vs 7.031) |
| ME9_C30_1X25T07_P010E500 | MDWANER | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (10.16 vs 10.16) |
| ME9_C30_1X25T07_P010E500 | TVFUE | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.02 vs 0.02) |
| ME9_C30_1X25T07_P010E500 | APMKDDF | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.61 vs 100) |
| ME9_C30_1X25T07_P010E500 | APMKDMN | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.9 vs 100) |
| ME9_C30_1X25T07_P010E500 | APMKDMX | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.9 vs 100) |
| ME9_C30_1X25T07_P010E500 | TLKD | value: 'X' = x * 1 +0, A2L t10msxs_uw_b655p35 = x * 0.01 -0 | value: with the A2L conversion t10msxs_uw_b655p35 (x * 0.01 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | ADCC_MX_UM | value: 'X' = x * 1 +0, A2L spg_ub_q0p0098 = x * 0.009765625 -0 | value: with the A2L conversion spg_ub_q0p0098 (x * 0.009765625 -0) the values equal the Focus RS (0.2051 vs 0.2051) |
| ME9_C30_1X25T07_P010E500 | ADCQ_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_1X25T07_P010E500 | AUSGH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_C30_1X25T07_P010E500 | AUSG_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (4 vs 4) |
| ME9_C30_1X25T07_P010E500 | AUSZH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (5000 vs 5000) |
| ME9_C30_1X25T07_P010E500 | AUSZ_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | NZMAX_UM | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_C30_1X25T07_P010E500 | TPUCA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_1X25T07_P010E500 | TPURA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_1X25T07_P010E500 | TPUST_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_C30_1X25T07_P010E500 | TDIFMX_UM | value: 'X' = x * 1 +0, A2L txms_uw_q0p0004 = x * 0.0004 -0 | value: with the A2L conversion txms_uw_q0p0004 (x * 0.0004 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | PACDE | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_C30_1X25T07_P010E500 | PACDMN | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (-27.06 vs -27.06) |
| ME9_C30_1X25T07_P010E500 | PACDMX | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (3195 vs 3195) |
| ME9_C30_1X25T07_P010E500 | PACDPL | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_C30_1X25T07_P010E500 | TDPAC | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | TMOTDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_1X25T07_P010E500 | TPLAUS2 | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | TUDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_1X25T07_P010E500 | TUMGDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-3 vs -3) |
| ME9_C30_1X25T07_P010E500 | AHTIMEF | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (360 vs 360) |
| ME9_C30_1X25T07_P010E500 | ALDTLIM | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_1X25T07_P010E500 | AMDTLIM | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_1X25T07_P010E500 | DTENLL | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (0.9961 vs 0.9961) |
| ME9_C30_1X25T07_P010E500 | DTENLR | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (3.008 vs 3.008) |
| ME9_C30_1X25T07_P010E500 | FILTDEL | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (120 vs 120) |
| ME9_C30_1X25T07_P010E500 | TABGFILT | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (30 vs 30) |
| ME9_C30_1X25T07_P010E500 | ALTEBX | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (79.5 vs 80.25) |
| ME9_C30_1X25T07_P010E500 | BKFRQAC | value: 'X' = x * 1 +0, A2L fak_q0p1 = x * 0.1 -0 | value: with the A2L conversion fak_q0p1 (x * 0.1 -0) the values equal the Focus RS (12 vs 12) |
| ME9_C30_1X25T07_P010E500 | LRNST7_T | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.4 vs 0.4) |
| ME9_C30_1X25T07_P010E500 | LRNST9_T | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_1X25T07_P010E500 | TMSUTMUMA | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (84.75 vs 84.75) |
| ME9_C30_1X25T07_P010E500 | UB_UANL | value: 'X' = x * 1 +0, A2L spg_ubatt = x * 0.0942 -0 | value: with the A2L conversion spg_ubatt (x * 0.0942 -0) the values equal the Focus RS (9.985 vs 9.985) |
| ME9_C30_1X25T07_P010E500 | UDKP1VVMA | value: 'X' = x * 1 +0, A2L fak_q0p0039 = x * 0.00390625 -0 | value: with the A2L conversion fak_q0p0039 (x * 0.00390625 -0) the values equal the Focus RS (4.324 vs 4.324) |
| ME9_C30_1X25T07_P010E500 | NNWSHKMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_1X25T07_P010E500 | TNWAPTA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_1X25T07_P010E500 | TNWAPTE | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_1X25T07_P010E500 | TNWPPTA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | TNWPPTE | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | TNWVBGNA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | TNWWSPA | value: 'X' = x * 1 +0, A2L t200msxs_ub_b51 = x * 0.2 -0 | value: with the A2L conversion t200msxs_ub_b51 (x * 0.2 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_1X25T07_P010E500 | NMOTDYFA | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (560 vs 560) |
| ME9_C30_1X25T07_P010E500 | NMOTDYNO | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (3520 vs 3520) |
| ME9_C30_1X25T07_P010E500 | NMOTDYNU | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1400 vs 1400) |
| ME9_C30_1X25T07_P010E500 | TVSNPF | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_1X25T07_P010E500 | DTWILABTS | value: 'X' = x * 1 +0, A2L temp_q0p0234 = x * 0.0234375 -0 | value: with the A2L conversion temp_q0p0234 (x * 0.0234375 -0) the values equal the Focus RS (0.5859 vs 0.5859) |
| ME9_C30_1X25T07_P010E500 | FCOSCHKIN | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | DMRLASH | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (6.999 vs 6.999) |
| ME9_C30_1X25T07_P010E500 | KTLAMSTEIG | value: 'X' = x * 1 +0, A2L fak_q0p002441_sm1 = x * 0.00244140625 -0 | value: with the A2L conversion fak_q0p002441_sm1 (x * 0.00244140625 -0) the values equal the Focus RS (0.1001 vs 0.1001) |
| ME9_C30_1X25T07_P010E500 | KTMLUSTEST | value: 'X' = x * 1 +0, A2L m_q0p1 = x * 0.1 -0 | value: with the A2L conversion m_q0p1 (x * 0.1 -0) the values equal the Focus RS (20 vs 20) |
| ME9_C30_1X25T07_P010E500 | LAMLASHMIN | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (0.7 vs 0.7) |
| ME9_C30_1X25T07_P010E500 | TMOTHSH | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (80.25 vs 80.25) |
| ME9_C30_1X25T07_P010E500 | NINJO | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_1X25T07_P010E500 | PODBVKVND | value: 'X' = x * 1 +0, A2L p_q0p1 = x * 0.1 -0 | value: with the A2L conversion p_q0p1 (x * 0.1 -0) the values equal the Focus RS (660 vs 660) |
| ME9_C30_1X25T07_P010E500 | FQFSTT | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_1X25T07_P010E500 | FSTDTOL | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (0.2 vs 0.2) |
| ME9_C30_1X25T07_P010E500 | FSTHYS | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (1.5 vs 1.5) |
| ME9_C30_1X25T07_P010E500 | FSTTAL | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (7 vs 7) |
| ME9_C30_1X25T07_P010E500 | FSTTAL1 | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (7 vs 7) |
| ME9_C30_1X25T07_P010E500 | TVHALT | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | TVKL15 | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_1X25T07_P010E500 | TAMBDMN | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-45 vs -45) |
| ME9_C30_1X25T07_P010E500 | TAMBDMX | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (114.8 vs 114.8) |
| ME9_C30_1X25T07_P010E500 | TODTUM | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | TUMTAI | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (20.25 vs 20.25) |
| ME9_C30_1X25T07_P010E500 | VTUMTA | value: 'X' = x * 1 +0, A2L vfzg_ub_q1p25 = x * 1.25 -0 | value: with the A2L conversion vfzg_ub_q1p25 (x * 1.25 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | FSOLDMX | value: 'X' = x * 1 +0, A2L s_ub_b45 = x * 0.1764705882 -0 | value: with the A2L conversion s_ub_b45 (x * 0.1764705882 -0) the values equal the Focus RS (45 vs 45) |
| ME9_C30_1X25T07_P010E500 | FSOLDN1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (880 vs 880) |
| ME9_C30_1X25T07_P010E500 | FSOLDN2 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (3000 vs 3000) |
| ME9_C30_1X25T07_P010E500 | FSOLVS | value: 'X' = x * 1 +0, A2L vfzg_ub_q1p25 = x * 1.25 -0 | value: with the A2L conversion vfzg_ub_q1p25 (x * 1.25 -0) the values equal the Focus RS (90 vs 90) |
| ME9_C30_1X25T07_P010E500 | MAXPULS | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.8281 vs 0.8281) |
| ME9_C30_1X25T07_P010E500 | MINPULS | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.1719 vs 0.1719) |
| ME9_C30_1X25T07_P010E500 | TXD2S | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (117.8 vs 117.8) |
| ME9_C30_1X25T07_P010E500 | NDTHMMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1200 vs 1200) |
| ME9_C30_1X25T07_P010E500 | NNPTMMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_1X25T07_P010E500 | TMMXRT | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (84.75 vs 84.75) |
| ME9_C30_1X25T07_P010E500 | TMPUPOFF | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-0.75 vs -0.75) |
| ME9_C30_1X25T07_P010E500 | TMSSSCO | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_1X25T07_P010E500 | TMSSSCU | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-30 vs -30) |
| ME9_C30_1X25T07_P010E500 | TDTM | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_1X25T07_P010E500 | TDTME | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_1X25T07_P010E500 | TDTMEF | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (500 vs 500) |
| ME9_C30_1X25T07_P010E500 | NDV | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1520 vs 1520) |
| ME9_C30_1X25T07_P010E500 | NDV1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (3000 vs 3000) |
| ME9_C30_1X25T07_P010E500 | NDVO | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4520 vs 4520) |
| ME9_C30_1X25T07_P010E500 | RLDV | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (50.25 vs 50.25) |
| ME9_C30_1X25T07_P010E500 | TDV | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (3 vs 3) |
| ME9_C30_1X25T07_P010E500 | TMDV | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (39.75 vs 39.75) |
| ME9_C30_1X25T07_P010E500 | MRFADVMN | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (20 vs 20) |
| ME9_C30_1X25T07_P010E500 | MRFADVMX | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (75 vs 75) |
| ME9_C30_1X25T07_P010E500 | THP | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | TVP | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_1X25T07_P010E500 | TEEMRDYMAX | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (2.2 vs 2.2) |
| ME9_C30_1X25T07_P010E500 | TDUFFGRL | value: 'X' = x * 1 +0, A2L t10msxs_ub_b2p55 = x * 0.01 -0 | value: with the A2L conversion t10msxs_ub_b2p55 (x * 0.01 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_1X25T07_P010E500 | TFGRHE | value: 'X' = x * 1 +0, A2L t10msxs_ub_b2p55 = x * 0.01 -0 | value: with the A2L conversion t10msxs_ub_b2p55 (x * 0.01 -0) the values equal the Focus RS (0.4 vs 0.4) |
| ME9_C30_1X25T07_P010E500 | TFGRTIP | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.6 vs 0.6) |
| ME9_C30_1X25T07_P010E500 | TFGRTIPL | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.7 vs 0.7) |
| ME9_C30_1X25T07_P010E500 | NFSNLDG | value: 'X' = x * 1 +0, A2L nmot_ub_q10 = x * 10 -0 | value: with the A2L conversion nmot_ub_q10 (x * 10 -0) the values equal the Focus RS (500 vs 500) |
| ME9_C30_1X25T07_P010E500 | UBMNPSDEN | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (8 vs 8) |
| ME9_C30_1X25T07_P010E500 | KFZWMN | x axis 'X*40.0000000000' should be 'X*0.2500000000' | axis at 0x1C8ED4 shared with KFDZWMNWE; with 'X*0.2500000000' its points equal the Focus RS breakpoints, with 'X*40.0000000000' they are 6.4e+04 ... 1.043e+06 |
| ME9_C30_1X25T07_P010E500 | KFZWMN | y axis 'X*0.7500000000' should be 'X*0.0234375000' | axis at 0x1C8EF6 shared with KFDZWMNWE; with 'X*0.0234375000' its points equal the Focus RS breakpoints, with 'X*0.7500000000' they are 288 ... 5304 |
| ME9_C30_1X25T07_P010E500 | KLPRDKVSFL | x axis 'X*0.0000305176' should be 'X*0.2500000000' | axis at 0x1D0334 shared with KFKWTMP; with 'X*0.2500000000' its points equal the Focus RS breakpoints, with 'X*0.0000305176' they are 0 ... 1.245 |
| ME9_C30_1X25T07_P010E500 | KLPRDKVSOH | x axis 'X*0.0468750000' should be 'X*0.0015258789' | axis at 0x1D0368 shared with KFMDDSLAD; with 'X*0.0015258789' its points equal the Focus RS breakpoints, with 'X*0.0468750000' they are 0 ... 1195 |
| ME9_C30_1X25T07_P010E500 | KLPRDKVSOL | x axis 'X*0.0468750000' should be 'X*0.2500000000' | axis at 0x1D039C shared with KFMDDSLFA; with 'X*0.2500000000' its points equal the Focus RS breakpoints, with 'X*0.0468750000' they are 0 ... 1195 |
| ME9_C30_S27442 | TDFUBSTF | value: 'X' = x * 1 +0, A2L t10msxs_ub_b2p55 = x * 0.01 -0 | value: with the A2L conversion t10msxs_ub_b2p55 (x * 0.01 -0) the values equal the Focus RS (0.3 vs 0.3) |
| ME9_C30_S27442 | EVTMODMNDK | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (5.25 vs 5.25) |
| ME9_C30_S27442 | NMOTCVWDK | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_C30_S27442 | DRLSOLMF | value: 'X' = x * 1 +0, A2L rel_uw_q0p0234 = x * 0.0234375 -0 | value: with the A2L conversion rel_uw_q0p0234 (x * 0.0234375 -0) the values equal the Focus RS (1.992 vs 1.992) |
| ME9_C30_S27442 | DWDKUGD | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (3 vs 3) |
| ME9_C30_S27442 | DWNWAMAX | value: 'X' = x * 1 +0, A2L kw_q0p0078 = x * 0.0078125 -0 | value: with the A2L conversion kw_q0p0078 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | LRSTPZA | value: 'X' = x * 1 +0, A2L t10msxs_uw_b655p35 = x * 0.01 -0 | value: with the A2L conversion t10msxs_uw_b655p35 (x * 0.01 -0) the values equal the Focus RS (0.75 vs 0.75) |
| ME9_C30_S27442 | FKUKAU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (0.9375 vs 0.9375) |
| ME9_C30_S27442 | FUKABAKI | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | FUKABAKU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (0.7969 vs 0.7969) |
| ME9_C30_S27442 | FUKABAWU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | FUKAVAKO | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | FUKAVAKU | value: 'X' = x * 1 +0, A2L fak_ub_b4 = x * 0.015625 -0 | value: with the A2L conversion fak_ub_b4 (x * 0.015625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | TMUKAU | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-5.25 vs -5.25) |
| ME9_C30_S27442 | FLAMRUKA | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | FRKWEH | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1.172 vs 1.172) |
| ME9_C30_S27442 | FWEFG | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | RKWEAUF | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.1289 vs 0.1289) |
| ME9_C30_S27442 | LASOAB | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1.047 vs 1.047) |
| ME9_C30_S27442 | NKRFM1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_S27442 | NKRFM2 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_S27442 | NKRFM3 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_C30_S27442 | FKELDYA | value: 'X' = x * 1 +0, A2L fak_ub_b16 = x * 0.0625 -0 | value: with the A2L conversion fak_ub_b16 (x * 0.0625 -0) the values equal the Focus RS (1.25 vs 1.25) |
| ME9_C30_S27442 | PZWKRA | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_S27442 | DYNMXNL | value: 'X' = x * 1 +0, A2L t5usxus_q5 = x * 5 -0 | value: with the A2L conversion t5usxus_q5 (x * 5 -0) the values equal the Focus RS (1e+04 vs 1e+04) |
| ME9_C30_S27442 | TNLSYNMX | value: 'X' = x * 1 +0, A2L t_q0p04_ms = x * 0.04 -0 | value: with the A2L conversion t_q0p04_ms (x * 0.04 -0) the values equal the Focus RS (375 vs 375) |
| ME9_C30_S27442 | APMKDDF | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.61 vs 100) |
| ME9_C30_S27442 | APMKDMN | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.9 vs 100) |
| ME9_C30_S27442 | APMKDMX | value: 'X' = x * 1 +0, A2L rel_q0p0977 = x * 0.09765625 -0 | value: with the A2L conversion rel_q0p0977 (x * 0.09765625 -0) the values equal the Focus RS (99.9 vs 100) |
| ME9_C30_S27442 | TLKD | value: 'X' = x * 1 +0, A2L t10msxs_uw_b655p35 = x * 0.01 -0 | value: with the A2L conversion t10msxs_uw_b655p35 (x * 0.01 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | ADCC_MX_UM | value: 'X' = x * 1 +0, A2L spg_ub_q0p0098 = x * 0.009765625 -0 | value: with the A2L conversion spg_ub_q0p0098 (x * 0.009765625 -0) the values equal the Focus RS (0.2051 vs 0.2051) |
| ME9_C30_S27442 | ADCQ_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_S27442 | AUSGH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_C30_S27442 | AUSG_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (4 vs 4) |
| ME9_C30_S27442 | AUSZH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (5000 vs 5000) |
| ME9_C30_S27442 | AUSZ_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (2 vs 2) |
| ME9_C30_S27442 | NZMAX_UM | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_C30_S27442 | TPUCA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_S27442 | TPURA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_S27442 | TPUST_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_C30_S27442 | TDIFMX_UM | value: 'X' = x * 1 +0, A2L txms_uw_q0p0004 = x * 0.0004 -0 | value: with the A2L conversion txms_uw_q0p0004 (x * 0.0004 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | PACDE | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_C30_S27442 | PACDMN | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (-27.06 vs -27.06) |
| ME9_C30_S27442 | PACDMX | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (3195 vs 3195) |
| ME9_C30_S27442 | PACDPL | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_C30_S27442 | TDPAC | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | TMOTDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_S27442 | TPLAUS2 | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | TUDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_S27442 | TUMGDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-3 vs -3) |
| ME9_C30_S27442 | AHTIMEF | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (360 vs 360) |
| ME9_C30_S27442 | ALDTLIM | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_S27442 | AMDTLIM | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (50 vs 50) |
| ME9_C30_S27442 | DTENLL | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (0.9961 vs 0.9961) |
| ME9_C30_S27442 | DTENLR | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (3.008 vs 3.008) |
| ME9_C30_S27442 | FILTDEL | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (120 vs 120) |
| ME9_C30_S27442 | TABGFILT | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (30 vs 30) |
| ME9_C30_S27442 | ALTEBX | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (79.5 vs 80.25) |
| ME9_C30_S27442 | BKFRQAC | value: 'X' = x * 1 +0, A2L fak_q0p1 = x * 0.1 -0 | value: with the A2L conversion fak_q0p1 (x * 0.1 -0) the values equal the Focus RS (12 vs 12) |
| ME9_C30_S27442 | LRNST7_T | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.4 vs 0.4) |
| ME9_C30_S27442 | NNWSHKMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_S27442 | TNWAPTA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_S27442 | TNWAPTE | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_S27442 | TNWPPTA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_S27442 | TNWPPTE | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_S27442 | TNWVBGNA | value: 'X' = x * 1 +0, A2L t50msxs_q0p05 = x * 0.05 -0 | value: with the A2L conversion t50msxs_q0p05 (x * 0.05 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | TNWWSPA | value: 'X' = x * 1 +0, A2L t200msxs_ub_b51 = x * 0.2 -0 | value: with the A2L conversion t200msxs_ub_b51 (x * 0.2 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_S27442 | TVSNPF | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_S27442 | DTWILABTS | value: 'X' = x * 1 +0, A2L temp_q0p0234 = x * 0.0234375 -0 | value: with the A2L conversion temp_q0p0234 (x * 0.0234375 -0) the values equal the Focus RS (0.5859 vs 0.5859) |
| ME9_C30_S27442 | DMRLASH | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (6.999 vs 6.999) |
| ME9_C30_S27442 | KTLAMSTEIG | value: 'X' = x * 1 +0, A2L fak_q0p002441_sm1 = x * 0.00244140625 -0 | value: with the A2L conversion fak_q0p002441_sm1 (x * 0.00244140625 -0) the values equal the Focus RS (0.1001 vs 0.1001) |
| ME9_C30_S27442 | LAMLASHMIN | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (0.7 vs 0.7) |
| ME9_C30_S27442 | TMOTHSH | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (80.25 vs 80.25) |
| ME9_C30_S27442 | TVNSADLROF | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | LAMLGFKT | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (0.8984 vs 0.8984) |
| ME9_C30_S27442 | LAMLGMKT | value: 'X' = x * 1 +0, A2L fak_ub_b2 = x * 0.0078125 -0 | value: with the A2L conversion fak_ub_b2 (x * 0.0078125 -0) the values equal the Focus RS (1.102 vs 1.102) |
| ME9_C30_S27442 | NINJO | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_S27442 | PODBVKVND | value: 'X' = x * 1 +0, A2L p_q0p1 = x * 0.1 -0 | value: with the A2L conversion p_q0p1 (x * 0.1 -0) the values equal the Focus RS (660 vs 660) |
| ME9_C30_S27442 | FQFSTT | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_S27442 | FSTDMX | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (52 vs 51) |
| ME9_C30_S27442 | FSTDTOL | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (0.2 vs 0.2) |
| ME9_C30_S27442 | FSTHYS | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (1.5 vs 1.5) |
| ME9_C30_S27442 | FSTTAL | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (7 vs 7) |
| ME9_C30_S27442 | FSTTAL1 | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (7 vs 7) |
| ME9_C30_S27442 | FSTTAV | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (59 vs 58) |
| ME9_C30_S27442 | FSTTEW | value: 'X' = x * 1 +0, A2L vol_q0p1_l = x * 0.1 -0 | value: with the A2L conversion vol_q0p1_l (x * 0.1 -0) the values equal the Focus RS (51 vs 51) |
| ME9_C30_S27442 | GVTMX | value: 'X' = x * 1 +0, A2L vol_q4p8828Em3_l = x * 0.0048828125 -0 | value: with the A2L conversion vol_q4p8828Em3_l (x * 0.0048828125 -0) the values equal the Focus RS (68 vs 68) |
| ME9_C30_S27442 | TVHALT | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | TVKL15 | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (5 vs 5) |
| ME9_C30_S27442 | TAMBDMN | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-45 vs -45) |
| ME9_C30_S27442 | TAMBDMX | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (114.8 vs 114.8) |
| ME9_C30_S27442 | TODTUM | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | TUMTAI | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (20.25 vs 20.25) |
| ME9_C30_S27442 | VTUMTA | value: 'X' = x * 1 +0, A2L vfzg_ub_q1p25 = x * 1.25 -0 | value: with the A2L conversion vfzg_ub_q1p25 (x * 1.25 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | FSOLDMX | value: 'X' = x * 1 +0, A2L s_ub_b45 = x * 0.1764705882 -0 | value: with the A2L conversion s_ub_b45 (x * 0.1764705882 -0) the values equal the Focus RS (45 vs 45) |
| ME9_C30_S27442 | FSOLDN1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (880 vs 880) |
| ME9_C30_S27442 | FSOLDN2 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (3000 vs 3000) |
| ME9_C30_S27442 | FSOLVS | value: 'X' = x * 1 +0, A2L vfzg_ub_q1p25 = x * 1.25 -0 | value: with the A2L conversion vfzg_ub_q1p25 (x * 1.25 -0) the values equal the Focus RS (90 vs 90) |
| ME9_C30_S27442 | MAXPULS | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.8281 vs 0.8281) |
| ME9_C30_S27442 | MINPULS | value: 'X' = x * 1 +0, A2L fak_ub_b1 = x * 0.00390625 -0 | value: with the A2L conversion fak_ub_b1 (x * 0.00390625 -0) the values equal the Focus RS (0.1719 vs 0.1719) |
| ME9_C30_S27442 | TXD2S | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (117.8 vs 117.8) |
| ME9_C30_S27442 | NDTHMMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1200 vs 1200) |
| ME9_C30_S27442 | NNPTMMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_C30_S27442 | TMMXRT | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (84.75 vs 84.75) |
| ME9_C30_S27442 | TMPUPOFF | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-0.75 vs -0.75) |
| ME9_C30_S27442 | TMSSSCO | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_C30_S27442 | TMSSSCU | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-30 vs -30) |
| ME9_C30_S27442 | TDTM | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_C30_S27442 | TDTME | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (2 vs 2) |
| ME9_C30_S27442 | TDTMEF | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (500 vs 500) |
| ME9_C30_S27442 | NDV | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1520 vs 1520) |
| ME9_C30_S27442 | NDV1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (3000 vs 3000) |
| ME9_C30_S27442 | NDVO | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4520 vs 4520) |
| ME9_C30_S27442 | RLDV | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (50.25 vs 50.25) |
| ME9_C30_S27442 | TDV | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (3 vs 3) |
| ME9_C30_S27442 | TMDV | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (39.75 vs 39.75) |
| ME9_C30_S27442 | MRFADVMN | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (20 vs 20) |
| ME9_C30_S27442 | MRFADVMX | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (75 vs 75) |
| ME9_C30_S27442 | THP | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (1 vs 1) |
| ME9_C30_S27442 | TVP | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_C30_S27442 | TEEMRDYMAX | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (2.2 vs 2.2) |
| ME9_C30_S27442 | TFGRTIP | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.6 vs 0.6) |
| ME9_C30_S27442 | TFGRTIPL | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.7 vs 0.7) |
| ME9_C30_S27442 | DNDLLRO | value: 'X' = x * 1 +0, A2L nmot_ub_q10 = x * 10 -0 | value: with the A2L conversion nmot_ub_q10 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_C30_S27442 | NFSNLDG | value: 'X' = x * 1 +0, A2L nmot_ub_q10 = x * 10 -0 | value: with the A2L conversion nmot_ub_q10 (x * 10 -0) the values equal the Focus RS (500 vs 500) |
| ME9_C30_S27442 | LAMFLGSL | x axis 'X*0.0910222222' should be 'X*0.7500000000-48.0000000000' | axis at 0x1D539E shared with FNSSTKM; with 'X*0.7500000000-48.0000000000' its points equal the Focus RS breakpoints, with 'X*0.0910222222' they are 2.185 ... 16.75 |
| ME9_C30_S27442 | KFMOF_UC | x axis 'X*0.3906250000' should be 'X*40.0000000000' | axis at 0x1C48A2 shared with KFMOF_UC; with 'X*40.0000000000' its points equal the Focus RS breakpoints, with 'X*0.3906250000' they are 9.766 ... 58.59 |
| ME9_C30_S27442 | AZYTIABB | x axis 'X' should be 'X*0.0500000000' | axis at 0x1CB0C6 shared with KLPRLDRPA; with 'X*0.0500000000' its points equal the Focus RS breakpoints, with 'X' they are 0 ... 51 |
| ME9_C30_S27442 | KFZWMN | x axis 'X*40.0000000000' should be 'X*0.2500000000' | axis at 0x1C8870 shared with KFDWSZ2; with 'X*0.2500000000' its points equal the Focus RS breakpoints, with 'X*40.0000000000' they are 6.4e+04 ... 1.043e+06 |
| ME9_C30_S27442 | KFZWMN | y axis 'X*0.7500000000' should be 'X*0.0234375000' | axis at 0x1C8892 shared with KFDWSZ2; with 'X*0.0234375000' its points equal the Focus RS breakpoints, with 'X*0.7500000000' they are 288 ... 5304 |
| ME9_C30_S27442 | KLPRDKVSFL | x axis 'X*0.0000305176' should be 'X*0.2500000000' | axis at 0x1CFDDC shared with KFKWTMP; with 'X*0.2500000000' its points equal the Focus RS breakpoints, with 'X*0.0000305176' they are 0 ... 1.245 |
| ME9_FORD_FOCUS_RS_S34255 | DNDLLRO | value: signed, A2L UBYTE |  |
| ME9_FORD_FOCUS_RS_S34255 | FHBASAPP | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | LBMINC | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | LBMINIT | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | NGNSNF | value: signed, A2L UBYTE |  |
| ME9_FORD_FOCUS_RS_S34255 | RDUNDEFR | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | WDKFPRZ1 | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | WDKFPRZ2 | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | WNWSPG1 | value: signed, A2L UWORD |  |
| ME9_FORD_FOCUS_RS_S34255 | WNWSPG2 | value: signed, A2L UWORD |  |
| ME9_P1_1X25T05_P010C900 | KFDWSZ2 | x axis (SNM16ZUUW): 'X*0.2500000000' = x * 0.25 +0, A2L nmot_ub_q40 = x * 40 -0; y axis (SRL12ZUUW): 'X*0.0234375000' = x * 0.0234375 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | x axis: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (400 vs 400); y axis: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (9 vs 9) |
| ME9_P1_1X25T05_P010C900 | KFDZWMNWE | x axis (SNM16ZUUW): 'X*0.2500000000' = x * 0.25 +0, A2L nmot_ub_q40 = x * 40 -0; y axis (SRL12ZUUW): 'X*0.0234375000' = x * 0.0234375 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | x axis: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (400 vs 400); y axis: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (9 vs 9) |
| ME9_P1_1X25T05_P010C900 | EVTMODMNDK | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (5.25 vs 5.25) |
| ME9_P1_1X25T05_P010C900 | NMOTCVWDK | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_P1_1X25T05_P010C900 | DRLSOLMF | value: 'X' = x * 1 +0, A2L rel_uw_q0p0234 = x * 0.0234375 -0 | value: with the A2L conversion rel_uw_q0p0234 (x * 0.0234375 -0) the values equal the Focus RS (1.992 vs 1.992) |
| ME9_P1_1X25T05_P010C900 | DWDKUGD | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (3 vs 3) |
| ME9_P1_1X25T05_P010C900 | DWNWAMAX | value: 'X' = x * 1 +0, A2L kw_q0p0078 = x * 0.0078125 -0 | value: with the A2L conversion kw_q0p0078 (x * 0.0078125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | TANWMNLIE | value: 'X' = x * 1 +0, A2L rel_sw_b200 = x * 0.006103515625 -0 | value: with the A2L conversion rel_sw_b200 (x * 0.006103515625 -0) the values equal the Focus RS (-20 vs -20) |
| ME9_P1_1X25T05_P010C900 | TANWMNSIE | value: 'X' = x * 1 +0, A2L rel_sw_b200 = x * 0.006103515625 -0 | value: with the A2L conversion rel_sw_b200 (x * 0.006103515625 -0) the values equal the Focus RS (-9.998 vs -9.998) |
| ME9_P1_1X25T05_P010C900 | TANWMXLIE | value: 'X' = x * 1 +0, A2L rel_sw_b200 = x * 0.006103515625 -0 | value: with the A2L conversion rel_sw_b200 (x * 0.006103515625 -0) the values equal the Focus RS (20 vs 20) |
| ME9_P1_1X25T05_P010C900 | TANWMXSIE | value: 'X' = x * 1 +0, A2L rel_sw_b200 = x * 0.006103515625 -0 | value: with the A2L conversion rel_sw_b200 (x * 0.006103515625 -0) the values equal the Focus RS (9.998 vs 9.998) |
| ME9_P1_1X25T05_P010C900 | TANWRMINE | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (6.25 vs 6.25) |
| ME9_P1_1X25T05_P010C900 | DYNLSULAU | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (0.2 vs 0.2) |
| ME9_P1_1X25T05_P010C900 | NKRFM1 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_P1_1X25T05_P010C900 | NKRFM2 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_P1_1X25T05_P010C900 | NKRFM3 | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (8000 vs 8000) |
| ME9_P1_1X25T05_P010C900 | FKELDYA | value: 'X' = x * 1 +0, A2L fak_ub_b16 = x * 0.0625 -0 | value: with the A2L conversion fak_ub_b16 (x * 0.0625 -0) the values equal the Focus RS (1.25 vs 1.25) |
| ME9_P1_1X25T05_P010C900 | PZWKRA | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (50 vs 50) |
| ME9_P1_1X25T05_P010C900 | DYNMXNL | value: 'X' = x * 1 +0, A2L t5usxus_q5 = x * 5 -0 | value: with the A2L conversion t5usxus_q5 (x * 5 -0) the values equal the Focus RS (1e+04 vs 1e+04) |
| ME9_P1_1X25T05_P010C900 | TNLSYNMX | value: 'X' = x * 1 +0, A2L t_q0p04_ms = x * 0.04 -0 | value: with the A2L conversion t_q0p04_ms (x * 0.04 -0) the values equal the Focus RS (375 vs 375) |
| ME9_P1_1X25T05_P010C900 | FNLMI0 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (3 vs 3) |
| ME9_P1_1X25T05_P010C900 | FNLMI1 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (2 vs 2) |
| ME9_P1_1X25T05_P010C900 | FNLMI2 | value: 'X' = x * 1 +0, A2L fak_ub_b8 = x * 0.03125 -0 | value: with the A2L conversion fak_ub_b8 (x * 0.03125 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | NPHERKMN | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_P1_1X25T05_P010C900 | NPHERKMX | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (4000 vs 4000) |
| ME9_P1_1X25T05_P010C900 | RLPHERKMN | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (39.75 vs 39.75) |
| ME9_P1_1X25T05_P010C900 | RLPHERKMX | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (60 vs 60) |
| ME9_P1_1X25T05_P010C900 | TPHERKMN | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (80.25 vs 80.25) |
| ME9_P1_1X25T05_P010C900 | DNABW | value: 'X' = x * 1 +0, A2L nmot_sw_q0p25 = x * 0.25 -0 | value: with the A2L conversion nmot_sw_q0p25 (x * 0.25 -0) the values equal the Focus RS (-75 vs -75) |
| ME9_P1_1X25T05_P010C900 | NMOTRDE | value: 'X' = x * 1 +0, A2L nmot_ub_q10 = x * 10 -0 | value: with the A2L conversion nmot_ub_q10 (x * 10 -0) the values equal the Focus RS (500 vs 500) |
| ME9_P1_1X25T05_P010C900 | UBDTRDE | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (1.4 vs 1.4) |
| ME9_P1_1X25T05_P010C900 | ZNWSP | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (7.031 vs 7.031) |
| ME9_P1_1X25T05_P010C900 | BGAK87_TW | value: 'X' = x * 1 +0, A2L t_q0p01 = x * 0.01 -0 | value: with the A2L conversion t_q0p01 (x * 0.01 -0) the values equal the Focus RS (2 vs 2) |
| ME9_P1_1X25T05_P010C900 | TDFUB | value: 'X' = x * 1 +0, A2L t_q0p01 = x * 0.01 -0 | value: with the A2L conversion t_q0p01 (x * 0.01 -0) the values equal the Focus RS (0.14 vs 0.14) |
| ME9_P1_1X25T05_P010C900 | TSASSTABL | value: 'X' = x * 1 +0, A2L t10msxs_ub_b2p55 = x * 0.01 -0 | value: with the A2L conversion t10msxs_ub_b2p55 (x * 0.01 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | DMDACCH | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (1.501 vs 1.501) |
| ME9_P1_1X25T05_P010C900 | DMDPOZ | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | DMIFLSD | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (2 vs 2) |
| ME9_P1_1X25T05_P010C900 | MRFALLO | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (1.999 vs 1.999) |
| ME9_P1_1X25T05_P010C900 | MRFALLU | value: 'X' = x * 1 +0, A2L rel_uw_b200 = x * 0.003051757812 -0 | value: with the A2L conversion rel_uw_b200 (x * 0.003051757812 -0) the values equal the Focus RS (1.001 vs 1.001) |
| ME9_P1_1X25T05_P010C900 | ADCC_MX_UM | value: 'X' = x * 1 +0, A2L spg_ub_q0p0098 = x * 0.009765625 -0 | value: with the A2L conversion spg_ub_q0p0098 (x * 0.009765625 -0) the values equal the Focus RS (0.2051 vs 0.2051) |
| ME9_P1_1X25T05_P010C900 | ADCQ_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | AUSGH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (2000 vs 2000) |
| ME9_P1_1X25T05_P010C900 | AUSG_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (4 vs 4) |
| ME9_P1_1X25T05_P010C900 | AUSZH_T_UM | value: 'X' = x * 1 +0, A2L t40ms_ub_b10200 = x * 40 -0 | value: with the A2L conversion t40ms_ub_b10200 (x * 40 -0) the values equal the Focus RS (5000 vs 5000) |
| ME9_P1_1X25T05_P010C900 | AUSZ_T_UM | value: 'X' = x * 1 +0, A2L dezsub1 = x * 1 +1 | value: with the A2L conversion dezsub1 (x * 1 +1) the values equal the Focus RS (2 vs 2) |
| ME9_P1_1X25T05_P010C900 | NZMAX_UM | value: 'X' = x * 1 +0, A2L nmot_ub_q40 = x * 40 -0 | value: with the A2L conversion nmot_ub_q40 (x * 40 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_P1_1X25T05_P010C900 | TPUCA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | TPURA_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | TPUST_T_UM | value: 'X' = x * 1 +0, A2L t10ms_ub_b2550 = x * 10 -0 | value: with the A2L conversion t10ms_ub_b2550 (x * 10 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_P1_1X25T05_P010C900 | TDIFMX_UM | value: 'X' = x * 1 +0, A2L txms_uw_q0p0004 = x * 0.0004 -0 | value: with the A2L conversion txms_uw_q0p0004 (x * 0.0004 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | T1HTRMST | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_P1_1X25T05_P010C900 | T2HTRMST | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (4.5 vs 4.5) |
| ME9_P1_1X25T05_P010C900 | T3HTRMST | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (7.5 vs 7.5) |
| ME9_P1_1X25T05_P010C900 | TVBLF1 | value: 'X' = x * 1 +0, A2L rel_ub_b99p6 = x * 0.390625 -0 | value: with the A2L conversion rel_ub_b99p6 (x * 0.390625 -0) the values equal the Focus RS (10.16 vs 10.16) |
| ME9_P1_1X25T05_P010C900 | T4HTRM | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (74 vs 74) |
| ME9_P1_1X25T05_P010C900 | TPHTRM | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | DDPAC | value: 'X' = x * 1 +0, A2L p_ub_q13p54 = x * 13.54 -0 | value: with the A2L conversion p_ub_q13p54 (x * 13.54 -0) the values equal the Focus RS (13.54 vs 13.54) |
| ME9_P1_1X25T05_P010C900 | PACDE | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_P1_1X25T05_P010C900 | PACDMN | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (-27.06 vs -27.06) |
| ME9_P1_1X25T05_P010C900 | PACDPL | value: 'X' = x * 1 +0, A2L p_ub_q13p54_o176 = x * 13.54 -176 | value: with the A2L conversion p_ub_q13p54_o176 (x * 13.54 -176) the values equal the Focus RS (94.8 vs 94.8) |
| ME9_P1_1X25T05_P010C900 | TDPAC | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_P1_1X25T05_P010C900 | TMOTDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_P1_1X25T05_P010C900 | TPLAUS2 | value: 'X' = x * 1 +0, A2L t50msxs_ub_b12p75 = x * 0.05 -0 | value: with the A2L conversion t50msxs_ub_b12p75 (x * 0.05 -0) the values equal the Focus RS (10 vs 10) |
| ME9_P1_1X25T05_P010C900 | TUDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (143.2 vs 143.2) |
| ME9_P1_1X25T05_P010C900 | TUMGDPAC | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (-3 vs -3) |
| ME9_P1_1X25T05_P010C900 | TUMGDPAC1 | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (15 vs 15) |
| ME9_P1_1X25T05_P010C900 | DTENLL | value: 'X' = x * 1 +0, A2L temp_q0p0195 = x * 0.01953125 -0 | value: with the A2L conversion temp_q0p0195 (x * 0.01953125 -0) the values equal the Focus RS (0.9961 vs 0.9961) |
| ME9_P1_1X25T05_P010C900 | TNWWSPA | value: 'X' = x * 1 +0, A2L t200msxs_ub_b51 = x * 0.2 -0 | value: with the A2L conversion t200msxs_ub_b51 (x * 0.2 -0) the values equal the Focus RS (5 vs 5) |
| ME9_P1_1X25T05_P010C900 | DRLHEMX | value: 'X' = x * 1 +0, A2L rel_ub_q0p75 = x * 0.75 -0 | value: with the A2L conversion rel_ub_q0p75 (x * 0.75 -0) the values equal the Focus RS (3 vs 3) |
| ME9_P1_1X25T05_P010C900 | UBDHELSUMN | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (10.7 vs 10.7) |
| ME9_P1_1X25T05_P010C900 | UBDHELSUMX | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (16 vs 16) |
| ME9_P1_1X25T05_P010C900 | TALSUSMX | value: 'X' = x * 1 +0, A2L temp_q0p0234_o273 = x * 0.0234375 -273.15 | value: with the A2L conversion temp_q0p0234_o273 (x * 0.0234375 -273.15) the values equal the Focus RS (750 vs 750) |
| ME9_P1_1X25T05_P010C900 | TVSNPF | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_P1_1X25T05_P010C900 | TMSHA | value: 'X' = x * 1 +0, A2L temp_ub_q0p75_o48 = x * 0.75 -48 | value: with the A2L conversion temp_ub_q0p75_o48 (x * 0.75 -48) the values equal the Focus RS (60 vs 60) |
| ME9_P1_1X25T05_P010C900 | TNSTDNH | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | TRSEH | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (0.6 vs 0.6) |
| ME9_P1_1X25T05_P010C900 | TUSKS | value: 'X' = x * 1 +0, A2L t20msxs_ub_b5p1 = x * 0.02 -0 | value: with the A2L conversion t20msxs_ub_b5p1 (x * 0.02 -0) the values equal the Focus RS (0.1 vs 0.1) |
| ME9_P1_1X25T05_P010C900 | TUSMAX | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (5 vs 5) |
| ME9_P1_1X25T05_P010C900 | UBSQDLS | value: 'X' = x * 1 +0, A2L spg_q0p1 = x * 0.1 -0 | value: with the A2L conversion spg_q0p1 (x * 0.1 -0) the values equal the Focus RS (11 vs 11) |
| ME9_P1_1X25T05_P010C900 | DLAMELSH | value: 'X' = x * 1 +0, A2L fak_uw_b16 = x * 0.000244140625 -0 | value: with the A2L conversion fak_uw_b16 (x * 0.000244140625 -0) the values equal the Focus RS (0.05005 vs 0.05005) |
| ME9_P1_1X25T05_P010C900 | DMRLSH | value: 'X' = x * 1 +0, A2L rel_uw_b100 = x * 0.001525878906 -0 | value: with the A2L conversion rel_uw_b100 (x * 0.001525878906 -0) the values equal the Focus RS (7.001 vs 7.001) |
| ME9_P1_1X25T05_P010C900 | DRISIGH | value: 'X' = x * 1 +0, A2L r_uw_q2 = x * 2 -0 | value: with the A2L conversion r_uw_q2 (x * 2 -0) the values equal the Focus RS (4e+04 vs 4e+04) |
| ME9_P1_1X25T05_P010C900 | RISIGRESH | value: 'X' = x * 1 +0, A2L r_uw_q2 = x * 2 -0 | value: with the A2L conversion r_uw_q2 (x * 2 -0) the values equal the Focus RS (1000 vs 1000) |
| ME9_P1_1X25T05_P010C900 | TAMDOGH | value: 'X' = x * 1 +0, A2L temp_q0p0234_o273 = x * 0.0234375 -273.15 | value: with the A2L conversion temp_q0p0234_o273 (x * 0.0234375 -273.15) the values equal the Focus RS (800 vs 800) |
| ME9_P1_1X25T05_P010C900 | TAMDUGH | value: 'X' = x * 1 +0, A2L temp_q0p0234_o273 = x * 0.0234375 -273.15 | value: with the A2L conversion temp_q0p0234_o273 (x * 0.0234375 -273.15) the values equal the Focus RS (200 vs 200) |
| ME9_P1_1X25T05_P010C900 | TAMSIGH | value: 'X' = x * 1 +0, A2L temp_q0p0234_o273 = x * 0.0234375 -273.15 | value: with the A2L conversion temp_q0p0234_o273 (x * 0.0234375 -273.15) the values equal the Focus RS (600 vs 600) |
| ME9_P1_1X25T05_P010C900 | TRSAFA | value: 'X' = x * 1 +0, A2L t100msxs_uw_q100 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_q100 (x * 0.1 -0) the values equal the Focus RS (50 vs 50) |
| ME9_P1_1X25T05_P010C900 | TRSAH | value: 'X' = x * 1 +0, A2L t100msxs_uw_q100 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_q100 (x * 0.1 -0) the values equal the Focus RS (600 vs 600) |
| ME9_P1_1X25T05_P010C900 | TTBMH | value: 'X' = x * 1 +0, A2L t100msxs_uw_q100 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_q100 (x * 0.1 -0) the values equal the Focus RS (90 vs 90) |
| ME9_P1_1X25T05_P010C900 | TUSEHKH | value: 'X' = x * 1 +0, A2L t100msxs_uw_q100 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_q100 (x * 0.1 -0) the values equal the Focus RS (10 vs 10) |
| ME9_P1_1X25T05_P010C900 | TUSTAL | value: 'X' = x * 1 +0, A2L t100msxs_uw_q100 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_q100 (x * 0.1 -0) the values equal the Focus RS (60 vs 60) |
| ME9_P1_1X25T05_P010C900 | USMAX | value: 'X' = x * 1 +0, A2L spg_uw_q0p00488_o1 = x * 0.0048828125 -1 | value: with the A2L conversion spg_uw_q0p00488_o1 (x * 0.0048828125 -1) the values equal the Focus RS (1.104 vs 1.104) |
| ME9_P1_1X25T05_P010C900 | TVLSUEK | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (40 vs 40) |
| ME9_P1_1X25T05_P010C900 | TVUSHIPL | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (3 vs 3) |
| ME9_P1_1X25T05_P010C900 | USHPLHEMN | value: 'X' = x * 1 +0, A2L spg_uw_q0p00488_o1 = x * 0.0048828125 -1 | value: with the A2L conversion spg_uw_q0p00488_o1 (x * 0.0048828125 -1) the values equal the Focus RS (0.4844 vs 0.4844) |
| ME9_P1_1X25T05_P010C900 | USHPLHEMX | value: 'X' = x * 1 +0, A2L spg_uw_q0p00488_o1 = x * 0.0048828125 -1 | value: with the A2L conversion spg_uw_q0p00488_o1 (x * 0.0048828125 -1) the values equal the Focus RS (0.6797 vs 0.6797) |
| ME9_P1_1X25T05_P010C900 | FRINOFH | value: 'X' = x * 1 +0, A2L fak_ub_b16 = x * 0.0625 -0 | value: with the A2L conversion fak_ub_b16 (x * 0.0625 -0) the values equal the Focus RS (1.5 vs 1.5) |
| ME9_P1_1X25T05_P010C900 | RBELH | value: 'X' = x * 1 +0, A2L r_uw_q2 = x * 2 -0 | value: with the A2L conversion r_uw_q2 (x * 2 -0) the values equal the Focus RS (8450 vs 8450) |
| ME9_P1_1X25T05_P010C900 | RINHMX | value: 'X' = x * 1 +0, A2L r_uw_q2 = x * 2 -0 | value: with the A2L conversion r_uw_q2 (x * 2 -0) the values equal the Focus RS (1.2e+05 vs 1.2e+05) |
| ME9_P1_1X25T05_P010C900 | RKSPH | value: 'X' = x * 1 +0, A2L r_uw_q2 = x * 2 -0 | value: with the A2L conversion r_uw_q2 (x * 2 -0) the values equal the Focus RS (4.7e+04 vs 4.7e+04) |
| ME9_P1_1X25T05_P010C900 | THSRIH | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (1 vs 1) |
| ME9_P1_1X25T05_P010C900 | TRIAKTH | value: 'X' = x * 1 +0, A2L t100msxs_uw_b6553p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_uw_b6553p5 (x * 0.1 -0) the values equal the Focus RS (8 vs 8) |
| ME9_P1_1X25T05_P010C900 | TDRLLRHKX | value: 'X' = x * 1 +0, A2L t100msxs_ub_b25p5 = x * 0.1 -0 | value: with the A2L conversion t100msxs_ub_b25p5 (x * 0.1 -0) the values equal the Focus RS (0.5 vs 0.5) |
| ME9_P1_1X25T05_P010C900 | TLRHFRXMON | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (0.3 vs 0.3) |
| ME9_P1_1X25T05_P010C900 | DVFZGMX | value: 'X' = x * 1 +0, A2L vfzg_uw_b512 = x * 0.0078125 -0 | value: with the A2L conversion vfzg_uw_b512 (x * 0.0078125 -0) the values equal the Focus RS (0.3984 vs 0.3984) |
| ME9_P1_1X25T05_P010C900 | TDCFCDEN | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (100 vs 100) |
| ME9_P1_1X25T05_P010C900 | TDCFCNIOLA | value: 'X' = x * 1 +0, A2L t_q0p1 = x * 0.1 -0 | value: with the A2L conversion t_q0p1 (x * 0.1 -0) the values equal the Focus RS (90 vs 90) |
