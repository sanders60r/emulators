"""Headless-Chrome replacement for run_patcher.js (node is not installed on this PC; from the
project review, 17 Dec 2026: proof/review-ms-la-o2/runner/run_patcher_edge.py).
python run_patcher_chrome.py <patcher.html> <in.bin> <out.bin> [extra-js]
Copies the patcher HTML to scratch with the bin inlined as base64 and a driver
script appended, runs msedge --headless --dump-dom, decodes the output blob."""
import sys, os, base64, subprocess, re, tempfile, uuid, shutil
EDGE = os.environ.get('ME7_CHROME', r'C:\Program Files\Google\Chrome\Application\chrome.exe')
import tempfile
HERE = tempfile.gettempdir()

DRIVER = r'''
<script>
window.__blobs=[];URL.createObjectURL=b=>{window.__blobs.push(b);return 'blob:x'};URL.revokeObjectURL=()=>{};
HTMLAnchorElement.prototype.click=function(){};
window.__alerts=[];window.alert=m=>window.__alerts.push(String(m));window.confirm=()=>true;
(async()=>{
 const sleep=ms=>new Promise(r=>setTimeout(r,ms));
 const out=document.createElement('pre');out.id='__out';
 try{
  const bin=Uint8Array.from(atob(window.__B64),c=>c.charCodeAt(0));
  const f=new File([bin],window.__NAME);
  const $=id=>document.getElementById(id);
  if(typeof window.load==='function') window.load(f);
  else if($('drop')) $('drop').ondrop({preventDefault(){},dataTransfer:{files:[f]}});
  else{const inp=document.querySelector('input[type=file]');const dt=new DataTransfer();dt.items.add(f);inp.files=dt.files;inp.dispatchEvent(new Event('change'));}
  await sleep(1500);
  if(window.__EXTRA) eval(window.__EXTRA);
  await sleep(100);
  const btn=$('btn')||$('go'); if(btn){btn.disabled=false;btn.click();} else window.go();
  await sleep(4000);
  const txt=(document.body.textContent||'').replace(/\s+/g,' ');
  if(!window.__blobs.length){out.textContent='NOOUTPUT|'+window.__alerts.join(' / ')+'|'+txt.slice(0,1500);}
  else{const ab=new Uint8Array(await window.__blobs[window.__blobs.length-1].arrayBuffer());
   let s='';for(let i=0;i<ab.length;i+=0x8000)s+=String.fromCharCode.apply(null,ab.subarray(i,i+0x8000));
   out.textContent='B64OUT|'+btoa(s)+'|TXT|'+window.__alerts.join(' / ')+' '+txt.slice(0,3000);}
 }catch(e){out.textContent='EXC|'+e+'|'+(e.stack||'');}
 document.body.appendChild(out);document.title='__DONE__';
})();
</script>'''

def run(html, inp, outp, extra=None):
    src = open(html, encoding='utf-8').read()
    b64 = base64.b64encode(open(inp, 'rb').read()).decode()
    pre = '<script>window.__B64="%s";window.__NAME=%r;window.__EXTRA=%s;</script>' % (
        b64, os.path.basename(inp), repr(extra) if extra else 'null')
    # place data before the page scripts? not needed: driver runs after page scripts
    page = src.replace('</body>', pre + DRIVER + '</body>') if '</body>' in src else src + pre + DRIVER
    wd = os.path.join(HERE, 'w_' + uuid.uuid4().hex[:8]); os.makedirs(wd)
    pf = os.path.join(wd, 'p.html'); open(pf, 'w', encoding='utf-8').write(page)
    try:
        r = subprocess.run([EDGE, '--headless', '--disable-gpu', '--no-first-run', '--user-data-dir=' + os.path.join(wd, 'ud'),
                            '--virtual-time-budget=60000', '--run-all-compositor-stages-before-draw', '--dump-dom',
                            'file:///' + pf.replace('\\', '/')], capture_output=True, text=True, timeout=180, encoding='utf-8', errors='replace')
        dom = r.stdout
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    m = re.search(r'<pre id="__out">(.*?)</pre>', dom, re.S)
    if not m: return False, 'NO DOM OUT ' + dom[-400:] + r.stderr[-300:]
    t = m.group(1)
    if t.startswith('B64OUT|'):
        _, b, _, txt = t.split('|', 3)
        data = base64.b64decode(b); open(outp, 'wb').write(data)
        mm = re.search(r'(\d+) bytes (changed|written)', txt)
        return True, 'OK %d %s | %s' % (len(data), mm.group(0) if mm else '', txt[:2500])
    return False, t[:2500]

if __name__ == '__main__':
    ok, msg = run(*sys.argv[1:5]) if len(sys.argv) > 4 else run(*sys.argv[1:4])
    print(msg); sys.exit(0 if ok else 2)
