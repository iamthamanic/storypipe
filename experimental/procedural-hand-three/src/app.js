/**
 * StoryPipe experimental hand renderer — skinned WebXR GLB + prop in one WebGL scene.
 * Loads SkinnedMesh once per job; per frame only bone locals + world transforms update.
 * Camera comes from the job (fixed look). RGBA alpha for compositing.
 * Location: experimental/procedural-hand-three/src/app.js
 */
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const state = {
  job: null,
  scene: null,
  camera: null,
  orthoCam: null,
  perspCam: null,
  width: 640,
  height: 640,
  renderer: null,
  handRoot: null,
  skinned: null,
  bonesByName: null,
  propRoot: null,
  table: null,
  armRig: null,
  characterGroup: null,
  materials: null,
  fixedLookAt: null,
  handBoneName: 'wrist',
  /** Bind-time wrist matrix relative to handRoot (column-major Array(16)). */
  wristBindLocal: null,
};

function _makeCelGradientMap() {
  const data = new Uint8Array([190, 190, 190, 255, 235, 235, 235, 255, 255, 255, 255, 255]);
  const tex = new THREE.DataTexture(data, 3, 1, THREE.RGBAFormat);
  tex.minFilter = THREE.NearestFilter;
  tex.magFilter = THREE.NearestFilter;
  tex.needsUpdate = true;
  return tex;
}

const CEL_GRADIENT = _makeCelGradientMap();

function katuluToon(fill, opts = {}) {
  const mat = new THREE.MeshToonMaterial({
    color: new THREE.Color(fill),
    gradientMap: CEL_GRADIENT,
    vertexColors: Boolean(opts.vertexColors),
    map: opts.map || null,
  });
  mat.emissive = new THREE.Color(fill).multiplyScalar(opts.map || opts.vertexColors ? 0.08 : 0.14);
  return mat;
}

function outlineMat(stroke, width = 0.0017) {
  const mat = new THREE.MeshBasicMaterial({
    color: new THREE.Color(stroke),
    side: THREE.BackSide,
  });
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uOutlineWidth = { value: width };
    shader.vertexShader = 'uniform float uOutlineWidth;\n' + shader.vertexShader;
    shader.vertexShader = shader.vertexShader.replace(
      '#include <begin_vertex>',
      '#include <begin_vertex>\n  transformed += normalize(normal) * uOutlineWidth;',
    );
  };
  mat.customProgramCacheKey = () => `katulu-outline-${width}`;
  return mat;
}

function quatFromArr(a) {
  // pose.json / glTF: [x, y, z, w]
  return new THREE.Quaternion(a[0], a[1], a[2], a[3]).normalize();
}

function ensureBindPosition(bone) {
  if (!bone.userData.bindPosition) {
    bone.userData.bindPosition = bone.position.clone();
  }
  return bone.userData.bindPosition;
}

function applyBoneLocals(bonesByName, bonePayload) {
  if (!bonesByName || !bonePayload) return;
  // WebXR generic-hand GLBs parent every bone under Armature (flat). Handhold
  // free bones export local position + quaternion — both must be applied.
  for (const b of bonePayload) {
    const bone = bonesByName.get(b.name);
    if (!bone || !b.quaternion) continue;
    bone.quaternion.copy(quatFromArr(b.quaternion));
    if (b.position) {
      const bind = ensureBindPosition(bone);
      const hold = new THREE.Vector3(b.position[0], b.position[1], b.position[2]);
      const t = Number.isFinite(b.position_blend) ? b.position_blend : 1.0;
      bone.position.lerpVectors(bind, hold, Math.min(1, Math.max(0, t)));
    }
    bone.updateMatrix();
  }
}

function setBoneLocalsRest(bonesByName, bonePayload) {
  if (!bonesByName || !bonePayload) return;
  for (const b of bonePayload) {
    const bone = bonesByName.get(b.name);
    if (!bone) continue;
    if (b.restQuaternion) {
      bone.quaternion.copy(quatFromArr(b.restQuaternion));
    }
    const bind = ensureBindPosition(bone);
    bone.position.copy(bind);
    bone.updateMatrix();
  }
}

function matFromTRS(position, quaternion, scale) {
  const m = new THREE.Matrix4();
  const p = new THREE.Vector3(...(position || [0, 0, 0]));
  const q = quaternion ? quatFromArr(quaternion) : new THREE.Quaternion();
  const s = new THREE.Vector3(...(scale || [1, 1, 1]));
  m.compose(p, q, s);
  return m;
}

function applyWorldMatrix(obj, elements16) {
  const m = new THREE.Matrix4().fromArray(elements16);
  m.decompose(obj.position, obj.quaternion, obj.scale);
  obj.updateMatrix();
}

function buildBottleFromSpec(b, mats) {
  // Props may be parametric primitives (contract). Geometry matches calibrated D/H.
  const g = new THREE.Group();
  g.name = 'bottle';
  const bodyR = b.radius ?? 0.023;
  const bodyH = b.height ?? 0.07;
  const capR = Math.min(b.cap_radius || bodyR * 0.85, bodyR * 1.05);
  const capH = b.cap_height || 0.018;
  const neckH = b.neck_height || 0.008;

  const body = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR, bodyR * 1.02, bodyH, 28),
    mats.bottle,
  );
  body.position.set(0, bodyH / 2, 0);
  const bodyOut = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR * 1.04, bodyR * 1.06, bodyH * 1.01, 28, 1, true),
    mats.outline,
  );
  bodyOut.position.copy(body.position);

  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(capR * 0.92, bodyR * 0.95, neckH, 24),
    mats.bottle,
  );
  neck.position.set(0, bodyH + neckH / 2, 0);

  const cap = new THREE.Mesh(
    new THREE.CylinderGeometry(capR, capR, capH, 20),
    mats.cap,
  );
  cap.position.set(0, bodyH + neckH + capH / 2, 0);
  const capOut = new THREE.Mesh(
    new THREE.CylinderGeometry(capR * 1.05, capR * 1.05, capH * 1.05, 20, 1, true),
    mats.outline,
  );
  capOut.position.copy(cap.position);

  const label = new THREE.Mesh(
    new THREE.CylinderGeometry(bodyR * 1.015, bodyR * 1.015, bodyH * 0.4, 28, 1, true),
    mats.label,
  );
  label.position.set(0, bodyH * 0.48, 0);

  const crossMat = mats.cross;
  const crossV = new THREE.Mesh(new THREE.BoxGeometry(bodyR * 0.12, bodyH * 0.22, bodyR * 0.04), crossMat);
  const crossH = new THREE.Mesh(new THREE.BoxGeometry(bodyR * 0.32, bodyH * 0.08, bodyR * 0.04), crossMat);
  const crossZ = bodyR * 1.02;
  crossV.position.set(0, bodyH * 0.48, crossZ);
  crossH.position.copy(crossV.position);

  // Center group so grip mid-body is near local origin (matches calibrated GLB).
  const totalH = bodyH + neckH + capH;
  g.position.set(0, -totalH / 2, 0);
  g.add(bodyOut, body, neck, capOut, cap, label, crossV, crossH);
  return g;
}

function setFixedView(cam, viewSpec, halfW, halfH, lookAt) {
  const az = ((viewSpec.azimuth_deg || 0) * Math.PI) / 180;
  const el = ((viewSpec.elevation_deg || 0) * Math.PI) / 180;
  const dist = viewSpec.distance_m || 0.42;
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

function requireSkinned(root) {
  let skinned = null;
  root.traverse((o) => {
    if (o.isSkinnedMesh && !o.userData.isOutline && !o.userData.isForearm && !o.userData.isCharacter) skinned = o;
  });
  if (!skinned) {
    throw new Error('hand asset has no SkinnedMesh — primitive/unskinned hands are rejected');
  }
  const geo = skinned.geometry;
  if (!geo?.attributes?.skinIndex || !geo?.attributes?.skinWeight) {
    throw new Error('SkinnedMesh missing skinIndex/skinWeight');
  }
  return skinned;
}

async function loadGltf(url) {
  const loader = new GLTFLoader();
  return new Promise((resolve, reject) => {
    loader.load(url, resolve, undefined, reject);
  });
}

function makeKatuluBottleTexture(geo, mats) {
  // Detect cap start UV.v directly from mesh geometry COLOR_0 / UV if available (fallback 0.851).
  let vCap = 0.851;
  const uvAttr = geo?.attributes?.uv;
  const colAttr = geo?.attributes?.color;
  if (uvAttr && colAttr) {
    let minBrightV = 1.0;
    let foundBright = false;
    for (let i = 0; i < uvAttr.count; i++) {
      const v = uvAttr.getY(i);
      const lum = (colAttr.getX(i) + colAttr.getY(i) + colAttr.getZ(i)) / 3.0;
      if (v > 0.72 && lum > 0.65) {
        if (v < minBrightV) minBrightV = v;
        foundBright = true;
      }
    }
    if (foundBright) vCap = Math.max(0.75, Math.min(0.92, minBrightV));
  }

  const W = 1024;
  const H = 1024;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');

  // Helper: map UV.v [0..1 bottom->top] to canvas y (CanvasTexture flipY=true -> y=0 is v=1)
  const vToY = (v) => Math.round((1.0 - v) * H);

  // 1. Base amber bottle fill (#c98e4d) + subtle cel rim highlight & shadow bands
  ctx.fillStyle = mats.bottleHex || '#c98e4d';
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = 'rgba(255, 240, 215, 0.22)';
  ctx.fillRect(Math.round(0.11 * W), vToY(vCap), Math.round(0.055 * W), H - vToY(vCap));
  ctx.fillStyle = 'rgba(85, 50, 22, 0.16)';
  ctx.fillRect(Math.round(0.68 * W), vToY(vCap), Math.round(0.18 * W), H - vToY(vCap));

  // 2. Screw cap (#ede5d7) with crisp dark ink seam (#302c32)
  const yCapBot = vToY(vCap);
  ctx.fillStyle = mats.capHex || '#ede5d7';
  ctx.fillRect(0, 0, W, yCapBot);
  ctx.fillStyle = mats.strokeHex || '#302c32';
  ctx.fillRect(0, Math.max(0, yCapBot - 4), W, 8);
  // Subtle ribbed cap lines
  ctx.fillStyle = 'rgba(48, 44, 50, 0.16)';
  for (let i = 0; i < 16; i++) {
    ctx.fillRect(Math.round((i / 16) * W), 14, 4, Math.max(12, yCapBot - 28));
  }

  // 3. Front medical label centered at u=0.25 (+Z) in lower-mid body (v in [0.18, 0.54])
  const uCenter = 0.25;
  const lx = Math.round((uCenter - 0.145) * W);
  const lw = Math.round(0.29 * W);
  const yTop = vToY(0.54);
  const yBot = vToY(0.18);
  const lh = yBot - yTop;

  ctx.fillStyle = mats.labelHex || '#f3eddf';
  ctx.fillRect(lx, yTop, lw, lh);
  ctx.strokeStyle = mats.strokeHex || '#302c32';
  ctx.lineWidth = 7;
  ctx.strokeRect(lx + 3, yTop + 3, lw - 6, lh - 6);

  // Red cross (#ab4545) inside upper-center of label
  const cx = Math.round(lx + lw * 0.5);
  const cy = Math.round(yTop + lh * 0.42);
  const arm = Math.round(lw * 0.19);
  const thick = Math.round(lw * 0.085);
  ctx.fillStyle = mats.crossHex || '#ab4545';
  ctx.fillRect(cx - thick / 2, cy - arm, thick, arm * 2);
  ctx.fillRect(cx - arm, cy - thick / 2, arm * 2, thick);

  // Muted pill / dosage typography bars (#77776c)
  ctx.fillStyle = '#77776c';
  const barY1 = Math.round(yTop + lh * 0.74);
  const barY2 = Math.round(yTop + lh * 0.84);
  ctx.fillRect(Math.round(lx + lw * 0.18), barY1, Math.round(lw * 0.64), 8);
  ctx.fillRect(Math.round(lx + lw * 0.28), barY2, Math.round(lw * 0.44), 6);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.needsUpdate = true;
  return tex;
}

function addOutlineHull(mesh, strokeMat, isSkinned = false) {
  if (!mesh?.geometry || mesh.userData.outlineAdded) return;
  let outline;
  // Share strokeMat directly so onBeforeCompile vertex-normal extrusion is preserved (clone() drops onBeforeCompile).
  if (isSkinned) {
    outline = new THREE.SkinnedMesh(mesh.geometry, strokeMat);
    outline.skeleton = mesh.skeleton;
    outline.bind(mesh.skeleton, mesh.bindMatrix);
  } else {
    outline = new THREE.Mesh(mesh.geometry, strokeMat);
  }
  outline.renderOrder = mesh.renderOrder - 1;
  outline.frustumCulled = false;
  outline.userData.isOutline = true;
  outline.userData.outlineAdded = true;
  mesh.add(outline);
  mesh.userData.outlineAdded = true;
}

function attachKatuluForearm(wristBone, midMetaBone, mats) {
  if (!wristBone || wristBone.userData.forearmAdded) return;
  // Determine arm axis pointing backward away from palm (wrist <- mid-metacarpal) in wrist local space.
  wristBone.updateWorldMatrix(true, false);
  let backDir = new THREE.Vector3(0, 0, 1);
  if (midMetaBone) {
    midMetaBone.updateWorldMatrix(true, false);
    const metaPosWorld = new THREE.Vector3().setFromMatrixPosition(midMetaBone.matrixWorld);
    const metaLocal = wristBone.worldToLocal(metaPosWorld.clone());
    if (metaLocal.lengthSq() > 1e-6) {
      backDir = metaLocal.normalize().negate();
    }
  }
  const qAlign = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), backDir);
  const grp = new THREE.Group();
  grp.name = 'katulu_forearm';
  grp.userData.isForearm = true;
  grp.quaternion.copy(qAlign);

  // Short bare wrist bridge (#aab494 skin) + Katulu coat cuff/sleeve (#566f77)
  const wristCuffGeo = new THREE.CylinderGeometry(0.025, 0.023, 0.024, 24);
  const wristCuff = new THREE.Mesh(wristCuffGeo, mats.fill.clone());
  wristCuff.position.set(0, 0.008, 0);
  wristCuff.userData.isForearm = true;
  addOutlineHull(wristCuff, mats.outline, false);

  const sleeveGeo = new THREE.CylinderGeometry(0.036, 0.0295, 0.145, 24);
  const sleeveMat = katuluToon(mats.sleeveHex || '#556e76');
  const sleeve = new THREE.Mesh(sleeveGeo, sleeveMat);
  sleeve.position.set(0, 0.088, 0);
  sleeve.userData.isForearm = true;
  addOutlineHull(sleeve, mats.outline, false);

  // Flush cuff band border wrapped snugly onto sleeve edge
  const bandGeo = new THREE.CylinderGeometry(0.0306, 0.0302, 0.007, 24);
  const band = new THREE.Mesh(bandGeo, new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.strokeHex || '#302c32') }));
  band.position.set(0, 0.019, 0);
  band.userData.isForearm = true;

  grp.add(wristCuff, sleeve, band);
  wristBone.add(grp);
  wristBone.userData.forearmAdded = true;
}

function styleHandMaterials(root, mats) {
  root.traverse((o) => {
    if (!o.isMesh || o.userData.isOutline || o.userData.isForearm || o.userData.isCharacter) return;
    // Flat Katulu fill #aab494 / #8d9776; keep skinning.
    const fill = mats.fill.clone();
    o.material = fill;
    // Visible silhouette outline #302c32 extruded along vertex normals (keeps bind & skinning).
    if (o.isSkinnedMesh && o.geometry) {
      addOutlineHull(o, mats.outline, true);
    }
  });
}

function makeKatuluHeadTexture(mats) {
  const W = 512;
  const H = 512;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = mats.fillHex || '#aab494';
  ctx.fillRect(0, 0, W, H);
  // Three.js SphereGeometry: u=0.25 or u=0.5 faces +Z depending on rotation; draw face at u=0.5 (x=256)
  const cx = W * 0.5;
  const cy = H * 0.48;
  // Subtle forehead crease & shadow tentacle streaks (#8d9776 / #302c32)
  ctx.strokeStyle = mats.strokeHex || '#302c32';
  ctx.lineWidth = 4;
  // Expressive Katulu eyes
  for (const dx of [-32, 32]) {
    ctx.fillStyle = '#f5efe0';
    ctx.beginPath();
    ctx.ellipse(cx + dx, cy - 18, 17, 13, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = '#302c32';
    ctx.beginPath();
    ctx.arc(cx + dx, cy - 18, 6.5, 0, Math.PI * 2);
    ctx.fill();
  }
  // Brow line
  ctx.beginPath();
  ctx.moveTo(cx - 50, cy - 36);
  ctx.lineTo(cx - 12, cy - 30);
  ctx.moveTo(cx + 12, cy - 30);
  ctx.lineTo(cx + 50, cy - 36);
  ctx.stroke();
  // Characteristic Katulu tentacle-beard curves along lower face
  for (const [ox, w] of [[-32, 14], [-10, 16], [12, 16], [34, 14]]) {
    ctx.fillStyle = '#8d9776';
    ctx.beginPath();
    ctx.roundRect(cx + ox - w / 2, cy + 10, w, 62, 7);
    ctx.fill();
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

function _addStaticSegment(grp, aArr, bArr, rA, rB, mat, outlineMatRef) {
  const a = new THREE.Vector3(...aArr);
  const b = new THREE.Vector3(...bArr);
  const diff = new THREE.Vector3().subVectors(b, a);
  const len = diff.length();
  const geo = new THREE.CylinderGeometry(rB, rA, len, 20);
  geo.translate(0, len * 0.5, 0);
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.copy(a);
  if (len > 1e-6) {
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), diff.normalize());
  }
  mesh.userData.isCharacter = true;
  mesh.userData.isForearm = true;
  if (outlineMatRef) addOutlineHull(mesh, outlineMatRef, false);
  grp.add(mesh);
  return mesh;
}

function buildKatuluCharacter(charSpec, mats) {
  const grp = new THREE.Group();
  grp.name = 'katulu_character';
  grp.userData.isCharacter = true;
  grp.userData.isForearm = true;

  const coatMat = katuluToon(mats.sleeveHex || '#556e76');
  const collarMat = katuluToon(mats.capHex || '#ede5d7');
  const skinMat = mats.fill.clone();
  const bandMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.strokeHex || '#302c32') });
  const tc = charSpec.torso_center || [0.0, 0.08, -0.18];
  const ts = charSpec.torso_size_m || [0.28, 0.36, 0.08];

  // Sculpted rounded-shoulder coat torso (preserves occluder bounds [-0.14..0.14] x [-0.10..0.26] x [-0.22..-0.14])
  const hw = ts[0] * 0.44;
  const hh = ts[1] * 0.46;
  const waistW = hw * 0.86;
  const torsoShape = new THREE.Shape();
  torsoShape.moveTo(-waistW, -hh);
  torsoShape.lineTo(waistW, -hh);
  torsoShape.quadraticCurveTo(hw * 1.06, -hh * 0.15, hw, hh * 0.72);
  torsoShape.quadraticCurveTo(hw * 0.92, hh * 1.02, hw * 0.44, hh);
  torsoShape.lineTo(-hw * 0.44, hh);
  torsoShape.quadraticCurveTo(-hw * 0.92, hh * 1.02, -hw, hh * 0.72);
  torsoShape.quadraticCurveTo(-hw * 1.06, -hh * 0.15, -waistW, -hh);
  const extrudeDepth = Math.max(0.036, ts[2] * 0.65);
  const bevel = 0.014;
  const torsoGeo = new THREE.ExtrudeGeometry(torsoShape, {
    depth: extrudeDepth,
    bevelEnabled: true,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelSegments: 4,
    curveSegments: 14,
  });
  torsoGeo.translate(0, 0, -extrudeDepth * 0.5);
  const torso = new THREE.Mesh(torsoGeo, coatMat);
  torso.position.set(tc[0], tc[1], tc[2]);
  torso.userData.isCharacter = true;
  torso.userData.isForearm = true;
  addOutlineHull(torso, mats.outline, false);
  grp.add(torso);

  const flankSpec = charSpec.behind_body_right_flank_occluder;
  if (flankSpec) {
    const fc = flankSpec.center || [-0.27, 0.10, -0.10];
    const fs = flankSpec.size_m || [0.16, 0.28, 0.16];
    const flankPad = new THREE.Mesh(
      new THREE.BoxGeometry(fs[0], fs[1], fs[2]),
      coatMat,
    );
    flankPad.position.set(fc[0], fc[1], fc[2]);
    flankPad.userData.isCharacter = true;
    flankPad.userData.isForearm = true;
    addOutlineHull(flankPad, mats.outline, false);
    grp.add(flankPad);
  }

  // Coat collar & visible Katulu skin neck column
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.068, 0.084, 0.038, 24), collarMat);
  collar.position.set(tc[0], tc[1] + ts[1] * 0.5 + 0.004, tc[2] + 0.002);
  collar.userData.isCharacter = true;
  collar.userData.isForearm = true;
  addOutlineHull(collar, mats.outline, false);
  grp.add(collar);

  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.038, 0.045, 0.048, 20), skinMat);
  neck.position.set(tc[0], tc[1] + ts[1] * 0.5 + 0.036, tc[2]);
  neck.userData.isCharacter = true;
  neck.userData.isForearm = true;
  addOutlineHull(neck, mats.outline, false);
  grp.add(neck);

  // Dark vertical coat placket on +Z torso front
  const placket = new THREE.Mesh(
    new THREE.BoxGeometry(0.010, ts[1] * 0.88, 0.008),
    bandMat,
  );
  placket.position.set(tc[0], tc[1] - 0.005, tc[2] + extrudeDepth * 0.5 + bevel + 0.002);
  placket.userData.isCharacter = true;
  placket.userData.isForearm = true;
  grp.add(placket);

  // Katulu head
  const hc = charSpec.head_center || [tc[0], tc[1] + ts[1] * 0.5 + 0.115, tc[2]];
  const headTex = makeKatuluHeadTexture(mats);
  const head = new THREE.Mesh(
    new THREE.SphereGeometry(0.105, 28, 22),
    katuluToon('#ffffff', { map: headTex }),
  );
  head.scale.set(0.96, 1.08, 0.92);
  // Rotate SphereGeometry so u=0.5 faces +Z
  head.rotation.y = -Math.PI / 2;
  head.position.set(hc[0], hc[1], hc[2]);
  head.userData.isCharacter = true;
  head.userData.isForearm = true;
  addOutlineHull(head, mats.outline, false);
  grp.add(head);

  // Articulated 2-segment resting opposite arm kept strictly above table_y (-0.06):
  // shoulder (+0.16, 0.20, -0.16) -> elbow (+0.205, 0.045, -0.145) -> cuff/hand (+0.15, -0.016, -0.055)
  const otherSh = charSpec.other_shoulder_world || [tc[0] + ts[0] * 0.54, tc[1] + ts[1] * 0.34, tc[2] + 0.01];
  const otherElbow = [otherSh[0] + 0.045, 0.048, otherSh[2] + 0.015];
  const otherCuff = [otherSh[0] - 0.005, -0.008, otherSh[2] + 0.095];
  const otherWrist = [otherSh[0] - 0.012, -0.018, otherSh[2] + 0.115];

  const otherShCap = new THREE.Mesh(new THREE.SphereGeometry(0.040, 18, 14), coatMat);
  otherShCap.position.set(otherSh[0], otherSh[1], otherSh[2]);
  otherShCap.userData.isCharacter = true;
  otherShCap.userData.isForearm = true;
  addOutlineHull(otherShCap, mats.outline, false);
  grp.add(otherShCap);

  const otherElCap = new THREE.Mesh(new THREE.SphereGeometry(0.034, 18, 14), coatMat);
  otherElCap.position.set(otherElbow[0], otherElbow[1], otherElbow[2]);
  otherElCap.userData.isCharacter = true;
  otherElCap.userData.isForearm = true;
  addOutlineHull(otherElCap, mats.outline, false);
  grp.add(otherElCap);

  _addStaticSegment(grp, otherSh, otherElbow, 0.040, 0.034, coatMat, mats.outline);
  _addStaticSegment(grp, otherElbow, otherCuff, 0.034, 0.028, coatMat, mats.outline);
  _addStaticSegment(grp, otherCuff, otherWrist, 0.029, 0.029, bandMat, null);

  const otherHand = new THREE.Mesh(new THREE.SphereGeometry(0.023, 16, 14), skinMat);
  otherHand.scale.set(0.85, 0.95, 1.35);
  otherHand.position.set(otherWrist[0] - 0.004, otherWrist[1] - 0.004, otherWrist[2] + 0.022);
  otherHand.userData.isCharacter = true;
  otherHand.userData.isForearm = true;
  addOutlineHull(otherHand, mats.outline, false);
  grp.add(otherHand);

  return grp;
}

function buildArticulatedArmRig(mats) {
  const root = new THREE.Group();
  root.name = 'articulated_arm_rig';
  root.userData.isCharacter = true;
  root.userData.isForearm = true;

  const coatMat = katuluToon(mats.sleeveHex || '#556e76');
  const skinMat = mats.fill.clone();
  const bandMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.strokeHex || '#302c32') });

  const shoulderCap = new THREE.Mesh(new THREE.SphereGeometry(0.042, 20, 16), coatMat);
  shoulderCap.userData.isCharacter = true;
  shoulderCap.userData.isForearm = true;
  addOutlineHull(shoulderCap, mats.outline, false);

  const elbowCap = new THREE.Mesh(new THREE.SphereGeometry(0.035, 20, 16), coatMat);
  elbowCap.userData.isCharacter = true;
  elbowCap.userData.isForearm = true;
  addOutlineHull(elbowCap, mats.outline, false);

  // Unit-length upper arm along +Y from 0..1 (scaled per frame by ||elbow - shoulder||)
  const upperGroup = new THREE.Group();
  upperGroup.userData.isCharacter = true;
  upperGroup.userData.isForearm = true;
  const upperGeo = new THREE.CylinderGeometry(0.035, 0.041, 1.0, 22);
  upperGeo.translate(0, 0.5, 0);
  const upperMesh = new THREE.Mesh(upperGeo, coatMat);
  upperMesh.userData.isCharacter = true;
  upperMesh.userData.isForearm = true;
  addOutlineHull(upperMesh, mats.outline, false);
  upperGroup.add(upperMesh);

  // Unit-length forearm along +Y from 0..1: sleeve [0..0.90], cuff band [0.89..0.92], wrist skin bridge [0.88..1.01]
  const forearmGroup = new THREE.Group();
  forearmGroup.userData.isCharacter = true;
  forearmGroup.userData.isForearm = true;

  const sleeveGeo = new THREE.CylinderGeometry(0.029, 0.035, 0.90, 22);
  sleeveGeo.translate(0, 0.45, 0);
  const sleeveMesh = new THREE.Mesh(sleeveGeo, coatMat);
  sleeveMesh.userData.isCharacter = true;
  sleeveMesh.userData.isForearm = true;
  addOutlineHull(sleeveMesh, mats.outline, false);

  const bandGeo = new THREE.CylinderGeometry(0.0305, 0.0305, 0.032, 22);
  bandGeo.translate(0, 0.90, 0);
  const bandMesh = new THREE.Mesh(bandGeo, bandMat);
  bandMesh.userData.isCharacter = true;
  bandMesh.userData.isForearm = true;

  const wristBridgeGeo = new THREE.CylinderGeometry(0.0225, 0.0245, 0.14, 20);
  wristBridgeGeo.translate(0, 0.945, 0);
  const wristBridge = new THREE.Mesh(wristBridgeGeo, skinMat);
  wristBridge.userData.isCharacter = true;
  wristBridge.userData.isForearm = true;
  addOutlineHull(wristBridge, mats.outline, false);

  forearmGroup.add(sleeveMesh, bandMesh, wristBridge);
  root.add(shoulderCap, elbowCap, upperGroup, forearmGroup);

  return {
    root,
    shoulderCap,
    elbowCap,
    upperGroup,
    forearmGroup,
  };
}

function updateSegmentGroup(group, startArr, endArr) {
  const a = new THREE.Vector3(startArr[0], startArr[1], startArr[2]);
  const b = new THREE.Vector3(endArr[0], endArr[1], endArr[2]);
  const diff = new THREE.Vector3().subVectors(b, a);
  const len = diff.length();
  group.position.copy(a);
  if (len > 1e-6) {
    const dir = diff.clone().divideScalar(len);
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    group.quaternion.copy(q);
    group.scale.set(1, len, 1);
  }
  group.updateMatrixWorld(true);
}

function applyCameraForFrame(frame, viewName) {
  const fcam = frame?.camera || null;
  const vcam = (state.job.views || {})[viewName] || null;
  const baseCam = state.job.camera || {};
  const kind = String(fcam?.kind || vcam?.kind || baseCam.kind || 'orthographic').toLowerCase();
  const aspect = state.width / Math.max(1, state.height);

  if (kind === 'perspective' || kind === 'persp') {
    if (!state.perspCam) {
      state.perspCam = new THREE.PerspectiveCamera(35, aspect, 0.05, 5.0);
    }
    state.perspCam.fov = Number(fcam?.fov_y_deg ?? vcam?.fov_y_deg ?? baseCam.fov_y_deg ?? 36);
    state.perspCam.aspect = aspect;
    state.perspCam.near = Number(fcam?.near ?? baseCam.near ?? 0.05);
    state.perspCam.far = Number(fcam?.far ?? baseCam.far ?? 5.0);
    const eye = fcam?.eye || vcam?.eye || baseCam.eye || [0, 0.16, 0.92];
    const target = fcam?.target || vcam?.target || baseCam.target || baseCam.fixed_look_at || [0, 0.10, -0.04];
    const up = fcam?.up || vcam?.up || baseCam.up || [0, 1, 0];
    state.perspCam.position.set(eye[0], eye[1], eye[2]);
    state.perspCam.up.set(up[0], up[1], up[2]);
    state.perspCam.lookAt(target[0], target[1], target[2]);
    state.perspCam.updateMatrixWorld(true);
    state.perspCam.updateProjectionMatrix();
    state.camera = state.perspCam;
    return;
  }

  // Orthographic path
  state.camera = state.orthoCam;
  const hw = Number(fcam?.ortho_half_w ?? vcam?.ortho_half_w ?? baseCam.ortho_half_w ?? 0.12);
  const hh = Number(fcam?.ortho_half_h ?? vcam?.ortho_half_h ?? baseCam.ortho_half_h ?? hw);
  state.orthoCam.near = Number(fcam?.near ?? baseCam.near ?? 0.01);
  state.orthoCam.far = Number(fcam?.far ?? baseCam.far ?? 4.0);
  if (fcam?.eye || vcam?.eye || (baseCam.eye && !vcam?.azimuth_deg)) {
    const eye = fcam?.eye || vcam?.eye || baseCam.eye;
    const target = fcam?.target || vcam?.target || baseCam.target || baseCam.fixed_look_at || [0, 0.02, 0];
    const up = fcam?.up || vcam?.up || baseCam.up || [0, 1, 0];
    state.orthoCam.position.set(eye[0], eye[1], eye[2]);
    state.orthoCam.up.set(up[0], up[1], up[2]);
    state.orthoCam.lookAt(target[0], target[1], target[2]);
    state.orthoCam.left = -hw;
    state.orthoCam.right = hw;
    state.orthoCam.top = hh;
    state.orthoCam.bottom = -hh;
    state.orthoCam.updateMatrixWorld(true);
    state.orthoCam.updateProjectionMatrix();
  } else {
    const view = vcam || { azimuth_deg: 0, elevation_deg: 0 };
    setFixedView(state.orthoCam, view, hw, hh, state.fixedLookAt);
  }
}

/** Apply Katulu flat materials + outlines to the calibrated or watertight prop GLB (issue #5/#7). */
function stylePropMaterials(root, mats) {
  root.traverse((o) => {
    if (!o.isMesh || o.userData.isOutline) return;
    const n = String(o.name || '').toLowerCase();
    if (n.includes('cap') || n.includes('lid')) {
      o.material = mats.cap.clone();
      addOutlineHull(o, mats.propOutline || mats.outline, false);
    } else if (n.includes('label')) {
      o.material = mats.label.clone();
    } else if (n.includes('cross')) {
      o.material = mats.cross.clone();
    } else if (n.includes('medicine_bottle') && o.geometry?.attributes?.uv) {
      const tex = makeKatuluBottleTexture(o.geometry, mats);
      o.material = katuluToon('#ffffff', { map: tex });
      addOutlineHull(o, mats.propOutline || mats.outline, false);
    } else if (o.geometry?.attributes?.color) {
      o.material = katuluToon('#ffffff', { vertexColors: true });
      addOutlineHull(o, mats.propOutline || mats.outline, false);
    } else {
      o.material = mats.bottle.clone();
      addOutlineHull(o, mats.propOutline || mats.outline, false);
    }
  });
}

function applyFrame(frame) {
  if (!state.skinned || !state.bonesByName) {
    throw new Error('hand not loaded');
  }

  // Bone locals: authoritative hold pose, or rest during approach/release blends.
  if (frame.bones && frame.bones.length) {
    applyBoneLocals(state.bonesByName, frame.bones);
  } else if (frame.bone_mode === 'rest' && state.job.grip?.bones) {
    setBoneLocalsRest(state.bonesByName, state.job.grip.bones);
  } else if (state.job.grip?.bones) {
    applyBoneLocals(state.bonesByName, state.job.grip.bones);
  }

  // job.hand_world is the desired WRIST bone world matrix. WebXR GLBs nest the
  // wrist under Armature, so convert: handRoot = T_wrist_world @ inv(T_wrist_bind_local).
  if (frame.hand_world && frame.hand_world.length === 16) {
    const wristWorld = new THREE.Matrix4().fromArray(frame.hand_world);
    if (state.wristBindLocal) {
      const invBind = new THREE.Matrix4().fromArray(state.wristBindLocal).invert();
      const rootMat = new THREE.Matrix4().multiplyMatrices(wristWorld, invBind);
      rootMat.decompose(state.handRoot.position, state.handRoot.quaternion, state.handRoot.scale);
    } else {
      applyWorldMatrix(state.handRoot, frame.hand_world);
    }
  } else if (frame.wrist_xyz) {
    state.handRoot.position.set(...frame.wrist_xyz);
    state.handRoot.rotation.set(
      frame.wrist_pitch || 0,
      frame.wrist_yaw || 0,
      frame.wrist_roll || 0,
    );
  }

  state.handRoot.updateMatrixWorld(true);
  for (const b of state.skinned.skeleton.bones) b.updateMatrix();
  state.skinned.skeleton.update();

  if (state.armRig && frame.arm?.shoulder_world && frame.arm?.elbow_world && frame.arm?.wrist_world) {
    state.armRig.shoulderCap.position.set(...frame.arm.shoulder_world);
    state.armRig.elbowCap.position.set(...frame.arm.elbow_world);
    updateSegmentGroup(state.armRig.upperGroup, frame.arm.shoulder_world, frame.arm.elbow_world);
    updateSegmentGroup(state.armRig.forearmGroup, frame.arm.elbow_world, frame.arm.wrist_world);
  }

  if (state.propRoot) {
    // Prefer authoritative prop_world from the job (transform invariant already applied).
    if (frame.prop_world && frame.prop_world.length === 16) {
      applyWorldMatrix(state.propRoot, frame.prop_world);
    } else if (frame.linked && state.job.grip?.objectInHandBone) {
      const handBone = state.bonesByName.get(state.handBoneName);
      if (handBone) {
        handBone.updateWorldMatrix(true, false);
        const oih = state.job.grip.objectInHandBone;
        const local = matFromTRS(oih.position, oih.quaternion, oih.scale);
        const world = new THREE.Matrix4().multiplyMatrices(handBone.matrixWorld, local);
        world.decompose(state.propRoot.position, state.propRoot.quaternion, state.propRoot.scale);
      }
    } else if (frame.bottle?.center) {
      state.propRoot.position.set(...frame.bottle.center);
      state.propRoot.rotation.set(0, frame.bottle.yaw || 0, 0);
    }
  }
}

window.HandPoC = {
  async init(job, size = 640, height = null) {
    state.job = job;
    state.width = Number(size) || 640;
    state.height = Number(height || size) || 640;
    if (!job.assets?.hand_glb_url) {
      throw new Error('job.assets.hand_glb_url required (skinned GLB)');
    }
    const mats = job.materials || {};
    const strokeHex = mats.stroke || '#302c32';
    const outlineWidth = Number.isFinite(mats.outline_width_m) ? mats.outline_width_m : 0.0017;
    state.materials = {
      fill: katuluToon(mats.fill || '#aab494'),
      outline: outlineMat(strokeHex, outlineWidth),
      propOutline: outlineMat(strokeHex, outlineWidth * 0.9),
      bottle: katuluToon(mats.bottle_body || '#c98e4d'),
      cap: katuluToon(mats.bottle_cap || '#ede5d7'),
      label: katuluToon(mats.bottle_label || '#f3eddf'),
      cross: new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.bottle_cross || '#ab4545') }),
      table: katuluToon(mats.table_color || (job.scene?.table ? '#a4805c' : '#d9d2c5')),
      fillHex: mats.fill || '#aab494',
      strokeHex,
      bottleHex: mats.bottle_body || '#c98e4d',
      capHex: mats.bottle_cap || '#ede5d7',
      labelHex: mats.bottle_label || '#f3eddf',
      crossHex: mats.bottle_cross || '#ab4545',
      sleeveHex: mats.sleeve || '#556e76',
    };

    state.scene = new THREE.Scene();
    // Transparent clear for compositing (contract).
    state.scene.background = null;

    const halfW = job.camera?.ortho_half_w || 0.12;
    const halfH = job.camera?.ortho_half_h || halfW;
    const near = Number(job.camera?.near ?? 0.01);
    const far = Number(job.camera?.far ?? 4.0);
    state.orthoCam = new THREE.OrthographicCamera(-halfW, halfW, halfH, -halfH, near, far);
    state.perspCam = new THREE.PerspectiveCamera(
      Number(job.camera?.fov_y_deg ?? 36),
      state.width / Math.max(1, state.height),
      Math.max(0.02, near),
      far,
    );
    state.camera = String(job.camera?.kind || '').toLowerCase().startsWith('persp')
      ? state.perspCam
      : state.orthoCam;
    const look = job.camera?.target || job.camera?.fixed_look_at || [0, 0.02, 0];
    state.fixedLookAt = new THREE.Vector3(...look);

    const light = new THREE.DirectionalLight(0xffffff, 1.05);
    light.position.set(0.35, 0.85, 0.55);
    state.scene.add(light);
    state.scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    const fill = new THREE.DirectionalLight(0xffffff, 0.35);
    fill.position.set(-0.4, 0.2, 0.3);
    state.scene.add(fill);

    // Stationary table / reference plane for lift judgment.
    if (job.scene?.table && typeof job.scene.table === 'object') {
      const tb = job.scene.table;
      const w = Number(tb.width ?? 0.72);
      const d = Number(tb.depth ?? 0.36);
      const h = Number(tb.thickness ?? 0.024);
      const ty = Number(tb.y ?? -0.06);
      const cx = Number((tb.center || [0, 0, 0.12])[0]);
      const cz = Number((tb.center || [0, 0, 0.12])[2]);
      const table = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), state.materials.table);
      table.position.set(cx, ty - h * 0.5, cz);
      table.name = 'table';
      table.visible = job.scene?.show_table !== false;
      addOutlineHull(table, state.materials.propOutline, false);
      state.table = table;
      state.scene.add(table);
    } else {
      const tableY = Number.isFinite(job.scene?.table_y) ? job.scene.table_y : -0.048;
      const table = new THREE.Mesh(new THREE.CircleGeometry(0.18, 48), state.materials.table);
      table.rotation.x = -Math.PI / 2;
      table.position.set(0, tableY, 0);
      table.name = 'table';
      table.visible = job.scene?.show_table !== false;
      state.table = table;
      state.scene.add(table);
    }

    state.characterGroup = null;
    state.armRig = null;
    if (job.scene?.character) {
      state.characterGroup = buildKatuluCharacter(job.scene.character, state.materials);
      state.scene.add(state.characterGroup);
      state.armRig = buildArticulatedArmRig(state.materials);
      state.scene.add(state.armRig.root);
    }

    const gltf = await loadGltf(job.assets.hand_glb_url);
    state.skinned = requireSkinned(gltf.scene);
    styleHandMaterials(gltf.scene, state.materials);
    state.handRoot = new THREE.Group();
    state.handRoot.name = 'hand_root';
    state.handRoot.add(gltf.scene);
    state.scene.add(state.handRoot);

    state.bonesByName = new Map();
    state.skinned.skeleton.bones.forEach((b) => state.bonesByName.set(b.name, b));
    state.handBoneName = job.grip?.handBone || 'wrist';
    if (!state.bonesByName.has(state.handBoneName)) {
      throw new Error(`handBone '${state.handBoneName}' not in skeleton`);
    }
    // Capture wrist bind local (relative to handRoot) for wrist-world targeting.
    state.handRoot.updateMatrixWorld(true);
    const wrist = state.bonesByName.get(state.handBoneName);
    wrist.updateWorldMatrix(true, false);
    const rootInv = state.handRoot.matrixWorld.clone().invert();
    const wristLocal = new THREE.Matrix4().multiplyMatrices(rootInv, wrist.matrixWorld);
    state.wristBindLocal = wristLocal.toArray();
    if (!job.scene?.character && mats.forearm !== false) {
      attachKatuluForearm(wrist, state.bonesByName.get('middle-finger-metacarpal'), state.materials);
    }

    // Prop mesh must match the validated asset pin (issue #5). Parametric
    // buildBottleFromSpec is debug-only when prop_glb_url is absent AND
    // job.prop.allow_parametric is true — acceptance jobs always ship the GLB.
    if (job.assets?.prop_glb_url) {
      const propGltf = await loadGltf(job.assets.prop_glb_url);
      state.propRoot = new THREE.Group();
      state.propRoot.name = 'prop_root';
      stylePropMaterials(propGltf.scene, state.materials);
      state.propRoot.add(propGltf.scene);
      // Record mesh AABB for QA (meters, local).
      const box = new THREE.Box3().setFromObject(propGltf.scene);
      state.propBounds = {
        min: box.min.toArray(),
        max: box.max.toArray(),
        size: box.getSize(new THREE.Vector3()).toArray(),
      };
    } else if (job.prop?.allow_parametric) {
      state.propRoot = buildBottleFromSpec(job.prop || {}, state.materials);
      state.propRoot.name = 'prop_root';
    } else {
      throw new Error('job.assets.prop_glb_url required (calibrated prop GLB); no silent parametric fallback');
    }
    state.scene.add(state.propRoot);

    state.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      preserveDrawingBuffer: true,
    });
    state.renderer.setClearColor(0x000000, 0);
    state.renderer.setSize(state.width, state.height);
    state.renderer.setPixelRatio(1);
    state.renderer.autoClear = true;
    document.body.appendChild(state.renderer.domElement);

    // Inventory for negative tests / QC.
    return {
      skinned: true,
      skinnedName: state.skinned.name,
      boneCount: state.skinned.skeleton.bones.length,
      hasSkinIndex: !!state.skinned.geometry.attributes.skinIndex,
      hasSkinWeight: !!state.skinned.geometry.attributes.skinWeight,
      verts: state.skinned.geometry.attributes.position.count,
      propFromGlb: Boolean(job.assets?.prop_glb_url),
      propBounds: state.propBounds || null,
    };
  },

  /** Reject jobs that still ship primitive joint capsules as the hand. */
  assertNotPrimitiveJob(job) {
    if (job?.renderer === 'primitive_capsules') {
      throw new Error('primitive capsule hand renderer is forbidden');
    }
    if (job?.frames?.[0]?.joints && !job?.assets?.hand_glb_url) {
      throw new Error('legacy joints-only job without skinned GLB is forbidden');
    }
  },

  renderFrame(frameIndex, viewName = 'q34') {
    const frame = state.job.frames[frameIndex];
    if (!frame) throw new Error('missing frame ' + frameIndex);
    applyCameraForFrame(frame, viewName);
    applyFrame(frame);
    state.renderer.render(state.scene, state.camera);
    return {
      phase: frame.phase,
      i: frameIndex,
      dataUrl: state.renderer.domElement.toDataURL('image/png'),
    };
  },

  inspectFrame(frameIndex, viewName = 'front') {
    const frame = state.job.frames[frameIndex];
    if (!frame) throw new Error('missing frame ' + frameIndex);
    applyCameraForFrame(frame, viewName);
    applyFrame(frame);
    state.renderer.render(state.scene, state.camera);

    state.handRoot.updateMatrixWorld(true);
    state.skinned.updateMatrixWorld(true);
    state.skinned.skeleton.update();
    if (state.propRoot) state.propRoot.updateMatrixWorld(true);

    const W = state.width;
    const H = state.height;
    const projPt = (arr) => {
      if (!arr) return null;
      const vWorld = new THREE.Vector3(arr[0], arr[1], arr[2]);
      const vView = vWorld.clone().applyMatrix4(state.camera.matrixWorldInverse);
      const vNdc = vWorld.clone().project(state.camera);
      return {
        x_px: (vNdc.x * 0.5 + 0.5) * W,
        y_px: (0.5 - vNdc.y * 0.5) * H,
        depth_m: -vView.z,
        ndc: [vNdc.x, vNdc.y, vNdc.z],
      };
    };

    const wristWorld = this.tipWorld(state.handBoneName);
    const midMetaWorld = this.tipWorld('middle-finger-metacarpal');
    const idxMetaWorld = this.tipWorld('index-finger-metacarpal');
    const pnkMetaWorld = this.tipWorld('pinky-finger-metacarpal');
    const midTipWorld = this.tipWorld('middle-finger-tip');
    const thumbTipWorld = this.tipWorld('thumb-tip');
    const propCenterWorld = state.propRoot ? state.propRoot.position.toArray() : null;

    // Skinned hand vertices -> real projected 2D screen bounding box
    const geom = state.skinned.geometry;
    const pos = geom.attributes.position;
    const skinIndex = geom.attributes.skinIndex;
    const skinWeight = geom.attributes.skinWeight;
    const boneMats = state.skinned.skeleton.boneMatrices;
    const bindM = state.skinned.bindMatrix;
    const bindInv = state.skinned.bindMatrixInverse;
    const meshM = state.skinned.matrixWorld;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const tmpV = new THREE.Vector4();
    const accV = new THREE.Vector4();
    const tmpM = new THREE.Matrix4();
    const wV = new THREE.Vector3();
    for (let vi = 0; vi < pos.count; vi++) {
      tmpV.set(pos.getX(vi), pos.getY(vi), pos.getZ(vi), 1.0).applyMatrix4(bindM);
      accV.set(0, 0, 0, 0);
      for (let k = 0; k < 4; k++) {
        const w = skinWeight.getComponent(vi, k);
        if (w === 0) continue;
        const bi = skinIndex.getComponent(vi, k);
        tmpM.fromArray(boneMats, bi * 16);
        const t = tmpV.clone().applyMatrix4(tmpM);
        accV.x += t.x * w;
        accV.y += t.y * w;
        accV.z += t.z * w;
        accV.w += t.w * w;
      }
      accV.applyMatrix4(bindInv);
      wV.set(accV.x, accV.y, accV.z).applyMatrix4(meshM);
      const p = wV.clone().project(state.camera);
      const sx = (p.x * 0.5 + 0.5) * W;
      const sy = (0.5 - p.y * 0.5) * H;
      if (sx < minX) minX = sx;
      if (sx > maxX) maxX = sx;
      if (sy < minY) minY = sy;
      if (sy > maxY) maxY = sy;
    }

    // Palm/dorsal/finger surface orientation wrt active camera
    let palmDotCam = null;
    let fingerDotCam = null;
    if (wristWorld && midMetaWorld && idxMetaWorld && pnkMetaWorld) {
      const wP = new THREE.Vector3(...wristWorld);
      const fwd = new THREE.Vector3(...midMetaWorld).sub(wP).normalize();
      const across = new THREE.Vector3(...idxMetaWorld).sub(new THREE.Vector3(...pnkMetaWorld)).normalize();
      const crossN = new THREE.Vector3().crossVectors(fwd, across).normalize();
      const side = String(state.job.grip?.handedness || 'right').toLowerCase();
      const palmN = side === 'right' ? crossN.clone().negate() : crossN.clone();
      const toCam = state.camera.position.clone().sub(wP).normalize();
      palmDotCam = palmN.dot(toCam);
      fingerDotCam = fwd.dot(toCam);
    }

    // Pixel census via 2D copy of WebGL canvas
    const off = document.createElement('canvas');
    off.width = W;
    off.height = H;
    const ctx2d = off.getContext('2d');
    ctx2d.drawImage(state.renderer.domElement, 0, 0);
    const img = ctx2d.getImageData(0, 0, W, H).data;

    const roiPad = 48;
    const roiCx = Number.isFinite(minX) ? (minX + maxX) * 0.5 : W * 0.5;
    const roiCy = Number.isFinite(minY) ? (minY + maxY) * 0.5 : H * 0.5;
    let alphaPx = 0, handSkinPx = 0, coatPx = 0, amberPx = 0;
    let handSkinInRoi = 0, coatInRoi = 0;

    for (let y = 0; y < H; y++) {
      const inY = Math.abs(y - roiCy) <= roiPad;
      for (let x = 0; x < W; x++) {
        const idx = (y * W + x) * 4;
        const a = img[idx + 3];
        if (a < 20) continue;
        alphaPx++;
        const r = img[idx], g = img[idx + 1], b = img[idx + 2];
        const isSkin = (g >= r + 3 && g >= b + 12 && r >= 85 && g >= 95);
        const isCoat = (b >= g - 2 && g >= r + 8 && r <= 125 && b >= 75);
        const isAmber = (r >= g + 22 && g >= b + 28 && r >= 120);
        if (isSkin) {
          handSkinPx++;
          if (inY && Math.abs(x - roiCx) <= roiPad) handSkinInRoi++;
        } else if (isCoat) {
          coatPx++;
          if (inY && Math.abs(x - roiCx) <= roiPad) coatInRoi++;
        } else if (isAmber) {
          amberPx++;
        }
      }
    }

    const projected = {
      wrist: projPt(wristWorld),
      middle_tip: projPt(midTipWorld),
      thumb_tip: projPt(thumbTipWorld),
      prop_center: projPt(propCenterWorld),
    };
    if (frame.arm?.shoulder_world) projected.shoulder = projPt(frame.arm.shoulder_world);
    if (frame.arm?.elbow_world) projected.elbow = projPt(frame.arm.elbow_world);

    let wristSleeveGapMm = null;
    if (frame.arm?.wrist_world && wristWorld) {
      wristSleeveGapMm = Math.hypot(
        frame.arm.wrist_world[0] - wristWorld[0],
        frame.arm.wrist_world[1] - wristWorld[1],
        frame.arm.wrist_world[2] - wristWorld[2],
      ) * 1000.0;
    }

    return {
      i: frameIndex,
      phase: frame.phase,
      camera_kind: state.camera.isPerspectiveCamera ? 'perspective' : 'orthographic',
      camera_eye: state.camera.position.toArray(),
      view_matrix: state.camera.matrixWorldInverse.elements.slice(),
      proj_matrix: state.camera.projectionMatrix.elements.slice(),
      wrist_world: wristWorld,
      prop_world_t: propCenterWorld,
      wrist_sleeve_gap_mm: wristSleeveGapMm,
      projected,
      hand_screen_bbox: {
        min_x: minX, min_y: minY, max_x: maxX, max_y: maxY,
        w_px: maxX - minX, h_px: maxY - minY,
        area_px2: Math.max(0, maxX - minX) * Math.max(0, maxY - minY),
      },
      orientation: {
        palm_dot_cam: palmDotCam,
        dorsal_dot_cam: palmDotCam != null ? -palmDotCam : null,
        finger_axis_dot_cam: fingerDotCam,
      },
      pixels: {
        alpha_pixels: alphaPx,
        hand_skin_pixels: handSkinPx,
        coat_pixels: coatPx,
        amber_bottle_pixels: amberPx,
        hand_skin_pixels_in_roi: handSkinInRoi,
        coat_pixels_in_roi: coatInRoi,
      },
    };
  },

  /** Sample skinned tip bone world positions (for deformation / slip checks). */
  tipWorld(name) {
    const b = state.bonesByName?.get(name);
    if (!b) return null;
    state.handRoot.updateMatrixWorld(true);
    state.skinned.skeleton.update();
    b.updateWorldMatrix(true, false);
    const e = b.matrixWorld.elements;
    return [e[12], e[13], e[14]];
  },

  /**
   * Measure world-space contact between skinned fingertip surfaces and the
   * rendered prop mesh (issue #6 / G02). Not joint-only / collider-only.
   */
  measureContact(frameIndex) {
    if (!state.skinned || !state.propRoot) {
      throw new Error('measureContact requires skinned hand + prop');
    }
    const frame = state.job.frames[frameIndex];
    if (!frame) throw new Error('missing frame ' + frameIndex);
    applyFrame(frame);
    state.handRoot.updateMatrixWorld(true);
    state.propRoot.updateMatrixWorld(true);
    for (const b of state.skinned.skeleton.bones) b.updateMatrix();
    state.skinned.skeleton.update();

    // Include thumb proximal/tip — Handhold's thumb contact often lands on the
    // pad (proximal/distal), not only the distal joint centre.
    const tipBones = [
      'thumb-phalanx-proximal',
      'thumb-phalanx-distal',
      'thumb-tip',
      'index-finger-phalanx-distal',
      'middle-finger-phalanx-distal',
      'ring-finger-phalanx-distal',
      'pinky-finger-phalanx-distal',
    ];
    const boneIndex = new Map();
    state.skinned.skeleton.bones.forEach((b, i) => boneIndex.set(b.name, i));

    const geom = state.skinned.geometry;
    const pos = geom.attributes.position;
    const skinIndex = geom.attributes.skinIndex;
    const skinWeight = geom.attributes.skinWeight;
    if (!pos || !skinIndex || !skinWeight) {
      throw new Error('skinned geometry missing position/skinIndex/skinWeight');
    }

    // Bone matrices for LBS — match three.js skinning_vertex.glsl.js exactly:
    //   skinVertex = bindMatrix * position
    //   skinned = Σ boneMat_i * skinVertex * w_i
    //   local = bindMatrixInverse * skinned
    //   world = modelMatrix * local
    // boneMat_i = bone.matrixWorld * boneInverse (already world-space offset).
    state.handRoot.updateMatrixWorld(true);
    state.skinned.updateMatrixWorld(true);
    state.skinned.skeleton.update();
    const boneMats = state.skinned.skeleton.boneMatrices;
    const bindMatrix = state.skinned.bindMatrix;
    const bindMatrixInverse = state.skinned.bindMatrixInverse;
    const meshWorld = state.skinned.matrixWorld;

    function skinnedVertexWorld(vi) {
      const skinVertex = new THREE.Vector4(pos.getX(vi), pos.getY(vi), pos.getZ(vi), 1.0);
      skinVertex.applyMatrix4(bindMatrix);
      const skinned = new THREE.Vector4(0, 0, 0, 0);
      for (let k = 0; k < 4; k++) {
        const bi = skinIndex.getComponent(vi, k);
        const w = skinWeight.getComponent(vi, k);
        if (w === 0) continue;
        const m = new THREE.Matrix4().fromArray(boneMats, bi * 16);
        const tmp = skinVertex.clone().applyMatrix4(m);
        skinned.x += tmp.x * w;
        skinned.y += tmp.y * w;
        skinned.z += tmp.z * w;
        skinned.w += tmp.w * w;
      }
      const local = skinned.applyMatrix4(bindMatrixInverse);
      return new THREE.Vector3(local.x, local.y, local.z).applyMatrix4(meshWorld);
    }

    // Prop world-space triangle soup (calibrated bottle is tiny — OK).
    const propTris = [];
    state.propRoot.traverse((o) => {
      if (!o.isMesh || !o.geometry || o.userData.isOutline || o.userData.isForearm || o.userData.isCharacter) return;
      const g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry;
      const p = g.attributes.position;
      o.updateWorldMatrix(true, false);
      const mw = o.matrixWorld;
      for (let i = 0; i < p.count; i += 3) {
        const a = new THREE.Vector3().fromBufferAttribute(p, i).applyMatrix4(mw);
        const b = new THREE.Vector3().fromBufferAttribute(p, i + 1).applyMatrix4(mw);
        const c = new THREE.Vector3().fromBufferAttribute(p, i + 2).applyMatrix4(mw);
        propTris.push([a, b, c]);
      }
    });
    if (!propTris.length) throw new Error('prop mesh has no triangles');

    function distPointTriangle(p, a, b, c) {
      // Ericson: closest point on triangle.
      const ab = new THREE.Vector3().subVectors(b, a);
      const ac = new THREE.Vector3().subVectors(c, a);
      const ap = new THREE.Vector3().subVectors(p, a);
      const d1 = ab.dot(ap);
      const d2 = ac.dot(ap);
      if (d1 <= 0 && d2 <= 0) return p.distanceTo(a);
      const bp = new THREE.Vector3().subVectors(p, b);
      const d3 = ab.dot(bp);
      const d4 = ac.dot(bp);
      if (d3 >= 0 && d4 <= d3) return p.distanceTo(b);
      const vc = d1 * d4 - d3 * d2;
      if (vc <= 0 && d1 >= 0 && d3 <= 0) {
        const v = d1 / (d1 - d3);
        return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ab, v));
      }
      const cp = new THREE.Vector3().subVectors(p, c);
      const d5 = ab.dot(cp);
      const d6 = ac.dot(cp);
      if (d6 >= 0 && d5 <= d6) return p.distanceTo(c);
      const vb = d5 * d2 - d1 * d6;
      if (vb <= 0 && d2 >= 0 && d6 <= 0) {
        const w = d2 / (d2 - d6);
        return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ac, w));
      }
      const va = d3 * d6 - d5 * d4;
      if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) {
        const w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return p.distanceTo(new THREE.Vector3().copy(b).addScaledVector(new THREE.Vector3().subVectors(c, b), w));
      }
      const denom = 1 / (va + vb + vc);
      const v = vb * denom;
      const w = vc * denom;
      return p.distanceTo(new THREE.Vector3().copy(a).addScaledVector(ab, v).addScaledVector(ac, w));
    }

    function minDistToProp(p) {
      let best = Infinity;
      for (const [a, b, c] of propTris) {
        const d = distPointTriangle(p, a, b, c);
        if (d < best) best = d;
      }
      return best;
    }

    // Inside test via +X ray parity against prop triangles. Handhold allows
    // ≤2 mm skin penetration: inside && surfaceDist > 2mm ⇒ deep penetration.
    const maxPenM = 0.002;

    function rayHitTri(orig, dir, a, b, c) {
      const eps = 1e-8;
      const ab = new THREE.Vector3().subVectors(b, a);
      const ac = new THREE.Vector3().subVectors(c, a);
      const pvec = new THREE.Vector3().crossVectors(dir, ac);
      const det = ab.dot(pvec);
      if (Math.abs(det) < eps) return false;
      const invDet = 1 / det;
      const tvec = new THREE.Vector3().subVectors(orig, a);
      const u = tvec.dot(pvec) * invDet;
      if (u < 0 || u > 1) return false;
      const qvec = new THREE.Vector3().crossVectors(tvec, ab);
      const v = dir.dot(qvec) * invDet;
      if (v < 0 || u + v > 1) return false;
      const t = ac.dot(qvec) * invDet;
      return t > eps;
    }

    function pointInsideProp(p) {
      const dir = new THREE.Vector3(1, 0.02, 0.01).normalize();
      let hits = 0;
      for (const [a, b, c] of propTris) {
        if (rayHitTri(p, dir, a, b, c)) hits += 1;
      }
      return hits % 2 === 1;
    }

    const perFinger = [];
    for (const name of tipBones) {
      const bi = boneIndex.get(name);
      if (bi === undefined) {
        perFinger.push({ bone: name, present: false });
        continue;
      }
      // Vertices whose dominant skin bone is this tip (weight >= 0.45),
      // restricted to a neighbourhood around the tip bone.
      const tipPos = this.tipWorld(name);
      const tipVec = tipPos ? new THREE.Vector3(...tipPos) : null;
      const samples = [];
      for (let vi = 0; vi < pos.count; vi++) {
        let bestW = 0;
        let bestB = -1;
        for (let k = 0; k < 4; k++) {
          const w = skinWeight.getComponent(vi, k);
          if (w > bestW) {
            bestW = w;
            bestB = skinIndex.getComponent(vi, k);
          }
        }
        if (bestB !== bi || bestW < 0.45) continue;
        const world = skinnedVertexWorld(vi);
        if (tipVec && world.distanceTo(tipVec) > 0.025) continue;
        const dist = minDistToProp(world);
        const inside = pointInsideProp(world);
        const deepPen = inside && dist > maxPenM;
        const nearSurface = dist <= maxPenM;
        samples.push({
          vi,
          dist_m: dist,
          dist_mm: dist * 1000,
          inside,
          penetration: deepPen,
          near_surface: nearSurface,
          xyz: [world.x, world.y, world.z],
        });
      }
      samples.sort((a, b) => a.dist_m - b.dist_m);
      const nearest = samples.slice(0, 8);
      const closest = nearest[0] || null;
      const minMm = closest ? closest.dist_mm : null;
      // Judge contact on the closest skinned sample (not a farther outlier).
      const hasContact = Boolean(closest && closest.near_surface && !closest.penetration);
      const deepPen = Boolean(closest && closest.penetration);
      perFinger.push({
        bone: name,
        present: true,
        sample_count: samples.length,
        min_dist_mm: minMm,
        contact: hasContact,
        penetration: deepPen,
        nearest,
      });
    }

    // Full-hand 100%-vertex penetration audit (wrist/palm/proximal/intermediate/distal/tip).
    let propMinX = Infinity, propMinY = Infinity, propMinZ = Infinity;
    let propMaxX = -Infinity, propMaxY = -Infinity, propMaxZ = -Infinity;
    for (const [ta, tb, tc] of propTris) {
      for (const tp of [ta, tb, tc]) {
        if (tp.x < propMinX) propMinX = tp.x;
        if (tp.y < propMinY) propMinY = tp.y;
        if (tp.z < propMinZ) propMinZ = tp.z;
        if (tp.x > propMaxX) propMaxX = tp.x;
        if (tp.y > propMaxY) propMaxY = tp.y;
        if (tp.z > propMaxZ) propMaxZ = tp.z;
      }
    }
    const indexToName = state.skinned.skeleton.bones.map((b) => b.name);
    let fullHandMaxPenMm = 0.0;
    let fullHandWorstBone = null;
    let fullHandPenOver05Mm = 0;
    let fullHandDeepPenCount = 0;
    const fullHandByBone = {};
    for (let vi = 0; vi < pos.count; vi++) {
      const world = skinnedVertexWorld(vi);
      if (
        world.x < propMinX || world.x > propMaxX ||
        world.y < propMinY || world.y > propMaxY ||
        world.z < propMinZ || world.z > propMaxZ
      ) {
        continue;
      }
      if (!pointInsideProp(world)) continue;
      const distMm = minDistToProp(world) * 1000.0;
      let bestW = -1;
      let bestB = -1;
      for (let k = 0; k < 4; k++) {
        const w = skinWeight.getComponent(vi, k);
        if (w > bestW) {
          bestW = w;
          bestB = skinIndex.getComponent(vi, k);
        }
      }
      const bname = (bestB >= 0 && indexToName[bestB]) ? indexToName[bestB] : 'unknown';
      if (distMm > (fullHandByBone[bname] || 0.0)) {
        fullHandByBone[bname] = Number(distMm.toFixed(3));
      }
      if (distMm > 0.5) fullHandPenOver05Mm++;
      if (distMm > maxPenM * 1000.0) fullHandDeepPenCount++;
      if (distMm > fullHandMaxPenMm) {
        fullHandMaxPenMm = distMm;
        fullHandWorstBone = bname;
      }
    }
    const fullHandOk = fullHandMaxPenMm <= maxPenM * 1000.0;

    const thumbParts = perFinger.filter((f) => f.present && f.bone.startsWith('thumb'));
    const thumb = thumbParts.find((f) => f.contact) || thumbParts[0];
    const others = perFinger.filter((f) => f.present && !f.bone.startsWith('thumb') && f.contact);
    const contacting = perFinger.filter((f) => f.contact);
    // Far non-contacting digits (e.g. open pinky) may omit contact; deep
    // penetration within 5 mm of the prop still fails the grip.
    const deepNearProp = perFinger.some(
      (f) => f.penetration && f.min_dist_mm != null && f.min_dist_mm <= 5.0,
    );
    const ok =
      Boolean(thumb?.contact) &&
      others.length >= 2 &&
      !deepNearProp &&
      fullHandOk;

    // Bone-tip worlds (debug / secondary metric; primary remains skinned verts).
    const tipWorlds = {};
    for (const name of tipBones.concat(['wrist'])) {
      tipWorlds[name] = this.tipWorld(name);
    }
    const boneLocals = {};
    for (const name of tipBones) {
      const bone = state.bonesByName.get(name);
      if (!bone) continue;
      boneLocals[name] = {
        position: bone.position.toArray(),
        bind: (bone.userData.bindPosition || bone.position).toArray?.() || null,
      };
    }

    return {
      schema: 'storypipe.hand.contact/1.0',
      frame: frameIndex,
      phase: frame.phase,
      tolerance_mm: 2.0,
      prop_tri_count: propTris.length,
      fingers: perFinger,
      thumb_opposition_contact: Boolean(thumb?.contact),
      independent_finger_contacts: others.length,
      contacting_bones: contacting.map((f) => f.bone),
      full_hand_vertex_count: pos.count,
      full_hand_max_penetration_mm: Number(fullHandMaxPenMm.toFixed(3)),
      full_hand_worst_bone: fullHandWorstBone,
      full_hand_pen_over_05mm_count: fullHandPenOver05Mm,
      full_hand_deep_pen_count: fullHandDeepPenCount,
      full_hand_ok: fullHandOk,
      full_hand_by_bone: fullHandByBone,
      tip_worlds: tipWorlds,
      bone_locals: boneLocals,
      prop_world_t: state.propRoot.position.toArray(),
      ok,
    };
  },
};
