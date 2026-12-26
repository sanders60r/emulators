# ME9 logging channels: scaling proof (17 Dec 2026)

Made by `me9/scaling.py --bench` (A2L, VIDA, bench; see its docstring) over the curated files of the
eight P1 programs, P020G200 and PS50F100: 793 channel rows, 81 names.

| verdict | rows |
|---|---|
| conflict | 10 |
| proven | 763 |
| unproven | 20 |

A2L = the Ford ME9 A2Ls in the archive (focus.a2l, project P050F100; P040C600), same Bosch names and
quantisations as the Volvo programs. VIDA = the identifier tables' scaling at the same RAM address.
Bench = physical input the bench applies against the converted reading (scalebench.py).

| channel | file conversion | programs | verdict | evidence (first program) | disagreement |
|---|---|---|---|---|---|
| B_ldimxr | byte x 1 +0 | 5 | unproven 5 |  |  |
| b_lrs | byte x 1 +0 | 10 | unproven 9, proven 1 | A2L focus.a2l B_lrs UBYTE B_TRUE (not linear / not byte-word: not compared); A2L Focus B_lrs UBYTE B_TRUE (not linear / not byte-word: not compared) |  |
| dlamatr_w | word x 0.000244140625 +0 signed | 11 | proven 11 | A2L focus.a2l dlamatr_w SWORD fak_sw_b8 agrees |  |
| fkmsdk_w | word x 6.103515625e-05 +0 | 11 | proven 11 | A2L focus.a2l fkmsdk_w UWORD fak_uw_b4 agrees; A2L focus.a2l fkmsdk_w UWORD fak_uw_b4 agrees; VIDA 0x1997 FKMSDK_W x*4/65536 agrees |  |
| fr_w | word x 3.051757812e-05 +0 | 11 | proven 11 | A2L focus.a2l fr_w UWORD fak_uw_b2 agrees; A2L focus.a2l fr_w UWORD fak_uw_b2 agrees; VIDA 0x105B FR_W x*0.00003052 agrees |  |
| fra_w | word x 3.051757812e-05 +0 | 11 | proven 11 | A2L focus.a2l fra_w UWORD fak_uw_b2 agrees; A2L focus.a2l fra_w UWORD fak_uw_b2 agrees; VIDA 0x105C FRA_W x*2.0/65535 agrees |  |
| frm_w | word x 3.051757812e-05 +0 | 11 | proven 11 | A2L focus.a2l frm_w UWORD fak_uw_b2 agrees; A2L focus.a2l frm_w UWORD fak_uw_b2 agrees; VIDA 0x1070 FRM_W x*2.0/65535 agrees |  |
| gangi | byte x 1 +0 | 11 | proven 11 | A2L focus.a2l gangi UBYTE dez agrees; A2L focus.a2l gangi UBYTE dez agrees; VIDA 0x1050 GANGI x*1 agrees |  |
| id_14AB | word x 0.001525878906 +0 | 10 | proven 10 | A2L focus.a2l tanwree_w UWORD tv_uw_b100 agrees; VIDA 0x14AB  x*100/65536 agrees |  |
| id_161A | word x 0.0078125 +0 signed | 10 | proven 10 | A2L focus.a2l dwnwa_w SWORD kw_q0p0078 agrees; VIDA 0x161A  x/128 agrees |  |
| id_161B | word x 0.0078125 +0 signed | 10 | proven 10 | A2L focus.a2l dwnwe_w SWORD kw_q0p0078 agrees; VIDA 0x161B  x/128 agrees |  |
| id_161D | byte x 1 +0 | 10 | proven 10 | A2L focus.a2l evz_austot UBYTE dez agrees; VIDA 0x161D  x*1 agrees |  |
| id_1892 | word x 0.0390625 +0 | 10 | proven 10 | A2L focus.a2l rinlsu_w UWORD r_q0p0391 agrees; VIDA 0x1892  x*2560/65536 agrees |  |
| id_18DB | word x 0.003051757812 +0 | 10 | proven 10 | A2L focus.a2l tahrlsu_w UWORD rel_uw_b200 agrees; VIDA 0x18DB  x*200/65536 agrees |  |
| id_1905 | word x 0.0244140625 +0 signed | 10 | conflict 10 | A2L focus.a2l wdkdlr_w UWORD relDK_q0p02441 agrees (sign differs: A2L unsigned); VIDA 0x1905  x*1600/65536 agrees | signed should be false (A2L UWORD) |
| id_1932 | word x 0.00152590219 +0 | 10 | proven 10 | A2L focus.a2l tanwraa_w UWORD tv_uw_b100 agrees; VIDA 0x1932  x*100/65535 agrees |  |
| lambts_w | word x 0.000244140625 +0 | 9 | proven 9 | A2L focus.a2l lambts_w UWORD fak_uw_b16 agrees |  |
| lamkh_w | word x 0.000244140625 +0 | 11 | proven 11 | A2L focus.a2l lamkh_w UWORD fak_q0p000244 agrees; VIDA 0x15B0  x*16/65536 agrees |  |
| lamsbg_w | word x 0.000244140625 +0 | 11 | proven 11 | A2L focus.a2l lamsbg_w UWORD fak_uw_b16 agrees |  |
| lamsoni_w | word x 0.000244140625 +0 | 11 | proven 11 | A2L focus.a2l lamsoni_w UWORD fak_uw_b16 agrees; A2L focus.a2l lamsoni_w UWORD fak_uw_b16 agrees; VIDA 0x1034 LAMSONI_W x*16/65536 agrees |  |
| lamsons_w | word x 0.000244140625 +0 | 11 | proven 11 | A2L focus.a2l lamsons_w UWORD fak_uw_b16 agrees; A2L focus.a2l lamsons_w UWORD fak_uw_b16 agrees; VIDA 0x12BB LAMSONS_W x*16/65536 agrees |  |
| ldagrid | byte x 1 +0 | 5 | unproven 2, proven 3 |  |  |
| ldimn_w | word x 0.005 +0 signed | 5 | proven 5 | A2L focus.a2l ldimn_w SWORD tv_sw_q0p005 agrees |  |
| ldimx_w | word x 0.005 +0 signed | 5 | proven 5 | A2L focus.a2l ldimx_w SWORD tv_sw_q0p005 agrees |  |
| ldimxak_w | word x 0.005 +0 signed | 10 | proven 10 | A2L focus.a2l ldimxak_w SWORD tv_sw_q0p005 agrees; A2L focus.a2l ldimxak_w SWORD tv_sw_q0p005 agrees; VIDA 0x15E7  x*0.005 agrees; VIDA 0x15E8 LDIMXAK_W x*0.005 agrees |  |
| ldimxr_w | word x 0.005 +0 signed | 5 | proven 5 | A2L focus.a2l ldimxr_w SWORD tv_sw_q0p005 agrees |  |
| ldimxrk_w | word x 0.005 +0 signed | 5 | proven 5 | A2L focus.a2l ldimxrk_w SWORD tv_sw_q0p005 agrees |  |
| lditv_w | word x 0.005 +0 signed | 10 | proven 10 | A2L focus.a2l lditv_w SWORD tv_sw_q0p005 agrees |  |
| ldrkd_w | word x 0.05 +0 | 4 | proven 4 | A2L focus.a2l ldrkd_w UWORD rel_uw_b3276p75 agrees |  |
| ldrki_w | word x 0.05 +0 | 5 | proven 5 | A2L focus.a2l ldrki_w UWORD rel_uw_b3276p75 agrees |  |
| ldrkp_w | word x 0.05 +0 | 4 | proven 4 | A2L focus.a2l ldrkp_w UWORD rel_uw_b3276p75 agrees |  |
| ldtv | word x 0.005 +0 signed | 11 | proven 11 | A2L focus.a2l ldtv SWORD tv_sw_q0p005 agrees; VIDA 0x158F  x*0.005 agrees |  |
| ldtvm | byte x 0.390625 +0 | 11 | proven 11 | A2L focus.a2l ldtvm UBYTE tv_ub_b100 agrees; A2L focus.a2l ldtvm UBYTE tv_ub_b100 agrees; VIDA 0x1037 LDTVM x*100/256 agrees |  |
| ldtvr_w | word x 0.005 +0 signed | 9 | proven 9 | A2L focus.a2l ldtvr_w SWORD tv_sw_q0p005 agrees |  |
| mifa_w | word x 0.001525878906 +0 | 11 | proven 11 | A2L focus.a2l mifa_w UWORD rel_uw_b100 agrees; A2L focus.a2l mifa_w UWORD rel_uw_b100 agrees; VIDA 0x12CB MIFA_W x*100/65536 agrees |  |
| miist_w | word x 0.001525878906 +0 | 11 | proven 11 | A2L focus.a2l miist_w UWORD rel_uw_b100 agrees; A2L focus.a2l miist_w UWORD rel_uw_b100 agrees; VIDA 0x12CD MIIST_W x*100/65536 agrees |  |
| miopt_w | word x 0.001525878906 +0 | 11 | proven 11 | A2L focus.a2l miopt_w UWORD rel_uw_b100 agrees; A2L focus.a2l miopt_w UWORD rel_uw_b100 agrees; VIDA 0x1076 MIOPT_W x*100/65536 agrees |  |
| misolv_w | word x 0.001525878906 +0 | 11 | proven 11 | A2L focus.a2l misolv_w UWORD rel_uw_b100 agrees; A2L focus.a2l misolv_w UWORD rel_uw_b100 agrees; VIDA 0x13C9 MISOLV_W x*100/65536 agrees |  |
| mizsolv_w | word x 0.001525878906 +0 | 9 | proven 9 | A2L focus.a2l mizsolv_w UWORD rel_uw_b100 agrees; A2L focus.a2l mizsolv_w UWORD rel_uw_b100 agrees; VIDA 0x13CA MIZSOLV_W x*100/65536 agrees |  |
| msdk_w | word x 0.1 +0 | 11 | proven 11 | A2L focus.a2l msdk_w UWORD m_uw_b6553p5 agrees; A2L focus.a2l msdk_w UWORD m_uw_b6553p5 agrees; VIDA 0x12B5 MSDK_W x*0.1 agrees |  |
| mshfm_w | word x 0.1 +0 | 11 | proven 11 | A2L focus.a2l mshfm_w UWORD m_uw_b6553p5 agrees; A2L focus.a2l mshfm_w UWORD m_uw_b6553p5 agrees; VIDA 0x10AE MSHFM_W x*0.1 agrees |  |
| nmot_w | word x 0.25 +0 | 11 | proven 11 | A2L focus.a2l nmot_w UWORD nmot_uw_q0p25 agrees; A2L focus.a2l nmot_w UWORD nmot_uw_q0p25 agrees; VIDA 0x10A4 NMOT_W x*0.25 agrees; bench: nmot_w read / bench set: 1.2e+03/1.2e+03, 800/800, 800/800, 800/800, 2e+03/2e+03, 2e+03/2e+03 |  |
| pistnd_w | word x 0.1 +0 | 5 | proven 5 | A2L focus.a2l pistnd_w UWORD p_q0p1 agrees; VIDA 0x1634  x*1/10 agrees |  |
| plsol_w | word x 0.0390625 +0 | 11 | proven 11 | A2L focus.a2l plsol_w UWORD p_uw_q0p039 agrees; VIDA 0x16B9  x*10/256 agrees |  |
| plsolr_w | word x 0.0390625 +0 | 9 | proven 9 | A2L focus.a2l plsolr_w UWORD p_uw_q0p039 agrees |  |
| ps_w | word x 0.0390625 +0 | 11 | proven 11 | A2L focus.a2l ps_w UWORD p_uw_q0p039 agrees; A2L focus.a2l ps_w UWORD p_uw_q0p039 agrees; VIDA 0x11EE PS_W x*10/256 agrees |  |
| psollnd_w | word x 0.1 +0 | 11 | proven 11 | A2L focus.a2l psollnd_w UWORD p_q0p1 agrees; VIDA 0x1633  x*0.1 agrees |  |
| pssol_w | word x 0.0390625 +0 | 11 | proven 11 | A2L focus.a2l pssol_w UWORD p_uw_q0p039 agrees |  |
| pu_w | word x 0.0390625 +0 | 11 | proven 11 | A2L focus.a2l pu_w UWORD p_uw_q0p039 agrees; A2L focus.a2l pu_w UWORD p_uw_q0p039 agrees; VIDA 0x11EF PU_W x*10/256 agrees |  |
| pvd_w | word x 0.078125 +0 | 11 | proven 11 | A2L focus.a2l pvd_w UWORD p_uw_q0p078 agrees; VIDA 0x196C pvd_w x*20/256 agrees |  |
| pvdkds_w | word x 0.0390625 +0 | 11 | proven 11 | A2L focus.a2l pvdkds_w UWORD p_uw_q0p039 agrees; A2L focus.a2l pvdkds_w UWORD p_uw_q0p039 agrees; VIDA 0x1125 PVDKDS_W x*10/256 agrees |  |
| rl_w | word x 0.0234375 +0 | 11 | proven 11 | A2L focus.a2l rl_w UWORD rel_uw_q0p0234 agrees; A2L focus.a2l rl_w UWORD rel_uw_q0p0234 agrees; VIDA 0x10B5 RL_W x*0.75/32 agrees |  |
| rlmax_w | word x 0.0234375 +0 | 11 | proven 11 | A2L focus.a2l rlmax_w UWORD rel_uw_q0p0234 agrees; VIDA 0x1596  x*0.75/32 agrees |  |
| rlsol_w | word x 0.0234375 +0 | 11 | proven 11 | A2L focus.a2l rlsol_w UWORD rel_uw_q0p0234 agrees; VIDA 0x1598  x*0.75/32 agrees |  |
| tabgm_w | word x 0.01953125 -50 | 11 | proven 11 | A2L focus.a2l tabgm_w UWORD temp_uw_q0p0195_o50 agrees; A2L focus.a2l tabgm_w UWORD temp_uw_q0p0195_o50 agrees |  |
| tans | byte x 0.75 -48 | 11 | proven 11 | A2L focus.a2l tans UBYTE temp_ub_q0p75_o48 agrees; A2L focus.a2l tans UBYTE temp_ub_q0p75_o48 agrees; VIDA 0x1028 TANS x*0.75-48 agrees |  |
| tapcm_w | word x 0.001525878906 +0 | 11 | proven 11 | A2L focus.a2l tapcm_w UWORD rel_uw_b100 agrees; VIDA 0x172A  x*100/65535 agrees |  |
| te_w | word x 0.016 +0 | 9 | proven 7, unproven 2 | VIDA 0x1930  x*0.000016 agrees |  |
| tkatm_w | word x 0.01953125 -50 | 11 | proven 11 | A2L focus.a2l tkatm_w UWORD temp_uw_q0p0195_o50 agrees; A2L focus.a2l tkatm_w UWORD temp_uw_q0p0195_o50 agrees |  |
| tmot | byte x 0.75 -48 | 11 | proven 11 | A2L focus.a2l tmot UBYTE temp_ub_q0p75_o48 agrees; A2L focus.a2l tmot UBYTE temp_ub_q0p75_o48 agrees; VIDA 0x1018 TMOT x*0.75-48 agrees |  |
| tmotlin | byte x 0.75 -48 | 11 | proven 11 | A2L focus.a2l tmotlin UBYTE temp_ub_q0p75_o48 agrees; A2L focus.a2l tmotlin UBYTE temp_ub_q0p75_o48 agrees; VIDA 0x10D8 TMOTLIN x*0.75-48 agrees |  |
| twilam_w | word x 0.0234375 -273.15 | 11 | proven 11 | A2L focus.a2l twilam_w UWORD temp_q0p0234_o273 agrees |  |
| twistm_w | word x 0.0234375 -273.15 | 11 | proven 11 | A2L focus.a2l twistm_w UWORD temp_q0p0234_o273 agrees |  |
| ub | byte x 0.0942 +0 | 11 | proven 11 | A2L focus.a2l ub UBYTE spg_ubatt agrees; A2L focus.a2l ub UBYTE spg_ubatt agrees; VIDA 0x100A UB x*1/10.6113989637306 agrees; bench: ub read / bench set: 14/14, 14/14, 14/14, 14/14, 14/14, 14/14 |  |
| uhfm_w | word x 0.0048828125 +0 | 7 | proven 7 | A2L focus.a2l uhfm_w UWORD spg_uw_q0p00488 agrees; A2L focus.a2l uhfm_w UWORD spg_uw_q0p00488 agrees; VIDA 0x10DF UHFM_W x*5/1024 agrees; bench: uhfm_w read / bench set: 1.86/1.86, 1.68/1.69, 1.63/1.63, 1.64/1.64, 2.65/2.65, 2.65/2.65 |  |
| upndm_w | word x 0.072479248 -69 | 9 | proven 7, unproven 2 | A2L focus.a2l upndm_w UWORD spg_q0p000305 gives the sensor voltage (V x 0.0003051757812); the file converts to kPa; VIDA 0x1724  x*0.0724792480-69 agrees |  |
| ushk | byte x 0.005215686275 -0.2 | 10 | proven 10 | A2L focus.a2l ushk UBYTE spg_ub_q0p0052_o0p2 agrees; bench: ushk read / bench set: 0.447/0.45, 0.447/0.45, 0.447/0.45, 0.447/0.45, 0.447/0.45, 0.447/0.45 |  |
| uulsuv_w | word x 0.0048828125 +0 | 10 | proven 10 | A2L focus.a2l uulsuv_w UWORD spg_uw_q0p00488 agrees; bench: uulsuv_w read / bench set: 1.5/1.5, 1.5/1.5, 1.5/1.5, 1.5/1.5, 1.5/1.5, 1.01/1.01 |  |
| vfzg_w | word x 0.0078125 +0 | 11 | proven 11 | A2L focus.a2l vfzg_w UWORD vfzg_uw_b512 agrees; A2L focus.a2l vfzg_w UWORD vfzg_uw_b512 agrees; VIDA 0x10A5 VFZG_W x*512/65536 agrees |  |
| wdkba | byte x 0.3921568627 +0 | 11 | proven 11 | A2L focus.a2l wdkba UBYTE relDK_ub_b100 agrees; A2L focus.a2l wdkba UBYTE relDK_ub_b100 agrees; VIDA 0x1058 WDKBA x*100/255 agrees |  |
| wkrm | byte x -0.75 +0 | 11 | proven 11 | A2L focus.a2l wkrm UBYTE zw_ub_qn0p75 agrees |  |
| wkrma | byte x -0.75 +0 | 11 | proven 11 | A2L focus.a2l wkrma UBYTE zw_ub_qn0p75 agrees |  |
| wnwe_w | word x 0.0078125 +0 signed | 11 | proven 11 | A2L focus.a2l wnwe_w SWORD kw_q0p0078 agrees; VIDA 0x15F4  x/128 agrees |  |
| wnwsa_w | word x 0.0078125 +0 signed | 11 | proven 11 | A2L focus.a2l wnwsa_w SWORD kw_sw_q0p0078 agrees; VIDA 0x15F5  x/128 agrees |  |
| wnwse_w | word x 0.0078125 +0 signed | 11 | proven 11 | A2L focus.a2l wnwse_w SWORD kw_sw_q0p0078 agrees; VIDA 0x15F6  x/128 agrees |  |
| wped_w | word x 0.00152590219 +0 | 11 | proven 11 | A2L focus.a2l wped_w UWORD relPED_uw_b100 agrees |  |
| zwbas | byte x 0.75 +0 signed | 9 | proven 9 | A2L focus.a2l zwbas SBYTE zw_sb_q0p75 agrees; VIDA 0x15B1  x*191.25/255 agrees |  |
| zwist | byte x 0.75 +0 signed | 11 | proven 11 | A2L focus.a2l zwist SBYTE zw_sb_q0p75 agrees; A2L focus.a2l zwist SBYTE zw_sb_q0p75 agrees; VIDA 0x1060 ZWIST x*191.25/255 agrees |  |
| zwopt | byte x 0.75 +0 signed | 11 | proven 11 | A2L focus.a2l zwopt SBYTE zw_sb_q0p75 agrees; VIDA 0x14BE  x*191.25/255 agrees |  |
| zwout | byte x 0.75 +0 signed | 11 | proven 11 | A2L focus.a2l zwout SBYTE zw_sb_q0p75 agrees; A2L focus.a2l zwout SBYTE zw_sb_q0p75 agrees; VIDA 0x1036 ZWOUT x*191.25/255 agrees |  |
| zwsol | byte x 0.75 +0 signed | 6 | proven 6 | A2L focus.a2l zwsol SBYTE zw_sb_q0p75 agrees |  |

## Addresses: PS50F100 against its own A2L

focus.a2l is project P050F100, the Focus RS family: its ECU_ADDRESS for each Bosch name was
compared with the addresses carried to PS50F100 by code matching (xport.py, tools/xportid.py).
- Curated file: 68 of 69 named channels at the A2L's address (the other 11 have no Bosch name
  in the A2L: identifier channels, te_w, ldagrid, B_ldimxr).
- Carried identifiers (xport/PS50F100_ids.csv): 24 of 25 are the A2L measurement the identifier
  names (rinlsu_w, tahrlsu_w, dwnwe_w, dwnwa_w, tanwree_w, tanwraa_w, wnwkwe_w, wnwkwa_w, B_nws,
  evz_austot, wdkdlr_w, lamsoni_w, uulsuv_w, ushk, rl_w, rk_w, fr_w, frm_w, lamsons_w, B_hshe,
  B_sbbvk, wnwse_w, wnwsa_w, B_hstlsua ...).
- Wrong: b_lrs (identifier 0x1048, the 2-vote one marked [check]). Carried 0x8034AE is the
  boost-control bit byte (bbldrAusBits); the A2L has B_lrs at 0x7FAA45, bit mask 0x01.

## Fixes this proves (applied in item 4)
- id_1905 (wdkdlr_w, throttle set point): signed -> false in all 10 files (A2L UWORD).
- PS50F100 b_lrs: address 0x7FAA45 (bit 0), not 0x8034AE; xport/PS50F100_ids.csv likewise.
- The identifier channels get their Bosch names from the A2L (rinlsu_w, tahrlsu_w, dwnwe_w,
  dwnwa_w, tanwree_w, tanwraa_w, evz_austot, wdkdlr_w): scaling.ID_BOSCH.
Not provable here: B_ldimxr and ldagrid (raw bytes, no conversion), b_lrs as a bit (the logging
format has no bit mask; logged as the whole byte, the bit named in the description).
