// Photoreal gigafactory: assembles the scene modules, lights them, moves the cameras and the
// robots, and exposes a small API for the page and for frame-exact film capture.
//   const factory = await mountGigafactory(element, { view: 'hall' });
//   factory.setView('workcell'); factory.setFaultDemo(true); factory.renderAt(12.5);
//   window.filmFrame(t)  renders the pull-back shot at film time t (seconds), UI hidden.
import { loadHallKit, fetchJsonMaybeGzip } from '../photo/kit.js';
import { configureRenderer, loadStudioEnvironment } from '../photo/look.js';
import * as layout from './layout.js';
import * as common from './common.js';
import { createPlates } from './plates.js';
import * as fleetPlan from './fleet.js';
import { buildStory, faultStatus, PLATE_ID, CELL_PLATE_ID, ROBOT_ID, HANDSHAKE } from './story.js';

export const HERO = 20; // workcell A11: west row, second from the south end, near the viewing walkway

// Camera views. Positions in metres; the hero workcell sits at x -10.3..-2.7, z 14.3..16.6.
export const VIEWS = {
  campus: { label: 'Campus', position: [430, 300, 560], target: [0, 0, 60], fov: 36, cutaway: 'open', exposure: .64 },
  hall: { label: 'Assay hall', position: [-11.0, 6.0, 21.95], target: [1.5, .6, -6], fov: 54, cutaway: 'interior', exposure: .72 },
  // Face across the short axis so cell supply, screening and analytics read left to right.
  overview: { label: 'Factory overview', position: [24, 110, 6], target: [0, 0, 6], fov: 27, cutaway: 'open', exposure: .72 },
  workcell: { label: 'Workcell', position: [-1.8, 3.2, 18.1], target: [-5.4, .95, 15.5], fov: 48, cutaway: 'interior', exposure: .72 },
  follow: { label: 'Follow a plate', follow: true, fov: 44, cutaway: 'interior', exposure: .72 },
  cells: { label: 'Cell factory', position: [0, 6.0, 24.05], target: [0, 1.0, 35], fov: 56, cutaway: 'interior', exposure: .72 },
  lcms: { label: 'Stability & LC–MS', position: [7.0, 2.5, -22.9], target: [-1.5, .9, -28.6], fov: 58, cutaway: 'interior', exposure: .72 }
};

// Named film moves: keyframes of target, distance, azimuth, elevation (degrees) and fov.
const MOVES = {
  pullback: {
    duration: 8, sceneStart: 22, keys: [
      { t: 0, target: [-5.4, 1.0, 15.4], distance: 3.4, azimuth: 52, elevation: 30, fov: 44, cutaway: 'interior' },
      { t: 2.4, target: [-3.5, .8, 11], distance: 17, azimuth: 40, elevation: 42, fov: 46, cutaway: 'open' },
      { t: 5.0, target: [0, 1, 6], distance: 95, azimuth: 34, elevation: 40, fov: 44, cutaway: 'open' },
      { t: 8, target: [0, 0, 60], distance: 820, azimuth: 37, elevation: 33, fov: 38, cutaway: 'open' }
    ]
  }
};

export async function mountGigafactory(host, options = {}) {
  const THREE = window.THREE;
  const quality = options.quality || (matchMedia('(max-width: 720px)').matches ? 'medium' : 'high');
  const canvas = document.createElement('canvas');
  canvas.className = 'gigafactory-canvas';
  host.appendChild(canvas);
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance', preserveDrawingBuffer: Boolean(options.preserveDrawingBuffer) });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, quality === 'high' ? 2 : 1.25));
  configureRenderer(renderer);
  renderer.shadowMap.autoUpdate = false;
  const base = new URL('../', import.meta.url);
  const progress = options.onProgress || (() => {});
  progress('Loading instruments');
  // The page may point at other copies of the assets (the shared link serves unpacked JSON).
  const assets = {
    kit: new URL('hall/hall-geometry.json.gz', base),
    motion: new URL('hall/hall-motion.json.gz', base),
    environment: new URL('photo/studio-128x64.rgbe', base),
    ...options.assets
  };
  const [kit, environment, motion] = await Promise.all([
    loadHallKit(assets.kit),
    loadEnvironment(renderer, assets.environment),
    fetchJsonMaybeGzip(assets.motion)
  ]);
  const scene = new THREE.Scene();
  scene.environment = environment;
  const sky = new THREE.Color(0xdfe6e8).convertSRGBToLinear();
  scene.background = sky;
  scene.fog = new THREE.Fog(sky.clone(), 900, 2600);
  const ctx = { THREE, renderer, kit, layout, common, scene, motion, quality };

  progress('Building the assay hall');
  const cells = await (await import('./workcells.js')).build(ctx, { hero: HERO, readout: 'IP1' });
  scene.add(cells.group);
  const status = { modules: { workcells: 'ok' } };
  // Views that frame the hero workcell are placed relative to it, so they follow the layout.
  const heroPoint = (x, y, z) => new THREE.Vector3(x, y, z).applyMatrix4(cells.anchors[HERO].matrix).toArray();
  Object.assign(VIEWS.workcell, { position: heroPoint(4.35, 3.05, 2.65), target: heroPoint(.4, .95, .15), fov: 50 });
  MOVES.pullback.keys[0].target = heroPoint(0, 1.0, .1);
  async function optional(name, opts) {
    try {
      const module = await import(`./${name}.js`);
      const built = await module.build(ctx, opts);
      if (!built?.group) throw new Error('no group returned');
      scene.add(built.group);
      status.modules[name] = 'ok';
      return built;
    } catch (error) {
      status.modules[name] = 'missing: ' + error.message;
      console.warn(`[gigafactory] ${name} not shown:`, error);
      return null;
    }
  }
  progress('Building the building, robots and campus');
  const building = await optional('building', { quality });
  const ROBOTS = 6;
  const mobile = await optional('mobile', { count: ROBOTS });
  const cellFactory = await optional('cellfactory', {});
  const analytics = await optional('analytics', {});
  const campus = null;   // campus.js is still a calibration stub (colour swatches), so it is not shown
  if (!building) scene.add(fallbackFloor(THREE));
  // Tall building parts must not shade the interior: the sun reaches the floor as if through the skylights.
  if (building) building.group.traverse(o => {
    if (!o.isMesh || !o.castShadow) return;
    o.geometry.computeBoundingBox?.();
    const box = new THREE.Box3().copy(o.geometry.boundingBox).applyMatrix4(o.matrixWorld);
    if (box.min.y > 3.6 || o.isInstancedMesh) {
      if (o.isInstancedMesh) {
        const m = new THREE.Matrix4(), p = new THREE.Vector3();
        let low = Infinity;
        for (let i = 0; i < Math.min(o.count, 64); i++) { o.getMatrixAt(i, m); p.setFromMatrixPosition(m); low = Math.min(low, p.y); }
        if (low + box.min.y > 3.6) o.castShadow = false;
      } else o.castShadow = false;
    }
  });

  // Lighting: studio environment for reflections and fill, a soft sky dome, and a high sun.
  const hemisphere = new THREE.HemisphereLight(0xffffff, 0xa3aaa6, .42);
  scene.add(hemisphere);
  const sun = new THREE.DirectionalLight(0xfff4e6, 3.1);
  const sunTarget = new THREE.Vector3(0, 0, 6);
  sun.position.copy(sunTarget).add(new THREE.Vector3(-14, 72, 11));   // high, like daylight through the roof
  sun.target.position.copy(sunTarget);
  sun.castShadow = true;
  sun.shadow.mapSize.set(quality === 'high' ? 4096 : 2048, quality === 'high' ? 4096 : 2048);
  Object.assign(sun.shadow.camera, { left: -46, right: 46, top: 46, bottom: -46, near: 10, far: 180 });
  sun.shadow.camera.updateProjectionMatrix();
  sun.shadow.bias = -.00035;
  sun.shadow.normalBias = .025;
  scene.add(sun, sun.target);

  // Robots: missions in the hall and the stability bay, plus two charging.
  const planner = fleetPlan.hallMissions(cells);
  const missions = [
    planner.workcellLoop(ROBOT_ID, HERO, 1),
    planner.workcellLoop('MM-12', 19, 2),
    planner.workcellLoop('MM-04', 14, 0),
    fleetPlan.stabilityLoop(analytics, 4)
  ];
  const parked = [
    { name: 'MM-02', x: 4.6, z: 19.2, heading: -Math.PI / 2 },
    { name: 'MM-03', x: -4.6, z: 19.2, heading: Math.PI / 2 }
  ];
  const fallbackFleet = mobile ? null : simpleFleet(THREE, missions.length + parked.length);
  if (fallbackFleet) scene.add(fallbackFleet.group);
  const robotPlates = createPlates(ctx, 24);
  scene.add(robotPlates.group);
  const heroMission = missions[0];
  const tagTime = (mission, tag) => mission.plan.segments.find(s => s.tag === tag);

  // Story: robot action times expressed in the hero workcell's cycle.
  const cycle = cells.cycle;
  const heroCycleTime = t => cells.localTime(HERO, t);
  const robotTagInCycle = tag => {
    const s = tagTime(heroMission, tag);
    const global = heroMission.offset + s.t0;
    return ((cells.localTime(HERO, global)) % cycle + cycle) % cycle;
  };
  const segmentTimes = Object.fromEntries(cells.segments.map(s => [s.key, s]));
  const story = buildStory({
    at: key => segmentTimes[key].start, end: key => segmentTimes[key].end,
    robot: robotTagInCycle, workcell: cells.anchors[HERO].name
  });
  let faultDemo = Boolean(options.faultDemo);

  // Clock.
  let time = options.startTime ?? 6, playing = !options.paused, speed = 1, last = performance.now();
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduceMotion && options.respectReducedMotion !== false) playing = false;

  // Camera rig.
  const camera = new THREE.PerspectiveCamera(50, 1, .05, 6000);
  const rig = cameraRig(THREE, camera, canvas);
  let view = options.view && VIEWS[options.view] ? options.view : 'hall';
  let cutaway = null;
  function setCutaway(mode) {
    if (cutaway === mode) return;
    cutaway = mode;
    building?.setCutaway?.(mode);
    renderer.shadowMap.needsUpdate = true;
  }
  function setView(name, instant = false) {
    if (!VIEWS[name]) return;
    view = name;
    const v = VIEWS[name];
    setCutaway(v.cutaway);
    renderer.toneMappingExposure = v.exposure;
    if (v.follow) rig.follow(true);
    else rig.go(v.position, v.target, v.fov, instant ? 0 : (name === 'campus' || rig.far() ? 2.6 : 1.6));
    listeners.forEach(f => f({ type: 'view', view: name }));
  }

  // Positions of the hero plate and its robot.
  const tmp = new THREE.Matrix4(), plateMatrix = new THREE.Matrix4(), v3 = new THREE.Vector3();
  const pickSegment = tagTime(heroMission, 'pick-outbound');
  const pickReleaseLocal = pickSegment.t0 + fleetPlan.GRASP.pickRight * (pickSegment.t1 - pickSegment.t0);
  function heroPlateHolder(t) {
    // Before the robot's grasp in this cycle, the plate is in the workcell; afterwards the robot carries it
    // until the cycle wraps (a new plate starts at the seeder).
    const local = fleetPlan.missionState(heroMission, t).local;
    const cycleTime = heroCycleTime(t);
    const inPickup = cells.segmentAt(HERO, t).key === 'await-pickup';
    if (inPickup && local >= pickReleaseLocal && local < pickReleaseLocal + 8) return 'robot';
    return 'workcell';
  }

  // Per-frame scene update. Everything is a function of t.
  const robotStates = [];
  function update(t) {
    cells.update(t);
    // Hero workcell overrides: collected plate leaves with the robot; caught errors show on the stack light.
    const cycleTime = heroCycleTime(t);
    cells.setOverride(HERO, {
      hidePayload: heroPlateHolder(t) === 'robot',
      status: faultDemo ? faultStatus(story, cycleTime) : null
    });
    missions.forEach((mission, i) => {
      if (mission.kind === 'hall') {
        const s = fleetPlan.missionState(mission, t);
        const pickupNow = cells.segmentAt(mission.workcell, t).key === 'await-pickup';
        const pick = tagTime(mission, 'pick-outbound');
        const grasp = pick.t0 + fleetPlan.GRASP.pickRight * (pick.t1 - pick.t0);
        if (i > 0) cells.setOverride(mission.workcell, { hidePayload: pickupNow && s.local >= grasp && s.local < grasp + 8 });
        robotStates[i] = s;
      } else robotStates[i] = fleetPlan.missionState(mission, t);
    });
    parked.forEach((p, k) => { robotStates[missions.length + k] = { x: p.x, z: p.z, heading: p.heading, status: 'charging' }; });
    applyRobots(t);
    cellFactory?.update?.(t, camera);
    analytics?.update?.(t, camera);
    building?.update?.(t, camera);
    campus?.update?.(t, camera);
  }

  // Plates in robot grippers and on port nests during exchanges.
  function applyRobots(t) {
    let plate = 0;
    const show = m => { if (plate < robotPlates.capacity) robotPlates.set(plate++, m); };
    robotStates.forEach((s, i) => {
      const mission = missions[i];
      const act = s.act;
      let carrying = mission ? carriedCount(mission, s.local) : 0;
      if (mobile) {
        const m = act ? mobile.motion?.(act.kind, act.u) : mobile.motion?.('stow', 0);
        mobile.setPose(i, {
          x: s.x, z: s.z, heading: s.heading, lift: m?.lift ?? .4,
          right: m?.right ?? null, left: m?.left ?? null, grip: m?.grip ?? { right: 0, left: 0 },
          cassette: [carrying > 0, carrying > 1, false, false], reservoir: i < 3, status: s.status === 'charging' ? 'idle' : s.status
        });
        const holder = m?.plate?.holder;
        if (act && (holder === 'right' || holder === 'left') && mobile.tcp) show(mobile.tcp(i, holder));
      } else fallbackFleet.set(i, s, carrying);
      // Plates on nests around exchanges (drawn here; the workcells draw their own outbound plate).
      if (mission?.kind === 'hall') nestPlates(mission, s, show);
      if (mission?.kind === 'stability') stabilityPlates(mission, s, show);
    });
    for (; plate < robotPlates.capacity; plate++) robotPlates.set(plate, null);
    robotPlates.commit();
    mobile?.update?.(t, camera);
    fallbackFleet?.commit();
  }
  // How many plates a hall robot has in its cassette at mission time `local`.
  function carriedCount(mission, local) {
    const seg = tag => tagTime(mission, tag);
    const graspAt = (tag, kind) => { const s = seg(tag); return s ? s.t0 + fleetPlan.GRASP[kind] * (s.t1 - s.t0) : null; };
    if (mission.kind === 'stability') {
      const a = graspAt('star-pick', 'pickRight'), b = graspAt('lcms-place', 'placeRight');
      return local >= a && local < b ? 1 : 0;
    }
    const pickCells = graspAt('dispatch-pick', 'pickRight'), placeCells = graspAt('place-inbound', 'placeRight');
    const pickOut = graspAt('pick-outbound', 'pickRight'), returnOut = graspAt('dispatch-return', 'placeRight');
    let n = 0;
    if (local >= pickCells && local < placeCells) n++;
    if (local >= pickOut && local < returnOut) n++;
    return n;
  }
  const portMatrix = (position, slide = 0, drop = 0, heading = 0) => tmp.compose(
    v3.set(position.x + Math.sin(heading) * slide, position.y - drop, position.z + Math.cos(heading) * slide),
    new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), heading), new THREE.Vector3(1, 1, 1));
  function nestPlates(mission, s, show) {
    const cell = cells.anchors[mission.workcell];
    const place = tagTime(mission, 'place-inbound');
    const release = place.t0 + fleetPlan.GRASP.placeRight * (place.t1 - place.t0);
    // Inbound cell plate: on the near nest after release, then drawn into the port.
    const since = s.local - release;
    if (since >= 0 && since < 3.2) {
      const slide = since < 1.4 ? 0 : Math.min(1, (since - 1.4) / 1.6);
      const inward = cell.east ? Math.PI / 2 : -Math.PI / 2;
      if (slide < .98) show(portMatrix(cell.nearNest, slide * .16, slide * .05, inward));
    }
    // Dispatch: a cell plate waits on the dispatch far nest until collected; a returned plate is drawn in.
    const dock = layout.CELLS.dispatchPorts[mission.dispatch];
    const far = new THREE.Vector3(dock.x + .145, layout.HALL.nestHeight + .0072, dock.z);
    const near = new THREE.Vector3(dock.x - .145, layout.HALL.nestHeight + .0072, dock.z);
    const pick = tagTime(mission, 'dispatch-pick');
    const grasp = pick.t0 + fleetPlan.GRASP.pickRight * (pick.t1 - pick.t0);
    if (s.local < grasp || s.local > mission.period - 6) show(portMatrix(far));
    const back = tagTime(mission, 'dispatch-return');
    const backRelease = back.t0 + fleetPlan.GRASP.placeRight * (back.t1 - back.t0);
    const after = s.local - backRelease;
    if (after >= 0 && after < 3) show(portMatrix(near, 0, Math.min(.06, Math.max(0, after - 1.2) * .05)));
  }
  function stabilityPlates(mission, s, show) {
    const lc = analytics?.lcms?.[mission.lcmsIndex];
    const place = tagTime(mission, 'lcms-place'), drawerWait = tagTime(mission, 'lcms-drawer'), accept = tagTime(mission, 'lcms-accept');
    // Drawer opens while the robot docks, receives the plate, then closes and loads it.
    if (lc?.drawer) {
      let open = 0;
      if (s.local >= drawerWait.t0 && s.local < accept.t0) open = Math.min(1, (s.local - drawerWait.t0) / 1.0);
      else if (s.local >= accept.t0 && s.local < accept.t1 + 1.2) open = 1 - Math.min(1, (s.local - accept.t0) / 1.6);
      lc.drawer(open);
      const release = place.t0 + fleetPlan.GRASP.placeRight * (place.t1 - place.t0);
      if (s.local >= release && open > .15 && lc.port) show(portMatrix(lc.port, 0, 0));
    }
    const pick = tagTime(mission, 'star-pick');
    const grasp = pick.t0 + fleetPlan.GRASP.pickRight * (pick.t1 - pick.t0);
    const starPort = analytics?.star?.port || new THREE.Vector3(layout.ANALYTICS.starPort.x, layout.HALL.nestHeight + .0072, layout.ANALYTICS.starPort.z);
    if (s.local < grasp || s.local > mission.period - 4) show(portMatrix(starPort));
    if (analytics?.setPortState) {
      analytics.setPortState('star', s.local < grasp ? 'ready' : 'idle');
      analytics.setPortState('lcms-' + mission.lcmsIndex, s.local >= drawerWait.t0 && s.local < accept.t1 ? (s.local >= accept.t0 ? 'acknowledged' : 'reserved') : 'idle');
    }
  }

  // Follow target: the hero plate in the workcell, or the robot carrying it.
  const followPoint = new THREE.Vector3(), followLook = new THREE.Vector3();
  function followPose(t, outPosition, outTarget) {
    // Deterministic smoothing: average the subject over the last 0.8 s.
    outTarget.set(0, 0, 0);
    const samples = 9;
    let side = new THREE.Vector3();
    for (let k = 0; k < samples; k++) {
      const ts = t - .8 * k / (samples - 1);
      if (heroPlateHolder(ts) === 'robot') {
        const s = fleetPlan.missionState(heroMission, ts);
        followPoint.set(s.x, .95, s.z);
        side.set(Math.cos(s.heading) * .9 - Math.sin(s.heading) * 2.6, 1.7, -Math.sin(s.heading) * .9 - Math.cos(s.heading) * 2.6);
      } else {
        cells.plateWorld(HERO, ts, plateMatrix);
        followPoint.setFromMatrixPosition(plateMatrix);
        side.set(1.25, 1.95, 1.15);   // above the enclosure, from the aisle side
      }
      outTarget.add(followPoint);
      if (k === 0) outPosition.copy(side);
    }
    outTarget.multiplyScalar(1 / samples);
    outPosition.add(outTarget);
    return { position: outPosition, target: outTarget };
  }

  // Labels for the UI (world anchors; the page projects them).
  const hero = cells.anchors[HERO];
  const labelSets = {
    workcell: [
      ['Cell seeder', hero.stations.seeder], ['Incubator', hero.stations.incubator], ['Liquid handler', hero.stations['liquid-handler']],
      ['Plate hotel', hero.stations.hotel], ['Bench arm', hero.stations.arm], ['Plate reader', hero.stations.reader],
      ['Linear rail', hero.stations.rail], ['Load port', hero.stations.port]
    ],
    hall: [
      ['Central cell factory', new THREE.Vector3(0, 3.2, 33)], [`Assay hall · 24 workcells · IP1`, new THREE.Vector3(0, 3.0, -2)],
      ['Stability + LC–MS', new THREE.Vector3(0, 3.0, -28)], [`${hero.name}: the followed plate`, hero.stations['liquid-handler'].clone().setY(2.6)]
    ],
    cells: [['Dispatch to the assay halls', new THREE.Vector3(0, 1.9, 24.75)]],
    lcms: [['Stability liquid handler', new THREE.Vector3(layout.ANALYTICS.starPort.x, 2.1, -23.2)], ['LC–MS bay (8 of ~2,460 drawn)', new THREE.Vector3(0, 2.3, -30.2)]],
    campus: campus?.labels?.map(l => [l.name, l.position]) || []
  };
  labelSets.overview = labelSets.hall;
  labelSets.follow = labelSets.workcell;

  // Rendering.
  const listeners = new Set();
  let frameCount = 0, slowFrames = 0;
  function resize() {
    const width = host.clientWidth || innerWidth, height = host.clientHeight || innerHeight;
    renderer.setSize(width, height, false);
    camera.aspect = width / Math.max(1, height);
    camera.updateProjectionMatrix();
  }
  addEventListener('resize', resize);
  resize();
  function draw(t) {
    update(t);
    if (VIEWS[view].follow) { const pose = followPose(t, new THREE.Vector3(), new THREE.Vector3()); rig.setFollow(pose.position, pose.target, VIEWS.follow.fov); }
    rig.apply();
    building?.beforeRender?.(renderer, scene, camera);
    renderer.render(scene, camera);
    frameCount++;
    if (frameCount === 2) renderer.shadowMap.needsUpdate = false;
  }
  let running = true;
  function loop(now) {
    if (!running) return;
    const dt = Math.min(.1, (now - last) / 1000);
    last = now;
    if (playing) time += dt * speed;
    rig.tick(dt);
    const started = performance.now();
    draw(time);
    const cost = performance.now() - started;
    if (cost > 45 && ++slowFrames > 40 && renderer.getPixelRatio() > 1) { renderer.setPixelRatio(1); resize(); slowFrames = 0; }
    const cycleTime = heroCycleTime(time);
    listeners.forEach(f => f({ type: 'frame', time, cycleTime, segment: cells.segmentAt(HERO, time), view }));
    requestAnimationFrame(loop);
  }
  renderer.shadowMap.needsUpdate = true;
  setView(view, true);
  if (options.autostart !== false) requestAnimationFrame(t => { last = t; loop(t); });

  // Film capture: render a named move at film time ft with the scene clock set from the move.
  function filmFrame(ft, name = 'pullback') {
    const move = MOVES[name];
    const k = Math.max(0, Math.min(move.duration, ft));
    const pose = moveAt(THREE, move, k);
    setCutaway(pose.cutaway);
    renderer.toneMappingExposure = pose.distance > 60 ? .66 : .72;
    rig.set(pose.position, pose.target, pose.fov);
    playing = false;
    time = move.sceneStart + k;
    view = 'hall';
    renderer.shadowMap.needsUpdate = true;
    update(time);
    rig.apply();
    building?.beforeRender?.(renderer, scene, camera);
    renderer.render(scene, camera);
    return { time, camera: pose };
  }

  const api = {
    THREE, renderer, scene, camera, cells, building, mobile, analytics, cellFactory, campus, status, story, labelSets,
    views: VIEWS, moves: MOVES, handshake: HANDSHAKE, plateId: PLATE_ID, cellPlateId: CELL_PLATE_ID, robotId: ROBOT_ID,
    heroName: hero.name, cycle, missions,
    get time() { return time; }, get view() { return view; }, get playing() { return playing; }, get faultDemo() { return faultDemo; },
    setView, setPlaying(p) { playing = p; last = performance.now(); }, setSpeed(s) { speed = s; },
    setTime(t) { time = t; }, setFaultDemo(on) { faultDemo = on; listeners.forEach(f => f({ type: 'fault', on })); },
    heroCycleTime, renderAt(t) { time = t; draw(t); }, filmFrame,
    onEvent(f) { listeners.add(f); return () => listeners.delete(f); },
    project(position, out = { x: 0, y: 0, visible: false }) {
      v3.copy(position).project(camera);
      const r = canvas.getBoundingClientRect();
      out.x = (v3.x * .5 + .5) * r.width; out.y = (-v3.y * .5 + .5) * r.height; out.visible = v3.z < 1 && Math.abs(v3.x) < 1.1 && Math.abs(v3.y) < 1.1;
      return out;
    },
    dispose() { running = false; removeEventListener('resize', resize); renderer.dispose(); }
  };
  return api;
}

// The studio lighting, as raw RGBE bytes (.rgbe) or as JSON carrying the same bytes in base64 (.json).
// Decoded exactly as photo/look.js does.
async function loadEnvironment(renderer, url) {
  if (!String(url).split(/[?#]/)[0].endsWith('.json')) return loadStudioEnvironment(renderer, url);
  const THREE = window.THREE;
  const response = await fetch(url);
  if (!response.ok) throw new Error('Missing studio lighting');
  const doc = await response.json();
  const binary = atob(doc.data);
  const rgbe = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) rgbe[i] = binary.charCodeAt(i);
  const { width, height } = doc;
  if (rgbe.length !== width * height * 4) throw new Error('Unexpected studio lighting size');
  const radiance = new Float32Array(width * height * 4);
  for (let i = 0; i < radiance.length; i += 4) {
    const scale = Math.pow(2, rgbe[i + 3] - 136);
    radiance[i] = rgbe[i] * scale; radiance[i + 1] = rgbe[i + 1] * scale; radiance[i + 2] = rgbe[i + 2] * scale; radiance[i + 3] = 1;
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

// Interpolate a film move. Distance is interpolated in log space so the pull-back feels even.
function moveAt(THREE, move, t) {
  const keys = move.keys;
  let i = 1;
  while (i < keys.length - 1 && t > keys[i].t) i++;
  const a = keys[i - 1], b = keys[i];
  const raw = Math.max(0, Math.min(1, (t - a.t) / (b.t - a.t)));
  const u = raw * raw * (3 - 2 * raw);
  const lerp = (x, y) => x + (y - x) * u;
  const target = a.target.map((v, j) => lerp(v, b.target[j]));
  const distance = Math.exp(lerp(Math.log(a.distance), Math.log(b.distance)));
  const azimuth = lerp(a.azimuth, b.azimuth) * Math.PI / 180, elevation = lerp(a.elevation, b.elevation) * Math.PI / 180;
  const position = [
    target[0] + distance * Math.cos(elevation) * Math.sin(azimuth),
    target[1] + distance * Math.sin(elevation),
    target[2] + distance * Math.cos(elevation) * Math.cos(azimuth)
  ];
  return { position, target, distance, fov: lerp(a.fov, b.fov), cutaway: u < .5 ? a.cutaway : b.cutaway };
}

// Orbit camera with eased transitions. Drag to orbit, wheel or pinch to zoom, right-drag to pan.
function cameraRig(THREE, camera, element) {
  const position = new THREE.Vector3(10, 10, 10), target = new THREE.Vector3();
  const from = { p: new THREE.Vector3(), t: new THREE.Vector3(), fov: 50 }, to = { p: new THREE.Vector3(), t: new THREE.Vector3(), fov: 50 };
  let fov = 50, transition = 1, duration = 0, following = false;
  let followPosition = new THREE.Vector3(), followTarget = new THREE.Vector3(), followOffset = new THREE.Vector3(), userOffset = null;
  const spherical = new THREE.Spherical();
  function go(p, t, f, seconds) {
    following = false; userOffset = null;
    from.p.copy(position); from.t.copy(target); from.fov = fov;
    to.p.set(...p); to.t.set(...t); to.fov = f;
    duration = seconds; transition = seconds > 0 ? 0 : 1;
    if (!seconds) { position.copy(to.p); target.copy(to.t); fov = f; }
  }
  function tick(dt) {
    if (transition < 1) {
      transition = Math.min(1, transition + dt / duration);
      const u = transition * transition * (3 - 2 * transition);
      // Arc up between distant views so the camera does not cut through the building.
      const span = from.p.distanceTo(to.p);
      position.lerpVectors(from.p, to.p, u);
      position.y += Math.sin(Math.PI * u) * Math.min(60, span * .18);
      target.lerpVectors(from.t, to.t, u);
      fov = from.fov + (to.fov - from.fov) * u;
    }
  }
  function apply() {
    if (following) {
      target.copy(followTarget);
      position.copy(followTarget).add(userOffset || followOffset);
    }
    camera.position.copy(position);
    camera.fov = fov;
    camera.updateProjectionMatrix();
    camera.lookAt(target);
  }
  // Pointer input.
  let drag = null;
  const pointers = new Map();
  element.addEventListener('pointerdown', e => {
    element.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    drag = { x: e.clientX, y: e.clientY, button: e.button, pinch: pointers.size === 2 ? pinchDistance() : 0 };
    transition = 1;
  });
  element.addEventListener('pointermove', e => {
    if (!drag || !pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    drag.x = e.clientX; drag.y = e.clientY;
    if (pointers.size === 2) { const d = pinchDistance(); if (drag.pinch) zoom(drag.pinch / d); drag.pinch = d; return; }
    const offset = (following ? (userOffset ||= followOffset.clone()) : position.clone().sub(target));
    if (drag.button === 2 || e.shiftKey) {
      if (following) return;
      const panScale = offset.length() * .0016;
      const right = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 0), up = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 1);
      const shift = right.multiplyScalar(-dx * panScale).add(up.multiplyScalar(dy * panScale));
      position.add(shift); target.add(shift);
      return;
    }
    spherical.setFromVector3(offset);
    spherical.theta -= dx * .005;
    spherical.phi = Math.max(.08, Math.min(1.5, spherical.phi - dy * .005));
    offset.setFromSpherical(spherical);
    if (!following) position.copy(target).add(offset);
  });
  const end = e => { pointers.delete(e.pointerId); if (!pointers.size) drag = null; };
  element.addEventListener('pointerup', end);
  element.addEventListener('pointercancel', end);
  element.addEventListener('contextmenu', e => e.preventDefault());
  element.addEventListener('wheel', e => { e.preventDefault(); transition = 1; zoom(Math.exp(e.deltaY * .0012)); }, { passive: false });
  function pinchDistance() { const [a, b] = [...pointers.values()]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; }
  function zoom(factor) {
    if (following) { userOffset ||= followOffset.clone(); userOffset.multiplyScalar(Math.max(.4, Math.min(2.5, factor))); if (userOffset.length() < .6) userOffset.setLength(.6); return; }
    const offset = position.clone().sub(target);
    const length = Math.max(.6, Math.min(2400, offset.length() * factor));
    position.copy(target).add(offset.setLength(length));
  }
  return {
    go, tick, apply,
    set(p, t, f) { following = false; transition = 1; position.set(...p); target.set(...t); fov = f; },
    follow(on) { following = on; userOffset = null; transition = 1; },
    setFollow(p, t, f) { followOffset.copy(p).sub(t); followTarget.copy(t); fov = f; },
    far: () => position.distanceTo(target) > 150
  };
}

// Plain floor used until (or unless) the building module is available.
function fallbackFloor(THREE) {
  const group = new THREE.Group();
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(27, 78), common.standard(0x9ea5a1, .38, 0, .6));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, -.002, 6);
  floor.receiveShadow = true;
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(4000, 4000), common.standard(0xb9bdb6, .9, 0, .2));
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -.12;
  ground.receiveShadow = true;
  group.add(floor, ground);
  return group;
}

// Stand-in robots (a wheeled base, a lift column and a plate deck) when mobile.js is unavailable.
function simpleFleet(THREE, count) {
  const p = common.parts();
  p.box('paintWhite', .6, .3, .8, 0, .19, 0, 0, .06).box('rubber', .62, .06, .82, 0, .06, 0, 0, .02);
  p.box('aluminium', .12, .7, .12, .12, .7, -.12, 0, .02).box('paintWhite', .3, .06, .4, .12, 1.06, -.05, 0, .02);
  p.box('darkGrey', .36, .2, .28, -.05, .45, .2, 0, .02).box('teal', .63, .02, .83, 0, .315, 0, 0, .01);
  const zero = new THREE.Matrix4().makeScale(0, 0, 0);
  const set = common.instanced(p.merged(), Array.from({ length: count }, () => zero), { dynamic: true, castShadow: false, name: 'stand-in robots' });
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0), pos = new THREE.Vector3(), one = new THREE.Vector3(1, 1, 1);
  return {
    group: set.group,
    set(i, s) { set.setMatrix(i, m.compose(pos.set(s.x, 0, s.z), q.setFromAxisAngle(up, s.heading), one)); },
    commit() { set.commit(); }
  };
}
