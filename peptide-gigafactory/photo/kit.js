// Loads the exported screening-hall geometry and bakes it into a small set of
// merged batches, so one workcell can be drawn many times with instancing.
// THREE is the classic r128 global loaded from hall/three.min.js.

export async function fetchJsonMaybeGzip(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('Missing asset: ' + url);
  const bytes = new Uint8Array(await response.arrayBuffer());
  // Some hosts send the .gz file as-is, others transparently decode it.
  if (bytes[0] === 31 && bytes[1] === 139) {
    if (typeof DecompressionStream !== 'function') throw new Error('This browser cannot unpack the equipment model');
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream).json();
  }
  return JSON.parse(new TextDecoder().decode(bytes));
}

// Indices into the exported scene. Mesh names were stripped by the export, so
// the kit is addressed by position in the tree (see tools notes in README).
const ROOM = 4, HALL = 5, LANE = 3, ANALYTICAL = 6;
// Direct children of a lane that are run-time helpers in the original film:
// plate pools driven by the animation, selection highlights and hit proxies.
const LANE_HELPERS = new Set([70, 71, 72, 73, 74, 75]);

export async function loadHallKit(url) {
  const THREE = window.THREE;
  const [doc, panels] = await Promise.all([
    fetchJsonMaybeGzip(url),
    fetchJsonMaybeGzip(new URL('./panels.json', import.meta.url))
  ]);
  for (const image of doc.images) {
    if (Object.hasOwn(panels, image.uuid)) image.url = panels[image.uuid];
  }
  const scene = await new Promise((resolve, reject) => {
    try { new THREE.ObjectLoader().parse(doc, resolve); } catch (error) { reject(error); }
  });
  scene.updateMatrixWorld(true);
  const hall = scene.children[HALL];
  const lane = hall.children[LANE];
  const analytical = hall.children[ANALYTICAL];
  const room = scene.children[ROOM];
  const laneHelpers = new Set([...LANE_HELPERS].map(i => lane.children[i]).filter(Boolean));
  return { scene, hall, lane, analytical, room, laneHelpers };
}

function isDrawable(material) {
  return material && !Array.isArray(material) && material.visible !== false && !(material.transparent && material.opacity === 0);
}

// Flatten every visible mesh below `root` into root-local space, grouped by
// material. `pick(object)` may return false to skip a subtree, or a string to
// route that subtree to a named sub-set (for example one instrument).
export function collectParts(root, pick) {
  const THREE = window.THREE;
  root.updateMatrixWorld(true);
  const toLocal = new THREE.Matrix4().copy(root.matrixWorld).invert();
  const sets = new Map();
  const local = new THREE.Matrix4();
  const instance = new THREE.Matrix4();
  function add(setName, geometry, material, matrix) {
    let set = sets.get(setName);
    if (!set) sets.set(setName, set = new Map());
    let bucket = set.get(material.uuid);
    if (!bucket) set.set(material.uuid, bucket = { material, parts: [] });
    bucket.parts.push({ geometry, matrix: matrix.clone() });
  }
  (function visit(object, setName) {
    if (!object.visible) return;
    const choice = pick ? pick(object) : true;
    if (choice === false) return;
    if (typeof choice === 'string') setName = choice;
    if (object.isMesh && object.geometry?.attributes?.position && isDrawable(object.material)) {
      local.multiplyMatrices(toLocal, object.matrixWorld);
      if (object.isInstancedMesh) {
        for (let i = 0; i < object.count; i++) {
          object.getMatrixAt(i, instance);
          add(setName, object.geometry, object.material, new THREE.Matrix4().multiplyMatrices(local, instance));
        }
      } else add(setName, object.geometry, object.material, local);
    }
    for (const child of object.children) visit(child, setName);
  })(root, 'main');
  return sets;
}

// Merge one material bucket into a single non-indexed geometry.
export function mergeParts(parts, wantUv) {
  const THREE = window.THREE;
  let count = 0;
  for (const { geometry } of parts) count += geometry.index ? geometry.index.count : geometry.attributes.position.count;
  const position = new Float32Array(count * 3);
  const normal = new Float32Array(count * 3);
  const uv = wantUv ? new Float32Array(count * 2) : null;
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
  const n = new THREE.Vector3(), e1 = new THREE.Vector3(), e2 = new THREE.Vector3();
  const normalMatrix = new THREE.Matrix3();
  const corner = [a, b, c];
  let out = 0;
  for (const { geometry, matrix } of parts) {
    const P = geometry.attributes.position, N = geometry.attributes.normal, U = geometry.attributes.uv, I = geometry.index;
    const total = I ? I.count : P.count;
    const flip = matrix.determinant() < 0;
    normalMatrix.getNormalMatrix(matrix);
    for (let k = 0; k + 2 < total; k += 3) {
      const ids = [0, 1, 2].map(j => { const at = k + (flip ? 2 - j : j); return I ? I.getX(at) : at; });
      for (let j = 0; j < 3; j++) corner[j].fromBufferAttribute(P, ids[j]).applyMatrix4(matrix);
      if (!N) n.crossVectors(e1.subVectors(b, a), e2.subVectors(c, a)).normalize();
      for (let j = 0; j < 3; j++) {
        position[out * 3] = corner[j].x; position[out * 3 + 1] = corner[j].y; position[out * 3 + 2] = corner[j].z;
        if (N) n.fromBufferAttribute(N, ids[j]).applyMatrix3(normalMatrix).normalize();
        normal[out * 3] = n.x; normal[out * 3 + 1] = n.y; normal[out * 3 + 2] = n.z;
        if (uv) { uv[out * 2] = U ? U.getX(ids[j]) : 0; uv[out * 2 + 1] = U ? U.getY(ids[j]) : 0; }
        out++;
      }
    }
  }
  const merged = new THREE.BufferGeometry();
  merged.setAttribute('position', new THREE.BufferAttribute(position, 3));
  merged.setAttribute('normal', new THREE.BufferAttribute(normal, 3));
  if (uv) merged.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  merged.computeBoundingBox();
  merged.computeBoundingSphere();
  return merged;
}

// Returns [{geometry, source}] where source is the exported material.
export function bakeBatches(root, pick) {
  const sets = collectParts(root, pick);
  const result = {};
  for (const [name, set] of sets) {
    result[name] = [...set.values()].map(({ material, parts }) => ({
      source: material,
      geometry: mergeParts(parts, Boolean(material.map)),
      triangles: 0
    }));
    for (const batch of result[name]) batch.triangles = batch.geometry.attributes.position.count / 3;
  }
  return result;
}
