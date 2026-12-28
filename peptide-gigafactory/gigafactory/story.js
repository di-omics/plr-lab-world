// The run record for one followed plate: what happened, who did it, and the evidence each handoff
// recorded. Times are seconds within the hero workcell's cycle. Everything here is illustrative:
// identifiers, readings and thresholds show the shape of the record, not measured values.
//
// Every handoff uses the same five steps (from the handoff design review):
//   1 Reserve   the receiving spot is reserved for this label before anything moves
//   2 Identify  the receiver reads the label itself; identity is never taken from the giver
//   3 Check fit seated flat, right way round, lid state, clock inside its window
//   4 Accept    the receiver signals accepted; only then does the giver let go (one owner at a time)
//   5 Confirm   the receiver reports finished and attaches what it produced
// A missing proof or an expired clock holds that one spot; everything else keeps running.

export const PLATE_ID = 'P-0412';
export const CELL_PLATE_ID = 'C-214';
export const ROBOT_ID = 'MM-07';

export const HANDSHAKE = [
  ['Reserve', 'The receiving spot is reserved for this barcode before anything moves.'],
  ['Identify', 'The receiver reads the barcode itself. Identity is never taken from the giver.'],
  ['Check fit', 'Seated flat, right way round, lid as expected, clock inside its window.'],
  ['Accept', 'The receiver signals accepted; only then does the giver let go. One owner at a time.'],
  ['Confirm', 'The receiver reports finished and attaches what it produced.']
];

// at(name) gives the start time of a workcell segment; robot(tag) the cycle time of a robot action.
export function buildStory({ at, end, robot, workcell }) {
  const w = workcell;
  const e = (t, actor, text, kind = 'ok', step = null) => ({ t, actor, text, kind, step });
  const events = [
    e(robot('place-inbound') + 0.0, ROBOT_ID, `Docked at ${w} load port. Cell plate ${CELL_PLATE_ID} from the central cell factory.`, 'info'),
    e(robot('place-inbound') + 1.6, `${w} port`, `${CELL_PLATE_ID} seated on the near nest, barcode read by the port, accepted. ${ROBOT_ID} released it.`, 'ok', 'Accept'),
    e(at('seed') + 0.6, 'Seeder', `Assay plate ${PLATE_ID} taken from the stack, barcode read, carrier seated.`, 'ok', 'Identify'),
    e(at('seed') + 2.4, 'Seeder', `Dispensing cells from ${CELL_PLATE_ID} into ${PLATE_ID}.`, 'info'),
    e(at('seed') + 6.4, 'Seeder', 'Fill check passed: every nozzle dispensed, volume in range.', 'ok', 'Confirm'),
    e(at('seed') + 8.4, 'Rail arm', `Took ${PLATE_ID} from the seeder carrier.`, 'info'),
    e(at('load-incubator') + 0.2, 'Incubator', `Transfer nest reserved for ${PLATE_ID}.`, 'ok', 'Reserve'),
    e(at('load-incubator') + 1.4, 'Incubator', 'Plate seated on the nest, barcode read by the incubator, accepted. Rail arm released.', 'ok', 'Accept'),
    e(at('incubate') + 1.0, 'Incubator', 'Incubating 16 h at 37 \u00b0C, 5% CO\u2082 (shown time-compressed). Clock started.', 'info'),
    e(at('to-liquid-handler') + 0.4, 'Liquid handler', `Deck position reserved; ${PLATE_ID} clock inside its window.`, 'ok', 'Check fit'),
    e(at('to-liquid-handler') + 2.2, 'Liquid handler', `${PLATE_ID} on the deck, barcode read on the deck, accepted.`, 'ok', 'Accept'),
    e(at('dispense') + 0.8, 'Liquid handler', 'Adding the peptide dilution series and plate controls.', 'info'),
    e(end('dispense') - 0.8, 'Liquid handler', 'Transfer log attached: tips, volumes and source plates for every well.', 'ok', 'Confirm'),
    e(at('to-hotel') + 1.6, 'Bench arm', `${PLATE_ID} parked in the plate hotel to equilibrate.`, 'info'),
    e(at('to-reader') + 0.4, 'Reader', `Tray reserved for ${PLATE_ID}.`, 'ok', 'Reserve'),
    e(at('to-reader') + 2.2, 'Reader', 'Plate seated, barcode read by the reader, accepted. Bench arm released.', 'ok', 'Accept'),
    e(at('read') + 0.3, 'Reader', 'Measuring every well.', 'info'),
    e(at('unload') + 0.6, 'Reader', `Readout file attached to ${PLATE_ID}: one value per well, instrument settings, control wells.`, 'ok', 'Confirm'),
    e(at('unload') + 2.4, 'Quality check', 'Control window passes. Result released to the campaign agent.', 'ok'),
    e(at('to-port') + 0.4, 'Conveyor', `Carrying ${PLATE_ID} to the load port.`, 'info'),
    e(at('await-pickup') + 0.2, `${w} port`, `${PLATE_ID} on the far nest, barcode read by the port. Waiting for collection.`, 'ok', 'Identify'),
    e(robot('pick-outbound') + 0.3, ROBOT_ID, `Reads ${PLATE_ID} itself before touching it: match.`, 'ok', 'Identify'),
    e(robot('pick-outbound') + 2.0, ROBOT_ID, `Gripper seat sensor confirms ${PLATE_ID}. Accepted; the port released custody.`, 'ok', 'Accept'),
    e(robot('scan-outbound') + 0.6, ROBOT_ID, `Leaving ${w} with ${PLATE_ID} for the outbound store.`, 'info')
  ];
  // The caught error: one off-centre plate at the reader, and one failed control that holds a result.
  const faults = [
    e(at('to-reader') + 1.3, 'Reader', 'Seat check failed: camera sees the plate 12 mm off-centre. Plate held, tray stays open.', 'fault', 'Check fit'),
    e(at('to-reader') + 2.0, 'Bench arm', 'Reseated the plate. Camera recheck passed. A second failure would call an operator.', 'ok', 'Check fit'),
    e(at('unload') + 2.4, 'Quality check', 'Control wells outside their window (Z\u2032 0.38, needs 0.5). Result held for review, not released.', 'hold'),
    e(at('unload') + 3.6, 'Trace', `Back from ${PLATE_ID}: cells ${CELL_PLATE_ID}, seeder, incubator slot, liquid-handler run, reader run, control source plate CS-0098.`, 'hold'),
    e(at('unload') + 4.8, 'Trace', 'Forward from CS-0098: 3 other plates used it. Their results are held too; a repeat is queued on another workcell.', 'hold')
  ];
  return { events, faults };
}

// Status shown on the hero workcell's stack light during a fault, by cycle time.
export function faultStatus(story, t) {
  for (const f of story.faults) if (f.kind === 'fault' && t >= f.t && t < f.t + .9) return 'fault';
  for (const f of story.faults) if (f.kind === 'hold' && t >= f.t && t < f.t + 4.2) return 'held';
  return null;
}
