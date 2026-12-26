"""stuck_listen.py: hold a connection to emuserver.py (--keep --echo-fail-baud 124800) after a job got the ECU stuck, and
count what the ECU sends for 2 minutes. Result: 07 every 30 ms for as long as it runs (no retry limit, no reset);
only an ignition cycle ends it. Port 5720."""
import socket,struct,time
s=socket.create_connection(('127.0.0.1',5720)); s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
def rd(n,ms):
    s.sendall(b'R'+struct.pack('<HI',n,ms)); k=struct.unpack('<H',s.recv(2))[0]; d=b''
    while len(d)<k: d+=s.recv(k-len(d))
    return d
s.sendall(b'C'+struct.pack('<I',124800))
t0=time.time(); per=[]
while time.time()-t0<120:
    t=time.time(); n=0; last=b''
    while time.time()-t<10:
        d=rd(512,200); n+=len(d); last=d[-4:] or last
    per.append((round(time.time()-t0),n,last.hex()))
    print('t=%3ds bytes in last 10 s: %d  last %s'%per[-1],flush=True)
s.sendall(b'Q'); k=struct.unpack('<H',s.recv(2))[0]; print(s.recv(k).decode())
