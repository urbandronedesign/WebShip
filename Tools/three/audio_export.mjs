// The export's `audio` step: the ambient sounds of <Project>/WebShip/effects.json ("audio": [{name, position, file, volume,
// radius_m, loop}], file = audio/<id>.wav relative to <Project>/WebShip/) -> <Project>/WebShip/three/audio/:
//   <id>.ogg     each referenced WAV once (several emitters share a file), mono Ogg Opus ~80 kbps through ffmpeg
//   audio.json   the emitters with `file` = the encoded name, what viewer/audio.js reads (scene/audio/audio.json)
// Why Ogg Opus: it is the best speech/ambience codec per kbit, decodes gapless in decodeAudioData (Opus carries its own
// pre-skip, so a loop has no click; AAC in .m4a pads the start and the end and loops with a gap), and Chromium, the Quest
// Browser and Firefox play it. Safari plays Ogg Opus only from 18.4: this is a Quest / desktop-Chrome viewer, and the
// viewer simply stays silent where the browser cannot decode a file (it checks canPlayType).
// No ffmpeg (PATH, FFMPEG, a known install: nothing is downloaded): the WAVs are shipped as they are, with a WARN line.
// No sound at all (an old effects.json, or the audio list holds no file): SKIP, and a stale audio/ folder is removed so
// the site and the app do not carry it. Usage: node audio_export.mjs <ProjectDir> [--no-encode]. Last line: WEBSHIP_AUDIO PASS|SKIP|FAIL <text>.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { parseAudio } from './viewer/audio.js';

export const BITRATE = '80k';
export const SIZE_WARN_MB = 25;                              // the encoded set: a site is limited (GitHub Pages ~1 GB, 100 MB a file)

// effects.json -> what to do, pure (existsFn(absPath) injected). src: absolute path of the WAV, out: its name in audio/.
// entries: the emitters with `file` = out. missing: the files effects.json names that are not on disk.
export function planAudio(effects, webshipDir, existsFn = fs.existsSync) {
  const list = effects && Array.isArray(effects.audio) ? effects.audio : [];
  const named = parseAudio(effects), byOut = new Map(), outOf = new Map(), usedOut = new Set(), missing = [], entries = [];
  for (const e of named) {
    const src = path.resolve(webshipDir, e.file);
    if (!existsFn(src)) { if (!missing.includes(e.file)) missing.push(e.file); continue; }
    if (!outOf.has(src)) {
      const ext = path.extname(src), stem = path.basename(src, ext).replace(/[^\w.-]+/g, '_') || 'sound';
      let out = stem, n = 2;
      while (usedOut.has(out.toLowerCase())) out = `${stem}_${n++}`;          // two folders, one file name
      usedOut.add(out.toLowerCase()); outOf.set(src, out); byOut.set(out, { src, out, ext: ext.toLowerCase() });
    }
    entries.push({ ...e, file: outOf.get(src) });                              // the extension is added once the codec is known
  }
  return { files: [...byOut.values()], entries, missing, listed: list.length };
}

// audio.json as the viewer reads it: names finished with the extension of what was written (ogg or the WAV itself)
export function buildAudioJson(plan, ext = () => '.ogg', codec = 'opus') {
  return {
    frame: 'gltf-metres', codec,
    audio: plan.entries.map(e => ({ name: e.name, position: e.position, file: e.file + ext(e.file), volume: e.volume, radius_m: e.radius_m, loop: e.loop })),
  };
}

export const ffmpegArgs = (src, out, bitrate = BITRATE) =>
  ['-y', '-v', 'error', '-i', src, '-vn', '-map_metadata', '-1', '-ac', '1', '-c:a', 'libopus', '-b:a', bitrate, '-application', 'audio', out];

export function findFfmpeg(env = process.env, run = (exe) => spawnSync(exe, ['-version'], { stdio: 'ignore' }).status === 0) {
  const home = os.homedir();
  const cands = [env.FFMPEG, 'ffmpeg', 'C:\\ffmpeg\\bin\\ffmpeg.exe', 'C:\\Program Files\\ffmpeg\\bin\\ffmpeg.exe',
    'C:\\ProgramData\\chocolatey\\bin\\ffmpeg.exe', path.join(home, 'AppData', 'Local', 'Microsoft', 'WinGet', 'Links', 'ffmpeg.exe'),
    path.join(home, 'scoop', 'shims', 'ffmpeg.exe')].filter(Boolean);
  for (const c of cands) { try { if (run(c)) return c; } catch { /* next */ } }
  return null;
}

export function runAudio(project, { encode = true, ffmpeg = undefined } = {}) {
  const webship = path.join(project, 'WebShip'), outDir = path.join(webship, 'three', 'audio');
  let effects = null;
  try { effects = JSON.parse(fs.readFileSync(path.join(webship, 'effects.json'), 'utf8').replace(/^\uFEFF/, '')); } catch { /* none */ }
  const plan = planAudio(effects, webship);
  fs.rmSync(outDir, { recursive: true, force: true });                          // never keep the last export's sounds
  if (!plan.entries.length) {
    return { status: 'SKIP', text: plan.listed ? `${plan.listed} sound anchors, none with a file${plan.missing.length ? ` on disk (${plan.missing.join(', ')})` : ''}` : 'no sounds in effects.json' };
  }
  fs.mkdirSync(outDir, { recursive: true });
  const exe = encode ? (ffmpeg === undefined ? findFfmpeg() : ffmpeg) : null;
  const warns = plan.missing.length ? [`${plan.missing.length} named file(s) missing: ${plan.missing.join(', ')}`] : [];
  const wrote = new Map();
  if (!exe) warns.push(encode ? 'ffmpeg not found (PATH, FFMPEG, C:\\ffmpeg\\bin): the WAVs ship as they are, much bigger' : 'encoding off: the WAVs ship as they are');
  for (const f of plan.files) {
    if (exe) {
      const dest = path.join(outDir, f.out + '.ogg');
      const r = spawnSync(exe, ffmpegArgs(f.src, dest), { encoding: 'utf8' });
      if (r.status === 0 && fs.existsSync(dest)) { wrote.set(f.out, '.ogg'); continue; }
      warns.push(`ffmpeg failed on ${path.basename(f.src)} (${(r.stderr || '').trim().split('\n').pop()}): shipped as it is`);
    }
    fs.copyFileSync(f.src, path.join(outDir, f.out + f.ext)); wrote.set(f.out, f.ext);
  }
  const allOgg = [...wrote.values()].every(x => x === '.ogg');
  fs.writeFileSync(path.join(outDir, 'audio.json'), JSON.stringify(buildAudioJson(plan, e => wrote.get(e), allOgg ? 'opus' : 'mixed'), null, 2) + '\n');
  const bytes = fs.readdirSync(outDir).reduce((n, f) => n + fs.statSync(path.join(outDir, f)).size, 0);
  const mb = bytes / 1048576;
  if (mb > SIZE_WARN_MB) warns.push(`${mb.toFixed(0)} MB of sound: the site limit is shared with the scene`);
  const text = `${plan.entries.length} emitters, ${plan.files.length} files, ${mb.toFixed(1)} MB${allOgg ? ' (Ogg Opus mono ' + BITRATE + ')' : ''}`
    + (warns.length ? ' | WARN: ' + warns.join('; ') : '');
  return { status: 'PASS', text, warns };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const project = process.argv[2];
  if (!project) { console.error('usage: node audio_export.mjs <ProjectDir> [--no-encode]'); process.exit(2); }
  try {
    const r = runAudio(path.resolve(project), { encode: !process.argv.includes('--no-encode') });
    console.log(`WEBSHIP_AUDIO ${r.status} ${r.text}`);
  } catch (e) { console.log(`WEBSHIP_AUDIO FAIL ${e.message}`); process.exit(1); }
}
