// Missions for the mobile manipulators: where each robot is, which way it faces and what it is
// doing at scene time t. Pure functions of t. The robots themselves are drawn by mobile.js.
//
// Robot frame: +z forward, +x to the robot's left. Heading h faces world (sin h, 0, cos h).
// A docked robot has the load port on its right-hand side.
import { HALL, ANALYTICS, CELLS } from './layout.js';

const SPEED = 1.0;          // m/s along a path
const TURN = 1.5;           // rad/s turning on the spot
export const ACT = { placeRight: 3.2, pickRight: 3.6, scan: 1.2 };
// Fraction of each manipulation at which the gripper closes on (pick) or releases (place) the plate.
export const GRASP = { pickRight: .42, placeRight: .62 };

const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
const headingTo = (a, b) => Math.atan2(b[0] - a[0], b[1] - a[1]);

// A mission is a list of steps; each becomes timed segments.
// { path: [[x,z], ...] }  drive through the points (turning on the spot at each)
// { face: h }             turn on the spot to heading h
// { act: 'placeRight' | 'pickRight' | 'scan', tag }   manipulate at the current spot
// { wait: seconds, status }
export function planMission(start, steps) {
  const segments = [];
  let t = 0, at = start.slice(0, 2), heading = start[2];
  const turnTo = h => {
    const d = wrap(h - heading);
    if (Math.abs(d) < 1e-3) return;
    const duration = Math.abs(d) / TURN;
    segments.push({ type: 'turn', t0: t, t1: t + duration, at: at.slice(), h0: heading, h1: heading + d });
    t += duration; heading = wrap(heading + d);
  };
  for (const step of steps) {
    if (step.path) for (const point of step.path) {
      const length = Math.hypot(point[0] - at[0], point[1] - at[1]);
      if (length < 1e-3) continue;
      turnTo(headingTo(at, point));
      const duration = length / SPEED;
      segments.push({ type: 'move', t0: t, t1: t + duration, from: at.slice(), to: point.slice(), h: heading });
      t += duration; at = point.slice();
    }
    if (step.face !== undefined) turnTo(step.face);
    if (step.act) {
      const duration = ACT[step.act];
      segments.push({ type: 'act', kind: step.act, tag: step.tag, t0: t, t1: t + duration, at: at.slice(), h: heading });
      t += duration;
    }
    if (step.wait) { segments.push({ type: 'wait', status: step.status || 'idle', t0: t, t1: t + step.wait, at: at.slice(), h: heading, tag: step.tag }); t += step.wait; }
  }
  return { segments, duration: t };
}

// Smooth acceleration on a move (trapezoid-like): position fraction from time fraction.
const ease = k => k < 0 ? 0 : k > 1 ? 1 : k * k * (3 - 2 * k) * .35 + k * .65;

export function evaluate(mission, time) {
  const segments = mission.segments;
  let s = segments[0];
  for (const segment of segments) { if (time >= segment.t0) s = segment; else break; }
  const k = Math.min(1, Math.max(0, (time - s.t0) / Math.max(1e-6, s.t1 - s.t0)));
  if (s.type === 'move') {
    const e = ease(k);
    return { x: s.from[0] + (s.to[0] - s.from[0]) * e, z: s.from[1] + (s.to[1] - s.from[1]) * e, heading: s.h, status: 'moving', segment: s, k };
  }
  if (s.type === 'turn') return { x: s.at[0], z: s.at[1], heading: s.h0 + (s.h1 - s.h0) * (k * k * (3 - 2 * k)), status: 'moving', segment: s, k };
  if (s.type === 'act') return { x: s.at[0], z: s.at[1], heading: s.h, status: 'handoff', act: { kind: s.kind, u: k, tag: s.tag }, segment: s, k };
  return { x: s.at[0], z: s.at[1], heading: s.h, status: s.status, segment: s, k };
}

// Heading that puts a port on the robot's right-hand side, given the dock and port positions.
export function dockHeading(dock, port) {
  const rx = port[0] - dock[0], rz = port[1] - dock[1];
  // right = (-cos h, sin h)  =>  h = atan2(rz, -rx)
  return Math.atan2(rz, -rx);
}

// Missions for the hero hall and the stability bay. `cells` is workcells.build()'s result.
export function hallMissions(cells) {
  const P = cells.cycle;
  const pickAt = cells.segments.find(s => s.key === 'await-pickup').start + .25;   // workcell-local time
  const missions = [];
  const dispatch = CELLS.dispatchDocks.map(d => [d.x, d.z]);
  const dispatchHeading = dockHeading(dispatch[0], [CELLS.dispatchPorts[0].x, CELLS.dispatchPorts[0].z]);
  const southY = 22.55;   // the robots' turning line in the dispatch area, under the mezzanine
  // One delivery loop: dispatch port -> workcell port -> dispatch port, timed so the robot is docked
  // at the workcell while its finished plate waits at the far nest.
  function workcellLoop(name, w, dispatchIndex) {
    const cell = cells.anchors[w];
    const dock = [cell.dock.x, cell.dock.z], east = cell.east;
    const laneOut = HALL.travelX, laneBack = -HALL.travelX;       // north on +x, south on -x
    // West-row docks face south, east-row docks face north: drive in forwards, leave forwards.
    const approachZ = east ? dock[1] + 1.7 : dock[1] - 1.7;
    const exitZ = east ? dock[1] - 1.4 : dock[1] + 1.4;
    const home = dispatch[dispatchIndex];
    const steps = [
      { act: 'pickRight', tag: 'dispatch-pick' },                   // collect a cell plate from the cell factory
      { act: 'scan', tag: 'dispatch-scan' },
      { path: [[home[0], southY], [laneOut, southY], [laneOut, approachZ], [dock[0], approachZ], dock] },
      { face: cell.dockHeading },
      { wait: .6, status: 'docked', tag: 'docked' },
      { act: 'placeRight', tag: 'place-inbound' },
      { act: 'pickRight', tag: 'pick-outbound' },
      { act: 'scan', tag: 'scan-outbound' },
      { path: [[dock[0], exitZ], [laneBack, exitZ], [laneBack, southY], [home[0], southY], home] },
      { face: dispatchHeading },
      { act: 'placeRight', tag: 'dispatch-return' }
    ];
    const plan = planMission([home[0], home[1], dispatchHeading], steps);
    const pick = plan.segments.find(s => s.tag === 'pick-outbound');
    // Align: the outbound pick starts when the workcell's plate has been waiting for a moment.
    // Global time of that moment: t such that cells.localTime(w, t) = pickAt.
    const cellPhase = cells.localTime(w, 0);                          // local time at t = 0
    const pickGlobal = ((pickAt - cellPhase) % P + P) % P;
    const offset = pickGlobal - pick.t0;                               // mission time 0 happens at this global time
    // A loop that is longer than one workcell cycle serves every second (or third) cycle.
    const period = P * Math.ceil(plan.duration / P);
    plan.segments.push({ type: 'wait', status: 'charging', t0: plan.duration, t1: period, at: home.slice(), h: dispatchHeading });
    return { name, kind: 'hall', workcell: w, dispatch: dispatchIndex, plan, period, offset, cyclesPerLoop: period / P };
  }
  return { workcellLoop, P };
}

export function stabilityLoop(analytics, lcmsIndex = 4) {
  const star = [ANALYTICS.starDock.x, ANALYTICS.starDock.z];
  const starHeading = dockHeading(star, [ANALYTICS.starPort.x, ANALYTICS.starPort.z]);
  const lc = ANALYTICS.lcmsDocks[lcmsIndex], lcPort = ANALYTICS.lcmsPorts[lcmsIndex];
  const lcDock = [lc.x, lc.z];
  const lcHeading = dockHeading(lcDock, [lcPort.x, lcPort.z]);
  const corridor = ANALYTICS.corridor.travelZ;
  const steps = [
    { act: 'pickRight', tag: 'star-pick' },
    { act: 'scan', tag: 'star-scan' },
    { path: [[star[0], corridor], [lcDock[0], corridor], lcDock] },
    { face: lcHeading },
    { wait: 1.6, status: 'docked', tag: 'lcms-drawer' },
    { act: 'placeRight', tag: 'lcms-place' },
    { wait: 1.4, status: 'docked', tag: 'lcms-accept' },
    { path: [[lcDock[0], corridor], [star[0], corridor], star] },
    { face: starHeading },
    { wait: 3, status: 'docked', tag: 'star-wait' }
  ];
  const plan = planMission([star[0], star[1], starHeading], steps);
  return { name: 'MM-31', kind: 'stability', plan, period: plan.duration, offset: 0, lcmsIndex };
}

export function missionState(mission, t) {
  const local = ((t - mission.offset) % mission.period + mission.period) % mission.period;
  return { local, ...evaluate(mission.plan, local) };
}
