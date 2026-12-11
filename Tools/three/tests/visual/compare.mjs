// Visual regression gate, step 2: two shot folders (shots.mjs) -> SSIM + PSNR per view, a diff image, compare.md.
//   node tests/visual/compare.mjs <dirA> <dirB> [--threshold 0.97]
// A = the reference, B = the new run. Writes diff_<view>.png + compare.md into <dirB>; exit 1 when a view is under the
// threshold (or one is missing from B, or sizes differ). The shots.json numbers (calls, tris, seconds) are listed with deltas.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';
import { toGrey, ssim, psnr, diffPixels } from './ssim.mjs';

async function load(file) {
  const { data, info } = await sharp(file).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  return { rgb: data, width: info.width, height: info.height, channels: info.channels,
           grey: { width: info.width, height: info.height, data: toGrey(data, info.width, info.height, info.channels) } };
}

const readJson = f => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return []; } };
const fmt = (v, d = 4) => v == null ? '-' : Number.isFinite(v) ? v.toFixed(d) : String(v);
const delta = (a, b) => a == null || b == null ? '-' : `${b - a >= 0 ? '+' : ''}${+(b - a).toFixed(2)}`;

// results: [{ view, ssim, psnr, pass, note }]; statsA/B: shots.json arrays. Pure: tests/visual.test.mjs
export function report({ dirA, dirB, threshold, results, statsA = [], statsB = [] }) {
  const L = [`# Visual compare`, '', `A (reference): \`${dirA}\``, `B (new): \`${dirB}\``, `Threshold: SSIM >= ${threshold}`, '',
    '| View | SSIM | PSNR dB | Result |', '|---|---|---|---|'];
  for (const r of results) L.push(`| ${r.view} | ${fmt(r.ssim)} | ${fmt(r.psnr, 1)} | ${r.pass ? 'PASS' : 'FAIL'}${r.note ? ' (' + r.note + ')' : ''} |`);
  const bad = results.filter(r => !r.pass).length;
  L.push('', `**${bad ? 'FAIL' : 'PASS'}**: ${results.length - bad} of ${results.length} view(s) pass.`);
  const rows = [];
  for (const b of statsB) {
    const a = statsA.find(x => x.view === b.view);
    if (a) rows.push(`| ${b.view} | ${a.calls} -> ${b.calls} (${delta(a.calls, b.calls)}) | ${a.tris} -> ${b.tris} (${delta(a.tris, b.tris)}) | ${a.seconds} -> ${b.seconds} (${delta(a.seconds, b.seconds)}) | ${a.exposure} -> ${b.exposure} | ${(b.errors || []).length} |`);
  }
  if (rows.length) L.push('', '## Render stats', '', '| View | Draw calls | Triangles | Seconds | Exposure | Errors in B |', '|---|---|---|---|---|---|', ...rows);
  return L.join('\n') + '\n';
}

export async function main(argv) {
  let threshold = 0.97; const dirs = [];
  for (let i = 0; i < argv.length; i++) { if (argv[i] === '--threshold') threshold = Number(argv[++i]); else dirs.push(argv[i]); }
  if (dirs.length !== 2) throw new Error('usage: compare.mjs <dirA> <dirB> [--threshold 0.97]');
  const [A, B] = dirs.map(d => path.resolve(d));
  const pngs = d => fs.readdirSync(d).filter(f => /\.png$/.test(f) && !f.startsWith('diff_'));
  const inB = new Set(pngs(B)), results = [];
  for (const f of pngs(A)) {
    const view = f.replace(/\.png$/, '');
    if (!inB.has(f)) { results.push({ view, ssim: null, psnr: null, pass: false, note: 'missing in B' }); continue; }
    const [a, b] = await Promise.all([load(path.join(A, f)), load(path.join(B, f))]);
    if (a.width !== b.width || a.height !== b.height) { results.push({ view, ssim: null, psnr: null, pass: false, note: 'size differs' }); continue; }
    const s = ssim(a.grey, b.grey), p = psnr(a.grey, b.grey);
    await sharp(Buffer.from(diffPixels(a.rgb, b.rgb, a.channels)), { raw: { width: a.width, height: a.height, channels: a.channels } })
      .png().toFile(path.join(B, `diff_${f}`));
    results.push({ view, ssim: s, psnr: p, pass: s >= threshold });
  }
  for (const f of inB) if (!fs.existsSync(path.join(A, f))) results.push({ view: f.replace(/\.png$/, ''), ssim: null, psnr: null, pass: true, note: 'new view, no reference' });
  const md = report({ dirA: A, dirB: B, threshold, results, statsA: readJson(path.join(A, 'shots.json')), statsB: readJson(path.join(B, 'shots.json')) });
  fs.writeFileSync(path.join(B, 'compare.md'), md);
  console.log(md);
  return results.some(r => !r.pass) || !results.length ? 1 : 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(c => process.exit(c), e => { console.error('WEBSHIP_COMPARE FAIL ' + e.message); process.exit(2); });
}
