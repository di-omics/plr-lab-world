// Central cell factory wing (x -13.5..13.5, z 24.4..45), south of the assay hall.
// A proposed, simulated facility: it expands and banks every qualified receptor cell line and sends
// cell plates and cell reservoirs to the workcells through three outbound load ports.
//
// Layout in building coordinates (metres, see layout.js):
//   z 24.4..26.4  dispatch band: three pass-through load ports facing north. Each port's inner shuttle
//                 (a small gantry) lifts plates off the plate track behind it onto the port's two nests.
//   z 25.65..38.6 an indexing plate track loops through the room. Long incubator banks stand along both
//                 straights (singles on white bases, some stacked two-high with a plate lift).
//   inside loop   a plate-hotel aisle served by two rail robots, and two isolators (reservoir filling).
//   z 38.6..45    plating station on the loop and the bioreactor suite along the south wall.
//   west / east   cell culture cabinets, media preparation and fridges / cell counting, QC and cryogenic bank.
// Motion is a pure function of scene time t and update() allocates nothing.
import {
  bakeBatches, instanced, mat4, parts, roundedBox, cylinder, sphere, finish, standard,
  rng, clamp01, lerp, smoother, cyclic, track, canvasTexture
} from './common.js';

const PI = Math.PI, TAU = 2 * Math.PI, HALF = Math.PI / 2;
const FONT = '"Helvetica Neue", Helvetica, Arial, sans-serif';

// ------------------------------------------------------------------ plate track (indexing loop)
const TRACK = (() => {
  const W = 2.75, R = 0.5, zN = 25.65, pitch = 2 / 3, stops = 54, cycle = 2.4, move = 0.9;
  const length = stops * pitch;                      // 36 m
  const runX = 2 * (W - R);                          // north and south straights
  const runZ = (length - 2 * runX - TAU * R) / 2;    // west and east straights
  return {
    W, R, zN, zS: zN + runZ + 2 * R, pitch, stops, length, runX, runZ, cycle, move, dwell: cycle - move,
    loop: stops * cycle, carriers: stops / 2, s0: 0.25,
    level: 0.975                                     // plate bottom on a carrier, bridge or single incubator slot
  };
})();

function makePath() {
  const { W, R, zN, zS } = TRACK, a = W - R, q = HALF * R;
  const segs = [];
  let s = 0;
  const line = (x0, z0, x1, z1) => {
    const len = Math.hypot(x1 - x0, z1 - z0);
    segs.push({ arc: false, s, len, x0, z0, dx: (x1 - x0) / len, dz: (z1 - z0) / len });
    s += len;
  };
  const arc = (cx, cz, a0) => { segs.push({ arc: true, s, len: q, cx, cz, a0 }); s += q; };
  line(a, zN, -a, zN); arc(-a, zN + R, -HALF);          // north straight runs west
  line(-W, zN + R, -W, zS - R); arc(-a, zS - R, PI);    // west straight runs south
  line(-a, zS, a, zS); arc(a, zS - R, HALF);            // south straight runs east
  line(W, zS - R, W, zN + R); arc(a, zN + R, 0);        // east straight runs north
  const total = s;
  const at = (sIn, out) => {
    const u = ((sIn % total) + total) % total;
    let seg = segs[segs.length - 1];
    for (let i = 0; i < segs.length; i++) if (u < segs[i].s + segs[i].len) { seg = segs[i]; break; }
    const d = u - seg.s;
    if (seg.arc) {
      const th = seg.a0 - d / R;
      out.x = seg.cx + R * Math.cos(th); out.z = seg.cz + R * Math.sin(th);
      out.tx = Math.sin(th); out.tz = -Math.cos(th);
    } else {
      out.x = seg.x0 + seg.dx * d; out.z = seg.z0 + seg.dz * d; out.tx = seg.dx; out.tz = seg.dz;
    }
    out.lx = out.tz; out.lz = -out.tx;               // unit lateral pointing to the inside of the loop
    out.yaw = Math.atan2(-out.tz, out.tx);           // yaw that turns local +x along the track
    return out;
  };
  const polyline = () => {
    const pts = [];
    for (const seg of segs) {
      if (!seg.arc) { pts.push([seg.x0, seg.z0]); continue; }
      for (let i = 0; i < 12; i++) { const p = at(seg.s + seg.len * i / 12, {}); pts.push([p.x, p.z]); }
    }
    return pts;
  };
  return { at, total, polyline };
}

// A hard-edged profile swept along a polyline in the x-z plane. Edge = [u0, v0, u1, v1, nu, nv]
// with u lateral (toward the loop inside) and v height.
function sweepGeometry(THREE, pts, edges, closed = true) {
  const n = pts.length, count = closed ? n : n - 1;
  const frames = pts.map((p, i) => {
    const pi = closed ? (i - 1 + n) % n : Math.max(0, i - 1), ni = closed ? (i + 1) % n : Math.min(n - 1, i + 1);
    let ax = p[0] - pts[pi][0], az = p[1] - pts[pi][1], bx = pts[ni][0] - p[0], bz = pts[ni][1] - p[1];
    let la = Math.hypot(ax, az), lb = Math.hypot(bx, bz);
    if (la < 1e-9) { ax = bx; az = bz; la = lb; }
    if (lb < 1e-9) { bx = ax; bz = az; lb = la; }
    ax /= la; az /= la; bx /= lb; bz /= lb;
    let tx = ax + bx, tz = az + bz;
    const lt = Math.hypot(tx, tz) || 1; tx /= lt; tz /= lt;
    const k = 1 / Math.max(.4, tx * bx + tz * bz);
    return { x: p[0], z: p[1], ox: tz * k, oz: -tx * k, nx: tz, nz: -tx };
  });
  const pos = [], nor = [];
  const A = new THREE.Vector3(), B = new THREE.Vector3(), C = new THREE.Vector3(), D = new THREE.Vector3();
  const e1 = new THREE.Vector3(), e2 = new THREE.Vector3(), cr = new THREE.Vector3();
  for (let i = 0; i < count; i++) {
    const f0 = frames[i], f1 = frames[(i + 1) % n];
    for (const [u0, v0, u1, v1, nu, nv] of edges) {
      A.set(f0.x + f0.ox * u0, v0, f0.z + f0.oz * u0);
      B.set(f0.x + f0.ox * u1, v1, f0.z + f0.oz * u1);
      C.set(f1.x + f1.ox * u1, v1, f1.z + f1.oz * u1);
      D.set(f1.x + f1.ox * u0, v0, f1.z + f1.oz * u0);
      const n0 = [f0.nx * nu, nv, f0.nz * nu], n1 = [f1.nx * nu, nv, f1.nz * nu];
      cr.crossVectors(e1.subVectors(B, A), e2.subVectors(C, A));
      const flip = cr.x * (n0[0] + n1[0]) + cr.y * (n0[1] + n1[1]) + cr.z * (n0[2] + n1[2]) < 0;
      const quad = flip ? [[A, n0], [C, n1], [B, n0], [A, n0], [D, n1], [C, n1]] : [[A, n0], [B, n0], [C, n1], [A, n0], [C, n1], [D, n1]];
      for (const [P, N] of quad) { pos.push(P.x, P.y, P.z); nor.push(N[0], N[1], N[2]); }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  return g;
}
const rect = (u0, u1, v0, v1) => [[u0, v1, u1, v1, 0, 1], [u0, v0, u1, v0, 0, -1], [u1, v0, u1, v1, 1, 0], [u0, v0, u0, v1, -1, 0]];

// ------------------------------------------------------------------ textures
// Plate atlas, 512 x 256: 384-well plate top | reservoir top / plate side | barcode side.
const UV_TOP = [0, .332, .5, 1], UV_RES = [.5, .332, 1, 1], UV_SIDE = [0, 0, .5, .332], UV_CODE = [.5, 0, 1, .332];
function drawPlateAtlas(g) {
  g.fillStyle = '#efefec'; g.fillRect(0, 0, 256, 171);
  g.fillStyle = '#dedfdb'; g.fillRect(0, 0, 256, 5); g.fillRect(0, 166, 256, 5); g.fillRect(0, 0, 5, 171); g.fillRect(251, 0, 5, 171);
  for (let r = 0; r < 16; r++) for (let c = 0; c < 24; c++) {
    const x = 20 + c * 9, y = 14 + r * 9;
    g.fillStyle = '#b8455f'; g.fillRect(x + 1, y + 1, 7, 7);
    g.fillStyle = '#d66a83'; g.fillRect(x + 2, y + 2, 4, 4);
  }
  g.fillStyle = '#efefec'; g.fillRect(256, 0, 256, 171);
  const grad = g.createLinearGradient(256, 0, 512, 171);
  grad.addColorStop(0, '#d9768d'); grad.addColorStop(1, '#bf4d69');
  g.fillStyle = grad; g.fillRect(272, 15, 224, 141);
  g.fillStyle = 'rgba(255,255,255,.35)'; g.fillRect(272, 15, 224, 6);
  g.fillStyle = '#e8e2e3'; g.fillRect(0, 171, 512, 85);
  g.fillStyle = '#d5cdd0'; g.fillRect(0, 238, 512, 18);
  g.fillStyle = '#fbfbfa'; g.fillRect(318, 182, 140, 52);
  const random = rng(99);
  for (let x = 326; x < 450; x += 2) if (random() > .45) { g.fillStyle = '#202224'; g.fillRect(x, 188, random() > .6 ? 2 : 1, 36); }
}

function plateGeometry(THREE, h, top) {
  const g = new THREE.BoxGeometry(.1278, h, .0855);
  const uv = g.attributes.uv;
  const faces = [UV_SIDE, UV_SIDE, top, UV_SIDE, UV_CODE, UV_SIDE];
  for (let f = 0; f < 6; f++) for (let i = 0; i < 4; i++) {
    const k = f * 4 + i, r = faces[f];
    uv.setXY(k, r[0] + uv.getX(k) * (r[2] - r[0]), r[1] + uv.getY(k) * (r[3] - r[1]));
  }
  return g;
}

// A shelf-packed atlas of signs and small labels. Each entry: { key, title, sub, w, h, px }.
function signAtlas(THREE, renderer, list) {
  const width = 2048;
  let x = 0, y = 0, rowH = 0;
  const placed = [];
  for (const s of list) {
    const pw = Math.round(s.w * s.px), ph = Math.round(s.h * s.px);
    if (x + pw > width) { x = 0; y += rowH + 6; rowH = 0; }
    placed.push({ ...s, X: x, Y: y, pw, ph });
    x += pw + 6; rowH = Math.max(rowH, ph);
  }
  let height = 64;
  while (height < y + rowH) height *= 2;
  const texture = canvasTexture(width, height, g => {
    for (const p of placed) {
      const { X, Y, pw, ph } = p;
      g.fillStyle = p.bg || '#f5f6f3'; g.fillRect(X, Y, pw, ph);
      g.strokeStyle = 'rgba(40,50,52,.25)'; g.lineWidth = Math.max(1, ph * .02); g.strokeRect(X + 1, Y + 1, pw - 2, ph - 2);
      const bar = p.bar === false ? 0 : Math.round(ph * .13);
      if (bar) { g.fillStyle = p.accent || '#178f80'; g.fillRect(X + Math.round(ph * .12), Y + Math.round(ph * .18), bar, ph - Math.round(ph * .36)); }
      const left = X + (bar ? Math.round(ph * .12) * 2 + bar : 0);
      g.fillStyle = p.ink || '#1c2629';
      g.textBaseline = 'middle';
      if (p.center) {
        g.textAlign = 'center';
        g.font = `500 ${Math.round(ph * .56)}px ${FONT}`;
        g.fillText(p.title, X + pw / 2, Y + ph * .54);
        g.textAlign = 'left';
      } else if (p.sub) {
        g.font = `500 ${Math.round(ph * .38)}px ${FONT}`;
        g.fillText(p.title, left, Y + ph * .36);
        g.fillStyle = '#56656b';
        g.font = `400 ${Math.round(ph * .23)}px ${FONT}`;
        g.fillText(p.sub, left, Y + ph * .72);
      } else {
        g.font = `500 ${Math.round(ph * .5)}px ${FONT}`;
        g.fillText(p.title, left, Y + ph * .53);
      }
    }
  }, renderer);
  const uv = {};
  for (const p of placed) uv[p.key] = [p.X / width, 1 - (p.Y + p.ph) / height, (p.X + p.pw) / width, 1 - p.Y / height];
  return { texture, uv, sizes: Object.fromEntries(list.map(s => [s.key, [s.w, s.h]])) };
}

// Operator screens (unlit): 1024 x 512, four 512 x 256 panels.
const SCREEN_UV = { reactor: [0, .5, .5, 1], qc: [.5, .5, 1, 1], list: [0, 0, .5, .5], isolator: [.5, 0, 1, .5] };
function drawScreens(g) {
  const panel = (X, Y, title) => {
    g.fillStyle = '#0e171b'; g.fillRect(X, Y, 512, 256);
    g.fillStyle = '#173238'; g.fillRect(X, Y, 512, 34);
    g.fillStyle = '#9fe0d3'; g.font = `500 20px ${FONT}`; g.textBaseline = 'middle'; g.fillText(title, X + 14, Y + 17);
    g.fillStyle = '#5fc48f'; g.beginPath(); g.arc(X + 490, Y + 17, 7, 0, TAU); g.fill();
  };
  const trend = (X, Y, w, h, colour, seed, amp) => {
    const r = rng(seed); g.strokeStyle = colour; g.lineWidth = 2.5; g.beginPath();
    let v = .5;
    for (let i = 0; i <= 60; i++) { v = clamp01(v + (r() - .5) * amp); const px = X + w * i / 60, py = Y + h * (1 - (.3 + v * .4)); i ? g.lineTo(px, py) : g.moveTo(px, py); }
    g.stroke();
  };
  // Bioreactor
  panel(0, 0, 'Bioreactor \u00b7 fed batch');
  g.font = `500 30px ${FONT}`; g.fillStyle = '#e8f1ef';
  [['37.0 \u00b0C', 52], ['pH 7.10', 102], ['DO 40 %', 152], ['60 rpm', 202]].forEach(([s, y]) => g.fillText(s, 16, y + 12));
  g.strokeStyle = '#26444a'; g.lineWidth = 1; for (let i = 0; i < 5; i++) { g.beginPath(); g.moveTo(190, 50 + i * 45); g.lineTo(500, 50 + i * 45); g.stroke(); }
  trend(190, 44, 310, 200, '#43c6ad', 3, .25); trend(190, 44, 310, 200, '#e0a63c', 5, .18);
  // QC
  panel(512, 0, 'Cell count and viability');
  g.fillStyle = '#e8f1ef'; g.font = `500 34px ${FONT}`; g.fillText('96.4 % viable', 528, 70);
  g.font = `400 22px ${FONT}`; g.fillStyle = '#a9bcbc'; g.fillText('2.1 million cells per mL', 528, 108);
  const r = rng(11);
  for (let i = 0; i < 26; i++) { const h = 110 * Math.exp(-((i - 12) ** 2) / 30) * (.8 + r() * .3) + 4; g.fillStyle = i > 7 && i < 19 ? '#43c6ad' : '#3a5a60'; g.fillRect(540 + i * 17, 240 - h, 13, h); }
  // Cell line list
  panel(0, 256, 'Cell lines in expansion');
  g.font = `400 19px ${FONT}`;
  for (let i = 0; i < 8; i++) {
    const y = 256 + 58 + i * 24;
    g.fillStyle = i % 2 ? '#13252a' : '#0e171b'; g.fillRect(8, y - 12, 496, 24);
    g.fillStyle = '#d6e4e2'; g.fillText(`Receptor line ${String(37 + i * 13).padStart(3, '0')}`, 16, y);
    g.fillStyle = '#8fb3ad'; g.fillText(`passage ${4 + (i * 3) % 7}`, 250, y);
    g.fillStyle = i === 5 ? '#e0a63c' : '#5fc48f'; g.fillText(i === 5 ? 'hold' : 'ready', 420, y);
  }
  // Isolator
  panel(512, 256, 'Reservoir filling');
  g.fillStyle = '#e8f1ef'; g.font = `500 30px ${FONT}`; g.fillText('Batch 12 of 40', 528, 256 + 74);
  g.fillStyle = '#26444a'; g.fillRect(528, 256 + 110, 460, 22); g.fillStyle = '#43c6ad'; g.fillRect(528, 256 + 110, 140, 22);
  g.font = `400 20px ${FONT}`; g.fillStyle = '#a9bcbc'; g.fillText('Grade A air \u00b7 0.45 m/s', 528, 256 + 168); g.fillText('Pressure +15 Pa', 528, 256 + 200);
}

function quadGeometry(THREE, w, h, r) {
  const g = new THREE.PlaneGeometry(w, h);
  const uv = g.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, r[0] + uv.getX(i) * (r[2] - r[0]), r[1] + uv.getY(i) * (r[3] - r[1]));
  return g;
}

// ------------------------------------------------------------------ module
export async function build(ctx, options = {}) {
  const { THREE, kit, renderer } = ctx;
  const layout = ctx.layout;
  const hi = (ctx.quality || 'high') !== 'medium';
  const group = new THREE.Group();
  group.name = 'cell-factory';
  const S = parts();            // static geometry, casts shadows
  const Q = parts();            // static decals and floor markings, no shadow casting
  const random = rng(4242);
  const path = makePath();
  const UP = new THREE.Vector3(0, 1, 0), IDENT = new THREE.Matrix4();
  const LV = TRACK.level;

  // ---- materials
  const M = {
    white: finish('paintWhite'), panel: finish('panelWhite'), grey: finish('paintGrey'), steel: finish('structure'),
    galv: finish('galvanised'), ss: finish('stainless'), alu: finish('aluminium'), anod: finish('anodised'),
    dark: finish('darkGrey'), black: finish('blackPlastic'), rubber: finish('rubber'), teal: finish('teal'),
    yellow: finish('safetyYellow'), glass: finish('glass'), tint: finish('glassTinted'), screenOff: finish('screen'),
    medium: finish('medium'), green: finish('ledGreen'), amber: finish('ledAmber'), red: finish('ledRed'),
    blue: finish('ledBlue'), led: finish('ledWhite'), lamp: finish('lightPanel'),
    brushed: standard(0xc4c8c9, .34, .86, .9),
    hotel: standard(0x18191b, .36, .4, .65),
    resin: standard(0x30363a, .6, 0, .35),
    line: standard(0xe3b62c, .55, 0, .3, { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4 }),
    amberMedia: standard(0xd1923a, .18, 0, .9, { transparent: true, opacity: .86, depthWrite: false }),
    capBlue: standard(0x2d6aa8, .45, 0, .4),
    insul: standard(0xeef0ec, .6, 0, .4)
  };
  M.amberMedia.userData.glass = true;
  const plateTex = canvasTexture(512, 256, drawPlateAtlas, renderer);
  const plateMat = new THREE.MeshStandardMaterial({ map: plateTex, roughness: .42, metalness: 0, envMapIntensity: .5 });
  plateMat.name = 'cell-plates';
  const screenTex = canvasTexture(1024, 512, drawScreens, renderer);
  const screenMat = new THREE.MeshBasicMaterial({ map: screenTex, color: new THREE.Color(1.15, 1.15, 1.15) });
  screenMat.name = 'screens';

  // ---- builder: boxes, cylinders and members in a local frame
  const _t = new THREE.Matrix4();
  function F(base = IDENT, target = S) {
    const put = (material, geometry, local) => { target.add(material, geometry, _t.multiplyMatrices(base, local)); };
    const api = {
      base, put,
      box(m, w, h, d, x, y, z, ry = 0, r = 0) { put(m, roundedBox(w, h, d, r), mat4(x, y, z, ry)); return api; },
      cyl(m, rad, len, x, y, z, axis = 'y', seg = 16, radB = rad) {
        put(m, cylinder(rad, radB, len, seg), mat4(x, y, z, 0, axis === 'z' ? HALF : 0, axis === 'x' ? HALF : 0));
        return api;
      },
      member(m, a, b, w, round = false, seg = 10) {
        const s = new THREE.Vector3(...a), e = new THREE.Vector3(...b), dir = e.clone().sub(s), len = dir.length();
        const local = new THREE.Matrix4().compose(s.add(e).multiplyScalar(.5),
          new THREE.Quaternion().setFromUnitVectors(UP, dir.normalize()), new THREE.Vector3(1, 1, 1));
        put(m, round ? cylinder(w / 2, w / 2, len, seg) : roundedBox(w, len, w, 0), local);
        return api;
      },
      geo(m, geometry, local = IDENT) { put(m, geometry, local); return api; },
      at(x, y, z, ry = 0, rx = 0, rz = 0) { return F(new THREE.Matrix4().multiplyMatrices(base, mat4(x, y, z, ry, rx, rz)), target); }
    };
    return api;
  }
  const W0 = F();
  const decal = F(IDENT, Q);

  // ---- signs
  const SIGN_LIST = [
    { key: 'dispatch', title: 'Outbound dispatch', sub: 'Cell plates and cell reservoirs to every workcell', w: 2.3, h: .3, px: 300 },
    { key: 'bankA', title: 'Incubator bank A', sub: 'Expansion \u00b7 37 \u00b0C \u00b7 5 % CO2', w: 1.5, h: .28, px: 300 },
    { key: 'bankD', title: 'Incubator bank D', sub: 'Expansion \u00b7 37 \u00b0C \u00b7 5 % CO2', w: 1.5, h: .28, px: 300 },
    { key: 'bankB', title: 'Incubator bank B', sub: 'Banking \u00b7 37 \u00b0C \u00b7 5 % CO2', w: 1.5, h: .28, px: 300 },
    { key: 'bankC', title: 'Incubator bank C', sub: 'Banking \u00b7 37 \u00b0C \u00b7 5 % CO2', w: 1.5, h: .28, px: 300 },
    { key: 'hotels', title: 'Plate hotels', sub: 'Outbound buffer', w: 1.2, h: .28, px: 300 },
    { key: 'reactors', title: 'Bioreactors', sub: 'Suspension expansion', w: 1.5, h: .3, px: 300 },
    { key: 'media', title: 'Media preparation', sub: 'Fridges, mixing and filtration', w: 1.7, h: .3, px: 300 },
    { key: 'cabinets', title: 'Cell culture cabinets', sub: 'Passaging and harvest', w: 1.8, h: .3, px: 300 },
    { key: 'qc', title: 'Cell counting and QC', sub: 'Viability, identity, mycoplasma', w: 1.8, h: .3, px: 300 },
    { key: 'cryo', title: 'Cryogenic cell bank', sub: 'Master and working banks', w: 1.7, h: .3, px: 300 },
    { key: 'plating', title: 'Plating station', sub: 'Fresh plates to the banks', w: 1.4, h: .26, px: 300 },
    { key: 'reservoir', title: 'Reservoir filling', sub: 'Cell suspension for seeding', w: 1.3, h: .24, px: 300 },
    { key: 'thaw', title: 'Thaw and seed train', sub: 'Vials to first flasks', w: 1.3, h: .24, px: 300 },
    ...[1, 2, 3].map(i => ({ key: 'port' + i, title: 'Port ' + i, w: .16, h: .05, px: 1400, center: true, bar: false })),
    ...[1, 2, 3, 4, 5].map(i => ({ key: 'br' + i, title: 'Bioreactor ' + i, w: .30, h: .06, px: 1100, center: true, bar: false }))
  ];
  const atlas = signAtlas(THREE, renderer, SIGN_LIST);
  const signMat = new THREE.MeshStandardMaterial({ map: atlas.texture, roughness: .55, metalness: 0, envMapIntensity: .35 });
  signMat.name = 'signs';
  // A double-sided hanging sign centred at (x, y, z) facing north (yaw 0) with an aluminium edge.
  function sign(f, key, x, y, z, ry = 0, hang = 0) {
    const [w, h] = atlas.sizes[key];
    const g = f.at(x, y, z, ry);
    g.box(M.alu, w + .03, h + .03, .022, 0, 0, 0);
    g.geo(signMat, quadGeometry(THREE, w, h, atlas.uv[key]), mat4(0, 0, -.0125, PI));
    g.geo(signMat, quadGeometry(THREE, w, h, atlas.uv[key]), mat4(0, 0, .0125, 0));
    if (hang > 0) for (const sx of [-1, 1]) g.member(M.alu, [sx * w * .38, h / 2, 0], [sx * w * .38, h / 2 + hang, 0], .008, true, 6);
  }
  function label(f, key, x, y, z, ry = 0) {
    const [w, h] = atlas.sizes[key];
    f.geo(signMat, quadGeometry(THREE, w, h, atlas.uv[key]), mat4(x, y, z, ry));
  }

  // ---- shared item geometry
  const plateGeo = plateGeometry(THREE, .0144, UV_TOP), resGeo = plateGeometry(THREE, .044, UV_RES);
  // Static plate at (x, y = bottom, z) in frame f, long side along local x.
  const plateAt = (f, x, y, z, ry = 0) => f.geo(plateMat, plateGeo, mat4(x, y + .0072, z, ry));

  // ================================================================ plate track
  const pts = path.polyline();
  W0.geo(M.anod, sweepGeometry(THREE, pts, rect(-.056, .056, .80, .885)));
  W0.geo(M.alu, sweepGeometry(THREE, pts, rect(-.063, .063, .885, .895)));
  W0.geo(M.ss, sweepGeometry(THREE, pts, [...rect(.056, .065, .852, .872), ...rect(-.065, -.056, .852, .872)]));
  W0.geo(M.grey, sweepGeometry(THREE, pts, rect(-.045, .045, .60, .68)));
  W0.geo(M.teal, sweepGeometry(THREE, pts, [[.0565, .826, .0565, .832, 1, 0], [-.0565, .826, -.0565, .832, -1, 0]]));
  const P = {};
  for (let s = .6; s < path.total - .25; s += 1.2) {
    path.at(s, P);
    const f = W0.at(P.x, 0, P.z, P.yaw);
    f.box(M.alu, .05, .79, .05, 0, .405, 0).box(M.anod, .17, .012, .11, 0, .006, 0).box(M.anod, .03, .06, .07, 0, .77, 0);
  }

  // ================================================================ stations and units along the track
  // A unit stands beside the stop on side sigma (+1 inside the loop, -1 outside) and transfers across it.
  const stop = j => path.at(TRACK.s0 + j * TRACK.pitch, {});
  const units = [];          // every incubator unit with a door
  const lifts = [];          // stacked pairs
  const stations = {};       // key -> station description
  const kitMatrices = { incubator: [] };
  const D_IN = .445, D_FACE = .30, D_ST = .18;

  function unitFrame(j, sigma) {
    const p = stop(j);
    const Dx = -sigma * p.lx, Dz = -sigma * p.lz;          // from the unit toward the track
    const yaw = Math.atan2(-Dz, Dx);
    const Zx = -Dz, Zz = Dx;                               // unit local +z in world
    const cx = p.x - Dx * .545 - Zx * .14, cz = p.z - Dz * .545 - Zz * .14;
    const matrix = mat4(cx, 0, cz, yaw);
    return { p, sigma, yaw, cx, cz, matrix, f: F(matrix) };
  }
  function addDoorUnit(fr, slotY, kind) {
    const u = { index: units.length, slotY, kind, matrix: fr.matrix, p: fr.p, sigma: fr.sigma };
    units.push(u);
    // door housing above the slot (the door slides up behind it)
    fr.f.box(M.anod, .02, .11, .21, .264, slotY + .14, .14);
    fr.f.box(M.green, .004, .012, .03, .2745, slotY + .17, .06);
    return u;
  }
  function single(j, sigma) {
    const fr = unitFrame(j, sigma), f = fr.f;
    // white base cabinet with a recessed plinth and a stainless top
    f.box(M.black, .58, .07, .667, 0, .035, 0);
    f.box(M.white, .62, .69, .662, 0, .415, 0, 0, .006);
    f.box(M.grey, .003, .5, .5, -.311, .43, 0);
    f.box(M.ss, .63, .04, .667, 0, .78, 0);
    // transfer bridge from the slot to the track
    f.box(M.ss, .205, .012, .14, .3525, LV - .006, .14);
    f.box(M.alu, .2, .012, .006, .355, LV + .006, .14 - .075).box(M.alu, .2, .012, .006, .355, LV + .006, .14 + .075);
    f.box(M.anod, .02, LV - .012 - .80, .10, .30, (LV - .012 + .80) / 2, .14);
    f.box(M.anod, .18, .028, .03, .36, LV - .03, .14 + .05);
    kitMatrices.incubator.push(fr.matrix.clone().multiply(mat4(1.275, 0, 0)));
    return { fr, unit: addDoorUnit(fr, LV, 'single') };
  }
  function stack(j, sigma) {
    const fr = unitFrame(j, sigma), f = fr.f;
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
      f.box(M.steel, .05, 2.76, .05, sx * .285, 1.38, sz * .305);
      f.box(M.rubber, .09, .012, .09, sx * .285, .006, sz * .305);
    }
    for (const y of [.185, 1.485]) f.box(M.steel, .62, .03, .66, 0, y, 0, 0, .004);
    f.box(M.steel, .62, .04, .66, 0, 2.74, 0);
    for (const [y0, y1] of [[.2, 1.47], [1.5, 2.72]]) {
      f.member(M.steel, [-.285, y0, -.305], [-.285, y1, .305], .025);
      f.member(M.steel, [-.285, y0, .305], [-.285, y1, -.305], .025);
    }
    // plate lift on the track side
    f.box(M.alu, .06, 2.82, .05, .40, 1.41, .255).box(M.anod, .1, .12, .08, .40, 2.88, .255).box(M.anod, .16, .012, .12, .40, .006, .255);
    f.box(M.dark, .012, 2.6, .02, .40 - .036, 1.4, .255);
    kitMatrices.incubator.push(fr.matrix.clone().multiply(mat4(1.275, -.6, 0)));
    kitMatrices.incubator.push(fr.matrix.clone().multiply(mat4(1.275, .7, 0)));
    const lo = addDoorUnit(fr, .375, 'lo'), up = addDoorUnit(fr, 1.675, 'hi');
    const lift = { index: lifts.length, matrix: fr.matrix, units: [lo, up] };
    lifts.push(lift);
    lo.lift = up.lift = lift;
    return { fr, lo, up, lift };
  }

  // west straight: stops 8..25, east straight: stops 35..52 (z from 26.45 to 37.78)
  const westOuter = {}, eastOuter = {}, westInner = {}, eastInner = {};
  for (let j = 9; j <= 25; j++) westOuter[j] = (j >= 14 && j <= 19) ? stack(j, -1) : single(j, -1);
  for (let j = 35; j <= 51; j++) eastOuter[j] = (j >= 41 && j <= 46) ? stack(j, -1) : single(j, -1);
  for (let j = 10; j <= 24; j++) westInner[j] = single(j, 1);
  for (let j = 36; j <= 50; j++) eastInner[j] = single(j, 1);

  // utility frames over the outer banks: posts, beam, cable tray, CO2 header with drops
  for (const side of [-1, 1]) {
    const xo = side * 3.78, xt = side * 3.28, z0 = 26.85, z1 = 37.95;
    for (let z = z0; z <= z1 + .01; z += (z1 - z0) / 3) {
      W0.box(M.steel, .08, 3.2, .08, xo, 1.6, z).box(M.steel, .2, .012, .2, xo, .006, z);
      W0.box(M.steel, .7, .08, .06, side * 3.45, 3.06, z);
    }
    W0.box(M.steel, .08, .12, z1 - z0 + .08, xo, 3.16, (z0 + z1) / 2);
    W0.box(M.galv, .30, .012, z1 - z0, xt, 3.02, (z0 + z1) / 2);
    W0.box(M.galv, .012, .06, z1 - z0, xt - .15, 3.05, (z0 + z1) / 2).box(M.galv, .012, .06, z1 - z0, xt + .15, 3.05, (z0 + z1) / 2);
    W0.cyl(M.ss, .016, z1 - z0, side * 3.12, 2.94, (z0 + z1) / 2, 'z', 10);
    W0.cyl(M.teal, .02, z1 - z0, side * 3.42, 2.94, (z0 + z1) / 2, 'z', 10);
  }
  for (const u of units) {
    if (u.kind === 'lo') continue;
    const top = u.kind === 'hi' ? 2.68 : 1.98;
    const xw = u.p.x > 0 ? 3.12 : -3.12;
    if (u.sigma > 0) continue;
    const c = new THREE.Vector3(-.05, 0, -.1).applyMatrix4(u.matrix);
    W0.member(M.ss, [xw, 2.94, c.z], [c.x, top + .02, c.z], .012, true, 6);
  }

  // ================================================================ dispatch ports
  const portParts = [];
  const ports = layout.CELLS.dispatchPorts.map((port, i) => {
    const dockAt = layout.CELLS.dispatchDocks[i];
    const f = W0.at(port.x, 0, port.z);
    const j = Math.round((2.25 - port.x) / TRACK.pitch * 1) / 1;  // stop index on the north straight
    f.box(M.black, .54, .06, .50, 0, .03, 0);
    f.box(M.panel, .60, .705, .56, 0, .4125, 0, 0, .025);
    f.box(M.panel, .52, .5, .006, 0, .36, -.281, 0, .003);
    f.box(M.anod, .12, .012, .01, 0, .55, -.284);
    f.box(M.ss, .60, .008, .56, 0, .768, 0, 0, .003);
    f.box(M.dark, .50, .045, .01, 0, .705, -.284);                       // light bar bezel
    label(f, 'port' + (i + 1), -.17, .64, -.2815, PI);
    f.box(M.yellow, .05, .05, .016, .22, .64, -.287).cyl(M.red, .017, .022, .22, .64, -.299, 'z', 14);
    for (const nx of layout.HALL.nestOffsets) {
      f.box(M.anod, .15, .018, .104, nx, .781, 0, 0, .003);
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
        f.box(M.alu, .02, .01, .02, nx + sx * .052, .795, sz * .03);
        f.box(M.anod, .012, .024, .03, nx + sx * .07, .80, sz * .03);
      }
      f.box(M.anod, .03, .024, .012, nx, .80, -.048).box(M.anod, .03, .024, .012, nx, .80, .048);
    }
    // ID reader on a post and the check camera on its mast
    f.box(M.alu, .024, .17, .024, .262, .857, -.235).box(M.anod, .07, .045, .05, .262, .955, -.235, -.6, .006);
    f.box(M.red, .004, .014, .03, .262 - .036 * Math.cos(.6), .955, -.235 - .036 * Math.sin(.6), -.6);
    f.box(M.alu, .03, .66, .03, -.262, 1.102, -.235).box(M.alu, .27, .025, .025, -.13, 1.42, -.235);
    const cam = f.at(0, 1.385, -.235, 0, -.75);
    cam.box(M.anod, .075, .06, .095, 0, 0, 0, 0, .008).cyl(M.dark, .019, .03, 0, -.044, 0, 'y', 16).cyl(M.led, .027, .006, 0, -.059, 0, 'y', 20);
    // inner shuttle frame over the port and the track
    for (const sx of [-1, 1]) {
      f.box(M.alu, .04, .06, 1.24, sx * .29, 1.22, .45);
      f.box(M.alu, .04, .42, .04, sx * .29, .981, -.15);
      f.box(M.alu, .045, 1.19, .045, sx * .29, .595, 1.05).box(M.anod, .12, .012, .12, sx * .29, .006, 1.05);
      f.box(M.glass, .006, .40, .52, sx * .30, .98, .54);
    }
    f.box(M.alu, .62, .05, .04, 0, 1.22, -.15).box(M.alu, .62, .05, .04, 0, 1.22, 1.05);
    f.box(M.black, .05, .03, .7, .29, 1.265, .55);
    const nests = layout.HALL.nestOffsets.map(dx => new THREE.Vector3(port.x + dx, layout.HALL.nestHeight, port.z));
    portParts.push({ x: port.x, z: port.z, j });
    return { index: i, label: 'Port ' + (i + 1), x: port.x, z: port.z, stop: j, nests, dock: new THREE.Vector3(dockAt.x, 0, dockAt.z), heading: 0 };
  });

  // ================================================================ kit instancing
  const lane = kit.lane;
  const toLane = new THREE.Matrix4().copy(lane.matrixWorld).invert();
  const _box = new THREE.Box3(), _mw = new THREE.Matrix4();
  const insideIncubator = object => {
    if (!object.isMesh) return false;
    if (!object.geometry.boundingBox) object.geometry.computeBoundingBox();
    _box.copy(object.geometry.boundingBox).applyMatrix4(_mw.multiplyMatrices(toLane, object.matrixWorld));
    return _box.min.x > -1.505 && _box.max.x < -1.045 && _box.min.z > -.258 && _box.max.z < .258 && _box.min.y > .872 && _box.max.y < 1.665;
  };
  function bakeChildren(indices, skip) {
    const wanted = new Set(indices.map(i => lane.children[i]).filter(Boolean));
    return bakeBatches(lane, object => {
      if (object === lane) return true;
      if (object.parent === lane) return wanted.has(object);
      if (object.isLineSegments || object.isLine) return false;
      if (skip && skip(object)) return false;
      return true;
    }).main || [];
  }
  const kitStats = {};
  function kitSet(name, batches, matrices, opts = {}) {
    const set = instanced(batches, matrices, { renderer, name, ...opts });
    group.add(set.group);
    kitStats[name] = { count: matrices.length, triangles: set.triangles };
    return set;
  }
  kitSet('incubators', bakeChildren([13], insideIncubator), kitMatrices.incubator);

  // ================================================================ dynamic sets
  const ZERO = new THREE.Matrix4().makeScale(0, 0, 0);
  const zeros = n => Array.from({ length: n }, () => ZERO.clone());
  const dyn = (p, n, name) => { const set = instanced(p.merged(), zeros(n), { dynamic: true, castShadow: false, name }); group.add(set.group); return set; };

  // carriers
  const carrierParts = parts();
  F(IDENT, carrierParts)
    .box(M.anod, .20, .05, .15, 0, .885, 0, 0, .008)
    .box(M.panel, .19, .04, .14, 0, .93, 0, 0, .012)
    .box(M.alu, .15, .02, .102, 0, .965, 0)
    .box(M.blue, .05, .006, .003, 0, .925, .0715).box(M.blue, .05, .006, .003, 0, .925, -.0715);
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) F(IDENT, carrierParts).box(M.anod, .014, .022, .014, sx * .068, .98, sz * .047);
  const carriers = dyn(carrierParts, TRACK.carriers, 'carriers');

  // doors (one per incubator unit, plus the plating hatch)
  const doorParts = parts();
  F(IDENT, doorParts).box(M.panel, .008, .10, .16, 0, 0, 0, 0, .002).box(M.anod, .01, .012, .1, -.002, -.03, 0);
  const DOORS = units.length + 1;
  const doors = dyn(doorParts, DOORS, 'incubator-doors');

  // plate lifts (carriage + shelf), built with the shelf top at y = 0
  const liftParts = parts();
  F(IDENT, liftParts).box(M.anod, .085, .11, .075, .40, -.05, .255).box(M.alu, .20, .012, .14, .355, -.006, .14)
    .box(M.alu, .2, .012, .006, .355, .006, .065).box(M.alu, .2, .012, .006, .355, .006, .215);
  const liftSet = dyn(liftParts, Math.max(1, lifts.length), 'plate-lifts');

  // port shuttles: beam (moves in z), slide (x, z), gripper (x, y, z with the plate bottom at y = 0)
  const beamParts = parts(), slideParts = parts(), gripParts = parts();
  F(IDENT, beamParts).box(M.alu, .56, .045, .06, 0, 1.2725, 0).box(M.anod, .06, .04, .08, -.29, 1.27, 0).box(M.anod, .06, .04, .08, .29, 1.27, 0);
  F(IDENT, slideParts).box(M.anod, .09, .08, .09, 0, 1.28, .0, 0, .006).box(M.teal, .092, .012, .02, 0, 1.30, -.04);
  F(IDENT, gripParts).box(M.alu, .03, .5, .03, 0, .29, 0).box(M.anod, .11, .035, .07, 0, .0525, 0, 0, .004)
    .box(M.alu, .008, .04, .05, -.069, .024, 0).box(M.alu, .008, .04, .05, .069, .024, 0);
  const beams = dyn(beamParts, 3, 'shuttle-beams'), slides = dyn(slideParts, 3, 'shuttle-slides'), grippers = dyn(gripParts, 3, 'shuttle-grippers');

  // port light bars with per-instance colour
  const barMaterial = new THREE.MeshBasicMaterial({ color: 0xffffff });
  barMaterial.name = 'port-light-bars';
  const bars = new THREE.InstancedMesh(new THREE.BoxGeometry(.46, .022, .006), barMaterial, 3);
  bars.name = 'port-light-bars';
  ports.forEach((p, i) => { bars.setMatrixAt(i, mat4(p.x, .705, p.z - .29)); bars.setColorAt(i, new THREE.Color(.5, .5, .5)); });
  bars.instanceMatrix.needsUpdate = true; bars.frustumCulled = false; bars.castShadow = false;
  group.add(bars);

  // moving plates and reservoirs: carriers [0, 27), transfers [27, 45), nests [45, 51)
  const ITEM_POOL = 51;
  const platesDyn = instanced([{ geometry: plateGeo, material: plateMat }], zeros(ITEM_POOL), { dynamic: true, castShadow: false, name: 'moving-plates' });
  const resDyn = instanced([{ geometry: resGeo, material: plateMat }], zeros(ITEM_POOL), { dynamic: true, castShadow: false, name: 'moving-reservoirs' });
  group.add(platesDyn.group, resDyn.group);

  // ================================================================ routes
  // Carrier k unloads at port k mod 3. Every third group of three carriers takes a plate from bank A or B
  // (west), from the plating station into bank C or D and then a mature plate from D or C (east), or a
  // reservoir from the filling isolator spur.
  const portStop = [6, 3, 0];          // ports at x = -2, 0, 2
  const westPool = [], eastIn = [], eastOut = [];
  for (const [j, s] of Object.entries(westOuter)) (s.unit ? [s.unit] : [s.lo, s.up]).forEach(u => westPool.push({ j: +j, u }));
  for (const [j, s] of Object.entries(westInner)) westPool.push({ j: +j, u: s.unit });
  for (const [j, s] of Object.entries(eastOuter)) (s.unit ? [s.unit] : [s.lo, s.up]).forEach(u => (+j <= 43 ? eastIn : eastOut).push({ j: +j, u }));
  for (const [j, s] of Object.entries(eastInner)) (+j <= 43 ? eastIn : eastOut).push({ j: +j, u: s.unit });
  const shuffle = (list, r) => { for (let i = list.length - 1; i > 0; i--) { const k = Math.floor(r() * (i + 1)); [list[i], list[k]] = [list[k], list[i]]; } return list; };
  const rr = rng(77);
  shuffle(westPool, rr); shuffle(eastIn, rr); shuffle(eastOut, rr);
  const FEED_J = 30, SPUR_J = 51;
  const routes = [];
  let wi = 0, ei = 0, eo = 0;
  for (let k = 0; k < TRACK.carriers; k++) {
    const port = k % 3, type = Math.floor(k / 3) % 3;
    const acts = [];
    if (type === 0) {
      const a = westPool[wi++ % westPool.length];
      acts.push({ j: a.j, kind: 'unit', act: 'load', unit: a.u, item: 0 });
    } else if (type === 1) {
      const a = eastIn[ei++ % eastIn.length], b = eastOut[eo++ % eastOut.length];
      acts.push({ j: FEED_J, kind: 'feed', act: 'load', item: 0 });
      acts.push({ j: a.j, kind: 'unit', act: 'unload', unit: a.u, item: 0 });
      acts.push({ j: b.j, kind: 'unit', act: 'load', unit: b.u, item: 0 });
    } else {
      acts.push({ j: SPUR_J, kind: 'spur', act: 'load', item: 1 });
    }
    acts.push({ j: portStop[port], kind: 'port', act: 'unload', port, item: type === 2 ? 1 : 0 });
    for (const a of acts) {
      a.hand = a.act === 'load' ? .85 : (a.kind === 'port' ? .75 : .15);
      a.route = a.j * TRACK.cycle + a.hand;
    }
    // the item type carried after each load
    let carry = 0;
    for (const a of acts) if (a.act === 'load') carry = a.item; else a.item = carry;
    routes.push(acts);
  }
  // per-port delivery schedule: each port receives every six cycles
  const PORT_PERIOD = 6 * TRACK.cycle;
  const portSched = ports.map((port, p) => {
    const j = portStop[p];
    const list = [];
    for (let k = p; k < TRACK.carriers; k += 3) list.push({ k, ta: (((j - 2 * k) % TRACK.stops + TRACK.stops) % TRACK.stops) * TRACK.cycle, item: routes[k][routes[k].length - 1].item });
    list.sort((a, b) => a.ta - b.ta);
    return { j, list, t0: list[0].ta };
  });

  // ================================================================ update
  const _m = new THREE.Matrix4(), _m2 = new THREE.Matrix4(), _q = new THREE.Quaternion(), _p = new THREE.Vector3(), _s = new THREE.Vector3(1, 1, 1);
  const _c = new THREE.Color();
  const S1 = {}, S2 = {};
  const doorOpen = new Float32Array(DOORS);
  const liftY = new Float32Array(Math.max(1, lifts.length));
  const gantry = ports.map(() => ({ z: .9, x: 0, g: 1.12, item: -1 }));
  const overrides = ports.map(() => ({ state: null, nests: null }));
  const COLORS = {
    idle: [.42, .45, .46], reserved: [1.7, .9, .12], ready: [.12, 1.35, 1.15], acknowledged: [.25, 1.6, .55],
    held: [1.7, .9, .12], fault: [1.7, .18, .12]
  };
  let plateCount = 0, resCount = 0;
  const ramp = (u, a, b) => clamp01((u - a) / (b - a));
  const wrap = u => { u = ((u % TRACK.loop) + TRACK.loop) % TRACK.loop; return u > TRACK.loop / 2 ? u - TRACK.loop : u; };
  function compose(x, y, z, yaw) { _p.set(x, y, z); _q.setFromAxisAngle(UP, yaw); _s.set(1, 1, 1); return _m.compose(_p, _q, _s); }
  function emit(item, slot, x, y, z, yaw) {
    const set = item === 1 ? resDyn : platesDyn;
    const h = item === 1 ? .022 : .0072;
    set.setMatrix(slot, compose(x, y + h, z, yaw));
  }
  function emitTransfer(item, x, y, z, yaw) {
    if (item === 1) { if (resCount < 18) emit(1, 27 + resCount++, x, y, z, yaw); }
    else if (plateCount < 18) emit(0, 27 + plateCount++, x, y, z, yaw);
  }
  // lateral position d metres from the track centre toward a unit on side sigma
  const lat = (p, sigma, d, out) => { out.x = p.x + sigma * p.lx * d; out.z = p.z + sigma * p.lz * d; return out; };
  const L1 = {};

  function unitAnimation(a, u) {
    const unit = a.unit, p = unit.p, sigma = unit.sigma, lift = unit.lift;
    let d = -1, y = unit.slotY;
    if (!lift) {
      if (a.act === 'load') {
        if (u < -3.2 || u > a.hand) return;
        doorOpen[unit.index] = Math.max(doorOpen[unit.index], ramp(u, -3.0, -2.65) * (1 - ramp(u, -1.35, -1.0)));
        if (u >= -2.65) d = u < -1.45 ? lerp(D_IN, D_ST, smoother((u + 2.65) / 1.2)) : u < .15 ? D_ST : lerp(D_ST, 0, smoother((u - .15) / .7));
      } else {
        if (u < a.hand || u > 2.6) return;
        doorOpen[unit.index] = Math.max(doorOpen[unit.index], ramp(u, .8, 1.1) * (1 - ramp(u, 2.0, 2.35)));
        if (u <= 2.1) d = u < .85 ? lerp(0, D_ST, smoother((u - .15) / .7)) : u < 1.15 ? D_ST : lerp(D_ST, D_IN, smoother((u - 1.15) / .95));
      }
    } else {
      if (a.act === 'load') {
        if (u < -5.6 || u > a.hand) return;
        liftY[lift.index] = u < -4.4 ? lerp(LV, unit.slotY, smoother((u + 5.4) / 1.0)) : u < -1.9 ? unit.slotY : lerp(unit.slotY, LV, smoother((u + 1.9) / 1.3));
        doorOpen[unit.index] = Math.max(doorOpen[unit.index], ramp(u, -4.3, -4.0) * (1 - ramp(u, -2.5, -2.2)));
        if (u >= -4.0) { d = u < -2.9 ? lerp(D_IN, D_ST, smoother((u + 4.0) / 1.1)) : u < .15 ? D_ST : lerp(D_ST, 0, smoother((u - .15) / .7)); y = u < -1.9 ? unit.slotY : liftY[lift.index]; }
      } else {
        if (u < a.hand || u > 6.0) return;
        liftY[lift.index] = u < 1.0 ? LV : u < 2.3 ? lerp(LV, unit.slotY, smoother((u - 1.0) / 1.3)) : u < 4.0 ? unit.slotY : lerp(unit.slotY, LV, smoother((u - 4.0) / 1.3));
        doorOpen[unit.index] = Math.max(doorOpen[unit.index], ramp(u, 2.3, 2.6) * (1 - ramp(u, 3.7, 4.0)));
        if (u <= 3.6) { d = u < .85 ? lerp(0, D_ST, smoother((u - .15) / .7)) : u < 2.6 ? D_ST : lerp(D_ST, D_IN, smoother((u - 2.6) / 1.0)); y = u < 1.0 ? LV : liftY[lift.index]; }
      }
    }
    if (d >= 0) { lat(p, sigma, d, L1); emitTransfer(a.item, L1.x, y, L1.z, p.yaw); }
  }

  function update(t) {
    plateCount = 0; resCount = 0;
    doorOpen.fill(0);
    liftY.fill(LV);
    const n = Math.floor(t / TRACK.cycle), f = t - n * TRACK.cycle;
    const adv = f <= TRACK.dwell ? 0 : smoother((f - TRACK.dwell) / TRACK.move);
    for (const g of gantry) { g.z = .9; g.x = 0; g.g = 1.12; g.item = -1; }
    for (let k = 0; k < TRACK.carriers; k++) {
      const J = (((2 * k + n) % TRACK.stops) + TRACK.stops) % TRACK.stops;
      path.at(TRACK.s0 + (J + adv) * TRACK.pitch, S1);
      carriers.setMatrix(k, compose(S1.x, 0, S1.z, S1.yaw));
      const rc = J * TRACK.cycle + f;
      // most recent hand-over decides what the carrier holds
      const acts = routes[k];
      let last = null, best = Infinity;
      for (const a of acts) {
        const since = ((rc - a.route) % TRACK.loop + TRACK.loop) % TRACK.loop;
        if (since < best) { best = since; last = a; }
      }
      const loaded = last && last.act === 'load';
      platesDyn.setMatrix(k, loaded && last.item === 0 ? compose(S1.x, LV + .0072, S1.z, S1.yaw) : ZERO);
      resDyn.setMatrix(k, loaded && last.item === 1 ? compose(S1.x, LV + .022, S1.z, S1.yaw) : ZERO);
      // transfers in progress
      for (const a of acts) {
        const u = wrap(rc - a.j * TRACK.cycle);
        if (a.kind === 'unit') unitAnimation(a, u);
        else if (a.kind === 'feed') {
          if (u < -2.6 || u > a.hand) continue;
          const p = path.at(TRACK.s0 + a.j * TRACK.pitch, S2);
          doorOpen[DOORS - 1] = Math.max(doorOpen[DOORS - 1], ramp(u, -2.5, -2.2) * (1 - ramp(u, -1.1, -.8)));
          const d = u < -1.2 ? lerp(.62, D_ST, smoother((u + 2.3) / 1.1)) : u < .15 ? D_ST : lerp(D_ST, 0, smoother((u - .15) / .7));
          if (u >= -2.3) { lat(p, -1, d, L1); emitTransfer(0, L1.x, LV, L1.z, p.yaw); }
        } else if (a.kind === 'spur') {
          if (u < -6.5 || u > a.hand) continue;
          const p = path.at(TRACK.s0 + a.j * TRACK.pitch, S2);
          const d = u < -1.0 ? lerp(.86, D_ST, clamp01((u + 6.5) / 5.5)) : u < .15 ? D_ST : lerp(D_ST, 0, smoother((u - .15) / .7));
          lat(p, 1, d, L1); emitTransfer(1, L1.x, LV, L1.z, p.yaw);
        } else if (a.kind === 'port') {
          if (u < 0 || u > 5.3) continue;
          const g = gantry[a.port];
          const nest = Math.round((t - u - portSched[a.port].t0) / PORT_PERIOD) % 2 === 0 ? 0 : 1;
          const nx = layout.HALL.nestOffsets[(nest + 2) % 2];
          g.z = u < 1.3 ? .9 : u < 2.7 ? lerp(.9, 0, smoother((u - 1.3) / 1.4)) : u < 3.8 ? 0 : lerp(0, .9, smoother((u - 3.8) / 1.4));
          g.x = u < 1.3 ? 0 : u < 2.7 ? lerp(0, nx, smoother((u - 1.3) / 1.4)) : u < 3.8 ? nx : lerp(nx, 0, smoother((u - 3.8) / 1.4));
          g.g = u < .1 ? 1.12 : u < .5 ? lerp(1.12, LV, smoother((u - .1) / .4)) : u < .75 ? LV : u < 1.15 ? lerp(LV, 1.12, smoother((u - .75) / .4))
            : u < 2.7 ? 1.12 : u < 3.1 ? lerp(1.12, .80, smoother((u - 2.7) / .4)) : u < 3.3 ? .80 : u < 3.7 ? lerp(.80, 1.12, smoother((u - 3.3) / .4)) : 1.12;
          if (u >= a.hand && u < 3.2) g.item = a.item;
        }
      }
    }
    // shuttles, their held items and the nests
    ports.forEach((port, i) => {
      const g = gantry[i];
      beams.setMatrix(i, compose(port.x, 0, port.z + g.z, 0));
      slides.setMatrix(i, compose(port.x + g.x, 0, port.z + g.z, 0));
      grippers.setMatrix(i, compose(port.x + g.x, g.g, port.z + g.z, 0));
      if (g.item >= 0) emitTransfer(g.item, port.x + g.x, g.g, port.z + g.z, 0);
      const st = portStatus(i, t);
      for (let s = 0; s < 2; s++) {
        const item = st.nests[s];
        const x = port.nests[s].x, y = port.nests[s].y, z = port.nests[s].z;
        platesDyn.setMatrix(45 + i * 2 + s, item === 'plate' ? compose(x, y + .0072, z, 0) : ZERO);
        resDyn.setMatrix(45 + i * 2 + s, item === 'reservoir' ? compose(x, y + .022, z, 0) : ZERO);
      }
      const rgb = COLORS[st.state] || COLORS.idle;
      const on = st.state !== 'held' || cyclic(t, .8) < .4;
      _c.setRGB(on ? rgb[0] : .05, on ? rgb[1] : .05, on ? rgb[2] : .05);
      bars.setColorAt(i, _c);
    });
    bars.instanceColor.needsUpdate = true;
    for (let i = 27 + plateCount; i < 45; i++) platesDyn.setMatrix(i, ZERO);
    for (let i = 27 + resCount; i < 45; i++) resDyn.setMatrix(i, ZERO);
    // doors and lifts
    for (const u of units) {
      _m2.makeTranslation(.249, u.slotY + .035 + doorOpen[u.index] * .095, .14);
      doors.setMatrix(u.index, _m.multiplyMatrices(u.matrix, _m2));
    }
    doors.setMatrix(DOORS - 1, feedDoorMatrix(doorOpen[DOORS - 1]));
    for (const l of lifts) {
      _m2.makeTranslation(0, liftY[l.index], 0);
      liftSet.setMatrix(l.index, _m.multiplyMatrices(l.matrix, _m2));
    }
    animateExtras(t);
  }

  // Port timeline: plates arrive every PORT_PERIOD, alternating nests; a robot takes both after the second.
  function portStatus(i, t) {
    const sched = portSched[i], o = overrides[i];
    const local = t - sched.t0, q = Math.floor(local / (2 * PORT_PERIOD)), u = local - q * 2 * PORT_PERIOD;
    const tA = sched.t0 + q * 2 * PORT_PERIOD;
    const itemOf = m => { const e = sched.list[((m % sched.list.length) + sched.list.length) % sched.list.length]; return e.item === 1 ? 'reservoir' : 'plate'; };
    const base = Math.round(sched.t0 / PORT_PERIOD);
    const mA = 2 * q, mB = 2 * q + 1;
    let nests = [u >= 3.2 && u < 24 ? itemOf(mA) : null, u >= PORT_PERIOD + 3.2 && u < 24 ? itemOf(mB) : null];
    let state = u < 3.2 ? 'reserved' : u < PORT_PERIOD ? 'ready' : u < PORT_PERIOD + 3.2 ? 'reserved' : u < 21.5 ? 'ready' : u < 24 ? 'acknowledged' : 'idle';
    if (o.nests) nests = o.nests.map(v => v === true ? 'plate' : v || null);
    if (o.state) state = o.state;
    void base;
    return { state, nests, pickupAt: tA + 24, nextDeliveryAt: tA + (u < PORT_PERIOD ? PORT_PERIOD : 2 * PORT_PERIOD) };
  }

  // ================================================================ placeholders filled below
  let feedDoorMatrix = () => ZERO;
  let animateExtras = () => {};

  // ---- assemble static sets
  const staticSet = instanced(S.merged(), [new THREE.Matrix4()], { name: 'static' });
  const decalSet = instanced(Q.merged(), [new THREE.Matrix4()], { name: 'markings', castShadow: false });
  group.add(staticSet.group, decalSet.group);

  update(0);
  return {
    group,
    update,
    ports,
    setPortState(i, state) { if (overrides[i]) overrides[i].state = state || null; },
    setNestPlates(i, value) { if (overrides[i]) overrides[i].nests = value || null; },
    portStatus,
    anchors: { track: { ...TRACK }, ports: ports.map(p => ({ x: p.x, z: p.z })) },
    stats: { kit: kitStats },
    demoCamera: { position: [0, 5.5, 23], target: [0, 1, 36] }
  };
}
