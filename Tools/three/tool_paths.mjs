// Where Tools/setup-pc.ps1 puts the tools it fetches (KTX-Software, Open Image Denoise): this account's folder
// (%LOCALAPPDATA%\WebShip), then the one every account of the PC shares (%ProgramFiles%\WebShip\tools: an administrator
// ran the installer, often from another account than the one that exports). WEBSHIP_SHARED_TOOLS moves the shared one.
// The same places are in setup-pc.ps1 and webship/three.py (tool_roots).
import fs from 'node:fs';
import path from 'node:path';

export const KTX_DIR = 'KTX-Software-4.4.2';

export function toolRoots(env = process.env) {
  const pf = env.ProgramW6432 || env.ProgramFiles;
  return [env.LOCALAPPDATA && path.join(env.LOCALAPPDATA, 'WebShip'),
    env.WEBSHIP_SHARED_TOOLS || (pf && path.join(pf, 'WebShip', 'tools'))].filter(Boolean);
}

// ktx.exe's folder in front of PATH; false when it is in neither place (a ktx already on PATH still works)
export function addKtxToPath(env = process.env) {
  const bin = toolRoots(env).map(r => path.join(r, KTX_DIR, 'bin')).find(b => fs.existsSync(path.join(b, 'ktx.exe')));
  if (bin) env.PATH = bin + path.delimiter + (env.PATH || '');
  return !!bin;
}
