#!/usr/bin/env node
/** Measure tip→prop distances on the unmodified Handhold grip GLB (oracle). */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const THREE = await import(pathToFileURL(path.join(ROOT, 'node_modules/three/build/three.module.js')).href);
const { GLTFLoader } = await import(
  pathToFileURL(path.join(ROOT, 'node_modules/three/examples/jsm/loaders/GLTFLoader.js')).href
);

const gripPath = process.argv[2];
if (!gripPath || !fs.existsSync(gripPath)) {
  console.error('usage: node measure-oracle-grip.mjs <grip.glb>');
  process.exit(1);
}

const buf = fs.readFileSync(path.resolve(gripPath));
const loader = new GLTFLoader();
const gltf = await new Promise((resolve, reject) => {
  loader.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '', resolve, reject);
});

const skinned = [];
const props = [];
gltf.scene.traverse((o) => {
  if (o.isSkinnedMesh) skinned.push(o);
  else if (o.isMesh) props.push(o);
});
console.error(JSON.stringify({
  skinned: skinned.map((s) => s.name),
  props: props.map((p) => p.name),
  anims: (gltf.animations || []).map((a) => `${a.name}:${a.duration}`),
}));

const clip = (gltf.animations || [])[0];
if (clip) {
  const mixer = new THREE.AnimationMixer(gltf.scene);
  const action = mixer.clipAction(clip);
  action.play();
  mixer.setTime(clip.duration > 0 ? clip.duration : 0);
}
gltf.scene.updateMatrixWorld(true);
for (const s of skinned) s.skeleton.update();

const tipNames = [
  'thumb-phalanx-distal',
  'index-finger-phalanx-distal',
  'middle-finger-phalanx-distal',
  'ring-finger-phalanx-distal',
  'pinky-finger-phalanx-distal',
  'wrist',
];
const tips = {};
gltf.scene.traverse((o) => {
  if (tipNames.includes(o.name)) {
    const e = o.matrixWorld.elements;
    tips[o.name] = [e[12], e[13], e[14]];
  }
});

const propTris = [];
for (const mesh of props) {
  const g = mesh.geometry.index ? mesh.geometry.toNonIndexed() : mesh.geometry;
  const p = g.attributes.position;
  mesh.updateWorldMatrix(true, false);
  const mw = mesh.matrixWorld;
  for (let i = 0; i < p.count; i += 3) {
    propTris.push([
      new THREE.Vector3().fromBufferAttribute(p, i).applyMatrix4(mw),
      new THREE.Vector3().fromBufferAttribute(p, i + 1).applyMatrix4(mw),
      new THREE.Vector3().fromBufferAttribute(p, i + 2).applyMatrix4(mw),
    ]);
  }
}

function distPointTriangle(p, a, b, c) {
  const ab = new THREE.Vector3().subVectors(b, a);
  const ac = new THREE.Vector3().subVectors(c, a);
  const ap = new THREE.Vector3().subVectors(p, a);
  const d1 = ab.dot(ap); const d2 = ac.dot(ap);
  if (d1 <= 0 && d2 <= 0) return p.distanceTo(a);
  const bp = new THREE.Vector3().subVectors(p, b);
  const d3 = ab.dot(bp); const d4 = ac.dot(bp);
  if (d3 >= 0 && d4 <= d3) return p.distanceTo(b);
  const vc = d1 * d4 - d3 * d2;
  if (vc <= 0 && d1 >= 0 && d3 <= 0) {
    return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ab, d1 / (d1 - d3)));
  }
  const cp = new THREE.Vector3().subVectors(p, c);
  const d5 = ab.dot(cp); const d6 = ac.dot(cp);
  if (d6 >= 0 && d5 <= d6) return p.distanceTo(c);
  const vb = d5 * d2 - d1 * d6;
  if (vb <= 0 && d2 >= 0 && d6 <= 0) {
    return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ac, d2 / (d2 - d6)));
  }
  const va = d3 * d6 - d5 * d4;
  if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
    const w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
    return p.distanceTo(new THREE.Vector3().copy(b).addScaledVector(new THREE.Vector3().subVectors(c, b), w));
  }
  const denom = 1 / (va + vb + vc);
  return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ab, vb * denom).addScaledVector(ac, vc * denom));
}

function minDist(p) {
  let best = Infinity;
  for (const [a, b, c] of propTris) best = Math.min(best, distPointTriangle(p, a, b, c));
  return best;
}

const tipDists = {};
for (const [n, t] of Object.entries(tips)) {
  tipDists[n] = { tip: t, dist_mm: +(minDist(new THREE.Vector3(...t)) * 1000).toFixed(3) };
}
console.log(JSON.stringify({ tipDists, propTris: propTris.length }, null, 2));
