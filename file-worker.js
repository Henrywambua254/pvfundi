// Reads Deye exports and compares each grid clamp with the inverter's own sensor.
// Same rules as compare_ct.py. Runs on the device, nothing is uploaded.
const MINUTE = 60000, HOUR = 60 * MINUTE, DAY = 24 * HOUR, GAP = 20 * MINUTE;
class Problem extends Error { constructor(text, columns) { super(text); this.columns = columns; } }
const clean = s => String(s ?? "").toLowerCase().replace(/\(.*?\)/g, "").replace(/[^a-z0-9]/g, "");
const progress = (part, text) => postMessage({ type:"progress", part, text });

function findColumns(row) {
  const names = row.map(clean);
  const at = list => { for (const n of list) { const i = names.indexOf(n); if (i >= 0) return i; } return -1; };
  const time = at(["updatedtime", "time", "datetime"]), phases = [];
  for (const i of [1, 2, 3]) {
    const out = at([`externalct${i}power`, `externalctl${i}power`]);
    let own = at([`internall${i}power`, `internalctl${i}power`, `internalct${i}power`]);
    const sure = own >= 0;
    if (!sure) own = at([`gridpowerl${i}`]);
    if (out >= 0 && own >= 0) phases.push({ i:i - 1, out, own, sure });
  }
  if (time < 0 || !phases.length) return null;
  return { time, gen:at(["totalgenpower"]), phases, scale:row.map(h => /\(kw\)/i.test(h) ? 1000 : 1) };
}

const three = () => [[], [], []];
const data = { t:[], gen:[], out:three(), own:three(), sure:[true, true, true], bad:0, rows:0 };

function readTime(v) {
  if (typeof v === "number") return Math.round((v - 25569) * DAY / 1000) * 1000;
  const m = /^\s*(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(v);
  return m ? Date.UTC(m[1], m[2] - 1, m[3], m[4], m[5], m[6] || 0) : NaN;
}
function table(commas) {
  let cols = null, seen = 0, widest = [];
  const num = v => {
    if (typeof v === "number") return v;
    const s = String(v ?? "").trim();
    return s === "" ? NaN : Number(commas() ? s.replace(",", ".") : s);
  };
  return {
    add(row) {
      if (!cols) {
        if (row.length > widest.length) widest = row;
        cols = findColumns(row);
        if (!cols && ++seen >= 15) this.finish();
        return;
      }
      const when = row[cols.time];
      if (when === undefined || when === "") return;
      data.rows++;
      const t = readTime(when);
      if (isNaN(t)) { data.bad++; return; }
      const get = i => i < 0 ? NaN : num(row[i]) * cols.scale[i];
      data.t.push(t);
      data.gen.push(get(cols.gen) || 0);
      for (let i = 0; i < 3; i++) {
        const p = cols.phases.find(x => x.i === i);
        data.out[i].push(p ? get(p.out) : NaN);
        data.own[i].push(p ? get(p.own) : NaN);
        if (p && !p.sure) data.sure[i] = false;
      }
    },
    finish() {
      if (!cols) throw new Problem("I can't find the clamp readings in this file.", widest.map(c => String(c ?? "").trim()).filter(Boolean));
    }
  };
}

function splitLine(line, sep) {
  if (!line.includes('"')) return line.split(sep);
  const out = [];
  let cell = "", quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') { if (quoted && line[i + 1] === '"') { cell += c; i++; } else quoted = !quoted; }
    else if (c === sep && !quoted) { out.push(cell); cell = ""; }
    else cell += c;
  }
  out.push(cell);
  return out;
}
async function readCsv(file, report) {
  let sep = "", rest = "", done = 0;
  const rows = table(() => sep === ";");
  const take = line => {
    if (line.endsWith("\r")) line = line.slice(0, -1);
    if (!line.trim()) return;
    if (!sep) {
      const best = [",", ";", "\t"].map(c => [line.split(c).length, c]).sort((a, b) => b[0] - a[0])[0];
      if (best[0] < 3) return;
      sep = best[1];
    }
    rows.add(splitLine(line, sep));
  };
  const reader = file.stream().pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { value, done:end } = await reader.read();
    if (end) break;
    done += value.length;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    lines.forEach(take);
    report(done / file.size);
  }
  take(rest);
  rows.finish();
}

const plain = s => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&");
const texts = xml => plain([...xml.matchAll(/<(?:\w+:)?t\b[^>]*>([\s\S]*?)<\/(?:\w+:)?t>/g)].map(m => m[1]).join(""));
function openZip(buffer) {
  const v = new DataView(buffer), files = {};
  let end = buffer.byteLength - 22;
  while (end >= 0 && v.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw new Problem("This Excel file looks damaged. Export it again.");
  let p = v.getUint32(end + 16, true);
  for (let n = v.getUint16(end + 10, true); n > 0; n--) {
    const size = v.getUint32(p + 20, true), len = v.getUint16(p + 28, true), at = v.getUint32(p + 42, true);
    const name = new TextDecoder().decode(new Uint8Array(buffer, p + 46, len));
    const start = at + 30 + v.getUint16(at + 26, true) + v.getUint16(at + 28, true);
    files[name] = { method:v.getUint16(p + 10, true), bytes:new Uint8Array(buffer, start, size) };
    p += 46 + len + v.getUint16(p + 30, true) + v.getUint16(p + 32, true);
  }
  return files;
}
async function unpack(f) {
  if (f.method === 0) return new TextDecoder().decode(f.bytes);
  if (typeof DecompressionStream === "undefined") throw new Problem("This browser can't open Excel files. Update it, or save the file as CSV.");
  return new Response(new Blob([f.bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).text();
}
async function readExcel(file, report) {
  const zip = openZip(await file.arrayBuffer());
  const shared = zip["xl/sharedStrings.xml"]
    ? [...(await unpack(zip["xl/sharedStrings.xml"])).matchAll(/<(?:\w+:)?si\b[^>]*>([\s\S]*?)<\/(?:\w+:)?si>/g)].map(m => texts(m[1])) : [];
  const sheets = Object.keys(zip).filter(n => /^xl\/worksheets\/[^\/]+\.xml$/.test(n)).sort();
  let problem = new Problem("This Excel file has no data in it.");
  for (const sheet of sheets) {
    const xml = await unpack(zip[sheet]), rows = table(() => false);
    try {
      for (const r of xml.matchAll(/<(?:\w+:)?row\b[^>]*>([\s\S]*?)<\/(?:\w+:)?row>/g)) {
        const cells = [];
        for (const c of r[1].matchAll(/<(?:\w+:)?c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/(?:\w+:)?c>)/g)) {
          const ref = /\br="([A-Z]+)/.exec(c[1]), kind = (/\bt="(\w+)"/.exec(c[1]) || [])[1];
          const at = ref ? [...ref[1]].reduce((n, l) => n * 26 + l.charCodeAt(0) - 64, 0) - 1 : cells.length;
          while (cells.length < at) cells.push("");
          const inner = c[2] || "", v = (/<(?:\w+:)?v\b[^>]*>([\s\S]*?)<\/(?:\w+:)?v>/.exec(inner) || [])[1];
          cells[at] = kind === "inlineStr" ? texts(inner) : v === undefined ? "" : kind === "s" ? shared[Number(v)] ?? "" : kind === "str" ? plain(v) : Number(v);
        }
        rows.add(cells);
        if (data.rows % 500 === 0) report(r.index / xml.length);
      }
      rows.finish();
      return;
    } catch (e) { if (!(e instanceof Problem)) throw e; problem = e; }
  }
  throw problem;
}

const median = list => { const a = [...list].sort((x, y) => x - y), m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
function findStuck(t, v, other) {
  const stuck = new Array(v.length).fill(false);
  for (let a = 0, i = 1; i <= v.length; i++) {
    if (i < v.length && v[i] === v[i - 1] && t[i] - t[i - 1] <= GAP) continue;
    const length = t[i - 1] - t[a];
    if (v[a] !== 0 && !isNaN(v[a]) && length >= HOUR) {
      let low = Infinity, high = -Infinity;
      for (let k = a; k < i; k++) if (!isNaN(other[k])) { low = Math.min(low, other[k]); high = Math.max(high, other[k]); }
      if (length >= DAY || high - low > 500) stuck.fill(true, a, i);
    }
    a = i;
  }
  return stuck;
}
function check(t, out, own, limit) {
  const busy = [], perDay = new Map();
  for (let k = 0; k < t.length; k++) if (own[k] > limit && !isNaN(out[k])) {
    busy.push(out[k] / own[k]);
    const day = Math.floor(t[k] / DAY);
    perDay.set(day, (perDay.get(day) || 0) + 5);
  }
  if ([...perDay.values()].filter(m => m >= 60).length < 3) return { verdict:"can't tell", why:"import" };
  const percent = Math.round(median(busy) * 100), most = test => busy.filter(test).length >= 0.9 * busy.length;
  if (most(r => r > 0.65)) return { verdict:"working", percent };
  if (most(r => r < -0.65)) return { verdict:"reversed", percent };
  if (most(r => Math.abs(r) < 0.2)) return { verdict:"dead", percent };
  if (most(r => Math.abs(r) >= 0.2 && Math.abs(r) <= 0.65)) return { verdict:"wrong size", percent };
  return { verdict:"can't tell", why:"mixed", percent };
}

function analyse() {
  if (data.bad > 0.05 * data.rows) throw new Problem("I can't read the dates in this file. They should look like 2026-08-31 14:05.");
  if (data.t.length < 2) throw new Problem("This file has no readings in it.");
  const order = data.t.map((_, i) => i).sort((a, b) => data.t[a] - data.t[b]), sorted = v => order.map(i => v[i]);
  const t = sorted(data.t), gen = sorted(data.gen), step = median(t.slice(1).map((x, i) => x - t[i]));
  if (step > GAP) throw new Problem("The readings are too far apart. Export the detailed data, with 5-minute readings.");
  const found = [0, 1, 2].filter(i => data.out[i].some(v => !isNaN(v)) || data.own[i].some(v => !isNaN(v)));
  const phases = found.map(i => {
    const out = sorted(data.out[i]), own = sorted(data.own[i]), stuck = findStuck(t, out, own);
    return { i, out:out.map((v, k) => stuck[k] ? NaN : v), own, hours:stuck.filter(Boolean).length * step / HOUR };
  });
  const time = [], bins = phases.map(() => ({ out:[], own:[] }));
  const mean = (v, a, b) => { let sum = 0, n = 0; for (let k = a; k < b; k++) if (!isNaN(v[k])) { sum += v[k]; n++; } return n ? sum / n : NaN; };
  for (let a = 0; a < t.length;) {
    const bin = Math.floor(t[a] / (5 * MINUTE));
    let b = a;
    while (b < t.length && Math.floor(t[b] / (5 * MINUTE)) === bin) b++;
    if (Math.abs(mean(gen, a, b)) < 50) {
      time.push(bin * 5 * MINUTE);
      phases.forEach((p, n) => { bins[n].out.push(mean(p.out, a, b)); bins[n].own.push(mean(p.own, a, b)); });
    }
    a = b;
  }
  const high = v => { const a = v.filter(x => !isNaN(x)).map(Math.abs).sort((x, y) => x - y); return a.length ? a[Math.floor(0.995 * (a.length - 1))] : 0; };
  const limit = Math.max(500, 0.06 * Math.max(0, ...bins.map(b => high(b.own))));
  const results = phases.map((p, n) => {
    const stuck = findStuck(time, bins[n].own, bins[n].out);
    const own = bins[n].own.map((v, k) => stuck[k] ? NaN : v);
    let r = check(time, bins[n].out, own, limit);
    if (r.verdict === "can't tell" && p.hours >= 12) r = { verdict:"frozen", hours:Math.round(p.hours) };
    if (r.verdict === "working" && !data.sure[p.i]) r = { verdict:"can't tell", why:"same" };
    return { name:"L" + (p.i + 1), ...r };
  });
  return { phases:results, days:new Set(t.map(x => Math.floor(x / DAY))).size, skipped:data.bad };
}

onmessage = async e => {
  try {
    const files = e.data;
    for (let n = 0; n < files.length; n++) {
      const file = files[n], report = part => progress(Math.min(95, (n + Math.min(1, part)) / files.length * 95), `Reading ${data.rows.toLocaleString("en")} rows`);
      const start = new Uint8Array(await file.slice(0, 4).arrayBuffer());
      if (start[0] === 0xd0 && start[1] === 0xcf) throw new Problem("This is an old .xls file. Open it in Excel, save it as .xlsx or CSV, then try again.");
      await (start[0] === 0x50 && start[1] === 0x4b ? readExcel : readCsv)(file, report);
    }
    progress(97, "Comparing the sensors");
    postMessage({ type:"done", result:analyse() });
  } catch (error) {
    postMessage({ type:"error", text:error instanceof Problem ? error.message : "I couldn't read this file. Export it again and retry.", columns:error.columns });
  }
};
