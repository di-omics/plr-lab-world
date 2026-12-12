// Photographic look for the factory explorer: linear-light rendering, a studio
// environment for reflections, and physically based finishes.
// THREE is the classic r128 global loaded from hall/three.min.js.

export function configureRenderer(renderer) {
  const THREE = window.THREE;
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1;
  renderer.physicallyCorrectLights = true;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  // Shadows are re-rendered only when something that casts them has moved.
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
}

// The environment is a 128 x 64 Radiance (RGBE) average of a photographed
// studio: Photo Studio 01 from Poly Haven, CC0.
export async function loadStudioEnvironment(renderer, url) {
  const THREE = window.THREE;
  const response = await fetch(url);
  if (!response.ok) throw new Error('Missing studio lighting');
  const rgbe = new Uint8Array(await response.arrayBuffer());
  const width = 128, height = 64;
  if (rgbe.length !== width * height * 4) throw new Error('Unexpected studio lighting size');
  const radiance = new Float32Array(width * height * 4);
  for (let i = 0; i < radiance.length; i += 4) {
    const scale = Math.pow(2, rgbe[i + 3] - 136);
    radiance[i] = rgbe[i] * scale;
    radiance[i + 1] = rgbe[i + 1] * scale;
    radiance[i + 2] = rgbe[i + 2] * scale;
    radiance[i + 3] = 1;
  }
  const floatLinear = renderer.capabilities.isWebGL2 ? renderer.extensions.has('OES_texture_float_linear') : renderer.extensions.has('OES_texture_float') && renderer.extensions.has('OES_texture_float_linear');
  const panorama = new THREE.DataTexture(radiance, width, height, THREE.RGBAFormat, THREE.FloatType);
  panorama.mapping = THREE.EquirectangularReflectionMapping;
  panorama.minFilter = panorama.magFilter = floatLinear ? THREE.LinearFilter : THREE.NearestFilter;
  panorama.flipY = true;
  panorama.needsUpdate = true;
  const filter = new THREE.PMREMGenerator(renderer);
  const target = filter.fromEquirectangular(panorama);
  filter.dispose();
  panorama.dispose();
  return target.texture;
}

const converted = new Map();

function linear(color) {
  return color ? color.clone().convertSRGBToLinear() : new window.THREE.Color(1, 1, 1);
}

function colourMap(texture, renderer) {
  if (!texture) return null;
  const THREE = window.THREE;
  if (texture.encoding !== THREE.sRGBEncoding) {
    texture.encoding = THREE.sRGBEncoding;
    texture.anisotropy = Math.min(8, renderer ? renderer.capabilities.getMaxAnisotropy() : 4);
    texture.needsUpdate = true;
  }
  return texture;
}

// Convert an exported material into its physically based counterpart. The
// export mixes Standard finishes (already tuned), Phong glass and panels,
// Lambert consumables and unlit decals.
export function photoMaterial(source, renderer) {
  const THREE = window.THREE;
  if (converted.has(source.uuid)) return converted.get(source.uuid);
  let material;
  const map = colourMap(source.map, renderer);
  if (source.isMeshStandardMaterial) {
    material = source.clone();
    material.color.copy(linear(source.color));
    material.map = map;
  } else if (source.isMeshPhongMaterial && source.transparent) {
    // Enclosure glazing and clear plastic.
    material = new THREE.MeshPhysicalMaterial({
      color: linear(source.color), map, transparent: true, opacity: Math.min(.5, source.opacity * .85),
      roughness: .06, metalness: 0, envMapIntensity: 1.15, depthWrite: false, side: source.side
    });
  } else if (source.isMeshPhongMaterial) {
    material = new THREE.MeshStandardMaterial({
      color: linear(source.color), map, roughness: map ? .46 : .38, metalness: .04, envMapIntensity: .55, side: source.side
    });
  } else if (source.isMeshLambertMaterial) {
    material = new THREE.MeshStandardMaterial({ color: linear(source.color), roughness: .62, metalness: 0, envMapIntensity: .3, side: source.side });
  } else if (source.isMeshBasicMaterial) {
    material = source.clone();
    material.color.copy(linear(source.color));
    material.map = map;
  } else {
    material = source.clone();
  }
  material.userData.decal = Boolean(source.isMeshBasicMaterial && source.transparent && source.map);
  material.userData.glass = Boolean(source.transparent && !material.userData.decal);
  converted.set(source.uuid, material);
  return material;
}

// A tileable value-noise texture, used to break up the floor's reflections.
export function noiseTexture(size, seed) {
  const THREE = window.THREE;
  const data = new Uint8Array(size * size * 4);
  let state = seed >>> 0 || 1;
  const random = () => ((state = Math.imul(state ^ (state >>> 15), 2246822507) ^ Math.imul(state ^ (state >>> 13), 3266489909)) >>> 0) / 4294967296;
  const octaves = [[4, .5], [8, .25], [16, .15], [32, .1]];
  const grids = octaves.map(([cells]) => Float32Array.from({ length: cells * cells }, random));
  const smooth = t => t * t * (3 - 2 * t);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    let value = 0;
    octaves.forEach(([cells, weight], index) => {
      const gx = x / size * cells, gy = y / size * cells;
      const x0 = Math.floor(gx), y0 = Math.floor(gy), fx = smooth(gx - x0), fy = smooth(gy - y0);
      const at = (ix, iy) => grids[index][(iy % cells) * cells + (ix % cells)];
      value += weight * ((at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx) * (1 - fy) + (at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx) * fy);
    });
    const byte = Math.max(0, Math.min(255, Math.round(value * 255)));
    const i = (y * size + x) * 4;
    data[i] = data[i + 1] = data[i + 2] = byte; data[i + 3] = 255;
  }
  const texture = new THREE.DataTexture(data, size, size, THREE.RGBAFormat);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.magFilter = THREE.LinearFilter;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}
