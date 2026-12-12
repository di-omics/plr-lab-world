// A pool of barcoded 384-well microplates drawn with instancing.
// Plates are SBS footprint: 127.8 x 14.4 x 85.5 mm, long side along local x, centred on the origin.
import { canvasTexture, roundedBox, lin } from './common.js';

export const PLATE = { length: .1278, height: .0144, width: .0855 };

let shared = null;
function sharedParts(THREE, renderer) {
  if (shared) return shared;
  const body = roundedBox(PLATE.length, PLATE.height, PLATE.width, .0025, 2);
  // Top face with a 16 x 24 grid of wells.
  const top = new THREE.PlaneGeometry(PLATE.length - .006, PLATE.width - .006);
  top.rotateX(-Math.PI / 2);
  top.translate(0, PLATE.height / 2 + .0004, 0);
  const wells = canvasTexture(512, 342, (g, w, h) => {
    g.fillStyle = '#f2f3f0'; g.fillRect(0, 0, w, h);
    const cols = 24, rows = 16, padX = w * .06, padY = h * .08;
    const dx = (w - 2 * padX) / (cols - 1), dy = (h - 2 * padY) / (rows - 1), r = Math.min(dx, dy) * .38;
    for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) {
      const x = padX + i * dx, y = padY + j * dy;
      const well = g.createRadialGradient(x - r * .3, y - r * .3, r * .1, x, y, r);
      well.addColorStop(0, '#c9ccc9'); well.addColorStop(1, '#9aa09d');
      g.fillStyle = well; g.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
  }, renderer);
  // Barcode label on the long side facing local -z.
  const label = new THREE.PlaneGeometry(.072, .0085);
  label.rotateY(Math.PI);
  label.translate(.012, -.0005, -PLATE.width / 2 - .0004);
  const code = canvasTexture(256, 32, (g, w, h) => {
    g.fillStyle = '#fbfbf8'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#111';
    let x = 10, seed = 7;
    while (x < w - 10) { seed = (seed * 16807) % 2147483647; const bar = 1 + seed % 4; if (seed % 3) g.fillRect(x, 4, bar, h - 8); x += bar + 1 + (seed >> 5) % 3; }
  }, renderer);
  shared = {
    body, top, label,
    bodyMaterial: new THREE.MeshStandardMaterial({ color: lin(0xf1f2ef), roughness: .42, metalness: 0, envMapIntensity: .45 }),
    topMaterial: new THREE.MeshStandardMaterial({ map: wells, roughness: .38, metalness: 0, envMapIntensity: .45 }),
    labelMaterial: new THREE.MeshStandardMaterial({ map: code, roughness: .6, metalness: 0, envMapIntensity: .3 })
  };
  return shared;
}

// createPlates(ctx, capacity) -> { group, set(i, matrix|null), commit(), capacity }
export function createPlates(ctx, capacity, { castShadow = false } = {}) {
  const { THREE, renderer } = ctx;
  const p = sharedParts(THREE, renderer);
  const group = new THREE.Group();
  group.name = 'plates';
  const meshes = [[p.body, p.bodyMaterial], [p.top, p.topMaterial], [p.label, p.labelMaterial]].map(([geometry, material]) => {
    const mesh = new THREE.InstancedMesh(geometry, material, capacity);
    mesh.frustumCulled = false;
    mesh.castShadow = castShadow;
    mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  });
  const matrix = meshes[0].instanceMatrix;
  matrix.setUsage(THREE.DynamicDrawUsage);
  meshes[1].instanceMatrix = matrix;
  meshes[2].instanceMatrix = matrix;
  const zero = new THREE.Matrix4().makeScale(0, 0, 0);
  for (let i = 0; i < capacity; i++) zero.toArray(matrix.array, i * 16);
  matrix.needsUpdate = true;
  return {
    group, capacity,
    set(i, m) { (m || zero).toArray(matrix.array, i * 16); },
    commit() { matrix.needsUpdate = true; }
  };
}
