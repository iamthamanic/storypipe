#!/usr/bin/env node
/**
 * Headless environment frame render (toon-ish). Job JSON on stdin or --job file.
 */
import { createCanvas } from "canvas";
import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";

async function loadJob() {
  const idx = process.argv.indexOf("--job");
  if (idx >= 0) {
    return JSON.parse(fs.readFileSync(process.argv[idx + 1], "utf8"));
  }
  const chunks = [];
  for await (const c of process.stdin) chunks.push(c);
  return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
}

function addShell(scene, shell) {
  if (!shell) return;
  if (shell.type === "interior_box") {
    const [w, h, d] = shell.size_m || [6, 3, 5];
    const room = new THREE.Group();
    const floorMat = new THREE.MeshStandardMaterial({ color: 0xc8c0b4, roughness: 0.9 });
    const wallMat = new THREE.MeshStandardMaterial({ color: 0xe8e4dc, roughness: 0.95 });
    const floor = new THREE.Mesh(new THREE.BoxGeometry(w, 0.05, d), floorMat);
    floor.position.y = 0;
    room.add(floor);
    const back = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.1), wallMat);
    back.position.set(0, h / 2, -d / 2);
    room.add(back);
    const left = new THREE.Mesh(new THREE.BoxGeometry(0.1, h, d), wallMat);
    left.position.set(-w / 2, h / 2, 0);
    room.add(left);
    const right = left.clone();
    right.position.x = w / 2;
    room.add(right);
    scene.add(room);
  } else {
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(40, 40),
      new THREE.MeshStandardMaterial({ color: 0x9aab88, roughness: 1 })
    );
    ground.rotation.x = -Math.PI / 2;
    scene.add(ground);
  }
}

async function loadGltf(root, rel) {
  const loader = new GLTFLoader();
  const draco = new DRACOLoader();
  draco.setDecoderPath("node_modules/three/examples/jsm/libs/draco/gltf/");
  loader.setDRACOLoader(draco);
  const url = path.resolve(root, rel);
  return new Promise((resolve, reject) => {
    loader.load(
      url,
      (g) => resolve(g.scene),
      undefined,
      reject
    );
  });
}

async function main() {
  const job = await loadJob();
  const W = job.width || 1080;
  const H = job.height || 1920;
  const canvas = createCanvas(W, H);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(W, H, false);
  renderer.setClearColor(job.clear_color || 0x8eb4d4, 1);
  const scene = new THREE.Scene();
  const camSpec = job.camera || {};
  const camera = new THREE.PerspectiveCamera(camSpec.fov_deg || 45, W / H, 0.05, 200);
  const pos = camSpec.position || [0, 2, 6];
  const tgt = camSpec.target || [0, 1.2, 0];
  camera.position.set(...pos);
  camera.lookAt(new THREE.Vector3(...tgt));
  const lightSpec = job.lighting || {};
  scene.add(new THREE.AmbientLight(0xffffff, lightSpec.ambient ?? 0.35));
  const sun = new THREE.DirectionalLight(0xfff2dd, lightSpec.key_intensity ?? 1.0);
  const elev = ((lightSpec.sun_elevation_deg ?? 35) * Math.PI) / 180;
  const az = ((lightSpec.sun_azimuth_deg ?? 160) * Math.PI) / 180;
  sun.position.set(Math.cos(elev) * Math.sin(az) * 10, Math.sin(elev) * 10, Math.cos(elev) * Math.cos(az) * 10);
  scene.add(sun);
  addShell(scene, job.shell);
  const projectRoot = job.project_root || process.cwd();
  for (const obj of job.objects || []) {
    const bundle = obj.bundle_dir;
    const blobRel = obj.blob_path;
    if (!bundle || !blobRel) continue;
    try {
      const mesh = await loadGltf(bundle, blobRel);
      mesh.position.set(...(obj.position || [0, 0, 0]));
      mesh.rotation.y = ((obj.rotation_y_deg || 0) * Math.PI) / 180;
      const sc = obj.scale ?? 1;
      mesh.scale.set(sc, sc, sc);
      scene.add(mesh);
    } catch (e) {
      const box = new THREE.Mesh(
        new THREE.BoxGeometry(0.5, 0.5, 0.5),
        new THREE.MeshStandardMaterial({ color: 0xff6644 })
      );
      box.position.set(...(obj.position || [0, 0.25, 0]));
      scene.add(box);
      console.error("gltf load failed", obj.asset_id, String(e));
    }
  }
  if (job.style?.toon?.enabled) {
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
  }
  renderer.render(scene, camera);
  const out = job.output || "frame.png";
  fs.mkdirSync(path.dirname(path.resolve(out)), { recursive: true });
  fs.writeFileSync(out, canvas.toBuffer("image/png"));
  console.log(JSON.stringify({ ok: true, output: out, width: W, height: H }));
}

main().catch((e) => {
  console.error(JSON.stringify({ ok: false, error: String(e) }));
  process.exit(1);
});