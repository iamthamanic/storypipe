#!/usr/bin/env node
/**
 * Headless skinned-hand renderer (Playwright + Three.js).
 * Usage: node src/render.mjs --job poses.json --out out_dir [--views front,side,q34] [--frames all]
 *
 * Serves local assets/ for hand+prop GLBs. Fails on browser/page/decode errors.
 * Writes manifest + SHA256 per PNG. Does not reuse PNGs from older runs.
 */
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const LOCAL_NM = path.join(ROOT, 'node_modules');
const ASSETS = path.join(ROOT, 'assets');

function resolveThreeRoot() {
  const local = path.join(LOCAL_NM, 'three');
  if (fs.existsSync(path.join(local, 'build/three.module.js'))) return local;
  throw new Error('three not found — run npm install in experimental/procedural-hand-three');
}

function resolvePlaywright() {
  const pkgJson = path.join(ROOT, 'package.json');
  if (!fs.existsSync(pkgJson)) return null;
  try {
    const req = createRequire(pkgJson);
    return { chromium: req('playwright-core').chromium };
  } catch {
    return null;
  }
}

const THREE_ROOT = resolveThreeRoot();
const pw = resolvePlaywright();
if (!pw) {
  console.error('playwright-core not found — npm install in experimental/procedural-hand-three');
  process.exit(1);
}
const { chromium } = pw;

const args = process.argv.slice(2);
const arg = (n, d) => {
  const i = args.indexOf('--' + n);
  return i >= 0 ? args[i + 1] : d;
};

const jobPath = path.resolve(arg('job'));
const outDir = path.resolve(arg('out', path.join(ROOT, 'out')));
const views = (arg('views', 'front,side,q34')).split(',').map((s) => s.trim()).filter(Boolean);
const framesArg = arg('frames', 'all');
const size = Number(arg('size', '640'));
const width = Number(arg('width', String(size)));
const height = Number(arg('height', String(size)));
const collectMetrics = args.includes('--metrics');
const extraAssetsArg = arg('extra-assets', '');
const EXTRA_ASSETS = extraAssetsArg ? path.resolve(extraAssetsArg) : null;

if (!fs.existsSync(jobPath)) {
  console.error('missing job', jobPath);
  process.exit(1);
}

// Clean out dir — never encode stale sibling frames.
if (fs.existsSync(outDir)) {
  fs.rmSync(outDir, { recursive: true, force: true });
}
fs.mkdirSync(outDir, { recursive: true });

const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
if (!job.assets?.hand_glb) {
  console.error('job.assets.hand_glb required');
  process.exit(1);
}

function pickFrames(jobDoc) {
  const n = jobDoc.frames.length;
  if (framesArg === 'all') return [...Array(n).keys()];
  if (framesArg === 'keyframes') {
    const want = ['approach', 'close', 'hold', 'lift', 'rotate', 'place', 'release'];
    const picked = [];
    for (const phase of want) {
      const i = jobDoc.frames.findIndex((f) => f.phase === phase);
      if (i >= 0) picked.push(i);
    }
    return [...new Set(picked)].sort((a, b) => a - b);
  }
  return framesArg.split(',').map((s) => Number(s.trim())).filter((x) => !Number.isNaN(x));
}

function contentType(p) {
  if (p.endsWith('.html')) return 'text/html';
  if (p.endsWith('.js')) return 'text/javascript';
  if (p.endsWith('.json')) return 'application/json';
  if (p.endsWith('.css')) return 'text/css';
  if (p.endsWith('.glb')) return 'model/gltf-binary';
  return 'application/octet-stream';
}

function safeUnder(root, file) {
  const resolved = path.resolve(file);
  if (!resolved.startsWith(path.resolve(root) + path.sep) && resolved !== path.resolve(root)) {
    return false;
  }
  return true;
}

const server = http.createServer((req, res) => {
  let url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url.startsWith('/three/')) {
    file = path.join(THREE_ROOT, url.slice('/three/'.length));
    if (!safeUnder(THREE_ROOT, file)) {
      res.writeHead(403); res.end('forbidden'); return;
    }
  } else if (url.startsWith('/assets/')) {
    const rel = url.slice('/assets/'.length);
    const extraCand = EXTRA_ASSETS ? path.join(EXTRA_ASSETS, rel) : null;
    if (extraCand && safeUnder(EXTRA_ASSETS, extraCand) && fs.existsSync(extraCand)) {
      file = extraCand;
    } else {
      file = path.join(ASSETS, rel);
      if (!safeUnder(ASSETS, file)) {
        res.writeHead(403); res.end('forbidden'); return;
      }
    }
  } else if (url === '/' || url === '/index.html') {
    file = path.join(ROOT, 'src/page.html');
  } else if (url === '/app.js') {
    file = path.join(ROOT, 'src/app.js');
  } else {
    res.writeHead(404); res.end('not found'); return;
  }
  if (!fs.existsSync(file)) {
    res.writeHead(404); res.end('missing ' + url); return;
  }
  res.writeHead(200, { 'Content-Type': contentType(file) });
  fs.createReadStream(file).pipe(res);
});

let browser;
let exitCode = 0;
try {
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  const origin = `http://127.0.0.1:${port}`;

  // Rewrite asset paths to HTTP URLs served from this package.
  const handRel = job.assets.hand_glb.replace(/^assets\//, '');
  const propRel = (job.assets.prop_glb || '').replace(/^assets\//, '');
  job.assets.hand_glb_url = `${origin}/assets/${handRel}`;
  if (propRel) job.assets.prop_glb_url = `${origin}/assets/${propRel}`;

  const channel = process.env.E2E_CHANNEL || process.env.PLAYWRIGHT_CHANNEL || 'chrome';
  browser = await chromium.launch({
    headless: true,
    channel: fs.existsSync('/Applications/Google Chrome.app') ? channel : undefined,
    args: ['--use-gl=angle', '--enable-webgl', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
  const page = await browser.newPage({ viewport: { width, height } });
  const pageErrors = [];
  page.on('pageerror', (e) => {
    pageErrors.push(String(e));
    console.error('pageerror', e);
  });
  page.on('console', (m) => {
    if (m.type() === 'error') console.error('console', m.text());
  });

  await page.goto(origin + '/', { waitUntil: 'networkidle' });
  await page.waitForFunction(() => window.HandPoC, null, { timeout: 30000 });

  const initInfo = await page.evaluate(async ({ job, width, height }) => {
    window.HandPoC.assertNotPrimitiveJob(job);
    return await window.HandPoC.init(job, width, height);
  }, { job, width, height });

  if (!initInfo?.skinned || !initInfo?.hasSkinIndex || !initInfo?.hasSkinWeight) {
    throw new Error('init did not confirm skinned mesh with skin weights: ' + JSON.stringify(initInfo));
  }
  if (pageErrors.length) {
    throw new Error('page errors during init: ' + pageErrors.join(' | '));
  }

  const frameIdx = pickFrames(job);
  if (!frameIdx.length) throw new Error('no frames selected');

  const fps = job.fps || 24;
  const manifest = {
    schema: 'storypipe.procedural.hand_three.render/0.2',
    views,
    frames: [],
    job: path.basename(jobPath),
    job_schema: job.schema,
    three_root: path.relative(ROOT, THREE_ROOT),
    module: 'experimental/procedural-hand-three',
    fps,
    size: width === height ? width : [width, height],
    width,
    height,
    init: initInfo,
    asset_sha256: job.assets?.sha256 || null,
    frame_ids_expected: frameIdx.slice(),
  };

  const metricsRows = [];
  for (const view of views) {
    const vdir = path.join(outDir, view);
    fs.mkdirSync(vdir, { recursive: true });
    for (const i of frameIdx) {
      const result = await page.evaluate(({ i, view }) => window.HandPoC.renderFrame(i, view), { i, view });
      if (collectMetrics) {
        const m = await page.evaluate(({ i, view }) => window.HandPoC.inspectFrame(i, view), { i, view });
        metricsRows.push({ view, ...m });
      }
      if (pageErrors.length) {
        throw new Error(`page errors at frame ${i}/${view}: ${pageErrors.join(' | ')}`);
      }
      if (!result?.dataUrl?.startsWith('data:image/png')) {
        throw new Error(`bad PNG dataUrl at frame ${i}/${view}`);
      }
      const buf = Buffer.from(result.dataUrl.split(',')[1], 'base64');
      if (buf.length < 64) throw new Error(`empty/tiny PNG at frame ${i}/${view}`);
      const fname = `f${String(i).padStart(4, '0')}_${result.phase}.png`;
      const fpath = path.join(vdir, fname);
      fs.writeFileSync(fpath, buf);
      const sha = crypto.createHash('sha256').update(buf).digest('hex');
      manifest.frames.push({
        view,
        i,
        phase: result.phase,
        path: path.join(view, fname),
        sha256: sha,
        bytes: buf.length,
      });
      process.stdout.write(`rendered ${view} ${fname} ${sha.slice(0, 12)}\n`);
    }
  }
  if (collectMetrics) {
    fs.writeFileSync(path.join(outDir, 'frame_metrics.json'), JSON.stringify({
      schema: 'storypipe.procedural.hand_three.metrics/1.0',
      width,
      height,
      frames: metricsRows,
    }, null, 2) + '\n');
  }

  // Completeness: every selected frame × view present.
  const expected = frameIdx.length * views.length;
  if (manifest.frames.length !== expected) {
    throw new Error(`frame completeness fail: got ${manifest.frames.length} expected ${expected}`);
  }

  fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
  fs.writeFileSync(
    path.join(outDir, 'SHA256SUMS'),
    manifest.frames.map((f) => `${f.sha256}  ${f.path}`).join('\n') + '\n',
  );
  console.log('done', outDir, 'frames', manifest.frames.length, 'fps', fps);
} catch (err) {
  exitCode = 1;
  console.error('RENDER_FAIL', err?.stack || err);
  try {
    fs.writeFileSync(path.join(outDir, 'render_error.txt'), String(err?.stack || err));
  } catch { /* ignore */ }
} finally {
  try { if (browser) await browser.close(); } catch { /* ignore */ }
  try { server.close(); } catch { /* ignore */ }
}
process.exit(exitCode);
