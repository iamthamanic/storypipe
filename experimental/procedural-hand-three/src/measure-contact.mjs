#!/usr/bin/env node
/**
 * Measure skinned fingertip↔prop contact for a hold frame (G02 / issue #6).
 * Usage: node src/measure-contact.mjs --job poses.json --out contact.json [--frame N] [--mutate-offset-mm 0]
 */
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const LOCAL_NM = path.join(ROOT, 'node_modules');
const ASSETS = path.join(ROOT, 'assets');

function resolveThreeRoot() {
  const local = path.join(LOCAL_NM, 'three');
  if (fs.existsSync(path.join(local, 'build/three.module.js'))) return local;
  throw new Error('three not found — npm install in experimental/procedural-hand-three');
}

function resolvePlaywright() {
  try {
    const req = createRequire(path.join(ROOT, 'package.json'));
    return { chromium: req('playwright-core').chromium };
  } catch {
    return null;
  }
}

const THREE_ROOT = resolveThreeRoot();
const pw = resolvePlaywright();
if (!pw) {
  console.error('playwright-core not found');
  process.exit(1);
}
const { chromium } = pw;

const args = process.argv.slice(2);
const arg = (n, d) => {
  const i = args.indexOf('--' + n);
  return i >= 0 ? args[i + 1] : d;
};

const jobPath = path.resolve(arg('job'));
const outPath = path.resolve(arg('out', path.join(ROOT, 'out-contact.json')));
const frameOverride = arg('frame', '');
const mutateOffsetMm = Number(arg('mutate-offset-mm', '0'));
const extraAssetsArg = arg('extra-assets', '');
const EXTRA_ASSETS = extraAssetsArg ? path.resolve(extraAssetsArg) : null;
const size = 512;

if (!fs.existsSync(jobPath)) {
  console.error('missing job', jobPath);
  process.exit(1);
}
const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
if (!job.assets?.hand_glb || !job.assets?.prop_glb) {
  console.error('job requires assets.hand_glb and assets.prop_glb');
  process.exit(1);
}

function contentType(p) {
  if (p.endsWith('.html')) return 'text/html';
  if (p.endsWith('.js')) return 'text/javascript';
  if (p.endsWith('.glb')) return 'model/gltf-binary';
  return 'application/octet-stream';
}

function safeUnder(root, file) {
  const resolved = path.resolve(file);
  return resolved === path.resolve(root) || resolved.startsWith(path.resolve(root) + path.sep);
}

const server = http.createServer((req, res) => {
  let url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url.startsWith('/three/')) {
    file = path.join(THREE_ROOT, url.slice('/three/'.length));
    if (!safeUnder(THREE_ROOT, file)) { res.writeHead(403); res.end(); return; }
  } else if (url.startsWith('/assets/')) {
    const rel = url.slice('/assets/'.length);
    const extraCand = EXTRA_ASSETS ? path.join(EXTRA_ASSETS, rel) : null;
    if (extraCand && safeUnder(EXTRA_ASSETS, extraCand) && fs.existsSync(extraCand)) {
      file = extraCand;
    } else {
      file = path.join(ASSETS, rel);
      if (!safeUnder(ASSETS, file)) { res.writeHead(403); res.end(); return; }
    }
  } else if (url === '/' || url === '/index.html') {
    file = path.join(ROOT, 'src/page.html');
  } else if (url === '/app.js') {
    file = path.join(ROOT, 'src/app.js');
  } else {
    res.writeHead(404); res.end(); return;
  }
  if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'Content-Type': contentType(file) });
  fs.createReadStream(file).pipe(res);
});

let browser;
let exitCode = 0;
try {
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  const origin = `http://127.0.0.1:${port}`;
  job.assets.hand_glb_url = `${origin}/assets/${job.assets.hand_glb.replace(/^assets\//, '')}`;
  job.assets.prop_glb_url = `${origin}/assets/${job.assets.prop_glb.replace(/^assets\//, '')}`;

  // Optional negative mutation: translate hand away from prop along wrist→prop
  // vector (and a bit of world +Y) so mesh contact must break.
  if (mutateOffsetMm) {
    const mag = Math.abs(mutateOffsetMm) / 1000;
    for (const fr of job.frames) {
      if (!fr.hand_world || fr.hand_world.length !== 16) continue;
      if (!fr.prop_world || fr.prop_world.length !== 16) {
        fr.hand_world[13] += mag;
        continue;
      }
      const hx = fr.hand_world[12];
      const hy = fr.hand_world[13];
      const hz = fr.hand_world[14];
      const px = fr.prop_world[12];
      const py = fr.prop_world[13];
      const pz = fr.prop_world[14];
      let dx = hx - px;
      let dy = hy - py;
      let dz = hz - pz;
      const len = Math.hypot(dx, dy, dz) || 1;
      dx /= len; dy /= len; dz /= len;
      fr.hand_world[12] += dx * mag;
      fr.hand_world[13] += dy * mag;
      fr.hand_world[14] += dz * mag;
    }
  }

  const holdIdx = frameOverride !== ''
    ? Number(frameOverride)
    : job.frames.findIndex((f) => f.phase === 'hold');
  if (holdIdx < 0) throw new Error('no hold frame');

  const channel = process.env.E2E_CHANNEL || process.env.PLAYWRIGHT_CHANNEL || 'chrome';
  const launchOpts = {
    headless: true,
    args: ['--use-gl=angle', '--enable-webgl', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  };
  if (process.platform === 'darwin' && fs.existsSync('/Applications/Google Chrome.app')) {
    launchOpts.channel = channel;
  } else if (process.platform === 'linux') {
    // Cross-platform: prefer channel only when set explicitly; else bundled chromium.
    if (process.env.PLAYWRIGHT_CHANNEL) launchOpts.channel = process.env.PLAYWRIGHT_CHANNEL;
  } else if (fs.existsSync('/Applications/Google Chrome.app')) {
    launchOpts.channel = channel;
  }

  browser = await chromium.launch(launchOpts);
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(String(e)));
  await page.goto(origin + '/', { waitUntil: 'networkidle' });
  await page.waitForFunction(() => window.HandPoC, null, { timeout: 30000 });
  const initInfo = await page.evaluate(async ({ job, size }) => {
    window.HandPoC.assertNotPrimitiveJob(job);
    return await window.HandPoC.init(job, size);
  }, { job, size });
  if (!initInfo?.skinned) throw new Error('not skinned: ' + JSON.stringify(initInfo));
  const contact = await page.evaluate(({ i }) => window.HandPoC.measureContact(i), { i: holdIdx });
  if (pageErrors.length) throw new Error(pageErrors.join(' | '));
  contact.init = initInfo;
  contact.mutate_offset_mm = mutateOffsetMm;
  contact.job = path.basename(jobPath);
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(contact, null, 2) + '\n');
  console.log(JSON.stringify({ ok: contact.ok, out: outPath, thumb: contact.thumb_opposition_contact,
    fingers: contact.independent_finger_contacts, mutate_offset_mm: mutateOffsetMm }));
  if (!contact.ok && !mutateOffsetMm) exitCode = 1;
  if (mutateOffsetMm && contact.ok) {
    console.error('NEGATIVE_FAIL: offset mutation still reported contact ok');
    exitCode = 1;
  }
  if (mutateOffsetMm && !contact.ok) {
    console.log('NEGATIVE_OK: offset mutation broke contact as required');
  }
} catch (err) {
  exitCode = 1;
  console.error('CONTACT_FAIL', err?.stack || err);
} finally {
  try { if (browser) await browser.close(); } catch { /* */ }
  try { server.close(); } catch { /* */ }
}
process.exit(exitCode);
