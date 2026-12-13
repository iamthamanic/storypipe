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

function katuluToon(fill) {
  const mat = new THREE.MeshToonMaterial({
    color: new THREE.Color(fill),
    gradientMap: null,
  });
  mat.emissive = new THREE.Color(fill).multiplyScalar(0.08);
  return mat;
}

function outlineMat(stroke) {
  return new THREE.MeshBasicMaterial({
    color: new THREE.Color(stroke),
    side: THREE.BackSide,
  });
}

function quatFromArr(a) {
  // pose.json / glTF: [x, y, z, w]
  return new THREE.Quaternion(a[0], a[1], a[2], a[3]).normalize();
}

function applyBoneLocals(bonesByName, bonePayload) {
  if (!bonesByName || !bonePayload) return;
  // WebXR generic-hand GLBs parent every bone under Armature (flat). Setting
  // quaternion alone is not enough — updateMatrix() before skeleton.update().
  for (const b of bonePayload) {
    const bone = bonesByName.get(b.name);
    if (!bone || !b.quaternion) continue;
    bone.quaternion.copy(quatFromArr(b.quaternion));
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
      bone.updateMatrix();
    }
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
    if (o.isSkinnedMesh) skinned = o;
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

function styleHandMaterials(root, mats) {
  root.traverse((o) => {
    if (!o.isMesh) return;
    // Flat Katulu-ish fill; keep skinning.
    const fill = mats.fill.clone();
    o.material = fill;
    // Soft silhouette: inverted hull scaled slightly (no inner-sphere outlines).
    if (o.isSkinnedMesh && o.geometry) {
      const outline = o.clone();
      outline.material = mats.outline;
      outline.scale.multiplyScalar(1.035);
      outline.renderOrder = -1;
      // Do not add a second skinned clone (would double skeleton). Use edge-ish emissive instead.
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
    state.materials = {
      fill: katuluToon(mats.fill || '#aab494'),
      outline: outlineMat(mats.stroke || '#302c32'),
      bottle: katuluToon(mats.bottle_body || '#c98e4d'),
      cap: katuluToon(mats.bottle_cap || '#ede5d7'),
      label: katuluToon(mats.bottle_label || '#f3eddf'),
      cross: new THREE.MeshBasicMaterial({ color: new THREE.Color(mats.bottle_cross || '#ab4545') }),
      table: new THREE.MeshStandardMaterial({ color: '#d9d2c5', roughness: 0.9, metalness: 0 }),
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
    const table = new THREE.Mesh(new THREE.CircleGeometry(0.18, 48), state.materials.table);
    table.rotation.x = -Math.PI / 2;
    table.position.set(0, -0.048, 0);
    table.name = 'table';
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

    // Props may be parametric (contract). Prefer styled bottle mesh for visual QC;
    // collider/hash still comes from the calibrated GLB asset id in the job.
    state.propRoot = buildBottleFromSpec(job.prop || {}, state.materials);
    state.propRoot.name = 'prop_root';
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
};
