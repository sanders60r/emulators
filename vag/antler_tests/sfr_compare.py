"""sfr_compare.py: CPU registers at key-on, car (CarDay11 sfr_keyon / esfr_keyon) against the IROM emulator. Paths at the top
are the workspace ones; edit them. Result: RP0H 0xC1 on the car (bit 5 = 0), SSCBR 0x0A, input pins listed in the README."""
import sys
sys.path[:0]=['/home/claude/vagemu/fastcore','/home/claude/vagemu','/home/claude/vagemu/me7suite']
from emu_kline_fast import FastECU
from c166dis import SFR
D='/home/claude/in160/car/CarDay Tests/CarDay11/car-day 20261127-1721/'
sfr=open(D+'sfr_keyon.bin','rb').read(); esfr=open(D+'esfr_keyon.bin','rb').read()
R='/home/claude/rep2/antler_report_20261130_190242/VAG/'
fl=open(R+'flash_20261130_184044.bin','rb').read(); ee=open(R+'eeprom_20261130_183847.bin','rb').read()
ir=open('/home/claude/irom/irom.bin','rb').read()
adc={0: 0, 1: 155, 3: 868, 4: 480, 6: 306, 8: 147, 9: 74, 5: 664, 10: 566, 14: 537, 13: 920}
e=FastECU(fl,ee,irom=ir,rp0h=0xC0,boot_ms=10)
for ch,raw in adc.items(): e.L.cpu_set_adc(e.h,ch,raw)
e.run_until(6)
i=e.e.cpu.iram
names={}
for a,n in SFR.items(): names[a]=n
# ESFRs are not in SFR dict maybe; add common ones
names.update({0xF024:'XPERCON',0xF108:'RP0H',0xF0A0:'ADDAT2',0xF1C0:'EXICON',0xF1C4:'XP0IC',0xF186:'?'} )
volatile=('T','CC','ADDAT','S0RBUF','S0TBUF','SSCRB','SSCTB','CP','SP','PSW','IP','CSP','MDH','MDL','DPP','ZEROS','ONES','PECC','SRCP','DSTP','TFR','WDT','MDC')
rows=[]
for base,data in ((0xFE00,sfr),(0xF000,esfr)):
    for k in range(0,len(data),2):
        a=base+k; car=data[k]|data[k+1]<<8; emu=i[a]|i[a+1]<<8
        n=names.get(a,'')
        if car==emu: continue
        if n and any(n.startswith(v) for v in volatile) and n not in ('T2CON','T3CON','T4CON','T5CON','T6CON','T01CON','T78CON','CCM0','CCM1','CCM2','CCM3','CCM4','CCM5','CCM6','CCM7'): continue
        rows.append((a,n,car,emu))
print('registers that differ (car key-on vs emulator key-on), volatile ones left out:',len(rows))
for a,n,c,m in rows: print('  %04X %-10s car %04X emu %04X'%(a,n,c,m))
