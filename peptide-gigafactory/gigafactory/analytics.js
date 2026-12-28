// Stability and LC-MS bay: the analytical zone at the north end of the hero building
// (layout.ZONES.analytics: x -13.5..13.5, z -33..-21.5). Proposed, simulated equipment.
//
// North band: eight LC-MS systems (x = -10.5 ... 10.5, 3 m pitch). Each bench backs onto a
// service spine that carries nitrogen, exhaust and power. The UHPLC autosampler sits at the
// bench front; its plate drawer slides out to the port (nest top 0.80 m, z -28.75) facing the
// robot corridor, takes a plate and slides back in to load it.
// South band: the dedicated stability Hamilton STAR (kit mesh) on a low table with its bench
// arm, a small plate hotel and a plate sealer. A shuttle runs out of the STAR's east side wall
// and presents sealed plates at the star port (x -7.0, z -24.05). A matrix preparation bench
// with plasma, gastric and intestinal fluid stands against the partition.
// The corridor z -28.4..-24.4 is left completely clear (travel line z -26.4).
import {
  bakeBatches, mergeParts, finish, standard, lin, parts, instanced, roundedBox, cylinder,
  mat4, rng, lerp, smooth, smoother, cyclic, canvasTexture, contactShadow
} from './common.js';
import { ANALYTICS } from './layout.js';

const FONT = '"Helvetica Neue", Helvetica, Arial, sans-serif';

// ---- Layout of the bay ------------------------------------------------------------------
const LCMS_X = ANALYTICS.lcmsPorts.map(port => port.x);
const PORT_Z = ANALYTICS.lcmsPorts[0].z;            // -28.75: drawer nest centre when open
const DOCK_Z = ANALYTICS.lcmsDocks[0].z;            // -27.65
const NEST_Y = 0.80;                                // nest top: the robots' hand-over height
const BENCH_FRONT = -28.95, BENCH_DEPTH = 0.85, BENCH_TOP = 0.72;
const BENCH_BACK = BENCH_FRONT - BENCH_DEPTH;       // -29.80
const SPINE_FRONT = BENCH_BACK - 0.10, SPINE_DEPTH = 0.30, SPINE_H = 2.45;
const SPINE_Z = SPINE_FRONT - SPINE_DEPTH / 2;
const SPINE_END = 12.0;
const STACK_FRONT = BENCH_FRONT - 0.012;
const DRAWER_FACE = 0.093;                          // drawer front face, ahead of the nest centre
const DRAWER_CLOSED_Z = STACK_FRONT - DRAWER_FACE;
const MS = { x: 0.80, w: 0.88, d: 0.78, y0: BENCH_TOP + 0.012, h: 0.66 };
MS.front = STACK_FRONT - 0.006; MS.z = MS.front - MS.d / 2; MS.back = MS.front - MS.d;

// Stability STAR: the kit workcell turned 180 deg so the STAR's front faces the corridor. Its table
// is lowered so the deck sits just under the hand-over height; a shuttle runs along the front of
// the deck and straight out of the east side wall to the star port.
const STAR_PORT = ANALYTICS.starPort, STAR_DOCK = ANALYTICS.starDock;
const STAR_X = STAR_PORT.x - 1.0;                   // port is 1.0 m east of the STAR centre (local x -1.0)
const STAR_Z = STAR_PORT.z + 0.30;                  // and 0.30 m in front of it (local z +0.30)
const TABLE_TOP = 0.652, STAR_DROP = 0.8 - TABLE_TOP, TABLE_SCALE = TABLE_TOP / 0.8;
const SHUTTLE_IN = STAR_X + 0.68, SHUTTLE_OUT = STAR_PORT.x;
const PREP = { x0: -12.8, x1: -10.8, z0: -22.30, z1: -21.62, top: 0.90 };

const STATES = ['idle', 'reserved', 'ready', 'acknowledged', 'held', 'fault'];
const STATE_RGB = {
  idle: [0.30, 0.34, 0.36], reserved: [0.22, 0.55, 1.75], ready: [0.25, 1.6, 0.5],
  acknowledged: [0.55, 1.35, 1.5], held: [1.7, 0.9, 0.12], fault: [1.75, 0.16, 0.1]
};

// ---- Small geometry helpers -------------------------------------------------------------
const I4 = () => new window.THREE.Matrix4();

function tube(points, radius, tubular = 24, radial = 8) {
  const THREE = window.THREE;
  const curve = new THREE.CatmullRomCurve3(points.map(p => new THREE.Vector3(p[0], p[1], p[2])), false, 'centripetal');
  return new THREE.TubeGeometry(curve, tubular, radius, radial, false);
}

// A plane w x h whose UVs cover one cell [u0, v0, u1, v1] of an atlas.
function quad(w, h, rect) {
  const g = new window.THREE.PlaneGeometry(w, h);
  const uv = g.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, lerp(rect[0], rect[2], uv.getX(i)), lerp(rect[1], rect[3], uv.getY(i)));
  return g;
}

// Part of a cylinder's side (a wrap-around label) facing +z, UVs on an atlas cell.
function wrap(radius, height, arc, rect, segments = 12) {
  const g = new window.THREE.CylinderGeometry(radius, radius, height, segments, 1, true, -arc / 2, arc);
  const uv = g.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, lerp(rect[0], rect[2], uv.getX(i)), lerp(rect[1], rect[3], uv.getY(i)));
  return g;
}

const planeCache = new Map();
function flatPlane(w, d) {
  const key = w + ':' + d;
  if (!planeCache.has(key)) {
    const g = new window.THREE.PlaneGeometry(w, d);
    g.rotateX(-Math.PI / 2);
    planeCache.set(key, g);
  }
  return planeCache.get(key);
}

// Shelf-packs drawings into one canvas texture. items: [{ key, w, h, draw(g, w, h) }].
function atlas(width, height, items, renderer) {
  const rects = {};
  const pad = 4;
  const texture = canvasTexture(width, height, g => {
    let x = 0, y = 0, row = 0;
    for (const item of items) {
      if (x + item.w + pad > width) { x = 0; y += row + pad; row = 0; }
      g.save(); g.translate(x, y); g.beginPath(); g.rect(0, 0, item.w, item.h); g.clip();
      item.draw(g, item.w, item.h); g.restore();
      rects[item.key] = [(x + .5) / width, 1 - (y + item.h - .5) / height, (x + item.w - .5) / width, 1 - (y + .5) / height];
      x += item.w + pad; row = Math.max(row, item.h);
    }
  }, renderer);
  return { texture, rects };
}

// Bottle: cylindrical body, shoulder, neck and cap, with an optional liquid fill.
function bottle(p, M, x, y, z, r, h, liquid, cap, fill, seg) {
  p.cyl('glass', r, h, x, y + h / 2, z, 'y', seg);
  p.add('glass', cylinder(r * .42, r, r * .5, seg, true), mat4(x, y + h + r * .25, z));
  p.cyl('glass', r * .42, r * .28, x, y + h + r * .64, z, 'y', seg);
  p.cyl(cap, r * .5, r * .42, x, y + h + r * .99, z, 'y', seg);
  if (liquid) p.cyl(liquid, r - .0035, h * fill, x, y + .003 + h * fill / 2, z, 'y', seg);
  return y + h + r * 1.2;
}

// ---- Materials beyond the shared finishes -------------------------------------------------
function materials(THREE, renderer) {
  const transparent = (hex, opacity, roughness = .1) => {
    const m = new THREE.MeshStandardMaterial({ color: lin(hex), roughness, metalness: 0, transparent: true, opacity, envMapIntensity: .9, depthWrite: false });
    m.userData.glass = true;
    return m;
  };
  const shadowMap = contactShadow(1, 1, .4, .25).material.map;
  const contact = (opacity) => {
    const m = new THREE.MeshBasicMaterial({ map: shadowMap, transparent: true, opacity, depthWrite: false, color: 0x000000 });
    m.userData.decal = true;
    m.polygonOffset = true; m.polygonOffsetFactor = -1; m.polygonOffsetUnits = -2;
    return m;
  };
  return {
    benchTop: standard(0xc9cdca, .36, 0, .5),
    frame: finish('paintGrey'),
    peek: standard(0xd8c9a2, .42, 0, .4),
    capBlue: standard(0x2f5fae, .42, 0, .45),
    capRed: standard(0xb5453a, .45, 0, .4),
    capYellow: standard(0xd6a73a, .45, 0, .4),
    capGreen: standard(0x3f8f5a, .45, 0, .4),
    hdpe: standard(0xecede6, .62, 0, .3),
    iceBox: standard(0x5a87b8, .5, 0, .35),
    ice: standard(0xf2f5f6, .25, 0, .7),
    solvent: transparent(0xd8ecf2, .34, .06),
    plasma: transparent(0xd9aa45, .82, .18),
    gastric: transparent(0xe6edd8, .45, .08),
    intestinal: transparent(0xefe9d6, .86, .3),
    tubeBody: transparent(0xf1f3f1, .55, .2),
    foil: new THREE.MeshStandardMaterial({ map: foilTexture(renderer), color: lin(0xd8dcdf), roughness: .34, metalness: .55, envMapIntensity: .9 }),
    contact: contact(.5),
    contactSoft: contact(.32)
  };
}

function foilTexture(renderer) {
  return canvasTexture(256, 172, (g, w, h) => {
    g.fillStyle = '#c9cdd0'; g.fillRect(0, 0, w, h);
    const grad = g.createLinearGradient(0, 0, w, h);
    grad.addColorStop(0, 'rgba(255,255,255,.18)'); grad.addColorStop(1, 'rgba(0,0,0,.08)');
    g.fillStyle = grad; g.fillRect(0, 0, w, h);
    for (let r = 0; r < 8; r++) for (let c = 0; c < 12; c++) {
      const x = 22 + c * 19.3, y = 18 + r * 19.3;
      g.strokeStyle = 'rgba(90,96,100,.55)'; g.lineWidth = 1.6;
      g.beginPath(); g.arc(x, y, 7, 0, Math.PI * 2); g.stroke();
      g.strokeStyle = 'rgba(255,255,255,.5)'; g.lineWidth = 1;
      g.beginPath(); g.arc(x - .8, y - .8, 7, Math.PI, Math.PI * 1.6); g.stroke();
    }
  }, renderer);
}

// ---- One LC-MS system (system-local x, world y and z) -------------------------------------
function lcmsSystem(p, M, hi, A) {
  const seg = hi ? 20 : 12;
  const ZF = BENCH_FRONT, ZB = BENCH_BACK, BT = BENCH_TOP, zc = (ZF + ZB) / 2;
  const SF = STACK_FRONT, W = 0.45, D = 0.56, bodyD = D - 0.03, bodyZ = SF - 0.03 - bodyD / 2;
  const I = I4();

  // Bench: solid-surface top on a powder-coated frame, open at the front for the pump and carboy.
  p.box(M.benchTop, 2.6, 0.032, BENCH_DEPTH, 0, BT - 0.016, zc, 0, 0.008);
  const legX = 1.24;
  for (const sx of [-1, 1]) {
    for (const z of [ZF - 0.07, ZB + 0.07]) {
      p.box(M.frame, 0.05, BT - 0.052, 0.05, sx * legX, 0.02 + (BT - 0.052) / 2, z, 0, 0.008);
      p.cyl('rubber', 0.024, 0.02, sx * legX, 0.01, z, 'y', 12);
    }
    p.box(M.frame, 0.03, 0.06, BENCH_DEPTH - 0.19, sx * legX, BT - 0.062, zc);
    p.box(M.frame, 0.03, 0.04, BENCH_DEPTH - 0.19, sx * legX, 0.15, zc);
  }
  p.box(M.frame, 2.43, 0.06, 0.03, 0, BT - 0.062, ZF - 0.07);
  p.box(M.frame, 2.43, 0.06, 0.03, 0, BT - 0.062, ZB + 0.07);
  p.box(M.frame, 2.43, 0.04, 0.03, 0, 0.15, ZB + 0.07);

  // UHPLC stack: autosampler (bottom, with the robot drawer), column compartment, binary pump,
  // solvent tray. Modules 0.45 m wide with glossy front fascias.
  const body = (y0, h) => p.box('paintWhite', W, h - 0.004, bodyD, 0, y0 + h / 2, bodyZ, 0, 0.012);
  for (const sx of [-1, 1]) for (const z of [SF - 0.06, SF - 0.5]) p.box('blackPlastic', 0.04, 0.008, 0.04, sx * 0.18, BT + 0.004, z);
  const a0 = BT + 0.008, a1 = a0 + 0.30;
  body(a0, 0.30);
  p.box('panelWhite', W, 0.006, 0.03, 0, a0 + 0.003, SF - 0.015);                         // sill under the drawer
  for (const sx of [-1, 1]) p.box('panelWhite', 0.02, 0.126, 0.03, sx * 0.215, 0.797, SF - 0.015);
  p.box('panelWhite', W, a1 - 0.86, 0.03, 0, (0.86 + a1) / 2, SF - 0.015, 0, 0.008);       // upper fascia
  p.box('blackPlastic', 0.41, 0.126, 0.004, 0, 0.797, SF - 0.028);                         // drawer cavity
  p.box('blackPlastic', 0.32, 0.014, 0.003, 0, 0.873, SF + 0.0005);                        // light-bar recess
  p.add('screen', roundedBox(0.33, 0.112, 0.006, 0.003), mat4(-0.025, 0.952, SF + 0.001));  // black glass door
  p.cyl('anodised', 0.009, 0.008, 0.18, 0.905, SF + 0.004, 'z', 16);                         // power button

  const c0 = a1 + 0.002, c1 = c0 + 0.18;
  body(c0, 0.18);
  const wx0 = -0.19, wx1 = 0.13, wy0 = c0 + 0.032, wy1 = c1 - 0.03;
  p.box('panelWhite', W, c1 - wy1, 0.03, 0, (wy1 + c1) / 2, SF - 0.015);
  p.box('panelWhite', W, wy0 - c0, 0.03, 0, (c0 + wy0) / 2, SF - 0.015);
  p.box('panelWhite', wx0 + 0.225, wy1 - wy0, 0.03, (-0.225 + wx0) / 2, (wy0 + wy1) / 2, SF - 0.015);
  p.box('panelWhite', 0.225 - wx1, wy1 - wy0, 0.03, (wx1 + 0.225) / 2, (wy0 + wy1) / 2, SF - 0.015);
  p.box('blackPlastic', wx1 - wx0, wy1 - wy0, 0.003, (wx0 + wx1) / 2, (wy0 + wy1) / 2, SF - 0.028);
  p.box('aluminium', wx1 - wx0 - 0.03, 0.07, 0.004, (wx0 + wx1) / 2, (wy0 + wy1) / 2, SF - 0.025);   // heater plate
  for (const y of [wy0 + 0.035, wy0 + 0.082]) {
    p.cyl('stainless', 0.0075, 0.2, -0.03, y, SF - 0.016, 'x', 16);
    for (const sx of [-1, 1]) p.cyl('stainless', 0.0105, 0.016, -0.03 + sx * 0.108, y, SF - 0.016, 'x', 6);
  }
  p.box('glassTinted', wx1 - wx0, wy1 - wy0, 0.003, (wx0 + wx1) / 2, (wy0 + wy1) / 2, SF - 0.004);
  p.box('anodised', 0.012, 0.08, 0.016, 0.19, (c0 + c1) / 2 - 0.01, SF + 0.008, 0, 0.004);

  const b0 = c1 + 0.002, b1 = b0 + 0.28;
  body(b0, 0.28);
  p.box('panelWhite', W, 0.276, 0.03, 0, (b0 + b1) / 2, SF - 0.015, 0, 0.008);
  p.add('screen', roundedBox(0.17, 0.072, 0.006, 0.003), mat4(-0.085, b1 - 0.07, SF + 0.001));
  p.cyl('anodised', 0.02, 0.02, 0.12, b0 + 0.11, SF + 0.01, 'z', 20);
  p.cyl('stainless', 0.008, 0.014, 0.12, b0 + 0.11, SF + 0.026, 'z', 10);
  for (let k = 0; k < 3; k++) p.box('blackPlastic', 0.30, 0.005, 0.003, -0.04, b0 + 0.024 + k * 0.012, SF + 0.0005);

  const t0 = b1 + 0.002, top = t0 + 0.06;
  p.box('paintWhite', W, 0.06, D - 0.02, 0, t0 + 0.03, SF - (D - 0.02) / 2, 0, 0.012);
  const caps = [];
  for (const [x, z, big] of [[-0.162, SF - 0.12, 1], [-0.054, SF - 0.12, 1], [0.054, SF - 0.12, 1], [0.162, SF - 0.12, 1],
    [-0.115, SF - 0.36, 0], [0.0, SF - 0.36, 0], [0.115, SF - 0.36, 0]]) {
    const r = big ? 0.05 : 0.04, h = big ? 0.15 : 0.12;
    const capTop = bottle(p, M, x, top, z, r, h, M.solvent, M.capBlue, big ? 0.72 : 0.55, seg);
    caps.push([x, capTop, z]);
  }
  if (hi) for (const [x, capTop, z] of caps) {
    p.add(M.peek, tube([[x, capTop - 0.004, z], [x, capTop + 0.03, z - 0.02], [x * 0.7, capTop + 0.02, SF - 0.5],
      [x * 0.5, top - 0.02, SF - 0.575], [x * 0.4, b0 + 0.08, SF - 0.575]], 0.0018, 20, 5), I);
  }
  // Bottle labels (same on every system).
  for (const [k, [x, capTop, z]] of caps.slice(0, 4).entries()) {
    p.add(A.material, wrap(0.0505, 0.07, 1.5, A.rects['solvent' + k]), mat4(x, top + 0.075, z));
  }

  // Mass spectrometer: rounded body, glossy fascia with a dark visor, ion source on the front.
  for (const sx of [-1, 1]) for (const z of [MS.z - MS.d / 2 + 0.06, MS.z + MS.d / 2 - 0.06]) {
    p.box('blackPlastic', 0.05, 0.012, 0.05, MS.x + sx * (MS.w / 2 - 0.06), BT + 0.006, z);
  }
  p.box('paintWhite', MS.w, MS.h, MS.d - 0.03, MS.x, MS.y0 + MS.h / 2, MS.z - 0.015, 0, 0.045);
  p.box('panelWhite', MS.w - 0.02, MS.h - 0.04, 0.04, MS.x, MS.y0 + MS.h / 2 - 0.005, MS.front - 0.02, 0, 0.02);
  p.add('screen', roundedBox(MS.w - 0.12, 0.075, 0.008, 0.004), mat4(MS.x + 0.04, MS.y0 + MS.h - 0.10, MS.front + 0.002));
  p.box('paintGrey', MS.w - 0.16, 0.006, MS.d - 0.22, MS.x, MS.y0 + MS.h + 0.002, MS.z - 0.04, 0, 0.003);
  for (let k = 0; k < 7; k++) p.box('blackPlastic', 0.004, 0.012, 0.42, MS.x + MS.w / 2 + 0.0004, MS.y0 + 0.16 + k * 0.03, MS.z - 0.04);
  const sx = MS.x - MS.w / 2 + 0.16, sy = MS.y0 + 0.25, sf = MS.front;
  p.box('anodised', 0.25, 0.30, 0.03, sx, sy, sf + 0.01, 0, 0.012);                       // source interface plate
  p.cyl('stainless', 0.085, 0.13, sx, sy, sf + 0.02 + 0.065, 'z', 28);                     // spray chamber
  p.cyl('anodised', 0.07, 0.008, sx, sy, sf + 0.154, 'z', 28);                             // window ring
  p.cyl('screen', 0.058, 0.004, sx, sy, sf + 0.159, 'z', 28);                              // window
  p.cyl('stainless', 0.012, 0.07, sx, sy + 0.085 + 0.035, sf + 0.085, 'y', 12);           // ESI probe
  p.cyl('blackPlastic', 0.016, 0.014, sx, sy + 0.085 + 0.075, sf + 0.085, 'y', 12);
  for (const k of [-1, 1]) p.box('anodised', 0.02, 0.04, 0.03, sx + k * 0.09, sy - 0.07, sf + 0.06, 0, 0.005);
  p.box('anodised', 0.07, 0.07, 0.03, sx + 0.2, sy + 0.02, sf + 0.012, 0, 0.008);          // divert valve
  p.cyl('stainless', 0.012, 0.016, sx + 0.2, sy + 0.02, sf + 0.034, 'z', 12);
  if (hi) {
    p.add(M.peek, tube([[0.226, wy0 + 0.035, SF - 0.06], [0.28, wy0 + 0.05, SF - 0.02], [0.40, sy + 0.16, sf + 0.06],
      [sx, sy + 0.2, sf + 0.085], [sx, sy + 0.17, sf + 0.085]], 0.0016, 28, 5), I);
    p.add(M.peek, tube([[sx + 0.2, sy + 0.02, sf + 0.04], [sx + 0.12, sy + 0.1, sf + 0.07], [sx + 0.03, sy + 0.15, sf + 0.085]], 0.0014, 12, 5), I);
  }

  // Workstation: monitor, keyboard and mouse; the PC sits under the bench.
  const wx = -0.80;
  p.box('anodised', 0.24, 0.012, 0.18, wx, BT + 0.006, SF - 0.46, 0, 0.005);
  p.box('anodised', 0.05, 0.30, 0.025, wx, BT + 0.162, SF - 0.53, 0, 0.006);
  p.box('blackPlastic', 0.565, 0.345, 0.028, wx, BT + 0.39, SF - 0.50, 0, 0.008);
  p.box('blackPlastic', 0.44, 0.018, 0.145, wx, BT + 0.009, SF - 0.20, 0, 0.006);
  p.box('paintGrey', 0.41, 0.004, 0.12, wx, BT + 0.019, SF - 0.20, 0, 0.002);
  p.add('blackPlastic', roundedBox(0.062, 0.032, 0.105, 0.014), mat4(wx + 0.33, BT + 0.016, SF - 0.2));

  // Under the bench: dry scroll roughing pump, solvent waste carboy, PC.
  const px = MS.x, pz = ZB + 0.32;
  p.box('anodised', 0.54, 0.02, 0.34, px, 0.01, pz, 0, 0.004);
  p.box('paintWhite', 0.40, 0.26, 0.27, px - 0.04, 0.02 + 0.13, pz, 0, 0.03);
  p.box('blackPlastic', 0.30, 0.12, 0.004, px - 0.04, 0.15, pz + 0.136);
  p.cyl('darkGrey', 0.075, 0.15, px + 0.235, 0.12, pz, 'x', 24);
  p.cyl('blackPlastic', 0.079, 0.02, px + 0.32, 0.12, pz, 'x', 24);
  p.add('stainless', tube([[px - 0.12, 0.29, pz], [px - 0.12, 0.42, pz - 0.08], [px - 0.06, 0.58, ZB - 0.05],
    [px, BT + 0.06, ZB - 0.05], [px, BT + 0.2, MS.back - 0.02]], 0.022, hi ? 28 : 14, hi ? 10 : 6), I);
  p.box(M.hdpe, 0.2, 0.30, 0.2, 0.0, 0.16, ZB + 0.34, 0, 0.03);
  p.cyl(M.capBlue, 0.03, 0.03, 0.0, 0.325, ZB + 0.34, 'y', 16);
  p.add(M.peek, tube([[0, 0.34, ZB + 0.34], [0, 0.45, ZB + 0.15], [0, 0.6, ZB - 0.04], [0, BT + 0.1, ZB - 0.04], [0, BT + 0.22, SF - 0.57]], 0.003, 16, 5), I);
  p.box('blackPlastic', 0.19, 0.42, 0.44, -0.98, 0.02 + 0.21, ZB + 0.30, 0, 0.012);

  // Service spine panel behind the bench: seams, kick plate, capping, trunking, nitrogen panel,
  // exhaust port and the system sign.
  p.box('paintWhite', 3.0, SPINE_H, SPINE_DEPTH, 0, SPINE_H / 2, SPINE_Z);
  p.box('paintGrey', 3.0, 0.12, 0.01, 0, 0.06, SPINE_FRONT + 0.005);
  for (const x of [-1.5, -0.5, 0.5]) p.box('blackPlastic', 0.006, SPINE_H - 0.13, 0.002, x, 0.12 + (SPINE_H - 0.13) / 2, SPINE_FRONT + 0.001);
  p.box('aluminium', 3.0, 0.03, SPINE_DEPTH + 0.02, 0, SPINE_H + 0.015, SPINE_Z);
  p.box('paintWhite', 3.0, 0.09, 0.05, 0, BT + 0.115, SPINE_FRONT + 0.025, 0, 0.006);
  for (const x of [-1.2, -0.35, 0.35, 1.1]) p.box('panelWhite', 0.14, 0.066, 0.006, x, BT + 0.115, SPINE_FRONT + 0.052, 0, 0.002);
  const gx = 0.45, gy = 1.72;
  p.box('stainless', 0.22, 0.30, 0.012, gx, gy, SPINE_FRONT + 0.006, 0, 0.004);
  p.cyl('stainless', 0.026, 0.07, gx, gy - 0.02, SPINE_FRONT + 0.047, 'z', 16);
  p.cyl('blackPlastic', 0.034, 0.024, gx, gy - 0.02, SPINE_FRONT + 0.094, 'z', 20);
  p.cyl('stainless', 0.034, 0.024, gx + 0.055, gy + 0.08, SPINE_FRONT + 0.024, 'z', 24);
  p.cyl('label', 0.028, 0.004, gx + 0.055, gy + 0.08, SPINE_FRONT + 0.037, 'z', 24);
  p.cyl('galvanised', 0.07, 0.06, 1.0, 1.98, SPINE_FRONT + 0.03, 'z', 24);
  p.cyl('blackPlastic', 0.055, 0.004, 1.0, 1.98, SPINE_FRONT + 0.061, 'z', 24);
  p.add('rubber', tube([[1.0, 1.98, SPINE_FRONT + 0.05], [1.0, 1.86, SPINE_FRONT + 0.1], [1.02, 1.55, MS.back - 0.07],
    [1.02, 1.3, MS.back - 0.02]], 0.03, hi ? 20 : 10, hi ? 12 : 8), I);
  p.add(M.capBlue, tube([[gx, gy - 0.13, SPINE_FRONT + 0.04], [gx, 1.45, SPINE_FRONT + 0.06], [gx + 0.08, 1.3, MS.back - 0.04],
    [gx + 0.1, 1.24, MS.back - 0.005]], 0.004, 16, 6), I);
  p.box('anodised', 0.86, 0.16, 0.012, 0, 2.16, SPINE_FRONT + 0.006, 0, 0.004);

  // Exhaust duct on top of the spine, with saddles and joint collars.
  p.cyl('galvanised', 0.16, 3.0, 0, 2.74, SPINE_Z, 'x', hi ? 28 : 16);
  p.cyl('galvanised', 0.168, 0.05, -1.5, 2.74, SPINE_Z, 'x', hi ? 28 : 16);
  for (const x of [-0.75, 0.75]) p.box('galvanised', 0.05, 0.11, 0.24, x, 2.535, SPINE_Z);

  // Soft contact shadows.
  const shadow = (m, w, d, x, y, z) => p.add(m, flatPlane(w, d), mat4(x, y, z));
  shadow(M.contactSoft, 2.9, 1.15, 0, 0.003, zc - 0.02);
  shadow(M.contact, 0.6, 0.72, 0, BT + 0.0015, SF - 0.28);
  shadow(M.contact, 1.08, 0.98, MS.x, BT + 0.0015, MS.z);
  shadow(M.contact, 0.32, 0.24, wx, BT + 0.0015, SF - 0.46);
  shadow(M.contact, 0.6, 0.42, px, 0.003, pz);
  shadow(M.contact, 0.28, 0.28, 0, 0.003, ZB + 0.34);
  shadow(M.contact, 0.26, 0.54, -0.98, 0.003, ZB + 0.30);
}

// The drawer: local origin is the nest centre at nest-top height.
function drawerParts(p) {
  p.box('panelWhite', 0.40, 0.12, 0.018, 0, -0.003, DRAWER_FACE - 0.009, 0, 0.004);
  p.box('anodised', 0.18, 0.012, 0.012, 0, 0.044, DRAWER_FACE + 0.004, 0, 0.004);
  p.box('anodised', 0.37, 0.01, 0.17, 0, -0.022, -0.005);
  p.box('aluminium', 0.136, 0.012, 0.094, 0, -0.006, 0, 0, 0.002);
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) p.box('stainless', 0.012, 0.012, 0.012, sx * 0.07, 0.005, sz * 0.048);
  for (const sx of [-1, 1]) p.box('aluminium', 0.012, 0.022, 0.34, sx * 0.19, -0.02, -0.10);
}

// A sealed 96-well plate: local origin at the centre of its base.
function plateParts(p, M) {
  p.box('plate', 0.1278, 0.0144, 0.0855, 0, 0.0072, 0, 0, 0.003);
  p.add(M.foil, flatPlane(0.123, 0.081), mat4(0, 0.0147, 0));
}

// ---- Screens and labels -------------------------------------------------------------------
function monitorDrawing(i) {
  const random = rng(101 + i * 17);
  return (g, cw0, ch0) => {
    g.scale(cw0 / 512, ch0 / 288);
    const w = 512, h = 288;
    g.fillStyle = '#eef2f3'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#22323b'; g.fillRect(0, 0, w, 24);
    g.fillStyle = '#e3ecee'; g.font = `600 13px ${FONT}`; g.textBaseline = 'middle';
    g.fillText(`LC\u2013MS ${i + 1}  \u00b7  Peptide stability`, 10, 12);
    g.textAlign = 'right'; g.fillText(`Plate S-${2400 + i * 37}`, w - 10, 12); g.textAlign = 'left';
    // Plate map
    g.fillStyle = '#ffffff'; g.fillRect(8, 32, 170, 120);
    const done = 20 + Math.floor(random() * 60);
    for (let r = 0; r < 8; r++) for (let c = 0; c < 12; c++) {
      const n = c * 8 + r;
      g.fillStyle = n < done ? '#3aa676' : n === done ? '#2f7fd6' : '#cfd6d8';
      g.beginPath(); g.arc(20 + c * 13.3, 44 + r * 13.6, 5, 0, Math.PI * 2); g.fill();
    }
    g.fillStyle = '#4b5a61'; g.font = `500 11px ${FONT}`;
    g.fillText(`${done} of 96 injected`, 12, 166);
    // Chromatogram
    const cx = 190, cy = 32, cw = 314, ch = 118;
    g.fillStyle = '#ffffff'; g.fillRect(cx, cy, cw, ch);
    g.strokeStyle = '#c3cbce'; g.lineWidth = 1;
    g.beginPath(); g.moveTo(cx + 22, cy + 8); g.lineTo(cx + 22, cy + ch - 16); g.lineTo(cx + cw - 6, cy + ch - 16); g.stroke();
    const peaks = Array.from({ length: 5 }, () => [0.15 + random() * 0.75, 0.2 + random() * 0.8, 0.006 + random() * 0.01]);
    peaks.push([0.52, 1.0, 0.012]);
    g.strokeStyle = '#1f6fb8'; g.lineWidth = 1.6; g.beginPath();
    for (let k = 0; k <= 280; k++) {
      const u = k / 280;
      let v = 0.03 + 0.02 * Math.sin(u * 40 + i);
      for (const [m, a, s] of peaks) v += a * Math.exp(-((u - m) ** 2) / (2 * s * s));
      const x = cx + 22 + u * (cw - 30), y = cy + ch - 18 - Math.min(1.05, v) * (ch - 34);
      if (k) g.lineTo(x, y); else g.moveTo(x, y);
    }
    g.stroke();
    g.fillStyle = '#4b5a61'; g.font = `500 10px ${FONT}`;
    g.fillText('TIC', cx + 28, cy + 14); g.fillText('time (min)', cx + cw - 64, cy + ch - 6);
    // MRM trace
    const mx = 190, my = 158, mw = 150, mh = 122;
    g.fillStyle = '#ffffff'; g.fillRect(mx, my, mw, mh);
    g.fillStyle = 'rgba(58,166,118,.28)'; g.strokeStyle = '#2b8a5e'; g.lineWidth = 1.5;
    g.beginPath(); g.moveTo(mx + 10, my + mh - 14);
    for (let k = 0; k <= 60; k++) {
      const u = k / 60, y = my + mh - 14 - 88 * Math.exp(-((u - 0.5) ** 2) / 0.012);
      g.lineTo(mx + 10 + u * (mw - 20), y);
    }
    g.lineTo(mx + mw - 10, my + mh - 14); g.closePath(); g.fill(); g.stroke();
    g.fillStyle = '#4b5a61'; g.fillText(`P-${1200 + i * 53}  ${(700 + random() * 300).toFixed(1)} > ${(100 + random() * 60).toFixed(1)}`, mx + 6, my + 12);
    // Results table: remaining parent peptide over time
    const tx = 348, ty = 158;
    g.fillStyle = '#ffffff'; g.fillRect(tx, ty, 156, 122);
    g.fillStyle = '#22323b'; g.font = `600 11px ${FONT}`;
    g.fillText('Time', tx + 8, ty + 13); g.fillText('% remaining', tx + 66, ty + 13);
    g.font = `500 11px ${FONT}`;
    const k = 0.002 + random() * 0.006;
    [0, 15, 30, 60, 120, 240].forEach((m, r) => {
      g.fillStyle = r % 2 ? '#f3f6f7' : '#ffffff'; g.fillRect(tx + 2, ty + 22 + r * 16, 152, 16);
      g.fillStyle = '#33434a'; g.fillText(`${m} min`, tx + 8, ty + 31 + r * 16);
      g.fillText((100 * Math.exp(-k * m)).toFixed(1), tx + 88, ty + 31 + r * 16);
    });
  };
}

function pumpDisplayDrawing(i) {
  const random = rng(7 + i * 31);
  return (g, w, h) => {
    g.fillStyle = '#0d1a20'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#7fe0b0'; g.font = `600 26px ${FONT}`; g.textBaseline = 'middle';
    g.fillText('0.600 mL/min', 12, 26);
    g.fillStyle = '#d9eef2'; g.font = `500 20px ${FONT}`;
    g.fillText(`${(560 + random() * 120).toFixed(0)} bar`, 12, 62);
    g.fillText(`B ${(20 + random() * 40).toFixed(0)} %`, 150, 62);
  };
}

function signDrawing(text, sub, dark = true) {
  return (g, w, h) => {
    g.fillStyle = dark ? '#2a3236' : '#f4f5f2'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#178f80'; g.fillRect(0, 0, 10, h);
    g.fillStyle = dark ? '#f2f4f3' : '#1f2a2f'; g.textBaseline = 'middle';
    g.font = `700 ${Math.round(h * (sub ? .42 : .5))}px ${FONT}`;
    g.fillText(text, 30, sub ? h * .36 : h * .52);
    if (sub) { g.font = `500 ${Math.round(h * .2)}px ${FONT}`; g.fillStyle = dark ? '#b9c4c7' : '#4b5a61'; g.fillText(sub, 31, h * .77); }
  };
}

function labelDrawing(text, stripe, sub = '') {
  return (g, w, h) => {
    g.fillStyle = '#fbfbf8'; g.fillRect(0, 0, w, h);
    g.fillStyle = stripe; g.fillRect(0, 0, w, h * .16);
    g.fillStyle = '#1d2427'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = `700 ${Math.round(h * (sub ? .3 : .36))}px ${FONT}`;
    g.fillText(text, w / 2, sub ? h * .46 : h * .58, w - 12);
    if (sub) { g.font = `500 ${Math.round(h * .2)}px ${FONT}`; g.fillStyle = '#4b5a61'; g.fillText(sub, w / 2, h * .78, w - 12); }
  };
}

// ---- Floor markings for the corridor ------------------------------------------------------
function floorMarkings(renderer) {
  const THREE = window.THREE;
  const x0 = -13.5, x1 = 13.5, z0 = -29.0, z1 = -24.0, s = 64;
  const W = Math.round((x1 - x0) * s), H = Math.round((z1 - z0) * s);
  const X = x => (x - x0) * s, Z = z => (z - z0) * s;
  const texture = canvasTexture(W, H, g => {
    g.clearRect(0, 0, W, H);
    g.fillStyle = '#d9b23c';
    g.fillRect(X(-13.2), Z(-28.4) - 0.04 * s, 26.4 * s, 0.08 * s);
    g.fillRect(X(-13.2), Z(-24.4) - 0.04 * s, (13.2 - 2.6) * s, 0.08 * s);
    g.fillRect(X(2.6), Z(-24.4) - 0.04 * s, (13.2 - 2.6) * s, 0.08 * s);
    g.fillStyle = 'rgba(244,245,240,.82)';
    for (let x = -12.6; x < 12.4; x += 1.6) g.fillRect(X(x), Z(-26.4) - 0.03 * s, 0.8 * s, 0.06 * s);
    const dockBox = (x, z, name) => {
      g.strokeStyle = 'rgba(244,245,240,.9)'; g.lineWidth = 0.05 * s;
      g.strokeRect(X(x - 0.46), Z(z - 0.36), 0.92 * s, 0.72 * s);
      g.fillStyle = 'rgba(244,245,240,.88)'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = `700 ${Math.round(0.2 * s)}px ${FONT}`;
      g.fillText(name, X(x), Z(z + (z < -26.4 ? 0.55 : -0.55)));
    };
    LCMS_X.forEach((x, i) => dockBox(x, DOCK_Z, `LC\u2013MS ${i + 1}`));
    dockBox(STAR_DOCK.x, STAR_DOCK.z, 'STABILITY OUT');
    g.fillStyle = 'rgba(244,245,240,.55)'; g.font = `700 ${Math.round(0.26 * s)}px ${FONT}`;
    g.textAlign = 'left'; g.fillText('ROBOT CORRIDOR \u00b7 KEEP CLEAR', X(-12.9), Z(-25.2));
    g.textAlign = 'right'; g.fillText('ROBOT CORRIDOR \u00b7 KEEP CLEAR', X(12.9), Z(-25.2));
  }, renderer);
  const material = new THREE.MeshStandardMaterial({
    map: texture, transparent: true, roughness: .5, metalness: 0, envMapIntensity: .45, depthWrite: false,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(x1 - x0, z1 - z0), material);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.set((x0 + x1) / 2, 0.0025, (z0 + z1) / 2);
  mesh.receiveShadow = true;
  mesh.renderOrder = 1;
  mesh.name = 'analytics-floor-markings';
  return mesh;
}

// ---- The kit STAR cell ----------------------------------------------------------------------
function bakeStar(kit) {
  const THREE = window.THREE;
  const lane = kit.lane;
  const star = lane.children[0];
  const gantry = star.children[340], channels = gantry.children[3];
  const skip = new Set([star.children[31]]);                     // a carrier handle that the shuttle would cross
  const tables = new Set([1, 2, 3, 4, 5, 6, 7, 8, 9, 56, 57, 58, 59, 60].map(i => lane.children[i]));
  const mains = new Set([0, 10, 11, 12, 67].map(i => lane.children[i]));
  const sets = bakeBatches(lane, object => {
    if (object === lane) return true;
    if (object.parent === lane) return tables.has(object) ? 'tables' : mains.has(object);
    if (object.isLineSegments || object.isLine || skip.has(object)) return false;
    if (object === gantry) return 'gantry';
    if (object === channels) return 'channels';
    return true;
  });
  const scale = new THREE.Matrix4().makeScale(1, TABLE_SCALE, 1);
  const drop = new THREE.Matrix4().makeTranslation(0, -STAR_DROP, 0);
  const bySource = new Map();
  const push = (batches, matrix) => (batches || []).forEach(batch => {
    if (!bySource.has(batch.source)) bySource.set(batch.source, []);
    bySource.get(batch.source).push({ geometry: batch.geometry, matrix });
  });
  push(sets.tables, scale);
  push(sets.main, drop);
  const fixed = [...bySource].map(([source, list]) => ({ source, geometry: mergeParts(list, Boolean(source.map)) }));
  return { fixed, gantry: sets.gantry || [], channels: sets.channels || [], gantryX: gantry.position.x };
}

// STAR head programme (STAR-local metres): gantry x, channel z and tip dip (0 up .. 1 down).
const HEAD = [
  [0.0, -0.45, 0.04, 0], [0.5, -0.45, 0.04, 1], [1.1, -0.45, 0.04, 1], [1.6, -0.45, 0.04, 0],
  [3.0, 0.30, -0.10, 0], [3.4, 0.30, -0.10, 1], [4.4, 0.30, -0.10, 1], [4.8, 0.30, -0.10, 0],
  [6.0, -0.15, 0.12, 0], [6.4, -0.15, 0.12, 1], [7.6, -0.15, 0.12, 1], [8.0, -0.15, 0.12, 0],
  [9.2, 0.15, 0.20, 0], [9.6, 0.15, 0.20, 1], [10.4, 0.15, 0.20, 1], [10.8, 0.15, 0.20, 0],
  [12.2, 0.62, -0.02, 0], [12.6, 0.62, -0.02, 0.7], [13.0, 0.62, -0.02, 0],
  [14.6, -0.36, 0.04, 0], [15.0, -0.36, 0.04, 1], [15.6, -0.36, 0.04, 1], [16.0, -0.36, 0.04, 0],
  [17.4, 0.39, -0.10, 0], [17.8, 0.39, -0.10, 1], [18.8, 0.39, -0.10, 1], [19.2, 0.39, -0.10, 0],
  [20.4, -0.02, 0.12, 0], [20.8, -0.02, 0.12, 1], [22.0, -0.02, 0.12, 1], [22.4, -0.02, 0.12, 0],
  [23.6, 0.24, 0.20, 0], [24.0, 0.24, 0.20, 1], [24.8, 0.24, 0.20, 1], [25.2, 0.24, 0.20, 0],
  [26.6, 0.62, -0.02, 0], [27.0, 0.62, -0.02, 0.7], [27.4, 0.62, -0.02, 0],
  [29.0, -0.45, 0.04, 0]
];
const HEAD_PERIOD = 29.0, TIP_DIP = 0.04;

function headPose(t, out) {
  const u = cyclic(t, HEAD_PERIOD);
  let k = 1;
  while (k < HEAD.length - 1 && HEAD[k][0] < u) k++;
  const a = HEAD[k - 1], b = HEAD[k];
  const s = smooth((u - a[0]) / Math.max(1e-6, b[0] - a[0]));
  out[0] = lerp(a[1], b[1], s); out[1] = lerp(a[2], b[2], s); out[2] = lerp(a[3], b[3], s);
  return out;
}

// ---- Default cycles (pure functions of t) ---------------------------------------------------
const LCMS_PERIOD = 24, LCMS_STEP = 3, STAR_PERIOD = 30;

function lcmsCycle(t, i, out) {
  const u = cyclic(t - i * LCMS_STEP, LCMS_PERIOD);
  out.open = 0; out.state = 'idle'; out.plate = false; out.lift = 0; out.moving = false; out.running = false;
  if (u < 4) out.running = true;
  else if (u < 6) out.state = 'reserved';
  else if (u < 7.6) { out.state = 'ready'; out.open = smoother((u - 6) / 1.6); out.moving = true; }
  else if (u < 9) { out.state = 'ready'; out.open = 1; }
  else if (u < 11) { out.state = 'acknowledged'; out.open = 1; out.plate = true; out.lift = (1 - smooth((u - 9) / 0.35)) * 0.03; }
  else if (u < 12.6) { out.state = 'acknowledged'; out.open = 1 - smoother((u - 11) / 1.6); out.plate = true; out.moving = true; }
  else out.running = true;
  return out;
}

function starCycle(t, out) {
  const u = cyclic(t, STAR_PERIOD);
  out.open = 0; out.state = 'idle'; out.plate = false; out.lift = 0; out.moving = false;
  if (u < 4) {}
  else if (u < 7) { out.state = 'reserved'; out.plate = true; out.open = smoother((u - 4) / 3); out.moving = true; }
  else if (u < 19) { out.state = 'ready'; out.plate = true; out.open = 1; }
  else if (u < 21) { out.state = 'acknowledged'; out.plate = u < 20; out.open = 1; }
  else if (u < 24) { out.open = 1 - smoother((u - 21) / 3); out.moving = true; }
  return out;
}

// ---- Build ------------------------------------------------------------------------------------
export async function build(ctx, options = {}) {
  const { THREE, renderer, kit } = ctx;
  if (options.debugBox) { const g = roundedBox(1, 1, 1, 0.1); g.computeBoundingBox(); throw new Error('BOX ' + JSON.stringify(g.boundingBox)); }
  const hi = ctx.quality !== 'medium';
  const seg = hi ? 20 : 12;
  const group = new THREE.Group();
  group.name = 'analytics';
  const M = materials(THREE, renderer);
  const I = new THREE.Matrix4();

  // Atlases: lit labels and self-lit screens.
  const labelItems = [
    ...LCMS_X.map((x, i) => ({ key: 'sign' + i, w: 512, h: 96, draw: signDrawing(`LC\u2013MS ${i + 1}`, 'UHPLC\u2013MS/MS  \u00b7  peptide stability') })),
    ...['A1  water', 'A2  water', 'B1  MeCN', 'B2  MeCN'].map((text, k) => ({ key: 'solvent' + k, w: 128, h: 64, draw: labelDrawing(text, k < 2 ? '#2f5fae' : '#c56a2d') })),
    { key: 'n2', w: 128, h: 64, draw: labelDrawing('N\u2082', '#2f5fae', '5.5 bar') },
    { key: 'output', w: 384, h: 96, draw: signDrawing('Stability output', 'Sealed plates to LC\u2013MS', false) },
    { key: 'sealer', w: 256, h: 64, draw: labelDrawing('Plate sealer', '#178f80') },
    { key: 'hotel', w: 256, h: 64, draw: labelDrawing('Plate hotel', '#178f80') },
    { key: 'prep', w: 640, h: 96, draw: signDrawing('Matrix preparation', 'Plasma  \u00b7  simulated gastric and intestinal fluid', false) },
    { key: 'plasmaH', w: 192, h: 96, draw: labelDrawing('Human plasma', '#b5453a', 'K2-EDTA \u00b7 37 \u00b0C') },
    { key: 'plasmaR', w: 192, h: 96, draw: labelDrawing('Rat plasma', '#b5453a', 'K2-EDTA \u00b7 37 \u00b0C') },
    { key: 'sgf', w: 192, h: 96, draw: labelDrawing('SGF  gastric', '#d6a73a', 'pH 1.2 \u00b7 pepsin') },
    { key: 'sif', w: 192, h: 96, draw: labelDrawing('SIF  intestinal', '#3f8f5a', 'pH 6.8 \u00b7 pancreatin') },
    { key: 'quench', w: 192, h: 96, draw: labelDrawing('Quench', '#2f5fae', 'MeCN + 1% FA') },
    { key: 'fridge', w: 192, h: 64, draw: labelDrawing('4 \u00b0C', '#2f5fae') },
    { key: 'service', w: 384, h: 80, draw: signDrawing('Service corridor', 'Gas, exhaust and power', true) },
    { key: 'zone', w: 1024, h: 128, draw: signDrawing('Stability and LC\u2013MS', 'Plates in from the stability STAR  \u00b7  eight UHPLC\u2013MS/MS systems', true) }
  ];
  const labels = atlas(2048, 1024, labelItems, renderer);
  const labelMaterial = new THREE.MeshStandardMaterial({ map: labels.texture, roughness: .45, metalness: 0, envMapIntensity: .4 });
  const A = { material: labelMaterial, rects: labels.rects };

  const screenItems = [
    ...LCMS_X.map((x, i) => ({ key: 'monitor' + i, w: 480, h: 270, draw: monitorDrawing(i) })),
    ...LCMS_X.map((x, i) => ({ key: 'pump' + i, w: 256, h: 92, draw: pumpDisplayDrawing(i) })),
    { key: 'sealer', w: 128, h: 64, draw: (g, w, h) => {
      g.fillStyle = '#0d1a20'; g.fillRect(0, 0, w, h); g.fillStyle = '#7fe0b0'; g.font = `600 20px ${FONT}`;
      g.textBaseline = 'middle'; g.fillText('165 \u00b0C', 10, 22); g.fillStyle = '#d9eef2'; g.font = `500 15px ${FONT}`; g.fillText('2.0 s  seal', 10, 46);
    } }
  ];
  const screens = atlas(2048, 1024, screenItems, renderer);
  const screenMaterial = new THREE.MeshBasicMaterial({ map: screens.texture, color: new THREE.Color(1.35, 1.35, 1.35) });

  // ---- LC-MS row ----
  const sys = parts();
  lcmsSystem(sys, M, hi, A);
  const lcmsSet = instanced(sys.merged(), LCMS_X.map(x => mat4(x, 0, 0)), { renderer, name: 'lcms' });
  group.add(lcmsSet.group);

  const drawerP = parts();
  drawerParts(drawerP);
  const drawers = instanced(drawerP.merged(), LCMS_X.map(x => mat4(x, NEST_Y, DRAWER_CLOSED_Z)), { dynamic: true, castShadow: false, name: 'lcms-drawers' });
  group.add(drawers.group);

  const plateP = parts();
  plateParts(plateP, M);
  const hidden = new THREE.Matrix4().makeScale(0, 0, 0);
  const plates = instanced(plateP.merged(), [...LCMS_X.map(() => hidden), hidden], { dynamic: true, castShadow: false, name: 'plates' });
  group.add(plates.group);

  // ---- Single, static pieces (spine ends, stability cell furniture, preparation bench) ----
  const w = parts();
  const labelP = parts();
  const screenP = parts();
  const leds = [];
  const led = (x, y, z, sx, sy, sz, kind, port = -1) => leds.push({ x, y, z, sx, sy, sz, kind, port });

  // Signs, screens and LEDs of the LC-MS systems.
  LCMS_X.forEach((x, i) => {
    labelP.add(labelMaterial, quad(0.84, 0.1575, labels.rects['sign' + i]), mat4(x, 2.16, SPINE_FRONT + 0.0125));
    labelP.add(labelMaterial, quad(0.07, 0.035, labels.rects.n2), mat4(x + 0.45, 1.835, SPINE_FRONT + 0.0125));
    screenP.add(screenMaterial, quad(0.53, 0.298, screens.rects['monitor' + i]), mat4(x - 0.80, BENCH_TOP + 0.395, STACK_FRONT - 0.50 + 0.0145));
    const b1 = BENCH_TOP + 0.008 + 0.30 + 0.002 + 0.18 + 0.002 + 0.28;
    screenP.add(screenMaterial, quad(0.158, 0.06, screens.rects['pump' + i]), mat4(x - 0.085, b1 - 0.07, STACK_FRONT + 0.0045));
    const SF = STACK_FRONT;
    led(x, 0.873, SF + 0.002, 0.30, 0.008, 0.003, 'bar', i);
    led(x + 0.18, 0.995, SF + 0.002, 0.012, 0.012, 0.003, 'green');
    led(x + 0.18, 0.977, SF + 0.002, 0.012, 0.012, 0.003, 'active', i);
    led(x + 0.19, BENCH_TOP + 0.508, SF + 0.002, 0.012, 0.012, 0.003, 'green');
    led(x + 0.185, b1 - 0.035, SF + 0.002, 0.012, 0.012, 0.003, 'green');
    led(x + 0.185, b1 - 0.055, SF + 0.002, 0.012, 0.012, 0.003, 'run', i);
    led(x + MS.x + 0.12, MS.y0 + MS.h - 0.10, MS.front + 0.007, 0.42, 0.007, 0.003, 'strip', i);
    led(x + MS.x + 0.38, MS.y0 + MS.h - 0.10, MS.front + 0.007, 0.014, 0.014, 0.003, 'green');
    led(x - 0.98, 0.39, BENCH_BACK + 0.521, 0.012, 0.012, 0.003, 'blue');
    led(x - 0.56, BENCH_TOP + 0.23, STACK_FRONT - 0.4855, 0.008, 0.008, 0.002, 'white');
  });

  // Spine ends: return walls back to the north wall with a service door, duct risers.
  for (const side of [-1, 1]) {
    const x = side * (SPINE_END + 0.05);
    w.box('paintWhite', 0.10, SPINE_H, 3.0, x, SPINE_H / 2, SPINE_FRONT - 1.5);
    w.box('paintGrey', 0.012, 0.12, 3.0, x + side * 0.056, 0.06, SPINE_FRONT - 1.5);
    w.box('aluminium', 0.12, 0.03, 3.02, x, SPINE_H + 0.015, SPINE_FRONT - 1.5);
    const dz = SPINE_FRONT - 1.55;
    w.box('aluminium', 0.02, 2.14, 1.0, x + side * 0.058, 1.07, dz);
    w.box('paintGrey', 0.024, 2.06, 0.92, x + side * 0.064, 1.03, dz);
    w.box('glassTinted', 0.006, 0.5, 0.22, x + side * 0.077, 1.55, dz + 0.25);
    w.box('stainless', 0.03, 0.025, 0.14, x + side * 0.085, 1.02, dz - 0.36, 0, 0.008);
    w.box('anodised', 0.012, 0.15, 0.38, x + side * 0.066, 2.32, dz);
    labelP.add(labelMaterial, quad(0.38, 0.079, labels.rects.service), mat4(x + side * 0.0735, 2.32, dz, side * Math.PI / 2));
    // Exhaust riser to the roof fans.
    const rx = side * (SPINE_END - 0.18);
    w.cyl('galvanised', 0.16, 6.0, rx, 2.74 + 3.0, SPINE_Z, 'y', hi ? 28 : 16);
    w.add('galvanised', new THREE.SphereGeometry(0.16, hi ? 28 : 16, 12), mat4(rx, 2.74, SPINE_Z));
    w.cyl('galvanised', 0.168, 0.05, rx, 4.4, SPINE_Z, 'y', hi ? 28 : 16);
    w.cyl('galvanised', 0.168, 0.05, rx, 6.4, SPINE_Z, 'y', hi ? 28 : 16);
  }
  w.cyl('galvanised', 0.168, 0.05, SPINE_END - 0.4, 2.74, SPINE_Z, 'x', hi ? 28 : 16);
  labelP.add(labelMaterial, quad(1.9, 0.2375, labels.rects.zone), mat4(0, 2.30, SPINE_FRONT + 0.004));

  // ---- Stability STAR cell ----
  const starM = new THREE.Matrix4().compose(new THREE.Vector3(STAR_X, 0, STAR_Z),
    new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI), new THREE.Vector3(1, 1, 1));
  const starBake = bakeStar(kit);
  const starSet = instanced(starBake.fixed, [starM], { renderer, name: 'stability-star' });
  group.add(starSet.group);
  const headBase = starM.clone().multiply(new THREE.Matrix4().makeTranslation(0, -STAR_DROP, 0));
  const gantrySet = instanced(starBake.gantry, [headBase], { renderer, dynamic: true, castShadow: false, name: 'star-gantry' });
  const channelSet = instanced(starBake.channels, [headBase], { renderer, dynamic: true, castShadow: false, name: 'star-channels' });
  group.add(gantrySet.group, channelSet.group);

  // Pass-through: rail along the deck front and out through the east side wall, pedestal port.
  const pz = STAR_PORT.z, eastWall = STAR_X + 0.834;
  w.box('aluminium', SHUTTLE_OUT + 0.08 - (SHUTTLE_IN - 0.08), 0.012, 0.03, (SHUTTLE_IN + SHUTTLE_OUT) / 2, 0.786, pz);
  w.box('blackPlastic', 0.006, 0.05, 0.12, eastWall + 0.004, 0.80, pz);
  w.box('paintWhite', 0.40, 0.745, 0.40, -6.90, 0.02 + 0.3725, pz, 0, 0.02);
  w.box('rubber', 0.38, 0.02, 0.38, -6.90, 0.01, pz);
  w.box('anodised', 0.41, 0.015, 0.41, -6.90, 0.7725, pz, 0, 0.003);
  w.box('blackPlastic', 0.32, 0.018, 0.003, -6.90, 0.70, pz - 0.2015);
  w.box('paintGrey', 0.40, 0.004, 0.36, -6.90, 0.30, pz - 0.2005);
  for (const x of [-7.075, -6.725]) {
    w.box('blackPlastic', 0.026, 0.25, 0.026, x, 0.78 + 0.125, pz - 0.18, 0, 0.004);
    led(x + (x < -6.9 ? 0.0135 : -0.0135), 0.905, pz - 0.18, 0.002, 0.2, 0.01, 'curtain');
  }
  led(-6.90, 0.70, pz - 0.2035, 0.30, 0.012, 0.003, 'bar', 8);
  labelP.add(labelMaterial, quad(0.34, 0.085, labels.rects.output), mat4(-6.90, 0.56, pz - 0.2025, Math.PI));
  const carriageP = parts();
  carriageP.box('anodised', 0.15, 0.008, 0.10, 0, -0.004, 0, 0, 0.002);
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) carriageP.box('stainless', 0.01, 0.01, 0.01, sx * 0.069, 0.004, sz * 0.048);
  const carriage = instanced(carriageP.merged(), [mat4(SHUTTLE_IN, NEST_Y, pz)], { dynamic: true, castShadow: false, name: 'star-shuttle' });
  group.add(carriage.group);

  // Plate sealer (on the arm bench, stage facing the arm) and a small black plate hotel.
  const bt = TABLE_TOP, sx0 = STAR_X - 2.285, sz0 = STAR_Z;
  w.box('paintWhite', 0.46, 0.33, 0.30, sx0, bt + 0.165, sz0, 0, 0.022);
  w.box('panelWhite', 0.03, 0.31, 0.29, sx0 + 0.225, bt + 0.165, sz0, 0, 0.012);
  w.box('blackPlastic', 0.006, 0.07, 0.19, sx0 + 0.241, bt + 0.085, sz0);
  w.box('anodised', 0.13, 0.012, 0.15, sx0 + 0.29, bt + 0.07, sz0, 0, 0.003);
  w.cyl('paintGrey', 0.075, 0.27, sx0 - 0.1, bt + 0.33, sz0, 'z', seg);
  w.box('screen', 0.006, 0.06, 0.11, sx0 + 0.241, bt + 0.25, sz0 - 0.06);
  screenP.add(screenMaterial, quad(0.1, 0.05, screens.rects.sealer), mat4(sx0 + 0.2445, bt + 0.25, sz0 - 0.06, Math.PI / 2));
  led(sx0 + 0.242, bt + 0.25, sz0 + 0.07, 0.003, 0.012, 0.012, 'green');
  labelP.add(labelMaterial, quad(0.2, 0.05, labels.rects.sealer), mat4(sx0, bt + 0.2, sz0 - 0.1505, Math.PI));
  w.add(M.contact, flatPlane(0.6, 0.42), mat4(sx0 + 0.02, bt + 0.0015, sz0));

  const hx = STAR_X - 1.55, hz = STAR_Z + 0.52, hy = bt;
  w.box('plateBlack', 0.36, 0.02, 0.17, hx, hy + 0.01, hz, 0, 0.004);
  w.box('plateBlack', 0.36, 0.02, 0.17, hx, hy + 0.6, hz, 0, 0.004);
  for (const x of [-0.175, 0, 0.175]) w.box('plateBlack', 0.012, 0.58, 0.17, hx + x, hy + 0.3, hz);
  w.box('plateBlack', 0.36, 0.58, 0.008, hx, hy + 0.3, hz + 0.081);
  const hotelSlots = [];
  for (let k = 0; k < 14; k++) {
    const y = hy + 0.035 + k * 0.039;
    for (const col of [-1, 1]) {
      w.box('anodised', 0.155, 0.003, 0.012, hx + col * 0.0875, y - 0.002, hz - 0.075);
      if ((k * 3 + (col > 0 ? 1 : 0)) % 5 !== 2) hotelSlots.push([hx + col * 0.0875, y, hz - 0.005]);
    }
    led(hx - 0.175, y + 0.007, hz - 0.086, 0.004, 0.004, 0.002, (k % 4) === 3 ? 'blue' : 'green');
  }
  labelP.add(labelMaterial, quad(0.2, 0.05, labels.rects.hotel), mat4(hx, hy + 0.65, hz - 0.086, Math.PI));
  for (const [x, y, z] of hotelSlots) plateParts({ box: (m, ...a) => w.box(m, a[0], a[1], a[2], a[3] + x, a[4] + y, a[5] + z, a[6], a[7]), add: (m, g, mm) => w.add(m, g, mat4(x, y + 0.0147, z)) }, M);
  w.add(M.contact, flatPlane(0.48, 0.3), mat4(hx, bt + 0.0015, hz));

  // Matrix preparation bench against the partition: plasma, SGF and SIF bottles, ice box,
  // tube racks, pipettes, vortex, an undercounter fridge and a waste bin.
  const P = PREP, pzc = (P.z0 + P.z1) / 2, pxc = (P.x0 + P.x1) / 2, pw = P.x1 - P.x0, pd = P.z1 - P.z0;
  w.box(M.benchTop, pw, 0.032, pd, pxc, P.top - 0.016, pzc, 0, 0.008);
  for (const x of [P.x0 + 0.05, P.x1 - 0.05]) for (const z of [P.z0 + 0.06, P.z1 - 0.06]) {
    w.box(M.frame, 0.05, P.top - 0.052, 0.05, x, 0.02 + (P.top - 0.052) / 2, z, 0, 0.008);
    w.cyl('rubber', 0.024, 0.02, x, 0.01, z, 'y', 12);
  }
  w.box(M.frame, pw - 0.1, 0.06, 0.03, pxc, P.top - 0.062, P.z0 + 0.06);
  w.box(M.frame, pw - 0.1, 0.06, 0.03, pxc, P.top - 0.062, P.z1 - 0.06);
  w.box(M.frame, pw - 0.1, 0.04, 0.03, pxc, 0.15, P.z1 - 0.06);
  for (const x of [P.x0 + 0.06, P.x1 - 0.06]) w.box('aluminium', 0.035, 0.62, 0.035, x, P.top + 0.31, P.z1 - 0.04);
  w.box('paintWhite', pw - 0.04, 0.025, 0.30, pxc, P.top + 0.56, P.z1 - 0.17, 0, 0.006);
  w.box('paintWhite', pw - 0.1, 0.55, 0.012, pxc, P.top + 0.275, P.z1 - 0.03);
  labelP.add(labelMaterial, quad(1.0, 0.15, labels.rects.prep), mat4(pxc, P.top + 0.42, P.z1 - 0.0375, Math.PI));
  // Undercounter fridge
  const fx = P.x0 + 0.42;
  w.box('paintWhite', 0.6, 0.82, 0.6, fx, 0.43, pzc + 0.02, 0, 0.02);
  w.box('panelWhite', 0.58, 0.78, 0.02, fx, 0.43, pzc - 0.29, 0, 0.008);
  w.box('aluminium', 0.022, 0.4, 0.03, fx + 0.25, 0.5, pzc - 0.31, 0, 0.008);
  labelP.add(labelMaterial, quad(0.09, 0.03, labels.rects.fridge), mat4(fx - 0.18, 0.74, pzc - 0.2995, Math.PI));
  // Drawer unit
  w.box('paintWhite', 0.5, 0.7, 0.55, P.x1 - 0.42, 0.37, pzc + 0.03, 0, 0.015);
  for (let k = 0; k < 3; k++) {
    w.box('panelWhite', 0.48, 0.215, 0.02, P.x1 - 0.42, 0.13 + k * 0.23, pzc - 0.255, 0, 0.006);
    w.box('aluminium', 0.16, 0.015, 0.02, P.x1 - 0.42, 0.2 + k * 0.23, pzc - 0.272, 0, 0.005);
  }
  // Waste bin
  w.cyl('safetyYellow', 0.14, 0.42, P.x1 - 0.95, 0.21, pzc - 0.05, 'y', seg, 0.12);
  w.cyl('blackPlastic', 0.145, 0.03, P.x1 - 0.95, 0.435, pzc - 0.05, 'y', seg);
  // Ice box with plasma tubes
  const ix = P.x0 + 0.32, iz = pzc + 0.02;
  w.box(M.iceBox, 0.32, 0.12, 0.24, ix, P.top + 0.06, iz, 0, 0.02);
  w.box(M.ice, 0.29, 0.01, 0.21, ix, P.top + 0.115, iz, 0, 0.004);
  for (let r = 0; r < 2; r++) for (let c = 0; c < 5; c++) {
    const x = ix - 0.1 + c * 0.05, z = iz - 0.04 + r * 0.08;
    w.cyl(M.tubeBody, 0.014, 0.09, x, P.top + 0.115 + 0.03, z, 'y', 12);
    w.cyl(M.plasma, 0.011, 0.05, x, P.top + 0.115 + 0.02, z, 'y', 10);
    w.cyl(r ? M.capRed : M.capYellow, 0.015, 0.016, x, P.top + 0.115 + 0.083, z, 'y', 12);
  }
  // Matrix bottles with plain labels, facing the corridor
  const bottles = [
    ['plasmaH', M.plasma, M.capRed, 0.04, 0.13], ['plasmaR', M.plasma, M.capRed, 0.04, 0.13],
    ['sgf', M.gastric, M.capYellow, 0.045, 0.15], ['sif', M.intestinal, M.capGreen, 0.045, 0.15],
    ['quench', M.solvent, M.capBlue, 0.05, 0.16]
  ];
  bottles.forEach(([key, liquid, cap, r, h], k) => {
    const x = P.x0 + 0.62 + k * 0.13, z = pzc - 0.06;
    bottle(w, M, x, P.top, z, r, h, liquid, cap, 0.7, seg);
    labelP.add(labelMaterial, wrap(r + 0.0012, h * 0.45, 1.7, labels.rects[key]), mat4(x, P.top + h * 0.45, z, Math.PI));
    w.add(M.contact, flatPlane(r * 3.2, r * 3.2), mat4(x, P.top + 0.0015, z));
  });
  // Tube rack, tip box, pipettes on a stand, vortex mixer
  const rx = P.x1 - 0.62;
  w.box('paintWhite', 0.24, 0.05, 0.1, rx, P.top + 0.025, pzc - 0.12, 0, 0.006);
  for (let c = 0; c < 6; c++) {
    w.cyl(M.tubeBody, 0.007, 0.06, rx - 0.09 + c * 0.036, P.top + 0.06, pzc - 0.12, 'y', 8);
    w.cyl(c % 2 ? M.capBlue : 'label', 0.0075, 0.012, rx - 0.09 + c * 0.036, P.top + 0.095, pzc - 0.12, 'y', 8);
  }
  w.box(M.capBlue, 0.13, 0.07, 0.09, rx + 0.02, P.top + 0.035, pzc + 0.06, 0, 0.006);
  w.box('glassTinted', 0.125, 0.012, 0.085, rx + 0.02, P.top + 0.076, pzc + 0.06, 0, 0.003);
  const sx2 = P.x1 - 0.25;
  w.box('paintGrey', 0.2, 0.012, 0.12, sx2, P.top + 0.006, pzc + 0.1, 0, 0.004);
  w.box('paintGrey', 0.02, 0.36, 0.02, sx2, P.top + 0.18, pzc + 0.13);
  w.box('paintGrey', 0.2, 0.02, 0.05, sx2, P.top + 0.34, pzc + 0.11);
  for (const k of [-1, 0, 1]) {
    const x = sx2 + k * 0.06;
    w.cyl('paintWhite', 0.013, 0.17, x, P.top + 0.25, pzc + 0.085, 'y', 12);
    w.cyl('paintGrey', 0.006, 0.07, x, P.top + 0.13, pzc + 0.085, 'y', 8, 0.003);
    w.cyl(k ? M.capBlue : M.capYellow, 0.015, 0.02, x, P.top + 0.345, pzc + 0.085, 'y', 12);
  }
  w.box('paintWhite', 0.13, 0.08, 0.15, P.x1 - 0.95, P.top + 0.04, pzc - 0.02, 0, 0.02);
  w.cyl('rubber', 0.03, 0.02, P.x1 - 0.95, P.top + 0.09, pzc - 0.02, 'y', 16);
  w.add(M.contactSoft, flatPlane(pw + 0.4, pd + 0.35), mat4(pxc, 0.003, pzc));
  w.add(M.contact, flatPlane(0.4, 0.32), mat4(ix, P.top + 0.0015, iz));

  // Floor contact under the port pedestal.
  w.add(M.contact, flatPlane(0.56, 0.56), mat4(-6.90, 0.003, pz));

  const worldSet = instanced(w.merged(), [I], { renderer, name: 'analytics-static' });
  group.add(worldSet.group);
  const labelMesh = new THREE.Mesh(mergeParts(labelP.byMaterial.get(labelMaterial), true), labelMaterial);
  labelMesh.name = 'analytics-labels'; labelMesh.receiveShadow = true;
  const screenMesh = new THREE.Mesh(mergeParts(screenP.byMaterial.get(screenMaterial), true), screenMaterial);
  screenMesh.name = 'analytics-screens';
  group.add(labelMesh, screenMesh);
  if (options.markings !== false) group.add(floorMarkings(renderer));

  // LEDs and light bars: one instanced mesh, coloured per instance every frame.
  const ledMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: 0xffffff }), leds.length);
  ledMesh.name = 'analytics-leds';
  const q = new THREE.Quaternion(), v = new THREE.Vector3(), sc = new THREE.Vector3(), m4 = new THREE.Matrix4();
  leds.forEach((l, i) => ledMesh.setMatrixAt(i, m4.compose(v.set(l.x, l.y, l.z), q, sc.set(l.sx, l.sy, l.sz))));
  const kinds = { green: 0, blue: 1, white: 2, run: 3, active: 4, strip: 5, bar: 6, curtain: 7 };
  const ledKind = Int8Array.from(leds, l => kinds[l.kind]);
  const ledPort = Int8Array.from(leds, l => l.port);
  const random = rng(4242);
  const ledPhase = Float32Array.from(leds, () => random() * 6.283);
  const colour = new THREE.Color();
  leds.forEach((l, i) => ledMesh.setColorAt(i, colour.setRGB(1, 1, 1)));
  ledMesh.frustumCulled = false;
  group.add(ledMesh);

  // ---- Port state, engine control and the default cycle ----
  const ports = [...LCMS_X.map((x, i) => ({ name: 'lcms-' + i, index: i })), { name: 'star', index: 8 }];
  const auto = options.auto !== false;
  for (const port of ports) Object.assign(port, {
    open: 0, state: 'idle', plate: false, lift: 0, moving: false, running: false,
    drivenOpen: !auto, drivenState: !auto, drivenPlate: !auto
  });
  const byName = new Map(ports.map(port => [port.name, port]));
  const cycle = { open: 0, state: 'idle', plate: false, lift: 0, moving: false, running: false };
  const head = [0, 0, 0];
  const mA = new THREE.Matrix4(), mB = new THREE.Matrix4();
  let lastT = 0;

  function applyPort(port) {
    if (port.index < 8) {
      const x = LCMS_X[port.index], z = lerp(DRAWER_CLOSED_Z, PORT_Z, port.open);
      drawers.setMatrix(port.index, mA.makeTranslation(x, NEST_Y, z));
      plates.setMatrix(port.index, port.plate ? mA.makeTranslation(x, NEST_Y + port.lift, z) : hidden);
    } else {
      const x = lerp(SHUTTLE_IN, SHUTTLE_OUT, port.open);
      carriage.setMatrix(0, mA.makeTranslation(x, NEST_Y, pz));
      plates.setMatrix(8, port.plate ? mA.makeTranslation(x, NEST_Y + port.lift, pz) : hidden);
    }
  }

  function update(t) {
    lastT = t;
    for (const port of ports) {
      if (port.index < 8) lcmsCycle(t, port.index, cycle); else starCycle(t, cycle);
      if (!port.drivenOpen) { port.open = cycle.open; port.moving = cycle.moving; }
      if (!port.drivenState) port.state = cycle.state;
      if (!port.drivenPlate) { port.plate = cycle.plate; port.lift = cycle.lift; }
      port.running = port.drivenState ? port.state !== 'fault' && port.state !== 'held' : cycle.running;
      applyPort(port);
    }
    // STAR pipetting head.
    headPose(t, head);
    gantrySet.setMatrix(0, mB.copy(headBase).multiply(mA.makeTranslation(head[0] - starBake.gantryX, 0, 0)));
    channelSet.setMatrix(0, mB.copy(headBase).multiply(mA.makeTranslation(head[0] - starBake.gantryX, -TIP_DIP * head[2], head[1])));
    // LEDs.
    const pulse = 0.5 + 0.5 * Math.sin(t * 2.4);
    for (let i = 0; i < leds.length; i++) {
      const port = ledPort[i] >= 0 ? ports[ledPort[i]] : null;
      switch (ledKind[i]) {
        case 0: colour.setRGB(0.25, 1.6, 0.5); break;
        case 1: colour.setRGB(0.3, 0.7, 1.8); break;
        case 2: colour.setRGB(0.9, 0.95, 1.0); break;
        case 3: { const k = port.running ? 0.55 + 0.45 * Math.sin(t * 3.1 + ledPhase[i]) : 0.12; colour.setRGB(0.3 * k, 0.7 * k, 1.8 * k); break; }
        case 4: { const k = port.moving ? 1 : 0.08; colour.setRGB(1.7 * k, 0.9 * k, 0.12 * k); break; }
        case 5: { const k = port.running ? 0.7 + 0.3 * Math.sin(t * 1.3 + ledPhase[i]) : 0.45; colour.setRGB(0.25 * k, 0.6 * k, 1.75 * k); break; }
        case 6: {
          const rgb = STATE_RGB[port.state] || STATE_RGB.idle;
          const k = port.state === 'fault' ? 0.35 + 0.65 * (Math.sin(t * 6.28) > 0 ? 1 : 0) : 1;
          colour.setRGB(rgb[0] * k, rgb[1] * k, rgb[2] * k); break;
        }
        case 7: colour.setRGB(1.2 * (0.6 + 0.4 * pulse), 0.1, 0.08); break;
        default: colour.setRGB(1, 1, 1);
      }
      ledMesh.setColorAt(i, colour);
    }
    ledMesh.instanceColor.needsUpdate = true;
  }
  update(0);

  const portFor = name => {
    const port = byName.get(String(name).toLowerCase().replace(/\s+/g, ''));
    if (!port) throw new Error('Unknown analytics port: ' + name);
    return port;
  };
  function setPortState(name, state) {
    if (!STATES.includes(state)) throw new Error('Unknown port state: ' + state);
    const port = portFor(name);
    port.state = state; port.drivenState = true;
  }
  function setPlate(name, visible) {
    const port = portFor(name);
    port.plate = Boolean(visible); port.lift = 0; port.drivenPlate = true;
    applyPort(port);
  }
  function setOpen(port, open) {
    port.open = Math.max(0, Math.min(1, Number(open) || 0));
    port.moving = port.open > 0.001 && port.open < 0.999;
    port.drivenOpen = true;
    applyPort(port);
  }
  function setAuto(on = true) {
    for (const port of ports) port.drivenOpen = port.drivenState = port.drivenPlate = !on;
    update(lastT);
  }

  const lcms = ports.slice(0, 8).map(port => ({
    index: port.index, name: port.name, label: `LC\u2013MS ${port.index + 1}`,
    port: new THREE.Vector3(LCMS_X[port.index], NEST_Y, PORT_Z),
    closed: new THREE.Vector3(LCMS_X[port.index], NEST_Y, DRAWER_CLOSED_Z),
    dock: new THREE.Vector3(LCMS_X[port.index], 0, DOCK_Z),
    dockHeading: -Math.PI / 2,
    drawer: open => setOpen(port, open),
    plate: visible => setPlate(port.name, visible),
    setState: state => setPortState(port.name, state),
    get open() { return port.open; }, get state() { return port.state; }
  }));
  const starPort = ports[8];
  const star = {
    name: 'star',
    port: new THREE.Vector3(STAR_PORT.x, NEST_Y, STAR_PORT.z),
    inside: new THREE.Vector3(SHUTTLE_IN, NEST_Y, STAR_PORT.z),
    dock: new THREE.Vector3(STAR_DOCK.x, 0, STAR_DOCK.z),
    dockHeading: Math.PI / 2,
    shuttle: k => setOpen(starPort, k),
    plate: visible => setPlate('star', visible),
    setState: state => setPortState('star', state),
    get open() { return starPort.open; }, get state() { return starPort.state; }
  };

  return {
    group, update, lcms, star, setPortState, setPlate, setAuto,
    anchors: {
      corridor: { zMin: -28.4, zMax: -24.4, travelZ: ANALYTICS.corridor.travelZ, xMin: -13.2, xMax: 13.2 },
      lcmsPorts: lcms.map(l => l.port.clone()), lcmsDocks: lcms.map(l => l.dock.clone()),
      starPort: star.port.clone(), starDock: star.dock.clone(),
      spineFront: SPINE_FRONT, benchFront: BENCH_FRONT, prepBench: { ...PREP }
    },
    demoCamera: { position: [0, 3.2, -19], target: [0, 1, -29] }
  };
}

// Sandbox only: a stand-in north wall so the bay is seen against something.
export async function demo(ctx, built, params) {
  const { THREE, scene } = ctx;
  if (params.get('wall') === '0') return;
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(27, 9), standard(0xe9ebe7, .8, 0, .25));
  wall.position.set(0, 4.5, -33.0);
  wall.receiveShadow = true;
  const dado = new THREE.Mesh(new THREE.PlaneGeometry(27, 0.9), standard(0xb9c0bc, .6, .1, .3));
  dado.position.set(0, 0.45, -32.99);
  scene.add(wall, dado);
}
