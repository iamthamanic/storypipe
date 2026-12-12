#!/usr/bin/env node
/**
 * Headless render of shared-scene hand+bottle poses via Playwright + Three.js.
 * Usage: node src/render.mjs --job poses.json --out out_dir [--views front,side,q34] [--frames all|0,8,16]
 *
 * Resolves three/playwright from:
 *   1) this package's node_modules (after npm install)
 *   2) STORYPIPE_THREE_RENDERER_ROOT / private Katulu EP001 PoC renderer (fallback)
 */
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const LOCAL_NM = path.join(ROOT, 'node_modules');
const POC_RENDERER = process.env.STORYPIPE_THREE_POC_RENDERER
  || path.resolve(ROOT, '../../../storypipe-private/poc/KATULU_EP001_PoC/renderer');
const HOME_POC = path.join(process.env.HOME || '', 'storypipe-private/poc/KATULU_EP001_PoC/renderer');

function resolveThreeRoot() {
  const local = path.join(LOCAL_NM, 'three');
  if (fs.existsSync(path.join(local, 'build/three.module.js'))) return local;
  for (const base of [POC_RENDERER, HOME_POC]) {
    const t = path.join(base, 'node_modules/three');
    if (fs.existsSync(path.join(t, 'build/three.module.js'))) return t;
  }
  throw new Error('three not found — run npm install in experimental/procedural-hand-three');
}

function resolvePlaywright() {
  const tryPkg = (pkgJson) => {
    if (!fs.existsSync(pkgJson)) return null;
    try {
      const req = createRequire(pkgJson);
      return { chromium: req('playwright-core').chromium, browsers: path.join(path.dirname(pkgJson), '.browsers') };
    } catch {
      return null;
    }
  };
  return (
    tryPkg(path.join(ROOT, 'package.json'))
    || tryPkg(path.join(POC_RENDERER, 'package.json'))
    || tryPkg(path.join(HOME_POC, 'package.json'))
  );
}

const THREE_ROOT = resolveThreeRoot();
const pw = resolvePlaywright();
if (!pw) {
  console.error('playwright-core not found — npm install in experimental/procedural-hand-three');
  process.exit(1);
}
const { chromium } = pw;
const BROWSERS = process.env.PLAYWRIGHT_BROWSERS_PATH
  || (fs.existsSync(pw.browsers) ? pw.browsers : null)
  || path.join(HOME_POC, '.browsers');

const args = process.argv.slice(2);
const arg = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };

const jobPath = path.resolve(arg('job'));
const outDir = path.resolve(arg('out', path.join(ROOT, 'out')));
const views = (arg('views', 'front,side,q34')).split(',').map(s => s.trim()).filter(Boolean);
const framesArg = arg('frames', 'keyframes');
const size = Number(arg('size', '640'));

if (!fs.existsSync(jobPath)) {
  console.error('missing job', jobPath);
  process.exit(1);
}
const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
fs.mkdirSync(outDir, { recursive: true });

function pickFrames(job) {
  const n = job.frames.length;
  if (framesArg === 'all') return [...Array(n).keys()];
  if (framesArg === 'keyframes') {
    const want = ['approach', 'close', 'hold', 'lift', 'rotate', 'place', 'release'];
    const picked = [];
    for (const phase of want) {
      const i = job.frames.findIndex(f => f.phase === phase);
      if (i >= 0) picked.push(i);
    }
    return [...new Set(picked)].sort((a, b) => a - b);
  }
  return framesArg.split(',').map(s => Number(s.trim())).filter(x => !Number.isNaN(x));
}

function contentType(p) {
  if (p.endsWith('.html')) return 'text/html';
  if (p.endsWith('.js')) return 'text/javascript';
  if (p.endsWith('.json')) return 'application/json';
  if (p.endsWith('.css')) return 'text/css';
  return 'application/octet-stream';
}

const server = http.createServer((req, res) => {
  let url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url.startsWith('/three/')) {
    file = path.join(THREE_ROOT, url.slice('/three/'.length));
  } else if (url === '/' || url === '/index.html') {
    file = path.join(ROOT, 'src/page.html');
  } else if (url === '/app.js') {
    file = path.join(ROOT, 'src/app.js');
  } else {
    res.writeHead(404); res.end('not found'); return;
  }
  if (!file.startsWith(THREE_ROOT) && !file.startsWith(path.join(ROOT, 'src'))) {
    res.writeHead(403); res.end('forbidden'); return;
  }
  if (!fs.existsSync(file)) {
    res.writeHead(404); res.end('missing ' + url); return;
  }
  res.writeHead(200, { 'Content-Type': contentType(file) });
  fs.createReadStream(file).pipe(res);
});

await new Promise(r => server.listen(0, '127.0.0.1', r));
const port = server.address().port;
const origin = `http://127.0.0.1:${port}`;

const env = { ...process.env };
if (BROWSERS && fs.existsSync(BROWSERS)) env.PLAYWRIGHT_BROWSERS_PATH = BROWSERS;

const browser = await chromium.launch({
  headless: true,
  env,
  args: ['--use-gl=angle', '--enable-webgl'],
});
const page = await browser.newPage({ viewport: { width: size, height: size } });
page.on('pageerror', e => console.error('pageerror', e));
page.on('console', m => {
  if (m.type() === 'error') console.error('console', m.text());
});

await page.goto(origin + '/', { waitUntil: 'networkidle' });
await page.waitForFunction(() => window.HandPoC);
await page.evaluate(async ({ job, size }) => {
  await window.HandPoC.init(job, size);
}, { job, size });

const frameIdx = pickFrames(job);
const manifest = {
  schema: 'storypipe.procedural.hand_three.render/0.1',
  views,
  frames: [],
  job: path.basename(jobPath),
  three_root: THREE_ROOT,
  module: 'experimental/procedural-hand-three',
};

for (const view of views) {
  const vdir = path.join(outDir, view);
  fs.mkdirSync(vdir, { recursive: true });
  for (const i of frameIdx) {
    const result = await page.evaluate(({ i, view }) => window.HandPoC.renderFrame(i, view), { i, view });
    const buf = Buffer.from(result.dataUrl.split(',')[1], 'base64');
    const fname = `f${String(i).padStart(4, '0')}_${result.phase}.png`;
    fs.writeFileSync(path.join(vdir, fname), buf);
    manifest.frames.push({ view, i, phase: result.phase, path: path.join(view, fname) });
    process.stdout.write(`rendered ${view} ${fname}\n`);
  }
}

fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
await browser.close();
server.close();
console.log('done', outDir);
