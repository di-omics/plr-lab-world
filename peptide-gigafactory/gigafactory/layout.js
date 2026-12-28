// Master layout of the photoreal gigafactory. Metres, y up.
// Origin: the centre of the assay hall's transport aisle, at floor level.
// x runs west (-) to east (+) across the building; z runs north (-) to south (+) along the aisle.
// Every module positions its content with these numbers so the pieces meet.

// One assay hall in the capacity model: 24 workcells of a single readout.
export const HALL = {
  rows: 12,
  pitch: 2.8,                         // metres between neighbouring workcells in a row (0.44 m service gap)
  laneOrigin: 5.7,                    // |x| of a workcell's local origin (aisle faces 4.7 m apart)
  aisleHalf: 2.0,                     // the transport aisle spans |x| < 2.0
  travelX: 0.55,                      // one-way travel lanes: x = +0.55 runs north, x = -0.55 runs south
  // The load port sits at the aisle end of the workcell, in line with the bench nests (z 0.32),
  // so a short conveyor carries plates between the port and the rail arm's bench nest.
  portLocal: { x: 3.70, z: 0.32 },    // load port centre, workcell-local
  dockLocal: { x: 4.45, z: 0.32 },    // mobile manipulator centre when docked, workcell-local
  nestOffsets: [-0.145, 0.145],       // the port's two nests along the aisle (z, port-local)
  nestHeight: 0.80,                   // top of a port nest
  zMin: -21.5, zMax: 21.5
};

// The hero building: assay hall in the middle, stability and LC-MS bay to the north,
// a wing of the central cell factory to the south.
export const BUILDING = {
  xMin: -13.5, xMax: 13.5, zMin: -33, zMax: 45,
  eaves: 9.0,                         // clear height at the long walls
  ridge: 11.2,                        // roof ridge over the aisle
  frame: 6.8,                         // portal-frame spacing along z (two workcell pitches)
  columnX: 13.15                      // |x| of the perimeter column centre lines
};

export const ZONES = {
  analytics: { key: 'analytics', name: 'Stability and LC\u2013MS', xMin: -13.5, xMax: 13.5, zMin: -33, zMax: -21.5 },
  assay: { key: 'assay', name: 'Assay hall', xMin: -13.5, xMax: 13.5, zMin: -21.5, zMax: 21.5 },
  cells: { key: 'cells', name: 'Central cell factory', xMin: -13.5, xMax: 13.5, zMin: 21.5, zMax: 45 }
};

// Glazed partitions between zones. Mobile manipulators pass through the door gap.
export const PARTITIONS = [
  { name: 'north', z: -21.5, door: [-2.6, 2.6], height: 4.2 },
  { name: 'south', z: 21.5, door: [-2.6, 2.6], height: 4.2 }
];

// A viewing walkway on top of the south partition, looking north down the hall.
export const MEZZANINE = { xMin: -13.5, xMax: 13.5, zMin: 21.5, zMax: 24.2, deck: 4.3, stairX: -11.6 };

// Stability and LC-MS bay. Equipment bands leave a clear east-west robot corridor.
export const ANALYTICS = {
  corridor: { zMin: -28.4, zMax: -24.4, travelZ: -26.4 },
  northBand: { zMin: -33, zMax: -28.4 },      // LC-MS systems along the north wall
  southBand: { zMin: -24.4, zMax: -21.5 },    // dedicated stability Hamilton STAR and preparation
  lcmsCount: 8,                               // drawn; the model needs 250 across the campus
  // Each LC-MS takes a plate at a load drawer facing the corridor.
  lcmsPorts: [-10.5, -7.5, -4.5, -1.5, 1.5, 4.5, 7.5, 10.5].map(x => ({ x, z: -28.75, heading: Math.PI })),
  lcmsDocks: [-10.5, -7.5, -4.5, -1.5, 1.5, 4.5, 7.5, 10.5].map(x => ({ x, z: -27.65 })),
  // The stability STAR hands its plate to a pass-through port facing the corridor.
  starPort: { x: -7.0, z: -24.05 },
  starDock: { x: -7.0, z: -25.15 }
};

// Central cell factory wing. The dispatch station hands cell plates and reservoirs to robots.
export const CELLS = {
  dispatch: { zMin: 24.4, zMax: 26.4 },
  dispatchPorts: [-2.0, 0, 2.0].map(x => ({ x, z: 24.75 })),
  dispatchDocks: [-2.0, 0, 2.0].map(x => ({ x, z: 23.65 })),
  contents: { xMin: -13.5, xMax: 13.5, zMin: 26.4, zMax: 45 }
};

// Readouts and the capacity model's numbers (default scenario).
export const MODEL = {
  readouts: [
    { key: 'ip1', name: 'IP1', halls: 161, workcells: 3844, plates: 615000 },
    { key: 'camp', name: 'cAMP', halls: 161, workcells: 3844, plates: 615000 },
    { key: 'arrestin', name: '\u03b2-arrestin', halls: 160, workcells: 3838, plates: 614000 }
  ],
  halls: 482,
  workcellsPerHall: 24,
  workcells: 11526,
  lcms: 250,
  platesPerWeek: 1844000,
  platesPerDay: 368800,
  designsPerWeek: 256000,
  cellLines: 461,
  receptorNames: 266,
  platesPerWorkcellDay: 32,
  operatingDays: 5,
  injectionsPerWeek: 624000
};

export const CAMPUS = {
  // The hero building sits at the origin. Other halls are shells.
  hallShell: { width: 27, length: 46, height: 10.6 },
  heroIsReadout: 'ip1'
};

const UP = [0, 1, 0];

// The 24 workcells of the hero hall. Row A is west of the aisle, row B east.
// A workcell's local +x points toward the aisle; east-row workcells are turned 180 deg, not mirrored.
export function workcellPlacements(THREE) {
  const up = new THREE.Vector3(...UP), one = new THREE.Vector3(1, 1, 1);
  const list = [];
  for (let i = 0; i < HALL.rows * 2; i++) {
    const east = i % 2 === 1, row = Math.floor(i / 2);
    const z = (row - (HALL.rows - 1) / 2) * HALL.pitch;
    const position = new THREE.Vector3(east ? HALL.laneOrigin : -HALL.laneOrigin, 0, z);
    const turn = east ? Math.PI : 0;
    const matrix = new THREE.Matrix4().compose(position, new THREE.Quaternion().setFromAxisAngle(up, turn), one);
    const toWorld = (x, y, zl) => new THREE.Vector3(x, y, zl).applyMatrix4(matrix);
    list.push({
      index: i, east, row, z, turn, matrix, toWorld,
      name: (east ? 'B' : 'A') + String(row + 1).padStart(2, '0'),
      port: toWorld(HALL.portLocal.x, 0, HALL.portLocal.z),
      dock: toWorld(HALL.dockLocal.x, 0, HALL.dockLocal.z),
      // A docked robot faces along the aisle with the port on its right-hand side.
      dockHeading: east ? Math.PI : 0
    });
  }
  return list;
}
