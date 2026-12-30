// A small server for the browser checks (xr_session.mjs, touch_session.mjs): the viewer from this repository over a
// project's export, or a packaged site folder as it is. -> { url, close } on a free port of this PC only.
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { sceneSource } from '../../publish_files.mjs';

const VIEWER = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'viewer');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json', '.wasm': 'application/wasm' };

export async function serveExport(target) {
  const three = path.join(target, 'WebShip', 'three'), packaged = fs.existsSync(path.join(target, 'index.html'));
  if (!packaged && !fs.existsSync(path.join(three, 'collision.glb'))) throw new Error(`nothing exported in ${three}`);
  function fileFor(url) {
    const rel = decodeURIComponent(url.split('?')[0]).replace(/^\/+/, '') || 'index.html';
    if (rel.split('/').includes('..')) return null;
    if (packaged) return path.join(target, rel);
    if (!rel.startsWith('scene/')) return path.join(VIEWER, rel);
    const [first, ...rest] = rel.slice(6).split('/');
    const src = rest.length ? path.join(three, first) : sceneSource(three, first);
    return src && path.join(src, ...rest);
  }
  const srv = http.createServer((q, r) => {
    const f = fileFor(q.url);
    fs.readFile(f || '', (e, b) => { r.writeHead(e ? 404 : 200, { 'content-type': TYPES[path.extname(f || '')] || 'application/octet-stream' }); r.end(e ? '' : b); });
  });
  await new Promise(r => srv.listen(0, '127.0.0.1', r));
  return { url: `http://127.0.0.1:${srv.address().port}/`, close: () => srv.close() };
}
