// node --test tests/ : the tools setup-pc.ps1 fetched are found in this account's folder, then in the one all accounts share.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { toolRoots, addKtxToPath, KTX_DIR } from '../tool_paths.mjs';
import { findOidn } from '../denoise_lightmaps.mjs';

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'webship-tools-'));
test.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
const touch = f => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, ''); };
const OIDN = process.platform === 'win32' ? 'oidnDenoise.exe' : 'oidnDenoise';

test('the account folder comes first, then the shared one; no variable, no relative path', () => {
  assert.deepEqual(toolRoots({ LOCALAPPDATA: 'L', ProgramFiles: 'P' }), [path.join('L', 'WebShip'), path.join('P', 'WebShip', 'tools')]);
  assert.deepEqual(toolRoots({ LOCALAPPDATA: 'L', ProgramFiles: 'P', WEBSHIP_SHARED_TOOLS: 'S' }), [path.join('L', 'WebShip'), 'S']);
  assert.deepEqual(toolRoots({}), []);
});

test('ktx: shared copy found from an account without one, its own copy wins', () => {
  const env = { LOCALAPPDATA: path.join(tmp, 'student'), WEBSHIP_SHARED_TOOLS: path.join(tmp, 'shared'), PATH: 'x' };
  assert.equal(addKtxToPath(env), false);
  assert.equal(env.PATH, 'x');
  const bin = r => path.join(r, KTX_DIR, 'bin');
  touch(path.join(bin(env.WEBSHIP_SHARED_TOOLS), 'ktx.exe'));
  assert.equal(addKtxToPath(env), true);
  assert.equal(env.PATH, bin(env.WEBSHIP_SHARED_TOOLS) + path.delimiter + 'x');
  touch(path.join(bin(path.join(env.LOCALAPPDATA, 'WebShip')), 'ktx.exe'));
  addKtxToPath(env);
  assert.ok(env.PATH.startsWith(bin(path.join(env.LOCALAPPDATA, 'WebShip'))));
});

test('Open Image Denoise: shared copy found from an account without one', () => {
  const keys = ['LOCALAPPDATA', 'WEBSHIP_SHARED_TOOLS', 'WEBSHIP_OIDN'], old = keys.map(k => process.env[k]);
  const exe = path.join(tmp, 'shared2', 'oidn-2.5.1.x64.windows', 'bin', OIDN);
  touch(exe);
  try {
    process.env.LOCALAPPDATA = path.join(tmp, 'nobody');
    process.env.WEBSHIP_SHARED_TOOLS = path.join(tmp, 'shared2');
    delete process.env.WEBSHIP_OIDN;
    assert.equal(findOidn(), exe);
  } finally { keys.forEach((k, i) => { if (old[i] === undefined) delete process.env[k]; else process.env[k] = old[i]; }); }
});
