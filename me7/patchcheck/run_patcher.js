// node run_patcher.js <patcher.html> <in.bin> <out.bin> [js-to-run-after-load]
const fs = require('fs'), {JSDOM} = require('jsdom');
const [html, inp, outp, extra] = process.argv.slice(2);
const dom = new JSDOM(fs.readFileSync(html, 'utf8'), {runScripts: 'dangerously', pretendToBeVisual: true,
  beforeParse(w) {
    w.__blobs = [];
    w.URL.createObjectURL = b => { w.__blobs.push(b); return 'blob:x'; };
    w.URL.revokeObjectURL = () => {};
    w.HTMLAnchorElement.prototype.click = function () {};
    for (const k of ['DecompressionStream','CompressionStream','Response','ReadableStream','TextDecoder','TextEncoder']) if (globalThis[k]) w[k] = globalThis[k];
    w.alert = m => console.error('ALERT', m); w.confirm = () => true;
  }});
const w = dom.window, $ = id => w.document.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const data = fs.readFileSync(inp);
  const f = new w.File([data], require('path').basename(inp));
  if (typeof w.load === 'function') w.load(f); else $('drop').ondrop({preventDefault(){}, dataTransfer: {files: [f]}});
  await sleep(600);
  if (extra) w.eval(extra);
  await sleep(50);
  const btn = $('btn') || $('go');
  if (btn) btn.click(); else w.go();
  await sleep(1500);
  const txt = (w.document.body.textContent || '').replace(/\s+/g, ' ');
  if (!w.__blobs.length) { console.log('NO OUTPUT |', txt.slice(0, 600)); process.exit(2); }
  const b = w.__blobs[w.__blobs.length - 1];
  const ab = await b.arrayBuffer();
  fs.writeFileSync(outp, Buffer.from(ab));
  const m = txt.match(/(\d+) bytes (changed|written)/);
  console.log('OK', Buffer.from(ab).length, m ? m[0] : '');
  if (process.env.PC_LOG) fs.writeFileSync(process.env.PC_LOG, txt);
  process.exit(0);
})();
