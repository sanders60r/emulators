import sys, types
sys.path.insert(0, r"D:/Foundation/emulators/me7/vj2534")
import server
CEM = server.CEM

def fold8(s):
    s &= 0xFFFFFFFF
    while s >> 8:
        s = (s & 0xFF) + ((s >> 8) & 0xFF) + ((s >> 16) & 0xFF) + ((s >> 24) & 0xFF)
    return s & 0xFF

class Stub:
    def __init__(self):
        self.cem_cfg = bytearray(server.default_car_config())
        self.cem_vehinfo = bytearray(255); self.cem_vehinfo[0:17] = b"YV1RH527X5EMU0000"
        self.cem_flash = None; self.cem_wraddr = 0; self.cem_pbl = False
        self.replies = []
    def _queue_raw(self, data): self.replies.append(bytes(data))
# bind the real methods under test
Stub._cem_boot = server.Device._cem_boot
Stub._cem_commit_flash = server.Device._cem_commit_flash

def f(cmd, *rest):
    return bytes([CEM, cmd] + list(rest)) + bytes(8 - 2 - len(rest))
def addr_bytes(a): return [(a>>24)&0xFF,(a>>16)&0xFF,(a>>8)&0xFF,a&0xFF]
def move(a): return f(0x9C, *addr_bytes(a))
def datframes(block):
    out=[]
    for i in range(0,len(block),6):
        ch=block[i:i+6]; out.append(f(0xA8+len(ch), *ch))
    return out

def write_chunk(dev, addr, block):
    dev._cem_boot(move(addr))
    for fr in datframes(block): dev._cem_boot(fr)
    dev._cem_boot(move(addr))                       # second move (as transferData does)
    end = addr + len(block)
    dev._cem_boot(f(0xB4, *addr_bytes(end)))        # checksum request

BASE=0xFFA000
# ---- Case 1: full, safe write (both blocks) ----
d = Stub()
orig_cfg = bytes(d.cem_cfg); orig_veh = bytes(d.cem_vehinfo)
new_cfg = bytearray(orig_cfg); new_cfg[7] = 0x02 if new_cfg[7]!=0x02 else 0x03   # change gearbox-type byte (7-DF)
new_cfg[1] = sum(new_cfg[2:142]) & 0xFF                                          # fix checksum
d._cem_boot(f(0xC0))                                     # start PBL
d._cem_boot(move(BASE)); d._cem_boot(f(0xF8))            # erase sector
write_chunk(d, 0xFFA000, orig_veh)                       # restore vehicle-info
write_chunk(d, 0xFFA100, bytes(new_cfg))                 # write edited config
d._cem_commit_flash()                                    # FF C8 commit

# checks
c6 = d.replies[0][:2] == bytes([CEM,0xC6])
# collect checksum (B1) replies
b1 = [r for r in d.replies if r[1]==0xB1]
cs_ok = (b1[0][2]==fold8(sum(orig_veh))) and (b1[1][2]==fold8(sum(new_cfg)))
f9 = any(r[1]==0xF9 for r in d.replies)
print("Case1 safe write:")
print("  start-PBL C6 reply:", c6)
print("  erase F9 reply:", f9)
print("  checksum replies match C++ fold:", cs_ok, [hex(x[2]) for x in b1])
print("  config updated:", bytes(d.cem_cfg)==bytes(new_cfg))
print("  VIN/vehicle-info preserved:", bytes(d.cem_vehinfo)==orig_veh)
case1 = c6 and f9 and cs_ok and bytes(d.cem_cfg)==bytes(new_cfg) and bytes(d.cem_vehinfo)==orig_veh

# ---- Case 2: UNSAFE write (config only, vehicle-info dropped) -> model must show VIN lost ----
d2 = Stub()
d2._cem_boot(f(0xC0)); d2._cem_boot(move(BASE)); d2._cem_boot(f(0xF8))
write_chunk(d2, 0xFFA100, bytes(new_cfg))                # ONLY config, skip vehinfo
d2._cem_commit_flash()
vin_lost = bytes(d2.cem_vehinfo) == b"\xff"*255
print("Case2 unsafe write (VIN block dropped): model reports VIN lost:", vin_lost)

# ---- Case 3: live 0xBB VIN read (no dump) -> write can restore VIN without an external dump ----
Stub._cem_mem = server.Device._cem_mem
Stub._cem_dispatch = server.Device._cem_dispatch
def _cap_d2(self, data): self.d2.append(bytes(data))
Stub._queue_d2 = _cap_d2
d3 = Stub(); d3.d2 = []
# (a) the dispatch answers a 0xBB read with the echo + the vehicle-info bytes
d3._cem_dispatch(bytes([CEM, 0xBB, 0xFF, 0xA0, 0x00, 0xFF]))
reply = d3.d2[-1]
echo_ok = reply[:6] == bytes([CEM, 0xFB, 0xFF, 0xA0, 0x00, 0xFF])
data_ok = reply[6:] == bytes(d3.cem_vehinfo)
# (b) Antler reads it in 8-byte chunks (like D2ReaderME7Memory) and reassembles the 255-byte block
live = bytearray()
for a in range(0, 255, 8):
    n = min(8, 255 - a)
    live += d3._cem_mem(0xFFA000 + a, n)
chunk_ok = bytes(live) == bytes(d3.cem_vehinfo)
# (c) validation Antler applies: the live block must contain this car's VIN
vin_in_live = b"YV1RH527X5EMU0000" in bytes(live)
# (d) the config cross-check that proves 0xBB reads the right flash: 0xBB@0xFFA100 == the B9 FC config
cfg_live = bytearray()
for a in range(0, len(d3.cem_cfg), 8):
    n = min(8, len(d3.cem_cfg) - a)
    cfg_live += d3._cem_mem(0xFFA100 + a, n)
cfg_crosscheck = bytes(cfg_live) == bytes(d3.cem_cfg)
print("Case3 live 0xBB VIN read (no dump needed):")
print("  0xBB reply echo correct:", echo_ok)
print("  0xBB reply returns vehicle-info bytes:", data_ok)
print("  8-byte chunked read reassembles 255-byte block:", chunk_ok)
print("  live block contains the car's VIN (write-gate validation):", vin_in_live)
print("  0xBB@0xFFA100 config matches B9 FC (proves 0xBB reads the right flash):", cfg_crosscheck)
case3 = echo_ok and data_ok and chunk_ok and vin_in_live and cfg_crosscheck

# ---- Case 4: full-flash dump address math (0xBB sweep of 0xFB0000..0xFFFFFF -> 320 KB bin) ----
# Antler's "Dump full CEM" reads base 0xFB0000, 0x50000 bytes, 128/req. Config must land at dump offset
# 0x4A100 (addr 0xFFA100) and the VIN block at 0x4A000 (addr 0xFFA000), i.e. a standard M30855F layout.
BASE_DUMP, TOTAL = 0xFB0000, 0x50000
binout = bytearray()
for off in range(0, TOTAL, 0x80):
    n = min(0x80, TOTAL - off)
    binout += d3._cem_mem(BASE_DUMP + off, n)
size_ok = len(binout) == TOTAL
cfg_at = bytes(binout[0x4A100:0x4A100 + len(d3.cem_cfg)]) == bytes(d3.cem_cfg)
vin_at = bytes(binout[0x4A000:0x4A000 + 255]) == bytes(d3.cem_vehinfo)
print("Case4 full-dump address math (0xFB0000 + 320 KB):")
print("  dump is 320 KB:", size_ok)
print("  config at dump offset 0x4A100:", cfg_at)
print("  VIN block at dump offset 0x4A000:", vin_at)
case4 = size_ok and cfg_at and vin_at

# ---- Case 5: programming-mode read (0xBC) returns the VIN block, as the dump/write now use ----
# Antler enters prog mode + startPBL, then reads with 0xBC (6 bytes/frame) off the 0xFFA000 window.
d5 = Stub()
d5._cem_boot(f(0xC0))                                   # start PBL (also inits the 0x2000 flash window)
def bc(addr): return f(0xBC, (addr >> 24) & 0xFF, (addr >> 16) & 0xFF, (addr >> 8) & 0xFF, addr & 0xFF)
vin_block = bytearray()
for off in range(0, 255, 6):
    d5.replies = []
    d5._cem_boot(bc(0xFFA000 + off))
    rep = d5.replies[-1]                                # [CEM, 0xFC, data...]
    take = min(6, 255 - off)
    vin_block += rep[2:2 + take]
bc_echo = d5.replies[-1][1] == 0xFC
bc_ok = bytes(vin_block) == bytes(d5.cem_vehinfo)
print("Case5 prog-mode read (0xBC) returns the VIN block in programming mode:")
print("  0xFC reply code:", bc_echo)
print("  reassembled 255-byte block == VIN block:", bc_ok)
case5 = bc_echo and bc_ok

allpass = case1 and vin_lost and case3 and case4 and case5
print("\nALL PASS:", allpass)
sys.exit(0 if allpass else 1)
