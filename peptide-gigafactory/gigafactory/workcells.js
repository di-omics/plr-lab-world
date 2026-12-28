// The 24 screening workcells of the hero assay hall, with every instrument moving.
// Instrument motion replays the recorded clip (../hall/hall-motion.json.gz, 8 fps), cut and
// chained into one continuous plate journey that every workcell repeats with its own phase:
// cell seeder -> rail arm -> incubator -> liquid handler -> bench arm -> plate hotel
// -> plate reader -> rail arm -> conveyor -> load port (where a mobile manipulator collects it).
import { fetchJsonMaybeGzip } from '../photo/kit.js';
import { bakeBatches, instanced, parts, canvasTexture, smooth, cyclic, lerp, finish } from './common.js';
import { createPlates } from './plates.js';

const FPS = 8;
const STRIDE = 11; // px py pz qx qy qz qw sx sy sz visible

// Workcell enclosure, lane-local: stations run along x, the aisle end is +x, the rail is at z ~ 0.9.
export const ENCLOSURE = { x0: -4.42, x1: 3.36, z0: -1.02, z1: 1.34, height: 2.3 };
// Port nests, lane-local (the far nest is +z, which is the robot's forward side in both rows).
const NEST_66 = [2.282, .852, .324];
const CONVEYOR = { x0: 2.37, x1: 3.42, z: .32, top: .845 };
const SEEDER = new Set(['37', '41', '42']); // dispense streams, carrier, stack plate

// The plate journey. Segments replay a recorded lane between two frames, or are procedural.
// hold(key) keeps a part still (it stays where the previous segment left it).
const SEGMENTS = [
  { key: 'seed', label: 'Cell seeder plates cells', station: 'seeder', lane: 5, from: 100, to: 184, hold: k => k.startsWith('0/340/4') || k === '42', payload: 'seed' },
  { key: 'load-incubator', label: 'Rail arm loads the incubator', station: 'rail', procedural: 'rail-place', frames: 22 },
  { key: 'incubate', label: 'Incubator takes the plate in (hours, shown compressed)', station: 'incubator', lane: 5, from: 64, to: 104, hold: k => k.startsWith('0/340') || SEEDER.has(k), blendIn: 4 },
  { key: 'to-liquid-handler', label: 'Liquid handler lifts the plate onto its deck', station: 'liquid-handler', lane: 5, from: 104, to: 124, hold: k => SEEDER.has(k), blendIn: 3 },
  { key: 'dispense', label: 'Liquid handler adds the peptide series', station: 'liquid-handler', lane: 4, from: 46, to: 112, blendIn: 6 },
  { key: 'to-hotel', label: 'Bench arm parks the plate in the hotel', station: 'arm', lane: 4, from: 112, to: 141 },
  { key: 'to-reader', label: 'Bench arm loads the plate reader', station: 'arm', lane: 3, from: 0, to: 20, blendIn: 6 },
  { key: 'read', label: 'Reader measures every well', station: 'reader', lane: 3, from: 20, to: 112, step: 3 },
  { key: 'unload', label: 'Rail arm takes the plate to the exit nest', station: 'rail', lane: 3, from: 112, to: 169 },
  { key: 'to-port', label: 'Conveyor carries the plate to the load port', station: 'port', procedural: 'conveyor', frames: 26 },
  { key: 'await-pickup', label: 'Plate waits at the load port for a mobile manipulator', station: 'port', procedural: 'wait', frames: 44 }
];

export async function build(ctx, options = {}) {
  const { THREE, kit, renderer, layout } = ctx;
  const motion = ctx.motion || await fetchJsonMaybeGzip(new URL('../hall/hall-motion.json.gz', import.meta.url));
  const placements = layout.workcellPlacements(THREE);
  const count = placements.length;
  const hero = options.hero ?? 16;
  const group = new THREE.Group();
  group.name = 'workcells';

  // 1. Recorded tracks, keyed by their path below a lane ("67/10/0/2/0" ...), per source lane.
  const byUuid = new Map();
  kit.scene.traverse(object => byUuid.set(object.uuid, object));
  const tracks = {};
  for (const track of motion.tracks) {
    const object = byUuid.get(track.uuid);
    if (!object) continue;
    let top = object;
    while (top.parent && top.parent !== kit.hall) top = top.parent;
    if (top.parent !== kit.hall) continue;
    const lane = kit.hall.children.indexOf(top);
    if (lane < 3 || lane > 5) continue;
    const path = [];
    for (let o = object; o !== top; o = o.parent) path.unshift(o.parent.children.indexOf(o));
    (tracks[path.join('/')] ||= {})[lane] = track.frames;
  }
  const source = (key, lane, f) => {
    const frames = tracks[key]?.[lane];
    return frames ? frames[Math.max(0, Math.min(frames.length - 1, Math.round(f)))] : null;
  };

  // 2. Moving parts of the template workcell (lane 3 of the export), parents before children.
  const resolve = key => key.split('/').reduce((o, i) => o?.children[Number(i)], kit.lane);
  const nodes = Object.keys(tracks)
    .filter(key => !['70', '84', '92'].includes(key))
    .map(key => ({ key, node: resolve(key) }))
    .filter(n => n.node)
    .sort((a, b) => a.key.split('/').length - b.key.split('/').length);
  const index = new Map(nodes.map((n, i) => [n.node, i]));
  const keyIndex = key => nodes.findIndex(n => n.key === key);
  kit.scene.updateMatrixWorld(true);
  const laneInverse = new THREE.Matrix4().copy(kit.lane.matrixWorld).invert();
  for (const n of nodes) {
    n.parent = -1;
    for (let p = n.node.parent; p && p !== kit.lane; p = p.parent) if (index.has(p)) { n.parent = index.get(p); break; }
    const frame = n.parent >= 0 ? new THREE.Matrix4().copy(nodes[n.parent].node.matrixWorld).invert() : laneInverse.clone();
    n.pre = frame.multiply(n.node.parent.matrixWorld);
    const { position: p, quaternion: q, scale: s } = n.node;
    n.rest = [p.x, p.y, p.z, q.x, q.y, q.z, q.w, s.x, s.y, s.z, n.node.visible ? 1 : 0];
  }
  const N = nodes.length;

  // 3. Bake the still parts into one instanced set and every moving part into its own.
  const spare = kit.lane.children[93];
  const exclude = new Set([...kit.laneHelpers, spare, kit.lane.children[84], kit.lane.children[92]].filter(Boolean));
  const statics = bakeBatches(kit.lane, o => {
    if (o === kit.lane) return true;
    if (exclude.has(o) || index.has(o)) return false;
    return !(o.isLine || o.isLineSegments);
  }).main || [];
  const matrices = placements.map(p => p.matrix);
  const staticSet = instanced(statics, matrices, { renderer, name: 'workcell instruments' });
  group.add(staticSet.group);
  const zero = new THREE.Matrix4().makeScale(0, 0, 0);
  let movingTriangles = 0;
  for (const n of nodes) {
    // Parts hidden in the export (the seeder's dispense streams) are baked visible; the clip shows them.
    const hidden = [];
    n.node.traverse(o => { if (!o.visible) { hidden.push(o); o.visible = true; } });
    n.batches = bakeBatches(n.node, o => o === n.node || (!index.has(o) && !(o.isLine || o.isLineSegments))).main || [];
    hidden.forEach(o => { o.visible = false; });
    if (!n.batches.length) continue;
    n.set = instanced(n.batches, matrices.map(() => zero), { renderer, dynamic: true, castShadow: Boolean(options.dynamicShadows), name: 'moving ' + n.key });
    movingTriangles += n.set.triangles;
    group.add(n.set.group);
  }

  // 4. Forward kinematics on flat TRS arrays (no allocation per call).
  const laneLocal = nodes.map(() => new THREE.Matrix4());
  const hiddenNode = new Uint8Array(N);
  const local = new THREE.Matrix4(), vPos = new THREE.Vector3(), vQuat = new THREE.Quaternion(), vScale = new THREE.Vector3();
  function fk(values) {
    for (let i = 0; i < N; i++) {
      const o = i * STRIDE, n = nodes[i];
      vPos.set(values[o], values[o + 1], values[o + 2]);
      vQuat.set(values[o + 3], values[o + 4], values[o + 5], values[o + 6]);
      vScale.set(values[o + 7], values[o + 8], values[o + 9]);
      local.compose(vPos, vQuat, vScale);
      const out = laneLocal[i];
      if (n.parent >= 0) out.multiplyMatrices(laneLocal[n.parent], n.pre); else out.copy(n.pre);
      out.multiply(local);
      hiddenNode[i] = values[o + 10] < .5 || (n.parent >= 0 && hiddenNode[n.parent]) ? 1 : 0;
    }
  }
  const payloadMatrix = (values, target = new THREE.Matrix4()) => {
    vPos.set(values[0], values[1], values[2]);
    vQuat.set(values[3], values[4], values[5], values[6]);
    return target.compose(vPos, vQuat, vScale.set(1, 1, 1));
  };
  const payloadFrom = (position, quaternion = [0, 0, 0, 1], visible = 1) => Float32Array.from([...position, ...quaternion, 1, 1, 1, visible]);

  // 5. Compose the plate journey into one looping list of frames.
  const railJoints = ['69/19/1/2', '69/19/1/2/20', '69/19/1/2/20/20'].map(keyIndex);
  const incubatorNest = [-.922, 1.007, .14];
  const port = layout.HALL.portLocal;
  const farNest = [port.x, layout.HALL.nestHeight + .0072, port.z + layout.HALL.nestOffsets[1]];
  let ikError = 0;

  function compose(startValues, loopTarget) {
    const frames = [];
    let last = Float32Array.from(startValues), lastPayload = payloadFrom(farNest, undefined, 0);
    const push = (values, payload, segment) => { frames.push({ n: values, p: payload, s: segment }); last = values; lastPayload = payload; };
    const blend = (a, b, u) => {
      const out = new Float32Array(a.length);
      for (let o = 0; o < a.length; o += STRIDE) blendTRS(a, b, o, u, out);
      return out;
    };
    SEGMENTS.forEach((segment, s) => {
      const held = last;
      const laneValues = f => {
        const out = new Float32Array(N * STRIDE);
        nodes.forEach((n, i) => {
          const frame = segment.hold?.(n.key) ? null : source(n.key, segment.lane, f);
          out.set(frame || held.subarray(i * STRIDE, i * STRIDE + STRIDE), i * STRIDE);
        });
        return out;
      };
      if (segment.lane) {
        const step = segment.step || 1;
        const sourceFrames = [];
        for (let f = segment.from; f <= segment.to + 1e-6; f += step) sourceFrames.push(f);
        const payloadAt = f => {
          if (segment.payload === 'seed') {
            if (f < 109) {
              const stack = source('42', 5, f), k = (f - 100) / 9;
              return payloadFrom([stack[0], lerp(.876, .892, smooth(k)), stack[2]]);
            }
            if (f < 160) { const carrier = source('41', 5, f); return payloadFrom([carrier[0], carrier[1] + .011, carrier[2]]); }
          }
          const p = source('70', segment.lane, f);
          return payloadFrom([p[0], p[1], p[2]], [p[3], p[4], p[5], p[6]]);
        };
        const first = laneValues(sourceFrames[0]), firstPayload = payloadAt(sourceFrames[0]);
        for (let k = 1; k <= (segment.blendIn || 0); k++) {
          const u = smooth(k / ((segment.blendIn || 0) + 1));
          push(blend(held, first, u), blendPayload(lastPayload, firstPayload, u), s);
        }
        for (const f of sourceFrames) push(laneValues(f), payloadAt(f), s);
      } else if (segment.procedural === 'rail-place') {
        // The rail arm lowers the seeded plate onto the incubator's transfer nest, lets go and retracts.
        const start = Float32Array.from(last);
        fk(start);
        const wrist = railJoints[2];
        const attach = new THREE.Matrix4().copy(laneLocal[wrist]).invert().multiply(payloadMatrix(lastPayload));
        const angle = i => 2 * Math.atan2(start[i * STRIDE + 3], start[i * STRIDE + 6]);
        const theta0 = railJoints.map(angle);
        const probe = Float32Array.from(start), gripped = new THREE.Matrix4(), at = new THREE.Vector3(), up = new THREE.Vector3();
        const setTheta = (values, theta) => railJoints.forEach((i, j) => {
          values[i * STRIDE + 3] = Math.sin(theta[j] / 2); values[i * STRIDE + 4] = 0; values[i * STRIDE + 5] = 0; values[i * STRIDE + 6] = Math.cos(theta[j] / 2);
        });
        const residual = theta => {
          setTheta(probe, theta); fk(probe);
          gripped.multiplyMatrices(laneLocal[wrist], attach);
          at.setFromMatrixPosition(gripped); up.set(0, 1, 0).transformDirection(gripped);
          return [at.y - incubatorNest[1], at.z - incubatorNest[2], up.z * .25];
        };
        const theta = solve3(residual, theta0.slice());
        ikError = Math.hypot(...residual(theta).slice(0, 2));
        const pose = u => { const values = Float32Array.from(start); setTheta(values, theta0.map((a, j) => lerp(a, theta[j], u))); return values; };
        const nest = payloadFrom(incubatorNest);
        for (let k = 1; k <= 8; k++) {
          const values = pose(smooth(k / 8));
          fk(values);
          gripped.multiplyMatrices(laneLocal[wrist], attach);
          const e = new THREE.Vector3(), q = new THREE.Quaternion();
          gripped.decompose(e, q, new THREE.Vector3());
          // Ease the last few millimetres so the plate lands square on the nest.
          const settle = smooth((k - 5) / 3);
          push(values, blendPayload(payloadFrom([e.x, e.y, e.z], [q.x, q.y, q.z, q.w]), nest, settle), s);
        }
        for (let k = 0; k < 5; k++) push(pose(1), nest, s);
        for (let k = 1; k <= 9; k++) push(pose(1 - smooth(k / 9)), nest, s);
      } else if (segment.procedural === 'conveyor') {
        // Pusher moves the plate off the bench nest, the belt carries it through the wall, the port seats it.
        const path = [
          [0, NEST_66], [4, [CONVEYOR.x0 + .07, CONVEYOR.top + .0072, CONVEYOR.z]],
          [20, [CONVEYOR.x1 - .07, CONVEYOR.top + .0072, CONVEYOR.z]], [26, farNest]
        ];
        for (let k = 1; k <= segment.frames; k++) {
          let i = 1;
          while (i < path.length - 1 && k > path[i][0]) i++;
          const [f0, a] = path[i - 1], [f1, b] = path[i];
          const u = i === 2 ? (k - f0) / (f1 - f0) : smooth((k - f0) / (f1 - f0));
          push(Float32Array.from(last), payloadFrom(a.map((v, j) => lerp(v, b[j], u))), s);
        }
      } else if (segment.procedural === 'wait') {
        // Instruments return to the start of the next cycle while the plate waits; then the port
        // draws an uncollected plate into its outbound buffer.
        const from = Float32Array.from(last);
        for (let k = 1; k <= segment.frames; k++) {
          const values = loopTarget ? blend(from, loopTarget, smooth(k / segment.frames)) : Float32Array.from(from);
          const sink = smooth((k - (segment.frames - 6)) / 6);
          const p = payloadFrom([farNest[0] - .1 * sink, farNest[1] - .09 * sink, farNest[2]], undefined, sink >= 1 ? 0 : 1);
          push(values, p, s);
        }
      }
    });
    return frames;
  }
  // Two passes: the second starts from where the first ended, so parts that hold at the start
  // of the loop are already where the loop leaves them.
  const rest = Float32Array.from(nodes.flatMap(n => n.rest));
  const pass1 = compose(rest, null);
  const pass2 = compose(pass1[pass1.length - 1].n, pass1[0].n);
  const frames = compose(pass2[0].n, pass2[0].n);
  const total = frames.length;
  const CYCLE = total / FPS;
  const segments = [];
  frames.forEach((frame, i) => {
    const s = frame.s;
    if (!segments[s]) segments[s] = { ...SEGMENTS[s], start: i / FPS, end: (i + 1) / FPS };
    else segments[s].end = (i + 1) / FPS;
  });
  segments.forEach(s => { delete s.hold; });

  // 6. Plates riding through every workcell.
  const plates = createPlates(ctx, count);
  group.add(plates.group);

  // 7. Enclosures, load ports, conveyors, stack lights, displays and name signs.
  const fixtures = enclosureParts(layout);
  const fixtureSet = instanced(fixtures.merged(), matrices, { name: 'workcell enclosures' });
  group.add(fixtureSet.group);
  // Enclosure glass: clearer than the shared finish, because the camera often looks through two panes.
  const paneMaterial = new THREE.MeshPhysicalMaterial({ color: new THREE.Color(0xb4ddfc).convertSRGBToLinear(), roughness: .04, metalness: 0, transparent: true, opacity: .067, envMapIntensity: .85, depthWrite: false });
  paneMaterial.userData.glass = true;
  const glass = parts();
  glassPanels(glass, paneMaterial);
  const glassSet = instanced(glass.merged(), matrices, { castShadow: false, name: 'workcell glass' });
  group.add(glassSet.group);
  const screen = hmiScreen(THREE, renderer);
  const screenGeometry = new THREE.PlaneGeometry(.37, .225);
  screenGeometry.rotateY(Math.PI / 2);
  screenGeometry.translate(ENCLOSURE.x1 + .095, 1.42, ENCLOSURE.z0 + .5);
  const screenSet = instanced([{ geometry: screenGeometry, material: screen }], matrices, { castShadow: false, name: 'workcell displays' });
  group.add(screenSet.group);
  group.add(nameSigns(THREE, renderer, placements, options.readout || 'IP1'));
  const lamps = stackLamps(THREE, placements);
  group.add(lamps.group);
  const portLights = portLightBars(THREE, placements, layout);
  group.add(portLights.group);

  // 8. Phases: neighbours never run in step, and the hero workcell runs at phase 0.
  const phase = placements.map((p, i) => i === hero ? 0 : (((i * 0.6180339887) % 1) * CYCLE));
  const values = new Float32Array(N * STRIDE), payload = new Float32Array(STRIDE);
  const world = new THREE.Matrix4(), payloadLocal = new THREE.Matrix4();
  const override = placements.map(() => ({ hidePayload: false, status: null }));
  const segmentAt = time => { const u = cyclic(time, CYCLE); return segments.find(s => u >= s.start && u < s.end) || segments[segments.length - 1]; };

  function sample(time) {
    const u = cyclic(time, CYCLE) * FPS;
    const f0 = Math.floor(u) % total, f1 = (f0 + 1) % total, k = u - Math.floor(u);
    const a = frames[f0], b = frames[f1];
    for (let o = 0; o < N * STRIDE; o += STRIDE) blendTRS(a.n, b.n, o, k, values);
    blendTRS(a.p, b.p, 0, k, payload);
    payload[10] = a.p[10];
  }

  function update(t) {
    for (let w = 0; w < count; w++) {
      const time = t + phase[w];
      sample(time);
      fk(values);
      const placement = placements[w].matrix;
      for (let i = 0; i < N; i++) {
        const set = nodes[i].set;
        if (!set) continue;
        set.setMatrix(w, hiddenNode[i] ? zero : world.multiplyMatrices(placement, laneLocal[i]));
      }
      const showPlate = payload[10] > .5 && !override[w].hidePayload;
      plates.set(w, showPlate ? world.multiplyMatrices(placement, payloadMatrix(payload, payloadLocal)) : null);
      const segment = segmentAt(time);
      lamps.set(w, override[w].status || (segment.key === 'await-pickup' ? 'waiting' : 'running'));
      portLights.set(w, override[w].port || (segment.key === 'await-pickup' ? 'ready' : 'idle'));
    }
    for (const n of nodes) n.set?.commit();
    plates.commit();
    lamps.commit();
    portLights.commit();
  }
  update(0);

  // World pose of a workcell's plate at time t (for cameras and the story).
  function plateWorld(w, t, target = new THREE.Matrix4()) {
    sample(t + phase[w]);
    return target.multiplyMatrices(placements[w].matrix, payloadMatrix(payload, payloadLocal));
  }
  const stationsLocal = {
    seeder: [-2.12, 1.05, .2], incubator: [-1.27, 1.35, 0], 'liquid-handler': [0, 1.2, 0], hotel: [1.53, 1.1, -.55],
    arm: [1.53, 1.2, 0], reader: [2.29, 1.05, 0], rail: [0, .75, .9], port: [port.x, .95, port.z]
  };
  const anchors = placements.map(p => ({
    name: p.name, east: p.east, matrix: p.matrix, dock: p.dock, dockHeading: p.dockHeading,
    nearNest: p.toWorld(port.x, layout.HALL.nestHeight + .0072, port.z + layout.HALL.nestOffsets[0]),
    farNest: p.toWorld(...farNest),
    stations: Object.fromEntries(Object.entries(stationsLocal).map(([k, v]) => [k, p.toWorld(...v)]))
  }));
  const triangles = staticSet.triangles + movingTriangles + fixtureSet.triangles + glassSet.triangles;
  return {
    group, update, anchors, placements, hero, cycle: CYCLE, segments, plateWorld,
    localTime: (w, t) => cyclic(t + phase[w], CYCLE),
    segmentAt: (w, t) => segmentAt(t + phase[w]),
    setOverride(w, values) { Object.assign(override[w], values); },
    stats: { triangles, movingParts: nodes.filter(n => n.set).length, ikError, cycle: CYCLE },
    demoCamera: { position: [-0.6, 1.7, 8.5 + 3.6], target: [-5.2, 1.05, 8.5] }
  };
}

// Sandbox helper: publish stats for headless checks (read with --dump-dom).
export function demo(ctx, built) {
  const pre = document.createElement('pre');
  pre.id = 'stats';
  pre.hidden = true;
  pre.textContent = JSON.stringify({ ...built.stats, segments: built.segments.map(s => [s.key, +s.start.toFixed(2), +s.end.toFixed(2)]) });
  document.body.appendChild(pre);
}

// Interpolate one TRS record (position lerp, quaternion nlerp along the short arc, scale lerp).
function blendTRS(a, b, o, u, out) {
  out[o] = a[o] + (b[o] - a[o]) * u;
  out[o + 1] = a[o + 1] + (b[o + 1] - a[o + 1]) * u;
  out[o + 2] = a[o + 2] + (b[o + 2] - a[o + 2]) * u;
  const dot = a[o + 3] * b[o + 3] + a[o + 4] * b[o + 4] + a[o + 5] * b[o + 5] + a[o + 6] * b[o + 6];
  const sign = dot < 0 ? -1 : 1;
  let x = a[o + 3] + (sign * b[o + 3] - a[o + 3]) * u, y = a[o + 4] + (sign * b[o + 4] - a[o + 4]) * u;
  let z = a[o + 5] + (sign * b[o + 5] - a[o + 5]) * u, w = a[o + 6] + (sign * b[o + 6] - a[o + 6]) * u;
  const len = Math.hypot(x, y, z, w) || 1;
  out[o + 3] = x / len; out[o + 4] = y / len; out[o + 5] = z / len; out[o + 6] = w / len;
  out[o + 7] = a[o + 7] + (b[o + 7] - a[o + 7]) * u;
  out[o + 8] = a[o + 8] + (b[o + 8] - a[o + 8]) * u;
  out[o + 9] = a[o + 9] + (b[o + 9] - a[o + 9]) * u;
  out[o + 10] = u < 1 ? a[o + 10] : b[o + 10];
}
function blendPayload(a, b, u) {
  const out = new Float32Array(STRIDE);
  blendTRS(a, b, 0, u, out);
  out[10] = a[10] > .5 || b[10] > .5 ? 1 : 0;
  if (a[10] < .5) out.set(b);
  return out;
}

// Damped Gauss-Newton for three joint angles.
function solve3(residual, theta) {
  for (let iteration = 0; iteration < 60; iteration++) {
    const r = residual(theta);
    if (Math.hypot(...r) < 1e-5) break;
    const J = [0, 1, 2].map(j => { const d = theta.slice(); d[j] += 1e-4; return residual(d).map((v, k) => (v - r[k]) / 1e-4); });
    // Normal equations (J^TJ + lambdaI) delta = -J^Tr with J[j][k] = dr_k/dtheta_j.
    const A = [0, 1, 2].map(a => [0, 1, 2].map(b => J[a].reduce((sum, v, k) => sum + v * J[b][k], 0) + (a === b ? 1e-4 : 0)));
    const g = [0, 1, 2].map(a => -J[a].reduce((sum, v, k) => sum + v * r[k], 0));
    const delta = solveLinear(A, g);
    if (!delta) break;
    const scale = Math.min(1, .35 / Math.max(...delta.map(Math.abs)));
    theta = theta.map((v, j) => v + delta[j] * scale);
  }
  return theta;
}
function solveLinear(A, b) {
  const m = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < 3; c++) {
    let p = c;
    for (let r = c + 1; r < 3; r++) if (Math.abs(m[r][c]) > Math.abs(m[p][c])) p = r;
    if (Math.abs(m[p][c]) < 1e-12) return null;
    [m[c], m[p]] = [m[p], m[c]];
    for (let r = 0; r < 3; r++) if (r !== c) { const f = m[r][c] / m[c][c]; for (let k = c; k < 4; k++) m[r][k] -= f * m[c][k]; }
  }
  return [0, 1, 2].map(i => m[i][3] / m[i][i]);
}

// Aluminium-framed enclosure with a white back wall and fascia, the load port and the conveyor.
function enclosureParts(layout) {
  const { x0, x1, z0, z1, height: H } = ENCLOSURE;
  const p = parts();
  const post = .045;
  const posts = [x0, -2.85, -1.3, .25, 1.8, x1];
  for (const x of posts) for (const z of [z0, z1]) p.box('aluminium', post, H, post, x, H / 2, z, 0, .004);
  for (const z of [z0, z1]) {
    p.box('aluminium', x1 - x0, post, post, (x0 + x1) / 2, H - post / 2, z, 0, .004);
    p.box('aluminium', x1 - x0, .035, .035, (x0 + x1) / 2, .11, z, 0, .003);
    p.box('paintGrey', x1 - x0, .1, .012, (x0 + x1) / 2, .05, z, 0, .002);
  }
  for (const x of [x0, x1]) p.box('aluminium', post, post, z1 - z0, x, H - post / 2, (z0 + z1) / 2, 0, .004);
  // Back wall (toward the building wall) with service panels.
  p.box('paintWhite', .03, H - .06, z1 - z0 - .05, x0 - .02, H / 2, (z0 + z1) / 2, 0, .006);
  p.box('paintGrey', .012, .55, .4, x0 + .002, .55, z0 + .45, 0, .003);
  // Aisle-end fascia above the glass, carrying the name sign and the stack light.
  p.box('paintWhite', .05, .3, z1 - z0 + .05, x1 + .005, H - .15, (z0 + z1) / 2, 0, .008);
  p.box('aluminium', .05, .2, .035, x1 + .005, H + .1, z1 - .1, 0, .004);
  p.cyl('anodised', .012, .22, x1 + .005, H + .1, z1 - .1);
  p.cyl('blackPlastic', .036, .03, x1 + .005, H + .228, z1 - .1, 'y', 20);
  p.cyl('blackPlastic', .036, .014, x1 + .005, H + .394, z1 - .1, 'y', 20);
  // Display arm and bezel beside the port.
  p.box('anodised', .03, .03, .1, x1 + .02, 1.42, z0 + .5 - .2, 0, .004);
  p.box('blackPlastic', .03, .26, .41, x1 + .036, 1.42, z0 + .5, 0, .01);
  // Load port: cabinet straddling the aisle-end frame, two kinematic nests, ID reader, camera, light bar.
  const { portLocal: port, nestOffsets, nestHeight } = layout.HALL;
  const px = port.x, pz = port.z;
  p.box('paintWhite', .58, .74, .56, px, .4, pz, 0, .02);
  p.box('rubber', .6, .03, .58, px, .015, pz, 0, .005);
  p.box('paintGrey', .62, .024, .6, px, nestHeight - .018, pz, 0, .006);
  for (const dz of nestOffsets) {
    p.box('aluminium', .16, .008, .12, px, nestHeight - .004, pz + dz, 0, .002);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) p.box('anodised', .012, .016, .012, px + sx * .071, nestHeight + .004, pz + dz + sz * .05, 0, .002);
  }
  p.box('aluminium', .03, .5, .03, px - .27, 1.05, pz - .26, 0, .004);
  p.box('darkGrey', .07, .05, .09, px - .25, 1.3, pz - .24, 0, .008);
  p.box('aluminium', .03, 1.15, .03, px - .27, 1.375, pz + .26, 0, .004);
  p.box('aluminium', .3, .025, .025, px - .135, 1.94, pz + .26, 0, .004);
  p.box('darkGrey', .07, .06, .07, px, 1.91, pz + .26, 0, .01);
  p.box('darkGrey', .012, .09, .5, px + .296, .72, pz, 0, .003);
  // Conveyor from the bench nest through the end frame into the port.
  const c = CONVEYOR, length = c.x1 - c.x0, cx = (c.x0 + c.x1) / 2;
  p.box('rubber', length, .012, .1, cx, c.top - .006, c.z, 0, .003);
  for (const side of [-1, 1]) p.box('aluminium', length + .02, .04, .012, cx, c.top - .012, c.z + side * .058, 0, .002);
  for (const x of [c.x0 + .01, c.x1 - .01]) p.cyl('anodised', .016, .1, x, c.top - .016, c.z, 'z', 16);
  for (const x of [2.82, 3.3]) for (const side of [-1, 1]) p.box('aluminium', .025, c.top - .03, .025, x, (c.top - .03) / 2, c.z + side * .05, 0, .003);
  p.box('darkGrey', .05, .05, .05, c.x0 + .02, c.top - .055, c.z - .075, 0, .006);
  return p;
}

function glassPanels(p, m) {
  const { x0, x1, z0, z1, height: H } = ENCLOSURE;
  const top = H - .05, bottom = .13;
  for (const z of [z0, z1]) p.box(m, x1 - x0 - .05, top - bottom, .008, (x0 + x1) / 2, (top + bottom) / 2, z);
  // Aisle end: glass above the port and beside it.
  p.box(m, .008, H - .3 - .9, z1 - z0 - .05, x1, (.9 + H - .3) / 2, (z0 + z1) / 2);
  p.box(m, .008, .9 - bottom, .02 - z0, x1, (.9 + bottom) / 2, (z0 + .02) / 2);
  p.box(m, .008, .9 - bottom, z1 - .62, x1, (.9 + bottom) / 2, (z1 + .62) / 2);
}

function hmiScreen(THREE, renderer) {
  const texture = canvasTexture(512, 312, (g, w, h) => {
    g.fillStyle = '#0d1418'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#39749e'; g.fillRect(0, 0, w, 34);
    g.fillStyle = '#e9f2f0'; g.font = '600 20px Helvetica, Arial, sans-serif'; g.fillText('RUNNING  \u00b7  IP1 screen', 14, 24);
    g.font = '15px Helvetica, Arial, sans-serif';
    const rows = ['Seeder', 'Incubator', 'Liquid handler', 'Bench arm', 'Reader', 'Rail', 'Load port'];
    rows.forEach((row, i) => {
      const y = 62 + i * 33;
      g.fillStyle = '#9fb3b0'; g.fillText(row, 14, y + 12);
      g.fillStyle = '#1d2a2f'; g.fillRect(150, y, 280, 16);
      g.fillStyle = i === 4 ? '#c07a12' : '#7fb7e3'; g.fillRect(150, y, 280 * (.35 + ((i * 37) % 60) / 100), 16);
      g.fillStyle = '#b0d8ff'; g.beginPath(); g.arc(462, y + 8, 6, 0, Math.PI * 2); g.fill();
    });
  }, renderer);
  return new THREE.MeshBasicMaterial({ map: texture, color: new THREE.Color(2.1, 2.1, 2.1) });
}

// One merged mesh of 24 name signs on the aisle-end fascias, sharing a canvas atlas.
function nameSigns(THREE, renderer, placements, readout) {
  const cols = 4, rows = Math.ceil(placements.length / cols), cw = 320, ch = 80;
  const atlas = canvasTexture(cols * cw, rows * ch, (g) => {
    placements.forEach((p, i) => {
      const x = (i % cols) * cw, y = Math.floor(i / cols) * ch;
      g.fillStyle = '#f3f4f1'; g.fillRect(x, y, cw, ch);
      g.fillStyle = '#39749e'; g.fillRect(x + 16, y + 18, 8, ch - 36);
      g.fillStyle = '#1f2426'; g.font = '600 40px Helvetica, Arial, sans-serif'; g.textBaseline = 'middle';
      g.fillText(p.name, x + 38, y + ch / 2 + 1);
      g.fillStyle = '#6a7477'; g.font = '22px Helvetica, Arial, sans-serif';
      g.fillText(readout + ' screen', x + 140, y + ch / 2 + 2);
    });
  }, renderer);
  const quad = new THREE.PlaneGeometry(.72, .18);
  quad.rotateY(Math.PI / 2);
  const geometries = [];
  const offset = new THREE.Matrix4().makeTranslation(ENCLOSURE.x1 + .055, ENCLOSURE.height - .15, (ENCLOSURE.z0 + ENCLOSURE.z1) / 2);
  const position = [], normal = [], uv = [];
  placements.forEach((p, i) => {
    const g = quad.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(p.matrix, offset));
    const u0 = (i % cols) / cols, v0 = 1 - (Math.floor(i / cols) + 1) / rows;
    const P = g.attributes.position, Nn = g.attributes.normal, U = g.attributes.uv, I = g.index;
    for (let k = 0; k < I.count; k++) {
      const j = I.getX(k);
      position.push(P.getX(j), P.getY(j), P.getZ(j));
      normal.push(Nn.getX(j), Nn.getY(j), Nn.getZ(j));
      uv.push(u0 + U.getX(j) / cols, v0 + U.getY(j) / rows);
    }
    geometries.push(g);
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(position, 3));
  geometry.setAttribute('normal', new THREE.Float32BufferAttribute(normal, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ map: atlas, roughness: .5, metalness: 0, envMapIntensity: .4 }));
  mesh.name = 'workcell names';
  mesh.receiveShadow = true;
  return mesh;
}

// Three-colour stack light per workcell: green running, amber waiting or held, red fault.
function stackLamps(THREE, placements) {
  const group = new THREE.Group();
  group.name = 'stack lights';
  const { x1, z1, height: H } = ENCLOSURE;
  const colours = { green: new THREE.Color(.25, 1.7, .6), amber: new THREE.Color(1.9, 1.0, .12), red: new THREE.Color(1.9, .16, .1) };
  const dim = { green: new THREE.Color(.04, .12, .07), amber: new THREE.Color(.14, .09, .03), red: new THREE.Color(.14, .03, .03) };
  const lit = { running: 'green', waiting: 'amber', held: 'amber', fault: 'red', idle: null };
  const lampGeometry = new THREE.CylinderGeometry(.033, .033, .05, 20);
  const lamps = ['red', 'amber', 'green'].map((colour, level) => {
    const mesh = new THREE.InstancedMesh(lampGeometry, new THREE.MeshBasicMaterial({ color: 0xffffff }), placements.length);
    const offset = new THREE.Matrix4().makeTranslation(x1 + .005, H + .37 - level * .052, z1 - .1);
    placements.forEach((p, i) => { mesh.setMatrixAt(i, new THREE.Matrix4().multiplyMatrices(p.matrix, offset)); mesh.setColorAt(i, dim[colour]); });
    mesh.frustumCulled = false;
    group.add(mesh);
    return { colour, mesh };
  });
  const state = placements.map(() => '');
  return {
    group,
    set(i, status) {
      if (state[i] === status) return;
      state[i] = status;
      for (const lamp of lamps) lamp.mesh.setColorAt(i, lit[status] === lamp.colour ? colours[lamp.colour] : dim[lamp.colour]);
      lamps.forEach(l => { l.mesh.instanceColor.needsUpdate = true; });
    },
    commit() {}
  };
}

// The light bar on each load port's aisle face: grey idle, amber reserved, teal ready, green acknowledged, red fault.
export const PORT_COLOURS = { idle: [.32, .36, .38], reserved: [1.6, .85, .12], ready: [.12, 1.25, 1.05], acknowledged: [.2, 1.6, .45], held: [1.6, .85, .12], fault: [1.8, .15, .1] };
function portLightBars(THREE, placements, layout) {
  const group = new THREE.Group();
  const { portLocal: port } = layout.HALL;
  const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(.008, .045, .44), new THREE.MeshBasicMaterial({ color: 0xffffff }), placements.length);
  const offset = new THREE.Matrix4().makeTranslation(port.x + .306, .72, port.z);
  const colour = new THREE.Color();
  placements.forEach((p, i) => { mesh.setMatrixAt(i, new THREE.Matrix4().multiplyMatrices(p.matrix, offset)); mesh.setColorAt(i, colour.setRGB(...PORT_COLOURS.idle)); });
  mesh.frustumCulled = false;
  group.add(mesh);
  const state = placements.map(() => 'idle');
  return {
    group,
    set(i, s) { if (state[i] === s) return; state[i] = s; mesh.setColorAt(i, colour.setRGB(...(PORT_COLOURS[s] || PORT_COLOURS.idle))); mesh.instanceColor.needsUpdate = true; },
    commit() {}
  };
}
