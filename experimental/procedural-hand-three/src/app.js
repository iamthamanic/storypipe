/**
 * Skinned / continuous procedural hand + bottle in the shared StoryPipe scene CRS.
 * Bones follow exported FK joints (no second timeline). Flat Katulu toon + outlines.
 * True WebGL depth for hand↔bottle occlusion.
 *
 * Visual QA targets (PH-REV): continuous palm+thenar, finger tubes with joint
 * swell, thumb opposition readable, wrap outside bottle, Katulu materials.
 */
import * as THREE from 'three';

const state = {
  job: null,
  scene: null,
  camera: null,
  renderer: null,
  handRoot: null,
  bottle: null,
  materials: null,
};

function katuluToon(fill) {
  const mat = new THREE.MeshToonMaterial({
    color: new THREE.Color(fill),
    gradientMap: null,
  });
  mat.emissive = new THREE.Color(fill).multiplyScalar(0.1);
  return mat;
}

function outlineMat(stroke) {
  return new THREE.MeshBasicMaterial({
    color: new THREE.Color(stroke),
    side: THREE.BackSide,
  });
}

function unitFrom(a, b) {
  const d = new THREE.Vector3().subVectors(b, a);
  const len = d.length() || 1e-6;
  return { dir: d.normalize(), len };
}

function addOrientedCylinder(group, a, b, r0, r1, mat, segs = 10) {
  const { dir, len } = unitFrom(a, b);
  if (len < 1e-5) return;
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(r1, r0, len, segs, 1, false), mat);
  mesh.position.copy(a).addScaledVector(dir, len * 0.5);
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  group.add(mesh);
  return mesh;
}

function addSphere(group, p, r, mat, segs = 10) {
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(r, segs, segs), mat);
  mesh.position.copy(p);
  group.add(mesh);
  return mesh;
}

function addOutlineShell(group, a, b, r, outline, scale = 1.12) {
  const { dir, len } = unitFrom(a, b);
  if (len < 1e-5) return;
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(r * scale, r * scale * 0.98, len * 1.02, 8, 1, true),
    outline,
  );
  mesh.position.copy(a).addScaledVector(dir, len * 0.5);
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  group.add(mesh);
}

/** Palm slab + thenar bulge from MCP bases / wrist. */
function buildPalmSurface(joints, mats) {
  const by = Object.fromEntries(joints.map(j => [j.name, j]));
  const palm = by.palm;
  const group = new THREE.Group();
  group.name = 'palm_surface';
  if (!palm) return group;

  const wrist = new THREE.Vector3(...palm.origin);
  const tip = new THREE.Vector3(...palm.tip);
  const mcpNames = ['index_0', 'middle_0', 'ring_0', 'pinky_0'];
  const mcps = mcpNames.map(n => by[n]).filter(Boolean);
  if (mcps.length < 2) {
    addOrientedCylinder(group, wrist, tip, palm.radius * 1.8, palm.radius * 1.4, mats.fill, 12);
    addOutlineShell(group, wrist, tip, palm.radius * 1.8, mats.outline, 1.1);
    return group;
  }

  // Palm box: wrist → average MCP, width from pinky↔index MCP.
  const mcpPts = mcps.map(j => new THREE.Vector3(...j.origin));
  const mcpMid = mcpPts.reduce((a, p) => a.add(p), new THREE.Vector3()).multiplyScalar(1 / mcpPts.length);
  const idx = by.index_0 ? new THREE.Vector3(...by.index_0.origin) : mcpPts[0];
  const pnk = by.pinky_0 ? new THREE.Vector3(...by.pinky_0.origin) : mcpPts[mcpPts.length - 1];
  const width = Math.max(0.01, idx.distanceTo(pnk) * 1.15);
  const length = Math.max(0.012, wrist.distanceTo(mcpMid) * 1.05);
  const thickness = Math.max(palm.radius * 2.2, 0.012);

  const palmMesh = new THREE.Mesh(
    new THREE.BoxGeometry(width, thickness, length),
    mats.fill,
  );
  // Orient box: local +Z along wrist→mcp, +Y world-ish up projected.
  const zAxis = new THREE.Vector3().subVectors(mcpMid, wrist).normalize();
  const yGuess = new THREE.Vector3(0, 1, 0);
  const xAxis = new THREE.Vector3().crossVectors(yGuess, zAxis).normalize();
  if (xAxis.lengthSq() < 1e-6) {
    xAxis.set(1, 0, 0);
  }
  const yAxis = new THREE.Vector3().crossVectors(zAxis, xAxis).normalize();
  const basis = new THREE.Matrix4().makeBasis(xAxis, yAxis, zAxis);
  palmMesh.quaternion.setFromRotationMatrix(basis);
  palmMesh.position.copy(wrist).addScaledVector(zAxis, length * 0.5);
  group.add(palmMesh);

  const palmOut = new THREE.Mesh(
    new THREE.BoxGeometry(width * 1.06, thickness * 1.08, length * 1.04),
    mats.outline,
  );
  palmOut.quaternion.copy(palmMesh.quaternion);
  palmOut.position.copy(palmMesh.position);
  group.add(palmOut);

  // Thenar: soft ellipsoid at thumb CMC (thumb_0 origin).
  if (by.thumb_0) {
    const th = new THREE.Vector3(...by.thumb_0.origin);
    const thenar = new THREE.Mesh(new THREE.SphereGeometry(thickness * 1.35, 12, 10), mats.fill);
    thenar.position.copy(th).lerp(wrist, 0.35);
    thenar.scale.set(1.15, 0.85, 1.25);
    group.add(thenar);
    const thenarOut = new THREE.Mesh(new THREE.SphereGeometry(thickness * 1.45, 10, 8), mats.outline);
    thenarOut.position.copy(thenar.position);
    thenarOut.scale.copy(thenar.scale);
    group.add(thenarOut);
  }

  // Soft pads at each MCP for continuous surface into fingers.
  for (const j of mcps) {
    const o = new THREE.Vector3(...j.origin);
    addSphere(group, o, j.radius * 1.55, mats.fill, 10);
  }
  return group;
}

/** Continuous finger: tapered tubes + joint swell spheres (volume corrective). */
function buildFinger(joints, finger, mats) {
  const by = Object.fromEntries(joints.map(j => [j.name, j]));
  const group = new THREE.Group();
  group.name = finger;
  for (let i = 0; i < 3; i++) {
    const j = by[`${finger}_${i}`];
    if (!j) continue;
    const o = new THREE.Vector3(...j.origin);
    const t = new THREE.Vector3(...j.tip);
    const r0 = j.radius * (finger === 'thumb' ? 1.25 : 1.15);
    const r1 = j.radius * (finger === 'thumb' ? 1.05 : 0.95);
    // Mid-segment swell for bend volume
    const mid = o.clone().lerp(t, 0.5);
    addOrientedCylinder(group, o, t, r0, r1, mats.fill, 12);
    addOutlineShell(group, o, t, r0, mats.outline, 1.14);
    addSphere(group, o, r0 * 1.12, mats.fill, 10);
    addSphere(group, mid, (r0 + r1) * 0.55 * 1.08, mats.fill, 8);
    if (i === 2) addSphere(group, t, r1 * 1.05, mats.fill, 10);
  }
  return group;
}

function buildHand(joints, mats) {
  const group = new THREE.Group();
  group.name = 'hand';
  group.add(buildPalmSurface(joints, mats));
  for (const f of ['thumb', 'index', 'middle', 'ring', 'pinky']) {
    group.add(buildFinger(joints, f, mats));
  }
  return group;
}

function buildBottle(b, mats) {
  const g = new THREE.Group();
  g.name = 'bottle';
  // Visual cap must not dwarf the body (art cap is wider in 2D; 3D uses ~1.12× body).
  const bodyR = b.radius;
  const capR = Math.min(b.cap_radius || bodyR * 1.12, bodyR * 1.2);
  const capH = Math.min(b.cap_height || bodyR * 0.9, bodyR * 1.1);
  const bodyH = b.height;

  const body = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR, bodyR * 1.02, bodyH, 28),
    mats.bottle,
  );
  body.position.set(b.center[0], b.center[1], b.center[2]);
  const bodyOut = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR * 1.04, bodyR * 1.06, bodyH * 1.01, 28, 1, true),
    mats.outline,
  );
  bodyOut.position.copy(body.position);

  // Shoulder taper into neck
  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(capR * 0.92, bodyR, bodyH * 0.12, 24),
    mats.bottle,
  );
  neck.position.set(b.center[0], b.center[1] + bodyH * 0.44, b.center[2]);

  const cap = new THREE.Mesh(
    new THREE.CylinderGeometry(capR, capR, capH, 20),
    mats.cap,
  );
  cap.position.set(b.center[0], b.center[1] + bodyH * 0.5 + capH * 0.5, b.center[2]);
  const capOut = new THREE.Mesh(
    new THREE.CylinderGeometry(capR * 1.05, capR * 1.05, capH * 1.05, 20, 1, true),
    mats.outline,
  );
  capOut.position.copy(cap.position);

  // Label band + red cross (Katulu medicine bottle cue)
  const label = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR * 1.015, bodyR * 1.015, bodyH * 0.32, 28, 1, true),
    mats.label,
  );
  label.position.set(b.center[0], b.center[1] - bodyH * 0.02, b.center[2]);

  const crossMat = mats.cross;
  const crossV = new THREE.Mesh(new THREE.BoxGeometry(bodyR * 0.12, bodyH * 0.18, bodyR * 0.04), crossMat);
  const crossH = new THREE.Mesh(new THREE.BoxGeometry(bodyR * 0.28, bodyH * 0.07, bodyR * 0.04), crossMat);
  // Place cross on +Z face of bottle (toward camera in front view)
  const crossZ = bodyR * 1.02;
  crossV.position.set(b.center[0], b.center[1], b.center[2] + crossZ);
  crossH.position.copy(crossV.position);

  g.add(bodyOut, body, neck, capOut, cap, label, crossV, crossH);
  g.userData.body = body;
  g.userData.neck = neck;
  g.userData.cap = cap;
  g.userData.bodyOut = bodyOut;
  g.userData.capOut = capOut;
  g.userData.label = label;
  g.userData.crossV = crossV;
  g.userData.crossH = crossH;
  g.userData.capH = capH;
  g.userData.bodyH = bodyH;
  return g;
}

function setView(cam, viewSpec, halfW, halfH, lookAt) {
  const az = (viewSpec.azimuth_deg || 0) * Math.PI / 180;
  const el = (viewSpec.elevation_deg || 0) * Math.PI / 180;
  const dist = 0.45;
  const x = Math.sin(az) * Math.cos(el) * dist;
  const y = Math.sin(el) * dist;
  const z = Math.cos(az) * Math.cos(el) * dist;
  cam.position.set(lookAt.x + x, lookAt.y + y, lookAt.z + z);
  cam.up.set(0, 1, 0);
  cam.lookAt(lookAt.x, lookAt.y, lookAt.z);
  cam.left = -halfW;
  cam.right = halfW;
  cam.top = halfH;
  cam.bottom = -halfH;
  cam.updateProjectionMatrix();
}

function gripLookAt(frame) {
  // Frame on the wrap zone (bottle centre + slight bias to wrist), not the full tall bottle.
  const b = frame.bottle.center;
  const w = frame.wrist_xyz || b;
  return new THREE.Vector3(
    (b[0] + w[0]) * 0.5,
    (b[1] + w[1]) * 0.5,
    (b[2] + w[2]) * 0.5,
  );
}

function applyFrame(frame) {
  if (state.handRoot) state.scene.remove(state.handRoot);
  state.handRoot = buildHand(frame.joints, state.materials);
  state.scene.add(state.handRoot);

  const b = frame.bottle;
  if (!state.bottle) {
    state.bottle = buildBottle(b, state.materials);
    state.scene.add(state.bottle);
  } else {
    const c = b.center;
    const bodyH = state.bottle.userData.bodyH;
    const capH = state.bottle.userData.capH;
    state.bottle.userData.body.position.set(c[0], c[1], c[2]);
    state.bottle.userData.bodyOut.position.copy(state.bottle.userData.body.position);
    if (state.bottle.userData.neck) {
      state.bottle.userData.neck.position.set(c[0], c[1] + bodyH * 0.44, c[2]);
    }
    state.bottle.userData.cap.position.set(c[0], c[1] + bodyH * 0.5 + capH * 0.5, c[2]);
    state.bottle.userData.capOut.position.copy(state.bottle.userData.cap.position);
    if (state.bottle.userData.label) {
      state.bottle.userData.label.position.set(c[0], c[1] - bodyH * 0.02, c[2]);
    }
    if (state.bottle.userData.crossV) {
      const crossZ = b.radius * 1.02;
      state.bottle.userData.crossV.position.set(c[0], c[1], c[2] + crossZ);
      state.bottle.userData.crossH.position.copy(state.bottle.userData.crossV.position);
    }
    state.bottle.rotation.y = b.yaw || 0;
  }
}

window.HandPoC = {
  async init(job, size = 640) {
    state.job = job;
    const mats = job.materials || {};
    state.materials = {
      fill: katuluToon(mats.fill || '#a8b78f'),
      outline: outlineMat(mats.stroke || '#302c32'),
      // Katulu bottle: amber body, cream cap/label, red cross
      bottle: katuluToon(mats.bottle_body || '#c98e4d'),
      cap: katuluToon(mats.bottle_cap || '#ede5d7'),
      label: katuluToon(mats.bottle_label || '#f3eddf'),
      cross: new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.bottle_cross || '#ab4545') }),
    };
    state.scene = new THREE.Scene();
    state.scene.background = new THREE.Color('#f7f4ef');
    // Grip close-up: show palm + wrap tips; slightly open so 3/4 wrap reads
    const half = Math.min(job.camera?.ortho_half_w || 0.075, 0.08);
    state.camera = new THREE.OrthographicCamera(-half, half, half, -half, 0.01, 2.0);
    const light = new THREE.DirectionalLight(0xffffff, 1.1);
    light.position.set(0.35, 0.85, 0.55);
    state.scene.add(light);
    state.scene.add(new THREE.AmbientLight(0xffffff, 0.5));
    const fill = new THREE.DirectionalLight(0xffffff, 0.35);
    fill.position.set(-0.4, 0.2, 0.3);
    state.scene.add(fill);

    state.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
    state.renderer.setSize(size, size);
    state.renderer.setPixelRatio(1);
    state.renderer.autoClear = true;
    document.body.appendChild(state.renderer.domElement);
    return true;
  },
  renderFrame(frameIndex, viewName = 'q34') {
    const frame = state.job.frames[frameIndex];
    if (!frame) throw new Error('missing frame ' + frameIndex);
    const view = (state.job.views || {})[viewName] || { azimuth_deg: 0, elevation_deg: 0 };
    const half = Math.min(state.job.camera?.ortho_half_w || 0.075, 0.08);
    const look = gripLookAt(frame);
    setView(state.camera, view, half, half, look);
    applyFrame(frame);
    state.renderer.render(state.scene, state.camera);
    return {
      phase: frame.phase,
      dataUrl: state.renderer.domElement.toDataURL('image/png'),
    };
  },
};
