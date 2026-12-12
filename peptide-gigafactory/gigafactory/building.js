// The hero building around the assay hall: an epoxy floor with painted markings, insulated panel walls
// with a clerestory band, steel portal frames, the roof deck with skylights, high-bay lights, ducts,
// cable trays over the workcell rows, glazed partitions with robot doors, and the viewing mezzanine.
// Positions come from layout.js. setCutaway('open') lifts the roof and the services off for views from above.
import { BUILDING, HALL, ZONES, PARTITIONS, MEZZANINE, workcellPlacements } from './layout.js';
import { ENCLOSURE } from './workcells.js';

function seeded(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

export async function build(ctx) {
  const THREE = ctx.THREE;
  const group = new THREE.Group(); group.name = 'building';
  const roof = new THREE.Group(); roof.name = 'roof';
  const services = new THREE.Group(); services.name = 'services';
  group.add(roof, services);
  const { xMin, xMax, zMin, zMax, ridge, columnX } = BUILDING;
  const eaves = BUILDING.eaves;
  const width = xMax - xMin, length = zMax - zMin, cz = (zMin + zMax) / 2;
  const slope = Math.atan2(ridge - eaves, columnX);
  const rafterY = x => ridge - .25 - Math.abs(x) / columnX * (ridge - eaves);   // rafter centre line
  const deckY = x => rafterY(x) + .5;                                             // underside of the roof deck
  const frames = Array.from({ length: 13 }, (_, k) => zMin + k * length / 12);
  const anisotropy = Math.min(8, ctx.renderer.capabilities.getMaxAnisotropy());
  const lin = hex => new THREE.Color(hex).convertSRGBToLinear();
  const standard = (hex, roughness, metalness = 0, extra = {}) => new THREE.MeshStandardMaterial({ color: lin(hex), roughness, metalness, ...extra });
  const placements = workcellPlacements(THREE);
  const random = seeded(11);

  // Geometry helpers: boxes placed by position and rotation, merged into one non-indexed geometry.
  const place = (geometry, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0) =>
    [geometry, new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz)), new THREE.Vector3(1, 1, 1))];
  const box = (w, h, d, x, y, z, rx, ry, rz) => place(new THREE.BoxGeometry(w, h, d), x, y, z, rx, ry, rz);
  function merge(items) {
    const parts = items.map(([g, m]) => { const n = g.index ? g.toNonIndexed() : g.clone(); n.applyMatrix4(m); return n; });
    const count = parts.reduce((n, p) => n + p.attributes.position.count, 0);
    const position = new Float32Array(count * 3), normal = new Float32Array(count * 3), uv = new Float32Array(count * 2);
    let o = 0;
    for (const p of parts) {
      position.set(p.attributes.position.array, o * 3);
      normal.set(p.attributes.normal.array, o * 3);
      if (p.attributes.uv) uv.set(p.attributes.uv.array, o * 2);
      o += p.attributes.position.count;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(position, 3));
    g.setAttribute('normal', new THREE.BufferAttribute(normal, 3));
    g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    g.computeBoundingBox(); g.computeBoundingSphere();
    return g;
  }
  const matrix = (x, y, z, rx = 0, ry = 0, rz = 0, sx = 1, sy = 1, sz = 1) =>
    new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz)), new THREE.Vector3(sx, sy, sz));
  function add(geometry, material, { cast = false, receive = true, parent = group, position, rotation } = {}) {
    const mesh = new THREE.Mesh(geometry, material);
    if (position) mesh.position.set(...position);
    if (rotation) mesh.rotation.set(...rotation);
    mesh.castShadow = cast; mesh.receiveShadow = receive;
    parent.add(mesh);
    return mesh;
  }
  function instances(geometry, material, matrices, { cast = false, receive = true, parent = group } = {}) {
    const mesh = new THREE.InstancedMesh(geometry, material, matrices.length);
    matrices.forEach((m, i) => mesh.setMatrixAt(i, m));
    mesh.instanceMatrix.needsUpdate = true;
    mesh.castShadow = cast; mesh.receiveShadow = receive;
    mesh.frustumCulled = false;   // instances spread far beyond the geometry's own bounds
    parent.add(mesh);
    return mesh;
  }
  const metrePlane = (w, h) => {   // a plane whose UVs count metres, for repeating textures
    const g = new THREE.PlaneGeometry(w, h), uv = g.attributes.uv;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * w, uv.getY(i) * h);
    return g;
  };
  const texture = (canvas, repeat) => {
    const t = new THREE.CanvasTexture(canvas);
    t.encoding = THREE.sRGBEncoding; t.anisotropy = anisotropy;
    if (repeat) t.wrapS = t.wrapT = THREE.RepeatWrapping;
    return t;
  };

  // Epoxy floor: trowel mottling, saw cuts, and the painted markings of the assay hall.
  function floorTexture() {
    const W = 1024, H = Math.round(W * length / width);
    const canvas = document.createElement('canvas'); canvas.width = W; canvas.height = H;
    const g = canvas.getContext('2d');
    const X = x => (x - xMin) / width * W, Z = z => (z - zMin) / length * H, S = m => m * W / width;
    g.fillStyle = '#a4afb9'; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 1400; i++) {
      const x = random() * W, y = random() * H, r = 18 + random() * 110;
      const tone = random() < .5 ? '255,255,255' : '57,69,85';
      const gradient = g.createRadialGradient(x, y, 0, x, y, r);
      gradient.addColorStop(0, `rgba(${tone},${.025 + random() * .045})`); gradient.addColorStop(1, `rgba(${tone},0)`);
      g.fillStyle = gradient; g.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    for (let i = 0; i < 90000; i++) { g.fillStyle = random() < .5 ? 'rgba(255,255,255,.06)' : 'rgba(0,0,0,.06)'; g.fillRect(random() * W, random() * H, 1, 1); }
    g.strokeStyle = 'rgba(55,62,60,.3)'; g.lineWidth = 1.2;
    for (const z of frames) { g.beginPath(); g.moveTo(0, Z(z)); g.lineTo(W, Z(z)); g.stroke(); }
    for (const x of [-6.75, 6.75]) { g.beginPath(); g.moveTo(X(x), 0); g.lineTo(X(x), H); g.stroke(); }
    const assay = ZONES.assay, z0 = assay.zMin + .3, z1 = assay.zMax - .3;
    const edge = HALL.laneOrigin - ENCLOSURE.x1;                 // aisle face of the workcell enclosures
    g.fillStyle = '#779ab5';                                       // aisle edge lines
    for (const side of [-1, 1]) g.fillRect(X(side * (edge - .14)) - S(.05), Z(z0), S(.1), Z(z1) - Z(z0));
    g.fillStyle = 'rgba(244,245,243,.92)';                         // dashed centre line between the robot lanes
    for (let z = z0 + .5; z < z1 - 1; z += 2) g.fillRect(X(0) - S(.04), Z(z), S(.08), S(1));
    g.strokeStyle = 'rgba(244,245,243,.92)'; g.lineWidth = S(.045);   // docking boxes at every load port
    for (const p of placements) g.strokeRect(X(p.dock.x - .42), Z(p.dock.z - .52), S(.84), S(1.04));
    const back = HALL.laneOrigin - ENCLOSURE.x0;                   // back end of the workcells
    for (const side of [-1, 1]) {                                  // green service walkways behind the rows
      const a = Math.min(side * (back + .45), side * (xMax - .5)), b = Math.max(side * (back + .45), side * (xMax - .5));
      g.fillStyle = 'rgba(91,144,178,.84)'; g.fillRect(X(a), Z(z0), S(b - a), Z(z1) - Z(z0));
      g.fillStyle = 'rgba(244,245,243,.9)'; g.fillRect(X(a), Z(z0), S(.07), Z(z1) - Z(z0)); g.fillRect(X(b) - S(.07), Z(z0), S(.07), Z(z1) - Z(z0));
    }
    g.fillStyle = 'rgba(244,245,243,.9)';                          // crossings at the robot doors
    for (const p of PARTITIONS) for (let x = -2.4; x < 2.4; x += .8) g.fillRect(X(x), Z(p.z < 0 ? p.z + .3 : p.z - 1.8), S(.4), S(1.5));
        // Soft ambient occlusion at the enclosure bases and edges of the hall.
    g.save();
    for (const [blur,opacity,inside] of [[.54,.19,.12],[.17,.17,.21]]) {
      g.fillStyle='rgba(20,34,53,'+opacity+')';
      g.filter='blur('+S(blur)+'px)';
      for (const p of placements) {
        const mid=p.toWorld((ENCLOSURE.x0+ENCLOSURE.x1)/2,0,(ENCLOSURE.z0+ENCLOSURE.z1)/2);
        const a=(ENCLOSURE.x1-ENCLOSURE.x0)/2-inside,b=(ENCLOSURE.z1-ENCLOSURE.z0)/2-inside;
        g.fillRect(X(mid.x-a), Z(mid.z-b), S(2*a), S(2*b));
      }
    }
    g.restore();
    const shade=g.createLinearGradient(0,0,W,0);
    for(const [x,a] of [[0,.36],[.03,.07],[.14,0],[.84,0],[.97,.07],[1,.35]])shade.addColorStop(x,'rgba(23,41,61,'+a+')');
    g.fillStyle=shade; g.fillRect(0,0,W,H);
    // Broad bands of light from the roof. Clip them to the floor paint.
    g.save(); g.transform(1,-.2,0,1,0,0);
    for(let y=-H/10;y<H*1.15;y+=S(6.5)){
      const sun=g.createLinearGradient(0,y,0,y+S(6.5));
      for(const [q,a] of [[0,0],[.11,.02],[.22,.12],[.5,.095],[.63,.01],[1,0]])sun.addColorStop(q,'rgba(238,249,255,'+a+')');
      g.fillStyle=sun;g.fillRect(0,y,W,S(6.5));
    }
    g.restore();

    return texture(canvas);
  }
  function panelTexture() {           // insulated wall panels, one seam per metre
    const c = document.createElement('canvas'); c.width = 128; c.height = 4;
    const g = c.getContext('2d');
    g.fillStyle = '#e6ebef'; g.fillRect(0, 0, 128, 4);
    g.fillStyle = 'rgba(0,0,0,.18)'; g.fillRect(0, 0, 2, 4);
    g.fillStyle = 'rgba(255,255,255,.55)'; g.fillRect(2, 0, 1, 4);
    g.fillStyle = 'rgba(0,0,0,.035)'; g.fillRect(40, 0, 6, 4); g.fillRect(84, 0, 6, 4);
    return texture(c, true);
  }
  function deckTexture() {            // trapezoidal roof sheeting seen from below
    const c = document.createElement('canvas'); c.width = 4; c.height = 32;
    const g = c.getContext('2d');
    for (let y = 0; y < 32; y++) { const v = Math.round(255 * (.8 + .2 * Math.max(0, Math.cos(y / 32 * 2 * Math.PI)))); g.fillStyle = `rgb(${v},${v},${v})`; g.fillRect(0, y, 4, 1); }
    return texture(c, true);
  }

  const M = {
    floor: new THREE.MeshStandardMaterial({ map: floorTexture(), roughness: .36, metalness: 0, envMapIntensity: .5 }),
    ground: standard('#edf1f5', .95, 0, { envMapIntensity: .2 }),
    wall: new THREE.MeshStandardMaterial({ map: panelTexture(), roughness: .72, metalness: .05, envMapIntensity: .35, side: THREE.DoubleSide }),
    clerestory: new THREE.MeshBasicMaterial({ color: new THREE.Color(1.22, 1.28, 1.34), side: THREE.DoubleSide }),
    steel: standard('#d0d9e1', .55, .25, { envMapIntensity: .6 }),
    deckSteel: standard('#b3b8b6', .7, .2),
    deck: new THREE.MeshStandardMaterial({ map: deckTexture(), color: lin('#e2e5e3'), roughness: .7, metalness: .35, envMapIntensity: .45, side: THREE.DoubleSide }),
    skylight: new THREE.MeshBasicMaterial({ color: new THREE.Color(1.5, 1.55, 1.6), side: THREE.DoubleSide }),
    fixture: standard('#eceeec', .45, .2),
    lens: new THREE.MeshStandardMaterial({ color: lin('#ffffff'), emissive: new THREE.Color(1, .98, .95), emissiveIntensity: 3.4, roughness: .3 }),
    duct: standard('#c8ced0', .3, .9, { envMapIntensity: 1.1 }),
    galvanised: standard('#b3b8b7', .42, .8, { envMapIntensity: .9 }),
    rod: standard('#878e90', .5, .7),
    aluminium: standard('#c3c8ca', .35, .85, { envMapIntensity: 1 }),
    kick: standard('#e8eae7', .6, 0),
    safety: standard('#84a8c0', .5, .1),
    glass: new THREE.MeshPhysicalMaterial({ color: lin('#e6f0f1'), roughness: .05, metalness: 0, transparent: true, opacity: .1, envMapIntensity: .9, depthWrite: false, side: THREE.DoubleSide })
  };

  // Floor slab and the ground outside.
  add(new THREE.PlaneGeometry(width, length), M.floor, { position: [(xMin + xMax) / 2, -.003, cz], rotation: [-Math.PI / 2, 0, 0] });
  add(new THREE.PlaneGeometry(4000, 4000), M.ground, { position: [0, -.04, 0], rotation: [-Math.PI / 2, 0, 0] });

  // Walls: long walls with a clerestory band, gable end walls.
  const wallTop = deckY(xMax) + .06, band = [6.2, 7.6];
  for (const side of [-1, 1]) {
    const x = side * xMax, ry = -side * Math.PI / 2;
    add(metrePlane(length, band[0]), M.wall, { position: [x, band[0] / 2, cz], rotation: [0, ry, 0], cast: true });
    add(new THREE.PlaneGeometry(length, band[1] - band[0]), M.clerestory, { position: [x - side * .02, (band[0] + band[1]) / 2, cz], rotation: [0, ry, 0], receive: false });
    add(metrePlane(length, wallTop - band[1]), M.wall, { position: [x, (band[1] + wallTop) / 2, cz], rotation: [0, ry, 0] });
  }
  const mullions = [];
  for (const side of [-1, 1]) for (let z = zMin + .75; z < zMax; z += 1.5) mullions.push(matrix(side * (xMax - .04), (band[0] + band[1]) / 2, z));
  instances(merge([box(.06, band[1] - band[0], .07)]), M.aluminium, mullions);
  const gable = new THREE.Shape();
  gable.moveTo(xMin, 0); gable.lineTo(xMax, 0); gable.lineTo(xMax, wallTop); gable.lineTo(0, deckY(0) + .06); gable.lineTo(xMin, wallTop); gable.closePath();
  const gableGeometry = new THREE.ShapeGeometry(gable);
  for (const z of [zMin, zMax]) add(gableGeometry, M.wall, { position: [0, 0, z], cast: true });

  // Portal frames: I-section columns and rafters on 13 frame lines.
  const columnHeight = rafterY(columnX);
  const column = merge([box(.32, columnHeight, .022, 0, columnHeight / 2, -.17), box(.32, columnHeight, .022, 0, columnHeight / 2, .17),
    box(.018, columnHeight, .32, 0, columnHeight / 2, 0), box(.55, .03, .55, 0, .015, 0)]);
  instances(column, M.steel, frames.flatMap(z => [-1, 1].map(side => matrix(side * columnX, 0, z))), { cast: true });
  const rafterLength = Math.hypot(columnX, ridge - eaves) + .1;
  const rafter = merge([box(rafterLength, .022, .24, 0, .265, 0), box(rafterLength, .022, .24, 0, -.265, 0), box(rafterLength, .51, .014, 0, 0, 0)]);
  instances(rafter, M.steel, frames.flatMap(z => [-1, 1].map(side => matrix(side * columnX / 2, (rafterY(0) + rafterY(columnX)) / 2, z, 0, 0, -side * slope))), { parent: roof });
  const purlin = merge([box(.09, .2, length - .3)]);
  const purlins = [];
  for (const side of [-1, 1]) for (let i = 0; i < 9; i++) { const ax = (i + .5) / 9 * columnX; purlins.push(matrix(side * ax, rafterY(ax) + .375, cz, 0, 0, -side * slope)); }
  instances(purlin, M.steel, purlins, { parent: roof });

  // Roof deck, seen from below, with skylight strips.
  const deckSpan = xMax / Math.cos(slope) + .05;
  const deckGeometry = metrePlane(deckSpan, length);
  { const uv = deckGeometry.attributes.uv; for (let i = 0; i < uv.count; i++) uv.setY(i, uv.getY(i) / .25); }
  deckGeometry.rotateX(Math.PI / 2);
  for (const side of [-1, 1]) add(deckGeometry, M.deck, { parent: roof, position: [side * xMax / 2, deckY(xMax / 2), cz], rotation: [0, 0, -side * slope] });
  const skylight = new THREE.PlaneGeometry(1.7, 6.0); skylight.rotateX(Math.PI / 2);
  const skylights = [];
  for (const side of [-1, 1]) for (let k = 0; k < 8; k++) skylights.push(matrix(side * 6.0, deckY(6.0) - .03, zMin + 4.875 + k * 9.75, 0, 0, -side * slope));
  instances(skylight, M.skylight, skylights, { parent: roof, receive: false });

  // High-bay LED lights in five rows, hung on rods from the deck.
  const lightY = 6.6, fixtures = [], rods = [];
  for (const x of [-8.6, -4.3, 0, 4.3, 8.6]) for (let z = zMin + 2; z < zMax - 1.5; z += 3.2) {
    fixtures.push(matrix(x, lightY, z));
    const rod = deckY(x) - lightY - .04;
    for (const dx of [-.5, .5]) rods.push(matrix(x + dx, lightY + .04 + rod / 2, z, 0, 0, 0, 1, rod, 1));
  }
  instances(merge([box(1.3, .07, .28)]), M.fixture, fixtures, { parent: services, receive: false });
  instances(merge([box(1.22, .012, .2, 0, -.041, 0)]), M.lens, fixtures, { parent: services, receive: false });
  instances(new THREE.CylinderGeometry(.006, .006, 1, 6), M.rod, rods, { parent: services, receive: false });

  // Supply ducts over the workcell rows, with flanged joints, hangers and diffusers.
  const ductY = 7.7, ductR = .42, ductLength = length - 1;
  const ductRuns = [-6.2, 6.2];
  for (const x of ductRuns) add(new THREE.CylinderGeometry(ductR, ductR, ductLength, 32, 1, true), M.duct, { parent: services, position: [x, ductY, cz], rotation: [Math.PI / 2, 0, 0], receive: false });
  const flanges = [], hangers = [], diffusers = [];
  for (const x of ductRuns) for (let z = zMin + 1; z < zMax - 1; z += 3) {
    flanges.push(matrix(x, ductY, z, Math.PI / 2, 0, 0));
    const h = deckY(x) - (ductY + ductR);
    hangers.push(matrix(x, ductY + ductR + h / 2, z + .4, 0, 0, 0, 1, h, 1));
  }
  for (const x of ductRuns) for (let z = zMin + 2.5; z < zMax - 2; z += 6.5) diffusers.push(matrix(x, ductY - ductR - .16, z));
  instances(new THREE.CylinderGeometry(ductR + .025, ductR + .025, .05, 32, 1, true), M.galvanised, flanges, { parent: services, receive: false });
  instances(new THREE.CylinderGeometry(.008, .008, 1, 6), M.rod, hangers, { parent: services, receive: false });
  instances(merge([place(new THREE.CylinderGeometry(.11, .11, .2, 20), 0, .1, 0), place(new THREE.CylinderGeometry(.2, .24, .12, 24), 0, -.04, 0)]), M.duct, diffusers, { parent: services, receive: false });

  // Cable trays above the back of each workcell row, with a drop into every workcell.
  const trayX = HALL.laneOrigin - ENCLOSURE.x0 - .55, trayY = 3.35;
  const rowZ = placements.map(p => p.z), trayZ0 = Math.min(...rowZ) - 1.8, trayZ1 = Math.max(...rowZ) + 1.8, trayLength = trayZ1 - trayZ0;
  const tray = merge([box(.46, .016, trayLength), box(.016, .1, trayLength, -.225, .05, 0), box(.016, .1, trayLength, .225, .05, 0)]);
  instances(tray, M.galvanised, [-1, 1].map(side => matrix(side * trayX, trayY, (trayZ0 + trayZ1) / 2)), { parent: services });
  const drops = placements.map(p => matrix(p.east ? trayX : -trayX, (trayY + ENCLOSURE.height) / 2, p.z + .3, 0, 0, 0, 1, trayY - ENCLOSURE.height, 1));
  instances(new THREE.CylinderGeometry(.032, .032, 1, 10), M.rod, drops, { parent: services, receive: false });
  const trayRods = [];
  for (const side of [-1, 1]) for (let z = trayZ0 + .6; z < trayZ1; z += 2.8) {
    const h = deckY(trayX) - trayY;
    for (const dx of [-.25, .25]) trayRods.push(matrix(side * trayX + dx, trayY + h / 2, z, 0, 0, 0, 1, h, 1));
  }
  instances(new THREE.CylinderGeometry(.007, .007, 1, 6), M.rod, trayRods, { parent: services, receive: false });

  // Glazed partitions between the zones, each with a robot door.
  const posts = [], doorPosts = [];
  for (const p of PARTITIONS) {
    const h = p.height, [d0, d1] = p.door;
    for (const [a, b] of [[xMin, d0], [d1, xMax]]) {
      const w = b - a, mid = (a + b) / 2;
      add(new THREE.BoxGeometry(w, .3, .06), M.kick, { position: [mid, .15, p.z], cast: true });
      add(new THREE.PlaneGeometry(w, h - .3), M.glass, { position: [mid, (h + .3) / 2, p.z], receive: false });
      add(new THREE.BoxGeometry(w, .07, .1), M.aluminium, { position: [mid, h - .035, p.z] });
      add(new THREE.BoxGeometry(w, .05, .08), M.aluminium, { position: [mid, 2.3, p.z] });
      const n = Math.max(1, Math.round(w / 1.35));
      for (let i = 0; i <= n; i++) posts.push(matrix(a + i * w / n, h / 2, p.z));
    }
    add(new THREE.BoxGeometry(d1 - d0, .25, .12), M.aluminium, { position: [(d0 + d1) / 2, 2.95, p.z], cast: true });
    add(new THREE.PlaneGeometry(d1 - d0, h - 3.08), M.glass, { position: [(d0 + d1) / 2, (h + 3.08) / 2, p.z], receive: false });
    for (const x of [d0, d1]) doorPosts.push(matrix(x, h / 2, p.z));
  }
  instances(merge([box(.06, 1, .1)]), M.aluminium, posts.map(m => m.clone().scale(new THREE.Vector3(1, PARTITIONS[0].height, 1))), { cast: true });
  instances(merge([box(.14, 1, .14)]), M.safety, doorPosts.map(m => m.clone().scale(new THREE.Vector3(1, PARTITIONS[0].height, 1))), { cast: true });

  // Viewing mezzanine over the south partition: deck, fascia, railings on both edges, columns.
  const mz = MEZZANINE, deckDepth = mz.zMax - mz.zMin, mzc = (mz.zMin + mz.zMax) / 2;
  add(new THREE.BoxGeometry(mz.xMax - mz.xMin, .22, deckDepth), M.deckSteel, { position: [0, mz.deck - .11, mzc], cast: true });
  add(new THREE.BoxGeometry(mz.xMax - mz.xMin, .45, .06), M.kick, { position: [0, mz.deck - .225, mz.zMin - .03], cast: true });
  const railPosts = [];
  for (const z of [mz.zMin + .05, mz.zMax - .05]) {
    add(new THREE.BoxGeometry(mz.xMax - mz.xMin, .05, .07), M.aluminium, { position: [0, mz.deck + 1.1, z] });
    add(new THREE.BoxGeometry(mz.xMax - mz.xMin, .1, .02), M.safety, { position: [0, mz.deck + .05, z] });
    add(new THREE.PlaneGeometry(mz.xMax - mz.xMin, .9), M.glass, { position: [0, mz.deck + .6, z], receive: false });
    for (let x = mz.xMin + .2; x <= mz.xMax - .2; x += 1.5) railPosts.push(matrix(x, mz.deck + .55, z));
  }
  instances(merge([box(.05, 1.1, .05)]), M.aluminium, railPosts);
  instances(merge([box(.25, mz.deck - .22, .25, 0, (mz.deck - .22) / 2, 0)]), M.steel, [-9.5, -5.2, 5.2, 9.5].map(x => matrix(x, 0, mz.zMax - .2)), { cast: true });

  group.updateMatrixWorld(true);
  return {
    group,
    setCutaway(mode) { const open = mode === 'open'; roof.visible = !open; services.visible = !open; },
    update() {}
  };
}
