// Shared helpers for the photoreal gigafactory: finishes, geometry, instancing and
// access to the real instrument meshes in ../hall/hall-geometry.json.gz.
// THREE is the classic r128 global loaded from ../hall/three.min.js.
import { bakeBatches, mergeParts } from '../photo/kit.js';
import { photoMaterial } from '../photo/look.js';

export { bakeBatches, mergeParts, photoMaterial };

const three = () => window.THREE;

// Colours are written in sRGB hex and converted to linear for the renderer.
export function lin(hex) { return new (three().Color)(hex).convertSRGBToLinear(); }

export function standard(hex, roughness = .5, metalness = 0, envMapIntensity = .6, extra = {}) {
  return new (three().MeshStandardMaterial)({ color: lin(hex), roughness, metalness, envMapIntensity, ...extra });
}

const finishCache = new Map();
// A shared palette so every module reads as one building. Ask for a finish by name.
export function finish(name) {
  if (finishCache.has(name)) return finishCache.get(name);
  const THREE = three();
  const make = {
    paintWhite: () => standard(0xe8eae6, .45, .04, .55),     // instrument enclosures, cabinets
    panelWhite: () => standard(0xf1f2ef, .32, .02, .6),      // glossy instrument covers
    paintGrey: () => standard(0xb9c0bc, .55, .05, .4),       // service panels, dado
    structure: () => standard(0xdfe3e2, .48, .28, .5),       // white-painted structural steel
    galvanised: () => standard(0xa9afb0, .38, .82, .8),      // ducts, cable trays
    stainless: () => standard(0xc9ccce, .2, .92, 1.0),       // bioreactors, sinks
    aluminium: () => standard(0xb7babb, .28, .8, .85),       // extrusion frames, rails
    anodised: () => standard(0x2c2f31, .34, .55, .7),        // dark anodised parts
    darkGrey: () => standard(0x3a4043, .45, .35, .55),
    blackPlastic: () => standard(0x1f2224, .55, 0, .35),
    rubber: () => standard(0x1d2021, .85, 0, .12),
    teal: () => standard(0x178f80, .42, .08, .5),            // the page's accent colour
    safetyYellow: () => standard(0xd9b23c, .5, 0, .4),
    plate: () => standard(0xf3f4f1, .48, 0, .35),            // microplate body
    plateBlack: () => standard(0x141618, .5, 0, .3),         // black-walled assay plate
    label: () => standard(0xffffff, .6, 0, .3),
    screen: () => new THREE.MeshPhysicalMaterial({ color: lin(0x0d1317), roughness: .12, metalness: 0, clearcoat: .6, envMapIntensity: 1.1 }),
    glass: () => new THREE.MeshPhysicalMaterial({ color: lin(0xdfe9ea), roughness: .05, metalness: 0, transparent: true, opacity: .18, envMapIntensity: 1.3, depthWrite: false }),
    glassTinted: () => new THREE.MeshPhysicalMaterial({ color: lin(0x9fb6b8), roughness: .06, metalness: 0, transparent: true, opacity: .32, envMapIntensity: 1.2, depthWrite: false }),
    medium: () => new THREE.MeshStandardMaterial({ color: lin(0xd9849b), roughness: .25, metalness: 0, transparent: true, opacity: .82, envMapIntensity: .8 }),
    // Unlit emitters. Values above 1 read as bright after tone mapping.
    lightPanel: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(2.2, 2.18, 2.1) }),
    daylight: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(1.55, 1.62, 1.7) }),
    ledGreen: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(.25, 1.6, .55) }),
    ledAmber: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(1.7, .9, .12) }),
    ledRed: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(1.7, .18, .12) }),
    ledBlue: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(.3, .7, 1.8) }),
    ledWhite: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(1.4, 1.4, 1.4) })
  }[name];
  if (!make) throw new Error('Unknown finish: ' + name);
  const material = make();
  material.name = name;
  if (material.transparent) material.userData.glass = true;
  finishCache.set(name, material);
  return material;
}

const geometryCache = new Map();
function cached(key, build) {
  if (!geometryCache.has(key)) geometryCache.set(key, build());
  return geometryCache.get(key);
}

// A box with rounded vertical and horizontal edges (radius r, `segments` per quarter).
export function roundedBox(w, h, d, r = .02, segments = 3) {
  const THREE = three();
  r = Math.max(0, Math.min(r, w / 2 - 1e-4, h / 2 - 1e-4, d / 2 - 1e-4));
  if (r <= 0) return cached(['box', w, h, d].join(':'), () => new THREE.BoxGeometry(w, h, d));
  return cached(['rbox', w, h, d, r, segments].join(':'), () => {
    const shape = new THREE.Shape();
    const x = w / 2 - r, y = d / 2 - r;
    shape.absarc(x, y, r, 0, Math.PI / 2, false);
    shape.absarc(-x, y, r, Math.PI / 2, Math.PI, false);
    shape.absarc(-x, -y, r, Math.PI, Math.PI * 1.5, false);
    shape.absarc(x, -y, r, Math.PI * 1.5, Math.PI * 2, false);
    const geometry = new THREE.ExtrudeGeometry(shape, {
      depth: h - 2 * r, bevelEnabled: true, bevelThickness: r, bevelSize: r * .999, bevelSegments: segments, curveSegments: segments
    });
    geometry.rotateX(-Math.PI / 2);
    geometry.translate(0, -(h - 2 * r) / 2, 0);
    geometry.computeVertexNormals();
    return geometry;
  });
}

export function cylinder(radiusTop, radiusBottom, height, segments = 24, open = false) {
  return cached(['cyl', radiusTop, radiusBottom, height, segments, open].join(':'),
    () => new (three().CylinderGeometry)(radiusTop, radiusBottom, height, segments, 1, open));
}

export function sphere(radius, segments = 24) {
  return cached(['sph', radius, segments].join(':'), () => new (three().SphereGeometry)(radius, segments, Math.max(8, segments / 2)));
}

// Matrix from position, yaw (about y) and optional extra rotations and scale.
export function mat4(x, y, z, ry = 0, rx = 0, rz = 0, sx = 1, sy = 1, sz = 1) {
  const THREE = three();
  return new THREE.Matrix4().compose(new THREE.Vector3(x, y, z),
    new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'YXZ')), new THREE.Vector3(sx, sy, sz));
}

// Collects primitives by material, then merges them so one model costs one draw call per material.
export function parts() {
  const THREE = three();
  const byMaterial = new Map();
  const api = {
    byMaterial,
    add(material, geometry, matrix) {
      const m = typeof material === 'string' ? finish(material) : material;
      if (!byMaterial.has(m)) byMaterial.set(m, []);
      byMaterial.get(m).push({ geometry, matrix: matrix.clone ? matrix.clone() : matrix });
      return api;
    },
    // Box centred at (x, y, z). r > 0 rounds the edges.
    box(material, w, h, d, x, y, z, ry = 0, r = 0) { return api.add(material, roundedBox(w, h, d, r), mat4(x, y, z, ry)); },
    // Cylinder centred at (x, y, z) along `axis` ('x', 'y' or 'z').
    cyl(material, radius, length, x, y, z, axis = 'y', segments = 20, radiusBottom = radius) {
      const rx = axis === 'z' ? Math.PI / 2 : 0, rz = axis === 'x' ? Math.PI / 2 : 0;
      return api.add(material, cylinder(radius, radiusBottom, length, segments), mat4(x, y, z, 0, rx, rz));
    },
    // A straight member between two points, square (w x w) or round.
    member(material, a, b, w, round = false) {
      const start = new THREE.Vector3(...a), end = new THREE.Vector3(...b);
      const dir = end.clone().sub(start), length = dir.length();
      const matrix = new THREE.Matrix4().compose(start.clone().add(end).multiplyScalar(.5),
        new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize()), new THREE.Vector3(1, 1, 1));
      return api.add(material, round ? cylinder(w / 2, w / 2, length, 12) : roundedBox(w, length, w, 0), matrix);
    },
    // Merge everything added so far under one transform, keeping materials separate.
    merged() {
      return [...byMaterial].map(([material, list]) => ({ material, geometry: mergeParts(list, Boolean(material.map)) }));
    }
  };
  return api;
}

// Instance a merged parts list (from parts().merged()) or kit batches at many matrices.
// All meshes in the returned set share one instance-matrix buffer, so moving instance i
// moves every material of that copy. Pass dynamic: true for anything that moves.
export function instanced(batches, matrices, options = {}) {
  const THREE = three();
  const { castShadow = true, receiveShadow = true, dynamic = false, renderer = null, name = '' } = options;
  const group = new THREE.Group();
  group.name = name;
  let shared = null;
  const meshes = [];
  for (const batch of batches) {
    const material = batch.material || photoMaterial(batch.source, renderer);
    const mesh = new THREE.InstancedMesh(batch.geometry, material, Math.max(1, matrices.length));
    mesh.count = matrices.length;
    if (shared) mesh.instanceMatrix = shared;
    else {
      matrices.forEach((matrix, i) => mesh.setMatrixAt(i, matrix));
      shared = mesh.instanceMatrix;
      if (dynamic) shared.setUsage(THREE.DynamicDrawUsage);
    }
    mesh.instanceMatrix.needsUpdate = true;
    mesh.frustumCulled = false;
    const decal = material.userData.decal, glass = material.userData.glass || material.transparent;
    mesh.castShadow = castShadow && !decal && !glass && !material.isMeshBasicMaterial;
    mesh.receiveShadow = receiveShadow && !decal;
    if (decal) mesh.renderOrder = 2;
    if (glass) mesh.renderOrder = 4;
    meshes.push(mesh);
    group.add(mesh);
  }
  return {
    group, meshes, count: matrices.length,
    triangles: meshes.reduce((sum, m) => sum + (m.geometry.index ? m.geometry.index.count : m.geometry.attributes.position.count) / 3 * m.count, 0),
    setMatrix(i, matrix) { if (shared) { matrix.toArray(shared.array, i * 16); shared.needsUpdate = true; } },
    commit() { if (shared) shared.needsUpdate = true; }
  };
}

// Named instruments inside one exported workcell (hall.children[5].children[3]), by child index.
// Coordinates are workcell-local: stations run along x, the rail is at z ≈ +0.9, the aisle end is +x.
export const KIT_PIECES = {
  star: [0, 10, 11, 12],                 // Hamilton STAR liquid handler (x -0.83..0.83, top 1.70 m)
  starTable: [1, 2, 3, 4, 5, 6, 7, 8, 9],
  incubator: [13, 14, 15, 16, 17, 18, 19], // LiCONiC STX44 automated incubator (x -1.52..-1.03, top 1.98 m)
  incubatorTable: [20, 21, 22],
  cabinet: [23, 24],                     // cell culture cabinet with its floor shadow (x -4.16..-2.67, top 1.64 m)
  seeder: [28, 29, 30, 31, 32, 33, 34, 35, 36, 38, 39, 40, 41, 42, 43, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55],
  seederTable: [25, 26, 27],
  bench: [56, 57, 58, 59, 60],           // bench for the hotel, arm and reader (x 0.88..2.69)
  reader: [61, 62, 63],                  // plate reader (x 1.98..2.59)
  hotel: [64],                           // plate hotel (x 1.35..1.72, z -0.64..-0.46)
  nests: [65, 66],
  xarm: [67],                            // UFACTORY xArm 6 with BIO gripper G2 on the bench (27k triangles)
  rail: [68],                            // linear rail with supports (x -2.57..2.91, z 0.67..1.13)
  railArm: [69]                          // rail carriage with its three-joint arm
};

// Named parts of the exported analytical group (hall.children[5].children[6]), in hall coordinates.
export const ANALYTICAL_PIECES = {
  stabilityDeck: [0, 1, 2, 3, 4],        // stability preparation deck on a table (x 2.9..3.9)
  desk: [5],                             // operator desk
  lcmsBench: [12, 13, 14, 15, 17, 19, 20, 21, 22, 23, 24, 25, 27, 28, 29, 30, 31],
  xarm: [32]
};

// Bake one named piece into material batches in workcell-local (or hall) coordinates.
// Returns { batches, box } where box is a THREE.Box3 around the piece in those coordinates.
export function bakeKitPiece(kit, name) {
  const THREE = three();
  const fromLane = Object.hasOwn(KIT_PIECES, name);
  const root = fromLane ? kit.lane : kit.analytical;
  const indices = fromLane ? KIT_PIECES[name] : ANALYTICAL_PIECES[name];
  if (!indices) throw new Error('Unknown kit piece: ' + name);
  const wanted = new Set(indices.map(i => root.children[i]).filter(Boolean));
  const batches = bakeBatches(root, object => {
    if (object === root) return true;
    if (object.parent === root) return wanted.has(object);
    if (object.isLineSegments || object.isLine) return false;
    return true;
  }).main || [];
  const box = new THREE.Box3();
  for (const batch of batches) { batch.geometry.computeBoundingBox(); box.union(batch.geometry.boundingBox); }
  return { batches, box };
}

// Deterministic pseudo-random numbers. Never use Math.random in scene code.
export function rng(seed = 1) {
  let s = seed >>> 0 || 1;
  return () => {
    s = Math.imul(s ^ (s >>> 15), 2246822507);
    s = Math.imul(s ^ (s >>> 13), 3266489909);
    return ((s ^= s >>> 16) >>> 0) / 4294967296;
  };
}

export const clamp01 = v => Math.max(0, Math.min(1, v));
export const lerp = (a, b, k) => a + (b - a) * k;
export const smooth = k => { k = clamp01(k); return k * k * (3 - 2 * k); };
export const smoother = k => { k = clamp01(k); return k * k * k * (k * (k * 6 - 15) + 10); };
// Position of t within a repeating cycle, in [0, period).
export const cyclic = (t, period) => ((t % period) + period) % period;

// Piecewise motion: keys = [[time, value], ...] with numeric or array values; eased between keys.
export function track(keys, ease = smooth) {
  return t => {
    if (t <= keys[0][0]) return keys[0][1];
    for (let i = 1; i < keys.length; i++) {
      const [t1, v1] = keys[i];
      if (t <= t1) {
        const [t0, v0] = keys[i - 1];
        const k = ease((t - t0) / Math.max(1e-6, t1 - t0));
        return Array.isArray(v0) ? v0.map((v, j) => lerp(v, v1[j], k)) : lerp(v0, v1, k);
      }
    }
    return keys[keys.length - 1][1];
  };
}

// Canvas texture with sRGB encoding, for labels, screens and floor markings.
export function canvasTexture(width, height, draw, renderer = null) {
  const THREE = three();
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  draw(canvas.getContext('2d'), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.encoding = THREE.sRGBEncoding;
  texture.anisotropy = renderer ? Math.min(8, renderer.capabilities.getMaxAnisotropy()) : 4;
  return texture;
}

// A soft contact shadow: a horizontal plane with a blurred rectangle, laid just above the floor.
export function contactShadow(width, depth, opacity = .38, blur = .25) {
  const THREE = three();
  const texture = cached('contact:' + blur, () => canvasTexture(128, 128, (g, w, h) => {
    const pad = Math.round(w * blur * .5);
    g.filter = `blur(${Math.round(w * blur * .22)}px)`;
    g.fillStyle = '#000';
    g.fillRect(pad, pad, w - 2 * pad, h - 2 * pad);
  }));
  const material = new THREE.MeshBasicMaterial({ map: texture, transparent: true, opacity, depthWrite: false, color: 0x000000 });
  material.userData.decal = true;
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width * (1 + blur), depth * (1 + blur)), material);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = .004;
  mesh.renderOrder = 1;
  return mesh;
}
