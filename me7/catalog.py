"""One bin and one library entry per software: B[sw] = bin path, X[sw] = library
prefix (append _Params.xml / _PID_RAM.csv). Paths come from paths.py, so this
works on the PC (D:\\Foundation\\ECU_File_Archive) and on Claude's staged copy."""
import glob
from paths import ARCHIVE, LIBRARY

F = ARCHIVE + '/Flash Bins/'
OLD, NEW = LIBRARY + '/-2004 identifiers/', LIBRARY + '/2005+ identifiers/'

def _g(pat):
    hits = sorted(glob.glob(F + pat))
    if not hits:
        raise FileNotFoundError(F + pat)
    return hits[0]

BINS = {
    # 50 series
    '50GPHJ': 'Stock/50-series/50GPHJ/23GPPVD0*/50GPHJ-M66-R-US-Factory.bin',
    '50GSHJ': 'Stock/50-series/50GSHJ/22GSI*/2005 V70R Stock Readout.bin',
    '50GMHJ': 'Stock/50-series/50GMHJ/23GMJVD0*/factory.bin',
    '50GRHJ': '50-series/50GRHJ/22GRDVD0*/S60R-2005-*.bin',
    '50GNHJ': "50-series/50GNHJ/23GNMVD0*/Riv'sR.bin",          # the archive's only 50GNHJ read
    '50QFHJ': 'Stock/50-series/50QFHJ/E2QFQVD0*/Probable*/moose file read.bin',
    '50QGHJ': 'Stock/50-series/50QGHJ/CBQGTVD0*/Probable*/2004_S60R_stock.bin',
    '50QHHJ': 'Stock/50-series/50QHHJ/CBQHCVD0*/50QHHJ_Stock.bin',
    '50QKHJ': 'Stock/50-series/50QKHJ/CDQKG*/stockvolvo.bin',
    # 50WRHJ: one stock read per code build (Volvo ident 70195xx; the logging files follow the build)
    '50WRHJ-H8': 'Stock/50-series/50WRHJ/72WRA/Probable*/V70R-BASEMAP-ORIGINAL.bin',
    '50WRHJ-H9Z': 'Stock/50-series/50WRHJ/23WRA/Build B/23WRA-MAN-AWD-US.bin',
    '50WRHJ-H10': 'Stock/50-series/50WRHJ/23WRA/Build A/stock06rM66-wrhj.bin',
    '50WRHJ-Z5': 'Stock/50-series/50WRHJ/82WRA/Probable*A/Pacman22Stock.bin',
    '50WRHJ-Z6': 'Stock/50-series/50WRHJ/82WRA/Build B/stock read out.bin',
    '50WRHJ-Z8Z': 'Stock/50-series/50WRHJ/53WRA/VolvoS60T5.bin',
    # 40 series
    '40GPHJ': 'Stock/40-series/40GPHJ/*/*/adrianStock.bin',
    '40GSHJ': 'Stock/40-series/40GSHJ/*/*/YV1SW595261533848_STOCK_SW.bin',
    '40GMHJ': 'Stock/40-series/40GMHJ/*/*/apr19 stock ecu flash.bin',
    '40LLHJ': 'Stock/40-series/40LLHJ/*/*/KelvinV70T5 ori.bin',
    '40LPHJ': 'Stock/40-series/40LPHJ/*/*/hunterxc70.bin',
    '40LRHJ': 'Stock/40-series/40LRHJ/*/scottStockdecrypt.bin',
    '40LNHJ': '40-series/40LNHJ/ECLNGVD0*/Factory Readout.bin',
    '40LISC': '40-series/40LISC/HCLIBVD0*/2.5t 2003 stock.bin',
    '40LKMA': '40-series/40LKMA/HRLKJVD0*/B5254T2_AWD_Aut_Bosch666_210hp.bin',
    # 20 series
    '20FWHJ': 'Stock/20-series/20FWHJ/81FWOVD0*/20fwhj stock.bin',
    '20FMFP': '20-series/20FMFP/51FMA*/S60T5_stock.bin',
    '20FKTH': '20-series/20FKTH/51FKF*/Bosch ME7 2.3T 250 HP.Bin',
    '20FVHJ': '20-series/20FVHJ/L1FVOVD0*/VOLVO_V70_2.0Torig.bin',
    '20FEMH': '2x-series/2XFEMH/H1FEA*/stock tretiak flash 20 femh.bin',
    '20NHHJ': '20-series/20NHHJ/A0NHBVD0*/29f800bb ori.bin',
    '20NCHJ': 'Stock/20-series/20NCHJ/*/stock1.bin',
    '20NKHJ': 'Stock/20-series/20NKHJ/*/kevinstock.bin',
    '20KPSC': 'Stock/20-series/20KPSC/*/*/stockread.bin',
    '20KTHJ': 'Stock/20-series/20KTHJ/K0KTCVD0*/*.bin',
    '20NDMA': '20-series/20NDMA/K3NDPVD0*/2003T5M.bin',
    '20NGHJ': '20-series/20NGHJ/F3NGHVD0*/20NGHJ-02+2.3T5-MAN-US.bin',
    '20L0MH': '20-series/20L0MH/41L0XJI0*/bekah  20l0mhde.a2l.bin',
    '20R1HJ': '20-series/20R1HJ/21R1OVD0*/*20R1HJ_a2l_TUN.bin',
    '20N0MH': '20-series/20N0MH/21N0CJI0*/_incomplete or odd-size reads/Flash.bin',
    # 10 series
    '10ERHJ': 'Stock/10-series/10ERHJ/10ER0000/andrew_00r_hilton.bin',
    '10EVHJ': '10-series/10EVHJ/ZDEVIVD0*/2002_C70.bin',
    '10J0MG': '10-series/10J0MG/15J0EAA0*/*.bin',
    '10MMHJ': '10-series/10MMHJ/*/flash.bin',
    '10R1HJ': '10-series/10R1HJ/10R10000/StockBin.bin',
    # 1x / 0x / 00 series (P80 / early six)
    '1XEBMH': '1x-series/1XEBMH/F1EBI*/C70_T5_2000_orig.BIN',
    '1XEIMH': '1x-series/1XEIMH/JAEIR*/B5234T3_240hp_2000_Aut_4wd_Bosch_272.bin',
    '1XEKMH': '1x-series/1XEKMH/EBEKBJK0*/B5244T_193hp_2000_AWD_Bosch272.bin',
    '00ENFP': '00-series/00ENFP/T0ENA*/B6284T_272hp_2000_2wd_aut_Bosch272.bin',
    '00EPFP': '00-series/00EPFP/T2EPA*/B6284T AUT 2WD Bosch 829.bin',
    '00EVHJ': '00-series/00EVHJ/00EV0000/00EVHJ Ori.bin',
    '0XEKMH': '0x-series/0XEKMH/T0EKALB0*/B6284TAut.bin',
    # 30 / 60 series (six-cylinder)
    '30EUHJ': '30-series/30EUHJ/S1EUPVD0*/s80 2.9 NA flash.bin',
    '30NESC': '30-series/30NESC/S0NEEVD0*/29F800BB.bin',
    '60GPHJ': '60-series/60GPHJ/04GPRVD0*/29F800 Ori.bin',
    '60GSHJ': '60-series/60GSHJ/0TGSIHJ0*/29F800 Donor.bin',
    '60LPHJ': '60-series/60LPHJ/TRLPDVD0*/VOLVO XC90 ECU FLASH 29F800(2).bin',
    '60LRHJ': '60-series/60LRHJ/TTLRIHJC*/B6294T.bin',
}
NEW_IDS = {'40GPHJ', '40GSHJ', '40GMHJ', '50GPHJ', '50GSHJ', '50GMHJ', '50GRHJ', '50GNHJ', '60GPHJ', '60GSHJ'}

def bin_path(sw):
    return _g(BINS[sw])

def lib(sw):
    if sw.startswith('50WRHJ-'):                 # 50WRHJ-H10 -> 2005+ identifiers/50WRHJ_H10/50WRHJ-H10
        return NEW + '%s/%s' % (sw.replace('-', '_'), sw)
    return (NEW if sw in NEW_IDS else OLD) + '%s/%s' % (sw, sw)

def B(sw):
    return bin_path(sw)

def X(sw):
    return lib(sw)
