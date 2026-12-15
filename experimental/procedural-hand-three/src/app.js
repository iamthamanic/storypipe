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
  renderer: null,
  handRoot: null,
  skinned: null,
  bonesByName: null,
  propRoot: null,
  table: null,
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
    if (o.isSkinnedMesh && !o.userData.isOutline && !o.userData.isForearm) skinned = o;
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
    if (!o.isMesh || o.userData.isOutline || o.userData.isForearm) return;
    // Flat Katulu fill #aab494 / #8d9776; keep skinning.
    const fill = mats.fill.clone();
    o.material = fill;
    // Visible silhouette outline #302c32 extruded along vertex normals (keeps bind & skinning).
    if (o.isSkinnedMesh && o.geometry) {
      addOutlineHull(o, mats.outline, true);
    }
  });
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
  async init(job, size = 640) {
    state.job = job;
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
      table: new THREE.MeshStandardMaterial({ color: '#d9d2c5', roughness: 0.9, metalness: 0 }),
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

    const half = job.camera?.ortho_half_w || 0.12;
    state.camera = new THREE.OrthographicCamera(-half, half, half, -half, 0.01, 4.0);
    const look = job.camera?.fixed_look_at || [0, 0.02, 0];
    state.fixedLookAt = new THREE.Vector3(...look);

    const light = new THREE.DirectionalLight(0xffffff, 1.05);
    light.position.set(0.35, 0.85, 0.55);
    state.scene.add(light);
    state.scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    const fill = new THREE.DirectionalLight(0xffffff, 0.35);
    fill.position.set(-0.4, 0.2, 0.3);
    state.scene.add(fill);

    // Stationary table / reference plane for lift judgment.
    const tableY = Number.isFinite(job.scene?.table_y) ? job.scene.table_y : -0.048;
    const table = new THREE.Mesh(new THREE.CircleGeometry(0.18, 48), state.materials.table);
    table.rotation.x = -Math.PI / 2;
    table.position.set(0, tableY, 0);
    table.name = 'table';
    table.visible = job.scene?.show_table !== false;
    state.table = table;
    state.scene.add(table);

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
    if (mats.forearm !== false) {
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
    state.renderer.setSize(size, size);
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
    const view = (state.job.views || {})[viewName] || { azimuth_deg: 0, elevation_deg: 0 };
    const half = state.job.camera?.ortho_half_w || 0.12;
    // Fixed look-at for the whole clip (contract: camera must not track hand/bottle).
    setFixedView(state.camera, view, half, half, state.fixedLookAt);
    applyFrame(frame);
    state.renderer.render(state.scene, state.camera);
    return {
      phase: frame.phase,
      i: frameIndex,
      dataUrl: state.renderer.domElement.toDataURL('image/png'),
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
      if (!o.isMesh || !o.geometry || o.userData.isOutline || o.userData.isForearm) return;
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
      !deepNearProp;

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
      tip_worlds: tipWorlds,
      bone_locals: boneLocals,
      prop_world_t: state.propRoot.position.toArray(),
      ok,
    };
  },
};
