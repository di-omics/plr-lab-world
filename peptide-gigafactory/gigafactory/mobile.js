// Mobile manipulators for the photoreal gigafactory.
// A fleet of compact wheeled robots that carry SBS microplates between workcells. Each robot has a
// low rounded base (drive wheels, casters, rubber bumper, two corner safety lidars, a status LED
// strip), a telescoping lift column, a shoulder plate with two real UFACTORY xArm 6 arms and BIO
// grippers from the exported kit (primary on the right, assist on the left), a sensor head with a
// stereo camera and an ID reader, and on the rear deck a four-slot open plate cassette and a cell
// reservoir bottle.
//
// Frames
//   Robot-local: +z forward, +x to the robot's left, +y up, origin on the floor under the base centre.
//   Heading h: forward = (sin h, 0, cos h) in world; robot matrix = T(x, 0, z) * Ry(h).
//   Docked: the load port is on the robot's right (local -x); its nests are DOCK_NEST_LOCAL.
//   Plate frame (tcp, slotMatrix, nestMatrix): origin at the plate's centre, +y up through the top,
//   +x along the 127.8 mm side, +z along the 85.5 mm side. Draw a 0.1278 x 0.0144 x 0.0855 box there.
// Joint angles are radians in the xArm 6 convention of the kit (all zero = folded home pose); each
// joint rotates its link about the link's local z axis, exactly like the exported motion tracks.
import { HALL } from './layout.js';
import { bakeBatches, lin, standard, canvasTexture, contactShadow, KIT_PIECES, clamp01, smoother } from './common.js';

const three = () => window.THREE;
const HALF_PI = Math.PI / 2;
const D2R = Math.PI / 180;

// ---------------------------------------------------------------------------------------------
// Dimensions (metres, robot-local)
export const BASE = Object.freeze({ length: 0.80, width: 0.60, height: 0.34, clearance: 0.035, wheelRadius: 0.075, wheelX: 0.276 });
export const LIFT = Object.freeze({ min: 0.95, max: 1.15, travel: 0.20, column: Object.freeze({ x: 0, z: 0.06, width: 0.20, depth: 0.16 }) });
export const ARM_MOUNT_LOCAL = Object.freeze({
  right: Object.freeze({ x: -0.20, z: 0.06 }),   // primary arm, faces the load port when docked
  left: Object.freeze({ x: 0.20, z: 0.06 }),     // assist arm
  plate: 0.016                                   // mounting plate under each arm base
});
export const PLATE = Object.freeze({ length: 0.1278, width: 0.0855, height: 0.0144 });
// Grasp: the plate centre sits `right` / `left` metres along the fingers from the tool flange and
// `below` metres under it. The two grasps leave a 13 mm gap between the finger tips when both
// grippers hold one plate (handover).
export const GRASP = Object.freeze({ right: 0.165, left: 0.19, below: 0.0533, fingerOpen: 0.0192, fingerStroke: 0.0115 });
export const CASSETTE = Object.freeze({ x: 0, z: -0.22, slots: 4, pitch: 0.045, bottom: 0.585 });
export const PORT_OFFSET = HALL.dockLocal.x - HALL.portLocal.x;   // 0.75 m from the dock centre to the port centre
// The port's two nests in robot-local coordinates when docked; y is the nest top (plate bottom).
export const DOCK_NEST_LOCAL = Object.freeze(HALL.nestOffsets.map(z => Object.freeze({ x: -PORT_OFFSET, y: HALL.nestHeight, z })));
export const NEAR_NEST = 0;   // index into DOCK_NEST_LOCAL nearer the primary arm (z = +0.145)
export const FAR_NEST = 1;
export const RESERVOIR_LOCAL = Object.freeze({ x: 0.205, z: -0.335, height: 0.155 });
export const HEAD_LOCAL = Object.freeze({ x: 0, z: 0.135, mastBase: 0.95, pivot: 1.195 }); // heights at lift 0
const READER = { y: -0.038, z: 0.036, tilt: 0.2, reach: 0.27 }; // ID reader window in the head frame
export const MOTION_KINDS = Object.freeze(['placeRight', 'pickRight', 'scan', 'stow']);
export const STATUS_COLOURS = Object.freeze({
  idle: [0.42, 0.45, 0.48], moving: [0.12, 1.25, 1.0], docked: [0.85, 0.95, 1.05],
  handoff: [0.28, 0.62, 1.8], held: [1.7, 0.9, 0.12], fault: [1.7, 0.16, 0.1]
});
export const slotHeight = k => CASSETTE.bottom + CASSETTE.pitch * k;

// ---------------------------------------------------------------------------------------------
// Small row-major 4x4 matrix kit (Float64Array(16)) used by the kinematics.
function m4(out) { out = out || new Float64Array(16); out.fill(0); out[0] = out[5] = out[10] = out[15] = 1; return out; }
function m4mul(a, b, out) { // out = a * b; out may alias a, not b
  for (let i = 0; i < 4; i++) {
    const a0 = a[i * 4], a1 = a[i * 4 + 1], a2 = a[i * 4 + 2], a3 = a[i * 4 + 3];
    out[i * 4] = a0 * b[0] + a1 * b[4] + a2 * b[8] + a3 * b[12];
    out[i * 4 + 1] = a0 * b[1] + a1 * b[5] + a2 * b[9] + a3 * b[13];
    out[i * 4 + 2] = a0 * b[2] + a1 * b[6] + a2 * b[10] + a3 * b[14];
    out[i * 4 + 3] = a0 * b[3] + a1 * b[7] + a2 * b[11] + a3 * b[15];
  }
  return out;
}
function m4T(x, y, z, out) { out = m4(out); out[3] = x; out[7] = y; out[11] = z; return out; }
function m4Rx(a, out) { out = m4(out); const c = Math.cos(a), s = Math.sin(a); out[5] = c; out[6] = -s; out[9] = s; out[10] = c; return out; }
function m4Ry(a, out) { out = m4(out); const c = Math.cos(a), s = Math.sin(a); out[0] = c; out[2] = s; out[8] = -s; out[10] = c; return out; }
const chain = (...ms) => ms.reduce((acc, m) => m4mul(acc, m, acc), m4());
function postRz(m, q) { // m = m * Rz(q)
  const c = Math.cos(q), s = Math.sin(q);
  for (let i = 0; i < 3; i++) { const a = m[i * 4], b = m[i * 4 + 1]; m[i * 4] = a * c + b * s; m[i * 4 + 1] = b * c - a * s; }
  return m;
}
function postT(m, x, y, z, out) { // out = m * T(x, y, z)
  if (out !== m) out.set(m);
  for (let i = 0; i < 3; i++) out[i * 4 + 3] = m[i * 4] * x + m[i * 4 + 1] * y + m[i * 4 + 2] * z + m[i * 4 + 3];
  return out;
}
// Translate a frame in its parent's coordinates.
const shifted = (m, dx, dy, dz) => { const o = Float64Array.from(m); o[3] += dx; o[7] += dy; o[11] += dz; return o; };
// Write a row-major matrix into a column-major float array (instance buffers, THREE.Matrix4.elements).
function put(arr, i, m) {
  const o = i * 16;
  arr[o] = m[0]; arr[o + 1] = m[4]; arr[o + 2] = m[8]; arr[o + 3] = m[12];
  arr[o + 4] = m[1]; arr[o + 5] = m[5]; arr[o + 6] = m[9]; arr[o + 7] = m[13];
  arr[o + 8] = m[2]; arr[o + 9] = m[6]; arr[o + 10] = m[10]; arr[o + 11] = m[14];
  arr[o + 12] = m[3]; arr[o + 13] = m[7]; arr[o + 14] = m[11]; arr[o + 15] = m[15];
}
const hide = (arr, i) => arr.fill(0, i * 16, i * 16 + 16);

// ---------------------------------------------------------------------------------------------
// xArm 6 kinematics. Fixed transforms between joint frames (URDF of the kit arm, verified against
// the exported motion), then each joint rotates about its local z.
const ARM_FIXED = [
  m4T(0, 0, 0.267),
  m4Rx(-HALF_PI),
  m4T(0.0535, -0.2845, 0),
  m4mul(m4T(0.0775, 0.3425, 0), m4Rx(-HALF_PI), new Float64Array(16)),
  m4Rx(HALF_PI),
  m4mul(m4T(0.076, 0.097, 0), m4Rx(-HALF_PI), new Float64Array(16))
];
export const ARM_LIMITS = Object.freeze([[-2 * Math.PI, 2 * Math.PI], [-118 * D2R, 120 * D2R], [-225 * D2R, 11 * D2R],
  [-2 * Math.PI, 2 * Math.PI], [-97 * D2R, 180 * D2R], [-2 * Math.PI, 2 * Math.PI]]);
const FINGER_X = 0.059, FINGER_Z = 0.027;
// Arm base frame (z up) in robot-local coordinates: arm x -> robot +z, arm y -> robot +x.
const ARM_BASE_ROT = m4mul(m4Ry(-HALF_PI), m4Rx(-HALF_PI), new Float64Array(16));
function armMountLocal(side, lift, out) {
  const p = ARM_MOUNT_LOCAL[side];
  out = m4T(p.x, LIFT.min + ARM_MOUNT_LOCAL.plate + LIFT.travel * clamp01(lift), p.z, out);
  return m4mul(out, ARM_BASE_ROT, out);
}
function armFK(mount, q, frames) {
  frames[0].set(mount);
  for (let i = 0; i < 6; i++) { m4mul(frames[i], ARM_FIXED[i], frames[i + 1]); postRz(frames[i + 1], q[i]); }
  return frames;
}
// Gripper frame: origin at the held plate's centre, X along the fingers, Y up (= -tool axis), Z = j6 y.
function gripFrame(j6, G, out) {
  const tz = GRASP.below;
  for (let i = 0; i < 3; i++) {
    const c0 = j6[i * 4], c1 = j6[i * 4 + 1], c2 = j6[i * 4 + 2];
    out[i * 4] = c0; out[i * 4 + 1] = -c2; out[i * 4 + 2] = c1;
    out[i * 4 + 3] = c0 * G + c2 * tz + j6[i * 4 + 3];
  }
  out[12] = out[13] = out[14] = 0; out[15] = 1;
  return out;
}
// The plate frame of a side's grasp: the right gripper holds the plate turned half a turn, so both
// grippers agree on the plate's frame while they share it.
function plateFromGrip(side, g, out) {
  if (out !== g) out.set(g);
  if (side === 'right') for (let i = 0; i < 3; i++) { out[i * 4] = -g[i * 4]; out[i * 4 + 2] = -g[i * 4 + 2]; }
  return out;
}
const gripFromPlate = plateFromGrip; // the half turn is its own inverse

const ikScratch = {
  frames: Array.from({ length: 7 }, () => new Float64Array(16)), g: new Float64Array(16), R: new Float64Array(9),
  er: new Float64Array(3), e: new Float64Array(6), J: new Float64Array(36), A: new Float64Array(36), y: new Float64Array(6), dq: new Float64Array(6)
};
function rotErr(Rc, Rt, out) { // axis-angle vector of Rt * Rc^T
  const R = ikScratch.R;
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) R[i * 3 + j] = Rt[i * 4] * Rc[j * 4] + Rt[i * 4 + 1] * Rc[j * 4 + 1] + Rt[i * 4 + 2] * Rc[j * 4 + 2];
  const c = Math.max(-1, Math.min(1, (R[0] + R[4] + R[8] - 1) / 2)), ang = Math.acos(c), s = Math.sin(ang);
  if (s < 1e-6) {
    if (ang < 1e-6) { out[0] = out[1] = out[2] = 0; return out; }
    let x = Math.sqrt(Math.max(0, (R[0] + 1) / 2)), y = Math.sqrt(Math.max(0, (R[4] + 1) / 2)), z = Math.sqrt(Math.max(0, (R[8] + 1) / 2));
    if (R[1] < 0) y = -y; if (R[2] < 0) z = -z;
    out[0] = x * ang; out[1] = y * ang; out[2] = z * ang; return out;
  }
  const k = ang / (2 * s);
  out[0] = (R[7] - R[5]) * k; out[1] = (R[2] - R[6]) * k; out[2] = (R[3] - R[1]) * k;
  return out;
}
function solve6(A, b) {
  for (let c = 0; c < 6; c++) {
    let p = c, best = Math.abs(A[c * 6 + c]);
    for (let r = c + 1; r < 6; r++) { const v = Math.abs(A[r * 6 + c]); if (v > best) { best = v; p = r; } }
    if (p !== c) { for (let k = 0; k < 6; k++) { const t = A[c * 6 + k]; A[c * 6 + k] = A[p * 6 + k]; A[p * 6 + k] = t; } const t = b[c]; b[c] = b[p]; b[p] = t; }
    const d = A[c * 6 + c] || 1e-12;
    for (let r = c + 1; r < 6; r++) {
      const f = A[r * 6 + c] / d;
      if (f) { for (let k = c; k < 6; k++) A[r * 6 + k] -= f * A[c * 6 + k]; b[r] -= f * b[c]; }
    }
  }
  for (let r = 5; r >= 0; r--) { let s = b[r]; for (let k = r + 1; k < 6; k++) s -= A[r * 6 + k] * b[k]; b[r] = s / (A[r * 6 + r] || 1e-12); }
  return b;
}
// Damped least-squares IK of the gripper frame (position and full orientation) for one arm.
export function solveArmIK(mount, G, target, seed, options = {}) {
  const { iters = 160, lambda = 0.035, wRot = 0.3, maxStep = 0.12 } = options;
  const { frames, g, er, e, J, A, y, dq } = ikScratch;
  const q = Float64Array.from(seed);
  let posErr = 1, angErr = 1;
  for (let it = 0; it < iters; it++) {
    armFK(mount, q, frames);
    gripFrame(frames[6], G, g);
    e[0] = target[3] - g[3]; e[1] = target[7] - g[7]; e[2] = target[11] - g[11];
    rotErr(g, target, er);
    posErr = Math.hypot(e[0], e[1], e[2]); angErr = Math.hypot(er[0], er[1], er[2]);
    if (posErr < 1e-5 && angErr < 1e-4) break;
    e[3] = er[0] * wRot; e[4] = er[1] * wRot; e[5] = er[2] * wRot;
    for (let j = 0; j < 6; j++) {
      const f = frames[j + 1], zx = f[2], zy = f[6], zz = f[10], rx = g[3] - f[3], ry = g[7] - f[7], rz = g[11] - f[11];
      J[j] = zy * rz - zz * ry; J[6 + j] = zz * rx - zx * rz; J[12 + j] = zx * ry - zy * rx;
      J[18 + j] = zx * wRot; J[24 + j] = zy * wRot; J[30 + j] = zz * wRot;
    }
    for (let i = 0; i < 6; i++) for (let k = i; k < 6; k++) {
      let s = 0; for (let j = 0; j < 6; j++) s += J[i * 6 + j] * J[k * 6 + j];
      A[i * 6 + k] = A[k * 6 + i] = s + (i === k ? lambda * lambda : 0);
    }
    y.set(e); solve6(A, y);
    let mx = 0;
    for (let j = 0; j < 6; j++) { let s = 0; for (let i = 0; i < 6; i++) s += J[i * 6 + j] * y[i]; dq[j] = s; mx = Math.max(mx, Math.abs(s)); }
    const k = mx > maxStep ? maxStep / mx : 1;
    for (let j = 0; j < 6; j++) q[j] = Math.min(ARM_LIMITS[j][1], Math.max(ARM_LIMITS[j][0], q[j] + dq[j] * k));
  }
  return { q, posErr, angErr };
}

// ---------------------------------------------------------------------------------------------
// Geometry helpers. Everything opaque is merged into vertex-coloured batches that carry their own
// roughness, metalness and reflection strength, so one robot part costs one draw call.
const geoCache = new Map();
function roundedSlab(w, h, d, rc, re, cs = 3, bs = 2) {
  const THREE = three();
  rc = Math.max(0, Math.min(rc, w / 2 - 1e-4, d / 2 - 1e-4));
  re = Math.max(0, Math.min(re, h / 2 - 1e-4, rc > 0 ? rc - 1e-4 : 0, w / 2 - 1e-4, d / 2 - 1e-4));
  const key = ['slab', w, h, d, rc, re, cs, bs].join(':');
  if (geoCache.has(key)) return geoCache.get(key);
  const hw = w / 2 - re, hd = d / 2 - re, r = Math.max(0, rc - re), x = hw - r, y = hd - r;
  const shape = new THREE.Shape();
  if (r > 1e-5) {
    shape.absarc(x, y, r, 0, HALF_PI, false);
    shape.absarc(-x, y, r, HALF_PI, Math.PI, false);
    shape.absarc(-x, -y, r, Math.PI, Math.PI * 1.5, false);
    shape.absarc(x, -y, r, Math.PI * 1.5, Math.PI * 2, false);
  } else {
    shape.moveTo(hw, hd); shape.lineTo(-hw, hd); shape.lineTo(-hw, -hd); shape.lineTo(hw, -hd); shape.lineTo(hw, hd);
  }
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: Math.max(1e-4, h - 2 * re), bevelEnabled: re > 0, bevelThickness: re, bevelSize: re, bevelSegments: bs, curveSegments: cs });
  geometry.rotateX(-HALF_PI);
  geometry.translate(0, -(h - 2 * re) / 2, 0);
  geometry.computeVertexNormals();
  geoCache.set(key, geometry);
  return geometry;
}
function cyl(rt, rb, h, seg = 20, open = false) {
  const key = ['cyl', rt, rb, h, seg, open].join(':');
  if (!geoCache.has(key)) geoCache.set(key, new (three().CylinderGeometry)(rt, rb, h, seg, 1, open));
  return geoCache.get(key);
}
function boxGeo(w, h, d) {
  const key = ['box', w, h, d].join(':');
  if (!geoCache.has(key)) geoCache.set(key, new (three().BoxGeometry)(w, h, d));
  return geoCache.get(key);
}
function sphereGeo(r, ws = 16, hs = 10) {
  const key = ['sph', r, ws, hs].join(':');
  if (!geoCache.has(key)) geoCache.set(key, new (three().SphereGeometry)(r, ws, hs));
  return geoCache.get(key);
}
function mat(x = 0, y = 0, z = 0, ry = 0, rx = 0, rz = 0, sx = 1, sy = 1, sz = 1) {
  const THREE = three();
  return new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'YXZ')), new THREE.Vector3(sx, sy, sz));
}
// Surface finishes for vertex-coloured batches: [sRGB hex, roughness, metalness, reflection].
const SURF = {
  cover: [0xf0f1ee, 0.34, 0.02, 0.6],
  coverSatin: [0xe6e8e5, 0.45, 0.03, 0.5],
  greyPanel: [0xc3c8c6, 0.5, 0.04, 0.45],
  chassis: [0x2b2e30, 0.42, 0.5, 0.6],
  rubber: [0x1b1d1e, 0.82, 0, 0.14],
  tyre: [0x202224, 0.74, 0, 0.16],
  black: [0x1e2123, 0.5, 0, 0.35],
  gloss: [0x0b0e10, 0.07, 0, 1.15],
  aluminium: [0xb9bcbd, 0.3, 0.82, 0.85],
  brushed: [0xa7abac, 0.38, 0.75, 0.75],
  anodised: [0x2f3335, 0.34, 0.55, 0.7],
  mat: [0x34393b, 0.78, 0, 0.18],
  red: [0xc0242a, 0.35, 0, 0.5],
  yellow: [0xd9b23c, 0.45, 0, 0.4],
  lens: [0x05070a, 0.04, 0, 1.3],
  readerWindow: [0x3a0d10, 0.06, 0, 1.0],
  teal: [0x178f80, 0.4, 0.05, 0.5]
};
function item(surface, geometry, matrix) {
  const [hex, r, m, e] = Array.isArray(surface) ? surface : SURF[surface];
  return { geometry, matrix, color: lin(hex), rme: [r, m, e] };
}
// Merge items into one non-indexed geometry with position, normal, color and rme attributes.
function vcMerge(items) {
  const THREE = three();
  let count = 0;
  for (const it of items) { const g = it.geometry, n = g.index ? g.index.count : g.attributes.position.count; count += n - (n % 3); }
  const pos = new Float32Array(count * 3), nor = new Float32Array(count * 3), col = new Float32Array(count * 3), rme = new Float32Array(count * 3);
  const v = new THREE.Vector3(), n = new THREE.Vector3(), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), nm = new THREE.Matrix3();
  let o = 0;
  for (const it of items) {
    const g = it.geometry, P = g.attributes.position, N = g.attributes.normal, I = g.index;
    const total = (I ? I.count : P.count), m = it.matrix || new THREE.Matrix4();
    nm.getNormalMatrix(m);
    const flip = m.determinant() < 0;
    const cr = it.color.r, cg = it.color.g, cb = it.color.b, [rr, mm, ee] = it.rme;
    for (let k = 0; k + 2 < total; k += 3) {
      const ids = [0, 1, 2].map(j => { const at = k + (flip ? 2 - j : j); return I ? I.getX(at) : at; });
      if (!N) {
        a.fromBufferAttribute(P, ids[0]).applyMatrix4(m); b.fromBufferAttribute(P, ids[1]).applyMatrix4(m); c.fromBufferAttribute(P, ids[2]).applyMatrix4(m);
        n.crossVectors(b.sub(a), c.sub(a)).normalize();
      }
      for (let j = 0; j < 3; j++) {
        v.fromBufferAttribute(P, ids[j]).applyMatrix4(m);
        if (N) n.fromBufferAttribute(N, ids[j]).applyMatrix3(nm).normalize();
        pos[o * 3] = v.x; pos[o * 3 + 1] = v.y; pos[o * 3 + 2] = v.z;
        nor[o * 3] = n.x; nor[o * 3 + 1] = n.y; nor[o * 3 + 2] = n.z;
        col[o * 3] = cr; col[o * 3 + 1] = cg; col[o * 3 + 2] = cb;
        rme[o * 3] = rr; rme[o * 3 + 1] = mm; rme[o * 3 + 2] = ee;
        o++;
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geometry.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geometry.setAttribute('rme', new THREE.BufferAttribute(rme, 3));
  geometry.computeBoundingSphere();
  return geometry;
}
// Kit batches (from bakeBatches) to vertex-coloured items, keeping the kit's own finishes.
function kitItems(batches, matrix) {
  return batches.map(batch => {
    const s = batch.source;
    const hex = s.color ? s.color.getHex() : 0xcccccc;
    const rme = [s.roughness ?? 0.45, s.metalness ?? 0.05, s.envMapIntensity ?? 0.5];
    return { geometry: batch.geometry, matrix: matrix || new (three().Matrix4)(), color: lin(hex), rme };
  });
}
// One shared physically based material for every vertex-coloured batch.
let vcMaterialCache = null;
function vcMaterial() {
  if (vcMaterialCache) return vcMaterialCache;
  const THREE = three();
  const material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 1, metalness: 1, envMapIntensity: 1 });
  material.name = 'mobileVertexFinish';
  material.onBeforeCompile = shader => {
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nattribute vec3 rme;\nvarying vec3 vRme;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\n\tvRme = rme;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vRme;')
      .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = vRme.x;')
      .replace('#include <metalnessmap_fragment>', 'float metalnessFactor = vRme.y;')
      .replace('#include <envmap_physical_pars_fragment>',
        THREE.ShaderChunk.envmap_physical_pars_fragment.replace(/envMapIntensity/g, '( envMapIntensity * vRme.z )'));
  };
  material.customProgramCacheKey = () => 'mobile-vertex-finish-v1';
  vcMaterialCache = material;
  return material;
}

function makeInstanced(geometry, material, count, { receiveShadow = true, renderOrder = 0, name = '' } = {}) {
  const THREE = three();
  const mesh = new THREE.InstancedMesh(geometry, material, Math.max(1, count));
  mesh.count = count;
  mesh.name = name;
  mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  mesh.frustumCulled = false;
  mesh.castShadow = false;           // robots move; the engine renders the shadow map once
  mesh.receiveShadow = receiveShadow;
  mesh.renderOrder = renderOrder;
  mesh.matrixAutoUpdate = false;
  return mesh;
}

// ---------------------------------------------------------------------------------------------
// The robot's static body: base, outer lift column, rear-deck cassette and bottle holder.
function bodyItems(q) {
  const seg = q === 'high' ? 1 : 0.7;
  const s = n => Math.max(8, Math.round(n * seg));
  const L = BASE.length, W = BASE.width, H = BASE.height;
  const items = [];
  // Dark chassis between the bumpers, the wheels sit against its sides.
  items.push(item('chassis', roundedSlab(0.50, 0.125, 0.74, 0.06, 0.01, 2, 1), mat(0, 0.035 + 0.0625, 0)));
  // White top cover.
  items.push(item('cover', roundedSlab(W, H - 0.15, L, 0.075, 0.022, 3, 2), mat(0, 0.15 + (H - 0.15) / 2, 0)));
  // Rubber bumper bands wrapping the front and rear corners.
  for (const zs of [1, -1]) items.push(item('rubber', roundedSlab(W + 0.012, 0.068, 0.25, 0.082, 0.012, 3, 1), mat(0, 0.112, zs * (L / 2 - 0.12))));
  // Inset service seam and side grilles on the cover.
  for (const xs of [1, -1]) {
    items.push(item('greyPanel', roundedSlab(0.003, 0.05, 0.30, 0.0, 0.0), mat(xs * (W / 2 + 0.0005), 0.25, -0.17)));
    for (let k = 0; k < 6; k++) items.push(item('black', boxGeo(0.002, 0.006, 0.22), mat(xs * (W / 2 + 0.0016), 0.232 + k * 0.007, -0.17)));
  }
  // Rear deck: dark rubber mat, front deck: grey inlay with a status light pipe.
  items.push(item('mat', roundedSlab(0.52, 0.006, 0.36, 0.05, 0.002, 2, 1), mat(0, H + 0.003, -0.2)));
  items.push(item('greyPanel', roundedSlab(0.46, 0.004, 0.16, 0.04, 0.0015, 2, 1), mat(0, H + 0.002, 0.27)));
  // Front 3D camera window and a pair of white marker lamps.
  items.push(item('gloss', roundedSlab(0.24, 0.032, 0.012, 0.012, 0.004, 2, 1), mat(0, 0.262, L / 2 - 0.001)));
  for (const xs of [1, -1]) items.push(item('black', cyl(0.009, 0.009, 0.006, 12), mat(xs * 0.17, 0.262, L / 2 + 0.0, 0, HALF_PI)));
  // Corner safety lidars (front right, rear left): housing, dark scan window, cap.
  for (const [x, z] of [[-1, 1], [1, -1]]) {
    const cx = x * (W / 2 - 0.042), cz = z * (L / 2 - 0.042);
    items.push(item('black', cyl(0.043, 0.045, 0.028, s(24)), mat(cx, 0.168, cz)));
    items.push(item('gloss', cyl(0.041, 0.041, 0.032, s(24)), mat(cx, 0.198, cz)));
    items.push(item('black', cyl(0.038, 0.043, 0.02, s(24)), mat(cx, 0.224, cz)));
    items.push(item('yellow', cyl(0.02, 0.02, 0.004, 16), mat(cx, 0.2355, cz)));
  }
  // Casters at the four corners under the chassis.
  for (const xs of [1, -1]) for (const zs of [1, -1]) {
    const x = xs * 0.19, z = zs * 0.29;
    items.push(item('anodised', cyl(0.022, 0.022, 0.012, 12), mat(x, 0.072, z)));
    items.push(item('anodised', boxGeo(0.034, 0.03, 0.02), mat(x, 0.055, z - zs * 0.006)));
    items.push(item('tyre', cyl(0.028, 0.028, 0.022, 16), mat(x, 0.028, z - zs * 0.012, 0, 0, HALF_PI)));
  }
  // Emergency stop on the rear right of the deck.
  items.push(item('yellow', cyl(0.026, 0.028, 0.014, 20), mat(-0.21, H + 0.007, -0.355)));
  items.push(item('red', cyl(0.019, 0.02, 0.014, 20), mat(-0.21, H + 0.021, -0.355)));
  items.push(item('red', cyl(0.021, 0.019, 0.006, 20), mat(-0.21, H + 0.031, -0.355)));
  // Lift column, outer (fixed) section with a dark collar.
  const col = LIFT.column;
  items.push(item('cover', roundedSlab(col.width, 0.46, col.depth, 0.03, 0.008, 3, 1), mat(col.x, H + 0.23, col.z)));
  items.push(item('anodised', roundedSlab(col.width + 0.006, 0.014, col.depth + 0.006, 0.032, 0.004, 3, 1), mat(col.x, H + 0.455, col.z)));
  items.push(item('chassis', roundedSlab(col.width + 0.03, 0.012, col.depth + 0.03, 0.04, 0.004, 3, 1), mat(col.x, H + 0.006, col.z)));
  // Cassette: pedestal, open aluminium frame with plate ledges, top handle.
  const cx = CASSETTE.x, cz = CASSETTE.z, y0 = slotHeight(0) - PLATE.height / 2;
  const pedTop = y0 - 0.032;
  items.push(item('cover', roundedSlab(0.19, pedTop - H, 0.2, 0.025, 0.008, 3, 1), mat(cx, H + (pedTop - H) / 2, cz)));
  items.push(item('anodised', roundedSlab(0.20, 0.01, 0.21, 0.02, 0.003, 2, 1), mat(cx, pedTop + 0.005, cz)));
  const topY = slotHeight(CASSETTE.slots - 1) + PLATE.height / 2 + 0.045;
  for (const xs of [1, -1]) for (const zs of [1, -1]) {
    items.push(item('aluminium', roundedSlab(0.012, topY - pedTop, 0.012, 0.002, 0.001, 1, 1), mat(cx + xs * 0.074, (topY + pedTop) / 2, cz + zs * 0.082)));
  }
  for (let k = 0; k < CASSETTE.slots; k++) {
    const yl = slotHeight(k) - PLATE.height / 2 - 0.001;
    for (const zs of [1, -1]) {
      items.push(item('brushed', boxGeo(0.148, 0.002, 0.046), mat(cx, yl, cz + zs * 0.059)));
      items.push(item('aluminium', boxGeo(0.148, 0.012, 0.003), mat(cx, yl + 0.005, cz + zs * 0.0835)));
    }
  }
  items.push(item('aluminium', roundedSlab(0.16, 0.008, 0.18, 0.012, 0.003, 2, 1), mat(cx, topY + 0.004, cz)));
  items.push(item('anodised', boxGeo(0.07, 0.012, 0.016), mat(cx, topY + 0.026, cz)));
  for (const xs of [1, -1]) items.push(item('anodised', boxGeo(0.01, 0.02, 0.016), mat(cx + xs * 0.03, topY + 0.016, cz)));
  // Reservoir bottle holder: a dark cup on the rear deck.
  const rx = RESERVOIR_LOCAL.x, rz = RESERVOIR_LOCAL.z;
  items.push(item('anodised', cyl(0.043, 0.045, 0.05, s(24), true), mat(rx, H + 0.025, rz)));
  items.push(item('anodised', cyl(0.044, 0.044, 0.006, s(24)), mat(rx, H + 0.003, rz)));
  items.push(item('black', cyl(0.045, 0.045, 0.004, s(24)), mat(rx, H + 0.049, rz)));
  return items;
}
// Lift section (moves with the lift): inner column, shoulder plate, arm mounting plates, mast.
function liftItems(kitMount) {
  const items = [];
  const col = LIFT.column, top = LIFT.min;
  items.push(item('brushed', roundedSlab(col.width - 0.04, 0.44, col.depth - 0.035, 0.02, 0.004, 2, 1), mat(col.x, top - 0.035 - 0.22, col.z)));
  // Shoulder plate.
  items.push(item('cover', roundedSlab(0.56, 0.036, 0.2, 0.05, 0.012, 3, 2), mat(0, top - 0.018, col.z)));
  items.push(item('anodised', roundedSlab(0.5, 0.012, 0.17, 0.04, 0.004, 3, 1), mat(0, top - 0.04, col.z)));
  items.push(item('teal', roundedSlab(0.004, 0.012, 0.12, 0.0, 0.0), mat(0.28, top - 0.018, col.z)));
  items.push(item('teal', roundedSlab(0.004, 0.012, 0.12, 0.0, 0.0), mat(-0.28, top - 0.018, col.z)));
  for (const side of ['right', 'left']) {
    const p = ARM_MOUNT_LOCAL[side];
    items.push(...kitItems(kitMount, mat(p.x, top, p.z, -HALF_PI)));
  }
  // Head mast.
  items.push(item('anodised', cyl(0.024, 0.026, 0.02, 20), mat(HEAD_LOCAL.x, top + 0.01, HEAD_LOCAL.z)));
  items.push(item('aluminium', cyl(0.012, 0.012, HEAD_LOCAL.pivot - top - 0.02, 16), mat(HEAD_LOCAL.x, (top + HEAD_LOCAL.pivot) / 2, HEAD_LOCAL.z)));
  return items;
}
// Sensor head, origin at the pan/tilt pivot, looking along +z.
function headItems() {
  const items = [];
  items.push(item('cover', roundedSlab(0.15, 0.052, 0.062, 0.02, 0.008, 3, 1), mat(0, 0.0, 0.004)));
  items.push(item('gloss', roundedSlab(0.132, 0.034, 0.006, 0.01, 0.002, 2, 1), mat(0, 0.002, 0.036)));
  for (const xs of [1, -1]) {
    items.push(item('black', cyl(0.0135, 0.0135, 0.006, 20), mat(xs * 0.045, 0.002, 0.039, 0, HALF_PI)));
    items.push(item('lens', cyl(0.009, 0.009, 0.004, 20), mat(xs * 0.045, 0.002, 0.0425, 0, HALF_PI)));
  }
  items.push(item('black', cyl(0.004, 0.004, 0.003, 10), mat(0, 0.002, 0.04, 0, HALF_PI)));
  // ID reader under the camera bar, angled slightly down.
  items.push(item('black', roundedSlab(0.06, 0.028, 0.045, 0.006, 0.003, 2, 1), mat(0, -0.04, 0.012)));
  items.push(item('readerWindow', roundedSlab(0.04, 0.016, 0.004, 0.003, 0.001, 1, 1), mat(0, -0.04, 0.0355, 0, -0.2)));
  items.push(item('anodised', cyl(0.016, 0.016, 0.03, 16), mat(0, -0.012, -0.004)));
  return items;
}
// Drive wheel, origin at the axle centre, axis along x (outward +x for the left wheel).
function wheelItems(q) {
  const seg = q === 'high' ? 28 : 20;
  const items = [];
  items.push(item('tyre', cyl(BASE.wheelRadius, BASE.wheelRadius, 0.044, seg), mat(0, 0, 0, 0, 0, HALF_PI)));
  items.push(item('tyre', cyl(BASE.wheelRadius - 0.004, BASE.wheelRadius - 0.004, 0.047, seg), mat(0, 0, 0, 0, 0, HALF_PI)));
  items.push(item('anodised', cyl(0.05, 0.05, 0.048, seg), mat(0, 0, 0, 0, 0, HALF_PI)));
  items.push(item('aluminium', cyl(0.026, 0.03, 0.052, 16), mat(0, 0, 0, 0, 0, HALF_PI)));
  // Spokes make the rotation readable.
  for (let k = 0; k < 5; k++) items.push(item('chassis', boxGeo(0.004, 0.012, 0.076), mat(0.025, 0, 0, 0, k * Math.PI / 5)));
  return items;
}
// Reservoir bottle (transparent): pink medium, clear shoulder, blue cap.
function bottleGeometry() {
  const THREE = three();
  const pts = [[0, 0], [0.029, 0], [0.031, 0.004], [0.031, 0.088], [0.031, 0.0905], [0.031, 0.1], [0.026, 0.112], [0.016, 0.121], [0.0155, 0.13], [0, 0.13]]
    .map(([x, y]) => new THREE.Vector2(x, y));
  const body = new THREE.LatheGeometry(pts, 28);
  const pink = [0xd77f99, 0.22, 0, 0.9], clear = [0xe8eef0, 0.08, 0, 1.2], cap = [0x2f5fa8, 0.45, 0, 0.4];
  const items = [];
  // Colour the lathe by height: medium below the fill line.
  const P = body.attributes.position;
  const lower = new THREE.BufferGeometry(), upper = new THREE.BufferGeometry();
  const idx = body.index.array, lowIdx = [], upIdx = [];
  for (let k = 0; k < idx.length; k += 3) {
    const yMax = Math.max(P.getY(idx[k]), P.getY(idx[k + 1]), P.getY(idx[k + 2]));
    (yMax <= 0.0885 ? lowIdx : upIdx).push(idx[k], idx[k + 1], idx[k + 2]);
  }
  for (const [g, list] of [[lower, lowIdx], [upper, upIdx]]) {
    g.setAttribute('position', P); g.setAttribute('normal', body.attributes.normal); g.setIndex(list);
  }
  items.push(item(pink, lower, mat(0, 0, 0)), item(clear, upper, mat(0, 0, 0)));
  items.push(item(cap, cyl(0.019, 0.019, 0.024, 24), mat(0, 0.139, 0)));
  items.push(item(cap, cyl(0.0165, 0.019, 0.004, 24), mat(0, 0.153, 0)));
  return vcMerge(items);
}
// LED strip ring around the cover's lower edge (one unlit band).
function ledGeometry() {
  const THREE = three();
  const outer = roundedSlab(BASE.width + 0.003, 0.009, BASE.length + 0.003, 0.077, 0.0015, 3, 1);
  const g = outer.clone();
  g.translate(0, 0.157, 0);
  return g;
}
// Microplate: a box with a procedural 384-well top and a barcode label on its +z side.
function plateGeometry() {
  const THREE = three();
  const L = PLATE.length, H = PLATE.height, W = PLATE.width;
  const vTop = 1 - 342 / 512; // top face texture occupies canvas rows 0..342
  const faces = [
    // [normal, corners (u,v from face-local a,b in 0..1) as function]
    { n: [0, 1, 0], c: (a, b) => [(a - 0.5) * L, H / 2, (b - 0.5) * W], uv: (a, b) => [a, 1 - b * (1 - vTop)] },
    { n: [0, -1, 0], c: (a, b) => [(a - 0.5) * L, -H / 2, (0.5 - b) * W], uv: (a, b) => [0.7 + a * 0.29, 0.01 + b * 0.05] },
    { n: [0, 0, 1], c: (a, b) => [(a - 0.5) * L, (b - 0.5) * H, W / 2], uv: (a, b) => [a, (400 - 342) / 512 * 0 + (1 - 400 / 512) + b * (58 / 512)] },
    { n: [0, 0, -1], c: (a, b) => [(0.5 - a) * L, (b - 0.5) * H, -W / 2], uv: (a, b) => [a, (1 - 458 / 512) + b * (58 / 512)] },
    { n: [1, 0, 0], c: (a, b) => [L / 2, (b - 0.5) * H, (0.5 - a) * W], uv: (a, b) => [a * (342 / 512), (1 - 512 / 512) + 0.005 + b * (50 / 512)] },
    { n: [-1, 0, 0], c: (a, b) => [-L / 2, (b - 0.5) * H, (a - 0.5) * W], uv: (a, b) => [a * (342 / 512), 0.005 + b * (50 / 512)] }
  ];
  const pos = [], nor = [], uv = [], index = [];
  for (const f of faces) {
    const base = pos.length / 3;
    for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 1]]) { pos.push(...f.c(a, b)); nor.push(...f.n); uv.push(...f.uv(a, b)); }
    // Wind counter-clockwise as seen from outside.
    const p0 = new THREE.Vector3(...f.c(0, 0)), p1 = new THREE.Vector3(...f.c(1, 0)), p2 = new THREE.Vector3(...f.c(1, 1));
    const ccw = new THREE.Vector3().crossVectors(p1.sub(p0), p2.sub(p0)).dot(new THREE.Vector3(...f.n)) > 0;
    if (ccw) index.push(base, base + 1, base + 2, base, base + 2, base + 3);
    else index.push(base, base + 2, base + 1, base, base + 3, base + 2);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(index);
  g.computeBoundingSphere();
  return g;
}
function plateTexture(renderer) {
  return canvasTexture(512, 512, (g, w) => {
    g.fillStyle = '#f2f3f0'; g.fillRect(0, 0, w, 512);
    // Top face: 384 wells (16 x 24) at 4.5 mm pitch; canvas scale 4 px per mm.
    g.fillStyle = '#eceeea'; g.fillRect(0, 0, w, 342);
    g.strokeStyle = '#d4d7d3'; g.lineWidth = 3; g.strokeRect(5, 5, w - 10, 332);
    const x0 = 12.13 * 4, y0 = 8.99 * 4, p = 18;
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let r = 0; r < 16; r++) for (let c = 0; c < 24; c++) {
      const cx = x0 + c * p, cy = y0 + r * p;
      g.fillStyle = '#c9ccc8'; g.fillRect(cx - 7.5, cy - 7.5, 15, 15);
      const k = 0.85 + rnd() * 0.15;
      g.fillStyle = `rgb(${Math.round(222 * k)},${Math.round(150 * k)},${Math.round(172 * k)})`;
      g.fillRect(cx - 6, cy - 6, 12, 12);
      g.fillStyle = 'rgba(255,255,255,0.35)'; g.fillRect(cx - 5, cy - 5, 4, 3);
    }
    g.fillStyle = '#9da29e'; g.font = '7px Helvetica Neue, Helvetica, Arial, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    for (let c = 0; c < 24; c += 1) g.fillText(String(c + 1), x0 + c * p, 18);
    for (let r = 0; r < 16; r++) g.fillText('ABCDEFGHIJKLMNOP'[r], 22, y0 + r * p);
    // Long side with the barcode label (rows 342..400), plain long side (400..458), short side (458..512).
    g.fillStyle = '#e9ebe7'; g.fillRect(0, 342, w, 58);
    g.fillStyle = '#ffffff'; g.fillRect(200, 348, 250, 44);
    g.fillStyle = '#16181a';
    let x = 212;
    let s2 = 11;
    while (x < 438) { const bw = 1 + ((s2 = (s2 * 48271) % 2147483647) % 4); g.fillRect(x, 352, bw, 30); x += bw + 1 + (s2 % 3); }
    g.font = '8px Helvetica Neue, Helvetica, Arial, sans-serif'; g.textAlign = 'left';
    g.fillText('P-0418 7731', 214, 387);
    g.fillStyle = '#e6e8e4'; g.fillRect(0, 400, w, 58);
    g.fillStyle = '#dfe1dd'; g.fillRect(0, 456, w, 2);
    g.fillStyle = '#e6e8e4'; g.fillRect(0, 458, w, 54);
  });
}

// ---------------------------------------------------------------------------------------------
// Kit arm: bake each link in its own joint frame.
function extractArm(kit) {
  const xarm = kit.lane.children[KIT_PIECES.xarm[0]];
  const base = xarm.children[10].children[0];
  const joints = [base];
  for (let i = 0; i < 6; i++) joints.push(joints[i].children[2].children[0]);
  const j6 = joints[6];
  const links = joints.map((root, i) => {
    const skip = new Set(i < 6 ? [root.children[2]] : [root.children[2], root.children[3], root.children[4]]);
    return bakeBatches(root, o => !(o.parent === root && skip.has(o))).main || [];
  });
  const fingers = [j6.children[2], j6.children[3]].map(root => bakeBatches(root, () => true).main || []);
  const mountSet = new Set([0, 2, 3, 4, 5, 6, 7, 8, 9].map(i => xarm.children[i]));
  const mount = bakeBatches(xarm, o => o === xarm || o.parent !== xarm || mountSet.has(o)).main || [];
  return { links, fingers, mount };
}

// ---------------------------------------------------------------------------------------------
// Canned motions. Each motion is planned at build time: Cartesian waypoints are solved with the IK,
// straight moves are sampled densely, free moves interpolate in joint space. At run time a motion is
// a pure function of progress u in [0, 1].
export const STOW = Object.freeze({
  right: Object.freeze([180 * D2R, 100 * D2R, -8 * D2R, 0, 60 * D2R, 0]),
  left: Object.freeze([180 * D2R, 100 * D2R, -8 * D2R, 0, 60 * D2R, 0])
});
const plateAt = (x, y, z, yaw = 0) => m4mul(m4T(x, y, z), m4Ry(yaw), new Float64Array(16));
// Plate frames (row-major, robot-local) of the cassette slots and the docked port's nests.
const SLOT_FRAMES = Array.from({ length: CASSETTE.slots }, (_, k) => plateAt(CASSETTE.x, slotHeight(k), CASSETTE.z, Math.PI));
const NEST_FRAMES = DOCK_NEST_LOCAL.map(p => plateAt(p.x, p.y + PLATE.height / 2, p.z, 0));
export function slotPlateLocal(k, out = new Float64Array(16)) { out.set(SLOT_FRAMES[k]); return out; }
export function nestPlateLocal(n, out = new Float64Array(16)) { out.set(NEST_FRAMES[n]); return out; }
const HANDOVER = { y: 1.02, z: -0.2 };

function keyTrack(keys) { // keys [[u, value]] eased with smoother between keys
  return u => {
    if (u <= keys[0][0]) return keys[0][1];
    for (let i = 1; i < keys.length; i++) {
      if (u <= keys[i][0]) {
        const [u0, v0] = keys[i - 1], [u1, v1] = keys[i];
        return v0 + (v1 - v0) * smoother((u - u0) / Math.max(1e-6, u1 - u0));
      }
    }
    return keys[keys.length - 1][1];
  };
}
function stepTrack(keys) { // piecewise constant
  return u => { let v = keys[0][1]; for (const [k, value] of keys) if (u >= k) v = value; return v; };
}

function motionSpec(kind, slot) {
  const S = slotPlateLocal(slot), Hp = plateAt(0, HANDOVER.y, HANDOVER.z, Math.PI);
  const R = 'right', Lf = 'left';
  const g = (side, plate) => gripFromPlate(side, plate, new Float64Array(16));
  if (kind === 'placeRight') {
    const N = nestPlateLocal(NEAR_NEST);
    return {
      left: [
        { u: 0, joints: STOW.left },
        { u: 0.1, pose: g(Lf, shifted(S, 0.08, 0, 0)), mode: 'joint' },
        { u: 0.15, pose: g(Lf, S), mode: 'line' },
        { u: 0.19, pose: g(Lf, S), mode: 'line' },
        { u: 0.22, pose: g(Lf, shifted(S, 0, 0.005, 0)), mode: 'line' },
        { u: 0.28, pose: g(Lf, shifted(S, 0.17, 0.005, 0)), mode: 'line' },
        { u: 0.4, pose: g(Lf, Hp), mode: 'joint' },
        { u: 0.52, pose: g(Lf, Hp), mode: 'line' },
        { u: 0.56, pose: g(Lf, shifted(Hp, 0.08, 0, 0)), mode: 'line' },
        { u: 0.68, joints: STOW.left }
      ],
      right: [
        { u: 0, joints: STOW.right },
        { u: 0.24, joints: STOW.right },
        { u: 0.38, pose: g(R, shifted(Hp, -0.08, 0, 0)), mode: 'joint' },
        { u: 0.44, pose: g(R, Hp), mode: 'line' },
        { u: 0.52, pose: g(R, Hp), mode: 'line' },
        { u: 0.64, pose: g(R, shifted(N, 0, 0.06, 0)), mode: 'joint' },
        { u: 0.72, pose: g(R, N), mode: 'line' },
        { u: 0.77, pose: g(R, N), mode: 'line' },
        { u: 0.82, pose: g(R, shifted(N, 0, 0.06, 0)), mode: 'line' },
        { u: 1, joints: STOW.right }
      ],
      grip: { left: [[0, 0], [0.15, 0], [0.19, 1], [0.48, 1], [0.52, 0]], right: [[0, 0], [0.44, 0], [0.48, 1], [0.73, 1], [0.77, 0]] },
      lift: [[0, 0]],
      pan: [[0, 0], [0.08, 150], [0.3, 175], [0.5, 200], [0.62, 270], [0.85, 270], [1, 360]],
      tilt: [[0, 0], [0.08, 35], [0.3, 20], [0.55, 15], [0.62, 30], [0.85, 30], [1, 0]],
      scan: [[0, 0]],
      plate: [[0, 'cassette'], [0.19, 'left'], [0.5, 'right'], [0.75, 'nest']],
      nest: NEAR_NEST, status: [[0, 'handoff']]
    };
  }
  if (kind === 'pickRight') {
    const N = nestPlateLocal(FAR_NEST);
    const Sl = shifted(S, 0, 0.005, 0);
    return {
      right: [
        { u: 0, joints: STOW.right },
        { u: 0.12, pose: g(R, shifted(N, 0, 0.06, 0)), mode: 'joint' },
        { u: 0.2, pose: g(R, N), mode: 'line' },
        { u: 0.24, pose: g(R, N), mode: 'line' },
        { u: 0.3, pose: g(R, shifted(N, 0, 0.06, 0)), mode: 'line' },
        { u: 0.46, pose: g(R, shifted(Sl, -0.17, 0, 0)), mode: 'joint' },
        { u: 0.56, pose: g(R, Sl), mode: 'line' },
        { u: 0.65, pose: g(R, Sl), mode: 'line' },
        { u: 0.68, pose: g(R, S), mode: 'line' },
        { u: 0.71, pose: g(R, S), mode: 'line' },
        { u: 0.76, pose: g(R, shifted(S, -0.08, 0, 0)), mode: 'line' },
        { u: 0.92, joints: STOW.right }
      ],
      left: [
        { u: 0, joints: STOW.left },
        { u: 0.3, joints: STOW.left },
        { u: 0.46, pose: g(Lf, shifted(Sl, 0.08, 0, 0)), mode: 'joint' },
        { u: 0.56, pose: g(Lf, shifted(Sl, 0.08, 0, 0)), mode: 'line' },
        { u: 0.6, pose: g(Lf, Sl), mode: 'line' },
        { u: 0.65, pose: g(Lf, Sl), mode: 'line' },
        { u: 0.68, pose: g(Lf, S), mode: 'line' },
        { u: 0.74, pose: g(Lf, S), mode: 'line' },
        { u: 0.79, pose: g(Lf, shifted(S, 0.08, 0, 0)), mode: 'line' },
        { u: 0.95, joints: STOW.left }
      ],
      grip: { right: [[0, 0], [0.2, 0], [0.24, 1], [0.68, 1], [0.71, 0]], left: [[0, 0], [0.6, 0], [0.63, 1], [0.71, 1], [0.74, 0]] },
      lift: [[0, 0]],
      pan: [[0, 0], [0.1, -90], [0.3, -90], [0.45, -170], [0.75, -180], [1, -360]],
      tilt: [[0, 0], [0.1, 30], [0.3, 30], [0.45, 30], [0.8, 25], [1, 0]],
      scan: [[0, 0]],
      plate: [[0, 'nest'], [0.24, 'right'], [0.68, 'cassette']],
      nest: FAR_NEST, status: [[0, 'handoff']]
    };
  }
  if (kind === 'scan') {
    const P = plateAt(0.02, 1.1, 0.36, Math.PI);
    return {
      left: [
        { u: 0, joints: STOW.left },
        { u: 0.12, pose: g(Lf, shifted(S, 0.08, 0, 0)), mode: 'joint' },
        { u: 0.18, pose: g(Lf, S), mode: 'line' },
        { u: 0.22, pose: g(Lf, S), mode: 'line' },
        { u: 0.25, pose: g(Lf, shifted(S, 0, 0.005, 0)), mode: 'line' },
        { u: 0.31, pose: g(Lf, shifted(S, 0.17, 0.005, 0)), mode: 'line' },
        { u: 0.46, pose: g(Lf, P), mode: 'joint' },
        { u: 0.6, pose: g(Lf, P), mode: 'line' },
        { u: 0.75, pose: g(Lf, shifted(S, 0.17, 0.005, 0)), mode: 'joint' },
        { u: 0.81, pose: g(Lf, shifted(S, 0, 0.005, 0)), mode: 'line' },
        { u: 0.84, pose: g(Lf, S), mode: 'line' },
        { u: 0.88, pose: g(Lf, S), mode: 'line' },
        { u: 0.92, pose: g(Lf, shifted(S, 0.08, 0, 0)), mode: 'line' },
        { u: 1, joints: STOW.left }
      ],
      right: [{ u: 0, joints: STOW.right }],
      grip: { left: [[0, 0], [0.18, 0], [0.22, 1], [0.84, 1], [0.88, 0]], right: [[0, 0]] },
      lift: [[0, 0]],
      pan: [[0, 0], [0.12, 120], [0.31, 120], [0.46, 0], [1, 0]],
      tilt: [[0, 0], [0.12, 35], [0.31, 35], [0.46, 12], [0.6, 12], [0.75, 0]],
      scan: [[0, 0], [0.47, 0], [0.49, 1], [0.57, 1], [0.59, 0]],
      plate: [[0, 'cassette'], [0.22, 'left'], [0.84, 'cassette']],
      nest: null, status: [[0, 'handoff']]
    };
  }
  // stow
  return {
    right: [{ u: 0, joints: STOW.right }], left: [{ u: 0, joints: STOW.left }],
    grip: { right: [[0, 0]], left: [[0, 0]] }, lift: [[0, 0]], pan: [[0, 0]], tilt: [[0, 0]], scan: [[0, 0]],
    plate: [[0, null]], nest: null, status: [[0, 'idle']]
  };
}

const SAMPLES = 400;
function unwrapNear(q, ref) {
  for (const j of [0, 3, 5]) { while (q[j] - ref[j] > Math.PI) q[j] -= 2 * Math.PI; while (q[j] - ref[j] < -Math.PI) q[j] += 2 * Math.PI; }
  return q;
}
function lerpPose(a, b, k, out) { // position lerp, rotation slerp of row-major frames
  const THREE = three();
  const qa = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().set(a[0], a[1], a[2], 0, a[4], a[5], a[6], 0, a[8], a[9], a[10], 0, 0, 0, 0, 1));
  const qb = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().set(b[0], b[1], b[2], 0, b[4], b[5], b[6], 0, b[8], b[9], b[10], 0, 0, 0, 0, 1));
  qa.slerp(qb, k);
  const m = new THREE.Matrix4().makeRotationFromQuaternion(qa).elements; // column-major
  out[0] = m[0]; out[1] = m[4]; out[2] = m[8];
  out[4] = m[1]; out[5] = m[5]; out[6] = m[9];
  out[8] = m[2]; out[9] = m[6]; out[10] = m[10];
  out[3] = a[3] + (b[3] - a[3]) * k; out[7] = a[7] + (b[7] - a[7]) * k; out[11] = a[11] + (b[11] - a[11]) * k;
  out[12] = out[13] = out[14] = 0; out[15] = 1;
  return out;
}
function planArm(side, waypoints, liftAt, report) {
  const G = GRASP[side];
  const frames = Array.from({ length: 7 }, () => new Float64Array(16));
  const mount = new Float64Array(16), tmp = new Float64Array(16);
  // Solve every waypoint (seeded from the previous one) and record its pose.
  let prevQ = Float64Array.from(waypoints[0].joints || STOW[side]);
  const solved = waypoints.map((w, i) => {
    armMountLocal(side, liftAt(w.u), mount);
    let q;
    if (w.joints) q = Float64Array.from(w.joints);
    else {
      const seeds = [prevQ, ...(w.seeds || [])];
      for (const turn of [0,Math.PI/2,Math.PI,-Math.PI/2]) {
        for (const bend of [-1.6,-.65]) seeds.push([turn,.28,bend,0,1.22,0]);
      }
      let best = null;
      for (const s of seeds) {
        if (best && best.posErr < 1e-5 && best.angErr < 1e-4) break; const r = solveArmIK(mount, G, w.pose, s, { iters: 220 });
        const score = r.posErr + 0.05 * r.angErr + 0.002 * r.q.reduce((sum, v, j) => sum + Math.abs(v - prevQ[j]), 0);
        if (!best || score < best.score) best = { ...r, score };
      }
      q = unwrapNear(Float64Array.from(best.q), prevQ);
      if (best.posErr > 1e-3 || best.angErr > 2e-3) report.push(`${side} waypoint ${i} (u=${w.u}) unreachable: ${(best.posErr * 1000).toFixed(1)} mm ${(best.angErr / D2R).toFixed(1)} deg`);
    }
    armFK(mount, q, frames);
    const pose = gripFrame(frames[6], G, new Float64Array(16));
    prevQ = q;
    return { u: w.u, q, pose, mode: w.joints ? 'joint' : w.mode, target: w.pose || pose };
  });
  const out = new Float32Array(SAMPLES * 6);
  let q = Float64Array.from(solved[0].q);
  for (let s = 0; s < SAMPLES; s++) {
    const u = s / (SAMPLES - 1);
    let j = solved.findIndex(w => w.u >= u);
    if (j < 0) q = Float64Array.from(solved[solved.length - 1].q);
    else if (j === 0) q = Float64Array.from(solved[0].q);
    else {
      const a = solved[j - 1], b = solved[j];
      const k = smoother((u - a.u) / Math.max(1e-6, b.u - a.u));
      if (b.mode === 'line') {
        armMountLocal(side, liftAt(u), mount);
        lerpPose(a.target, b.target, k, tmp);
        const r = solveArmIK(mount, G, tmp, q, { iters: 60 });
        q = unwrapNear(Float64Array.from(r.q), q);
        if (r.posErr > 1e-3) report.push(`${side} line sample u=${u.toFixed(3)} error ${(r.posErr * 1000).toFixed(1)} mm`);
      } else {
        q = new Float64Array(6);
        for (let i = 0; i < 6; i++) q[i] = a.q[i] + (b.q[i] - a.q[i]) * k;
      }
    }
    for (let i = 0; i < 6; i++) out[s * 6 + i] = q[i];
  }
  return out;
}
function planMotion(kind, slot, report) {
  const spec = motionSpec(kind, slot);
  const lift = keyTrack(spec.lift);
  return {
    kind, slot, nest: spec.nest,
    right: planArm('right', spec.right, lift, report),
    left: planArm('left', spec.left, lift, report),
    gripR: keyTrack(spec.grip.right), gripL: keyTrack(spec.grip.left), lift,
    pan: keyTrack(spec.pan.map(([u, v]) => [u, v * D2R])), tilt: keyTrack(spec.tilt.map(([u, v]) => [u, v * D2R])),
    scan: keyTrack(spec.scan), plate: stepTrack(spec.plate), status: stepTrack(spec.status)
  };
}

// ---------------------------------------------------------------------------------------------
export async function build(ctx, options = {}) {
  const { THREE, kit, renderer } = ctx;
  const quality = ctx.quality || 'high';
  const count = Math.max(1, Math.floor(options.count ?? 8));
  const group = new THREE.Group();
  group.name = 'mobile-manipulators';
  const vc = vcMaterial();

  // Geometry
  const arm = extractArm(kit);
  const armGeos = arm.links.map(batches => vcMerge(kitItems(batches)));
  const fingerGeos = arm.fingers.map(batches => vcMerge(kitItems(batches)));
  const bodyGeo = vcMerge(bodyItems(quality));
  const liftGeo = vcMerge(liftItems(arm.mount));
  const headGeo = vcMerge(headItems());
  const wheelGeo = vcMerge(wheelItems(quality));
  const plateGeo = plateGeometry();
  const bottleGeo = bottleGeometry();
  const ledGeo = ledGeometry();

  // Materials
  const plateMat = standard(0xffffff, 0.42, 0, 0.4, { map: plateTexture(renderer) });
  plateMat.name = 'mobilePlate';
  const bottleMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.16, metalness: 0, envMapIntensity: 1.0, transparent: true, opacity: 0.88, depthWrite: false });
  bottleMat.userData.glass = true;
  const ledMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const beamMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(1.8, 0.08, 0.06), transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide });
  const shadowProto = contactShadow(BASE.width + 0.06, BASE.length + 0.06, 0.5, 0.32);

  // Instanced meshes
  const N = count, A = count * 2;
  const meshes = {
    body: makeInstanced(bodyGeo, vc, N, { name: 'body' }),
    wheels: makeInstanced(wheelGeo, vc, N * 2, { name: 'wheels' }),
    lift: makeInstanced(liftGeo, vc, N, { name: 'lift' }),
    head: makeInstanced(headGeo, vc, N, { name: 'head' }),
    links: armGeos.map((geo, i) => makeInstanced(geo, vc, A, { name: 'arm-link-' + i })),
    fingers: fingerGeos.map((geo, i) => makeInstanced(geo, vc, A, { name: 'finger-' + i })),
    plates: makeInstanced(plateGeo, plateMat, N * (CASSETTE.slots + 1), { name: 'plates' }),
    bottle: makeInstanced(bottleGeo, bottleMat, N, { name: 'bottle', receiveShadow: false, renderOrder: 4 }),
    led: makeInstanced(ledGeo, ledMat, N, { name: 'led', receiveShadow: false }),
    beam: makeInstanced(new THREE.PlaneGeometry(1, 1).translate(0, 0, 0), beamMat, N, { name: 'scan-beam', receiveShadow: false, renderOrder: 5 }),
    shadow: makeInstanced(shadowProto.geometry, shadowProto.material, N, { name: 'contact-shadow', receiveShadow: false, renderOrder: 1 })
  };
  meshes.led.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(N * 3), 3);
  meshes.led.instanceColor.setUsage(THREE.DynamicDrawUsage);
  const all = [meshes.shadow, meshes.body, meshes.wheels, meshes.lift, meshes.head, ...meshes.links, ...meshes.fingers, meshes.plates, meshes.led, meshes.bottle, meshes.beam];
  for (const m of all) group.add(m);

  // Motions, planned once.
  const report = [];
  const motions = { stow: [planMotion('stow', 0, report)] };
  for (const kind of ['placeRight', 'pickRight', 'scan']) motions[kind] = Array.from({ length: 1 }, (_, k) => planMotion(kind, k, report));
  if (report.length) console.warn('[mobile] motion planning:\n' + report.slice(0, 20).join('\n'));

  // Per-robot state
  const robots = Array.from({ length: N }, (_, i) => ({
    x: (i - (N - 1) / 2) * 1.3, z: 0, heading: 0, lift: 0, odometer: null,
    right: Float64Array.from(STOW.right), left: Float64Array.from(STOW.left), gripR: 0, gripL: 0,
    pan: 0, tilt: 0, scan: 0, cassette: [true, true, true, true], reservoir: true, status: 'idle', visible: true,
    plate: null, world: new Float64Array(16), liftWorld: new Float64Array(16),
    tcpR: new Float64Array(16), tcpL: new Float64Array(16)
  }));
  const frames = Array.from({ length: 7 }, () => new Float64Array(16));
  const mL = new Float64Array(16), tmp = new Float64Array(16), tmp2 = new Float64Array(16), gtmp = new Float64Array(16);
  const headM = new Float64Array(16), beamM = new Float64Array(16), rot = new Float64Array(16);

  function writeArm(r, i, side) {
    const k = i * 2 + (side === 'right' ? 0 : 1);
    if (!r.visible) {
      for (const m of meshes.links) hide(m.instanceMatrix.array, k);
      for (const m of meshes.fingers) hide(m.instanceMatrix.array, k);
      return;
    }
    armMountLocal(side, r.lift, mL);
    m4mul(r.world, mL, tmp);
    armFK(tmp, side === 'right' ? r.right : r.left, frames);
    meshes.links.forEach((m, j) => put(m.instanceMatrix.array, k, frames[j]));
    const grip = clamp01(side === 'right' ? r.gripR : r.gripL);
    const fy = GRASP.fingerOpen - GRASP.fingerStroke * grip;
    put(meshes.fingers[0].instanceMatrix.array, k, postT(frames[6], FINGER_X, -fy, FINGER_Z, tmp2));
    put(meshes.fingers[1].instanceMatrix.array, k, postT(frames[6], FINGER_X, fy, FINGER_Z, tmp2));
    gripFrame(frames[6], GRASP[side], gtmp);
    plateFromGrip(side, gtmp, side === 'right' ? r.tcpR : r.tcpL);
  }

  function writeRobot(i) {
    const r = robots[i];
    const W = r.world;
    m4T(r.x, 0, r.z, W); m4mul(W, m4Ry(r.heading, tmp), W);
    if (!r.visible) {
      for (const m of [meshes.body, meshes.lift, meshes.head, meshes.led, meshes.bottle, meshes.beam, meshes.shadow]) hide(m.instanceMatrix.array, i);
      hide(meshes.wheels.instanceMatrix.array, i * 2); hide(meshes.wheels.instanceMatrix.array, i * 2 + 1);
      for (let k = 0; k <= CASSETTE.slots; k++) hide(meshes.plates.instanceMatrix.array, i * (CASSETTE.slots + 1) + k);
      writeArm(r, i, 'right'); writeArm(r, i, 'left');
      return;
    }
    put(meshes.body.instanceMatrix.array, i, W);
    put(meshes.shadow.instanceMatrix.array, i, m4mul(postT(W, 0, 0.004, 0, tmp), m4Rx(-HALF_PI, tmp2), tmp));
    // Wheels: rotation from the odometer, or from the travelled distance along the heading.
    const travel = r.odometer ?? (r.x * Math.sin(r.heading) + r.z * Math.cos(r.heading));
    const spin = travel / BASE.wheelRadius;
    for (const [k, xs] of [[0, 1], [1, -1]]) {
      postT(W, xs * BASE.wheelX, BASE.wheelRadius, 0, tmp);
      m4mul(tmp, m4Rx(spin, tmp2), tmp);
      if (xs < 0) m4mul(tmp, m4Ry(Math.PI, tmp2), tmp);
      put(meshes.wheels.instanceMatrix.array, i * 2 + k, tmp);
    }
    // Lift section and head.
    postT(W, 0, LIFT.travel * clamp01(r.lift), 0, r.liftWorld);
    put(meshes.lift.instanceMatrix.array, i, r.liftWorld);
    postT(r.liftWorld, HEAD_LOCAL.x, HEAD_LOCAL.pivot, HEAD_LOCAL.z, headM);
    m4mul(headM, m4Ry(r.pan, rot), headM); m4mul(headM, m4Rx(r.tilt, rot), headM);
    put(meshes.head.instanceMatrix.array, i, headM);
    // Arms.
    writeArm(r, i, 'right'); writeArm(r, i, 'left');
    // Scan beam: a thin red sheet from the ID reader window forward (plane's +y along the beam).
    if (r.scan > 0.01) {
      postT(headM, 0, READER.y, READER.z, beamM);
      m4mul(beamM, m4Rx(HALF_PI + READER.tilt, rot), beamM);
      postT(beamM, 0, READER.reach / 2, 0, beamM);
      scaleCols(beamM, 0.012 + 0.05 * r.scan, READER.reach, 1);
      put(meshes.beam.instanceMatrix.array, i, beamM);
    } else hide(meshes.beam.instanceMatrix.array, i);
    // Plates: cassette slots and the transferred plate.
    const base = i * (CASSETTE.slots + 1);
    const holder = r.plate ? r.plate.holder : null;
    for (let k = 0; k < CASSETTE.slots; k++) {
      const occupied = r.cassette[k] || (holder === 'cassette' && r.plate.slot === k);
      if (occupied) put(meshes.plates.instanceMatrix.array, base + k, m4mul(W, slotPlateLocal(k, tmp2), tmp));
      else hide(meshes.plates.instanceMatrix.array, base + k);
    }
    const extra = base + CASSETTE.slots;
    if (holder === 'right') put(meshes.plates.instanceMatrix.array, extra, r.tcpR);
    else if (holder === 'left') put(meshes.plates.instanceMatrix.array, extra, r.tcpL);
    else if (holder === 'nest' && r.plate.nest != null) put(meshes.plates.instanceMatrix.array, extra, m4mul(W, nestPlateLocal(r.plate.nest, tmp2), tmp));
    else hide(meshes.plates.instanceMatrix.array, extra);
    // Reservoir bottle.
    if (r.reservoir) put(meshes.bottle.instanceMatrix.array, i, postT(W, RESERVOIR_LOCAL.x, BASE.height + 0.004, RESERVOIR_LOCAL.z, tmp));
    else hide(meshes.bottle.instanceMatrix.array, i);
    put(meshes.led.instanceMatrix.array, i, W);
  }
  function scaleCols(m, sx, sy, sz) { for (let k = 0; k < 3; k++) { m[k * 4] *= sx; m[k * 4 + 1] *= sy; m[k * 4 + 2] *= sz; } return m; }

  function markDirty() {
    for (const m of all) m.instanceMatrix.needsUpdate = true;
  }

  function setPose(i, pose = {}) {
    const r = robots[i];
    if (!r) return;
    if (pose.x !== undefined) r.x = pose.x;
    if (pose.z !== undefined) r.z = pose.z;
    if (pose.heading !== undefined) r.heading = pose.heading;
    if (pose.lift !== undefined) r.lift = clamp01(pose.lift);
    if (pose.odometer !== undefined) r.odometer = pose.odometer;
    if (pose.right !== undefined) r.right.set(pose.right && pose.right.joints ? pose.right.joints : STOW.right);
    if (pose.left !== undefined) r.left.set(pose.left && pose.left.joints ? pose.left.joints : STOW.left);
    if (pose.grip) { if (pose.grip.right !== undefined) r.gripR = pose.grip.right; if (pose.grip.left !== undefined) r.gripL = pose.grip.left; }
    if (pose.head) { if (pose.head.pan !== undefined) r.pan = pose.head.pan; if (pose.head.tilt !== undefined) r.tilt = pose.head.tilt; }
    if (pose.scan !== undefined) r.scan = pose.scan;
    if (pose.cassette) for (let k = 0; k < CASSETTE.slots; k++) r.cassette[k] = Boolean(pose.cassette[k]);
    if (pose.reservoir !== undefined) r.reservoir = Boolean(pose.reservoir);
    if (pose.status !== undefined) r.status = pose.status;
    if (pose.visible !== undefined) r.visible = pose.visible !== false;
    if (pose.plate !== undefined) r.plate = pose.plate ? { holder: pose.plate.holder, slot: pose.plate.slot, nest: pose.plate.nest } : null;
    writeRobot(i);
    markDirty();
  }

  function motion(kind, u, slot = 0, out = null) {
    const list = motions[kind] || motions.stow;
    const plan = list[Math.max(0, Math.min(list.length - 1, slot | 0))] || list[0];
    u = clamp01(u);
    const f = u * (SAMPLES - 1), s0 = Math.min(SAMPLES - 2, Math.floor(f)), a = f - s0;
    out = out || { right: { joints: [0, 0, 0, 0, 0, 0] }, left: { joints: [0, 0, 0, 0, 0, 0] }, grip: { right: 0, left: 0 }, head: { pan: 0, tilt: 0 }, plate: { holder: null, slot: 0, nest: null } };
    out.right = out.right || { joints: [0, 0, 0, 0, 0, 0] };
    out.left = out.left || { joints: [0, 0, 0, 0, 0, 0] };
    for (let j = 0; j < 6; j++) {
      out.right.joints[j] = plan.right[s0 * 6 + j] + (plan.right[(s0 + 1) * 6 + j] - plan.right[s0 * 6 + j]) * a;
      out.left.joints[j] = plan.left[s0 * 6 + j] + (plan.left[(s0 + 1) * 6 + j] - plan.left[s0 * 6 + j]) * a;
    }
    out.grip = out.grip || {}; out.grip.right = plan.gripR(u); out.grip.left = plan.gripL(u);
    out.lift = plan.lift(u);
    out.head = out.head || {}; out.head.pan = plan.pan(u); out.head.tilt = plan.tilt(u);
    out.scan = plan.scan(u);
    const holder = plan.plate(u);
    if (holder) { out.plate = out.plate || {}; out.plate.holder = holder; out.plate.slot = plan.slot; out.plate.nest = plan.nest; }
    else out.plate = null;
    out.status = plan.status(u);
    return out;
  }

  const toMatrix4 = (m, out) => { out = out || new THREE.Matrix4(); put(out.elements, 0, m); return out; };
  function tcp(i, side = 'right', out) { const r = robots[i]; return toMatrix4(side === 'left' ? r.tcpL : r.tcpR, out); }
  function slotMatrix(i, k, out) { return toMatrix4(m4mul(robots[i].world, slotPlateLocal(k, tmp2), tmp), out); }
  function nestMatrix(i, n, out) { return toMatrix4(m4mul(robots[i].world, nestPlateLocal(n, tmp2), tmp), out); }
  function robotMatrix(i, out) { return toMatrix4(robots[i].world, out); }

  const ledColor = new THREE.Color();
  const fleet = {
    group, count: N, robots, motions, report,
    setPose, motion, tcp, slotMatrix, nestMatrix, robotMatrix,
    plateGeometry: plateGeo, plateMaterial: plateMat,
    meshes, driver: null,
    update(t = 0, camera = null) {
      if (fleet.driver) fleet.driver(t);
      const arr = meshes.led.instanceColor.array;
      for (let i = 0; i < N; i++) {
        const r = robots[i];
        const c = STATUS_COLOURS[r.status] || STATUS_COLOURS.idle;
        let k = 1;
        if (r.status === 'fault') k = (t % 1) < 0.55 ? 1 : 0.12;
        else if (r.status === 'idle') k = 0.8 + 0.2 * Math.sin(t * 1.4 + i);
        else if (r.status === 'handoff') k = 0.85 + 0.15 * Math.sin(t * 5 + i);
        arr[i * 3] = c[0] * k; arr[i * 3 + 1] = c[1] * k; arr[i * 3 + 2] = c[2] * k;
      }
      meshes.led.instanceColor.needsUpdate = true;
    },
    demoCamera: { position: [2.6, 1.7, 3.2], target: [0, 0.8, 0] }
  };
  for (let i = 0; i < N; i++) writeRobot(i);
  markDirty();
  fleet.update(0);
  return fleet;
}

// ---------------------------------------------------------------------------------------------
// Sandbox demonstration: one robot drives along z, one is docked at a mock load port running
// 'placeRight' over t = 0..10 s, one idles.
export async function demo(ctx, built, params) {
  const { THREE } = ctx;
  const fleet = built;
  const group = new THREE.Group();
  group.name = 'mobile-demo';
  // Mock load port: a white cabinet with two nests, its centre PORT_OFFSET to the docked robot's right.
  const port = new THREE.Group();
  const white = standard(0xe8eae6, 0.45, 0.04, 0.55), grey = standard(0xb9c0bc, 0.5, 0.05, 0.45), dark = standard(0x2c2f31, 0.34, 0.55, 0.7);
  const add = (geo, material, x, y, z) => { const m = new THREE.Mesh(geo, material); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; port.add(m); return m; };
  add(roundedSlab(0.56, 0.74, 0.58, 0.03, 0.012, 3, 2), white, 0, 0.05 + 0.37, 0);
  add(roundedSlab(0.53, 0.05, 0.55, 0.01, 0.004, 2, 1), dark, 0, 0.025, 0);
  add(roundedSlab(0.57, 0.012, 0.59, 0.03, 0.004, 3, 1), grey, 0, 0.795 - 0.006, 0);
  add(roundedSlab(0.004, 0.5, 0.42, 0.0, 0.0), grey, 0.282, 0.42, 0);
  for (const z of HALL.nestOffsets) {
    add(roundedSlab(0.122, 0.006, 0.078, 0.004, 0.001, 1, 1), dark, 0, HALL.nestHeight - 0.003, z);
    for (const xs of [1, -1]) for (const zs of [1, -1]) add(cyl(0.004, 0.004, 0.012, 10), dark, xs * 0.068, HALL.nestHeight + 0.003, z + zs * 0.03);
  }
  const shadow = contactShadow(0.56, 0.58, 0.45, 0.25); shadow.position.y = 0.003; port.add(shadow);
  port.position.set(-PORT_OFFSET, 0, 0);
  group.add(port);
  // The plate already waiting in the far nest.
  const waiting = new THREE.Mesh(fleet.plateGeometry, fleet.plateMaterial);
  waiting.position.set(-PORT_OFFSET, HALL.nestHeight + PLATE.height / 2, HALL.nestOffsets[FAR_NEST]);
  waiting.receiveShadow = true;
  group.add(waiting);
  built.group.add(group);

  const out = fleet.motion('stow', 0);
  const n = fleet.count;
  fleet.driver = t => {
    // Docked robot at the origin, heading 0 (port on its right), running 'placeRight' over 0..10 s.
    const u = Math.min(1, Math.max(0, t / 10));
    fleet.motion('placeRight', u, 3, out);
    fleet.setPose(0, { x: 0, z: 0, heading: 0, ...out, status: u > 0 && u < 1 ? 'handoff' : 'docked', cassette: [true, true, true, false] });
    // A robot driving north to south along x = 1.55.
    if (n > 1) {
      const z = -3.2 + ((t * 0.7) % 7.0);
      fleet.motion('stow', 0, 0, out);
      fleet.setPose(1, { x: 1.55, z, heading: 0, ...out, status: 'moving', cassette: [true, true, false, true] });
    }
    if (n > 2) {
      fleet.motion('stow', 0, 0, out);
      fleet.setPose(2, { x: -1.6, z: -2.0, heading: 0.55, ...out, status: 'idle', cassette: [true, false, true, true], reservoir: true });
    }
    for (let i = 3; i < n; i++) fleet.setPose(i, { visible: false });
  };
}
