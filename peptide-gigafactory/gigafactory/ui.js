// Page controller for the photoreal gigafactory: views, playback, run record and labels.
// ?view=workcell  opens a view      ?fault=1  starts with the caught-error demo on
// ?film=1         hides the page and exposes window.filmFrame(t, move) for frame-exact capture
import { mountGigafactory } from './engine.js';
import { MODEL } from './layout.js';

const params = new URLSearchParams(location.search);
const film = params.has('film');
if (film) document.body.classList.add('film');
const $ = id => document.getElementById(id);
const fmt = n => n.toLocaleString('en-US');
// The shared link serves the models, motion and lighting as plain JSON files named on <body>.
function pageAssets() {
  const assets = {};
  for (const key of ['kit', 'motion', 'environment']) if (document.body.dataset[key]) assets[key] = new URL(document.body.dataset[key], document.baseURI);
  return assets;
}
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

const STATIONS = ['Seeder', 'Incubator', 'Liquid handler', 'Hotel', 'Reader', 'Load port', 'Robot'];
const STATION_OF = { seed: 0, 'load-incubator': 1, incubate: 1, 'to-liquid-handler': 2, dispense: 2, 'to-hotel': 3, 'to-reader': 4, read: 4, unload: 5, 'to-port': 5, 'await-pickup': 5 };

$('modelled').innerHTML = [
  [fmt(MODEL.designsPerWeek), 'peptide designs a week'],
  [fmt(MODEL.cellLines), `cell-line entries (${MODEL.receptorNames} receptors)`],
  ['118 million', 'pairs a week if all lines and readouts qualify'],
  ['3', 'readouts: IP1, cAMP, β-arrestin'],
  ['~20,200', 'assay workcells'],
  ['~2,460', 'shared LC–MS systems']
].map(([n, text]) => `<li><b>${n}</b> ${text}</li>`).join('');
$('journey').innerHTML = STATIONS.map(s => `<li>${s}</li>`).join('');

let factory;
let lastCount = -1, lastCycle = -1;
try {
  factory = await mountGigafactory($('stage'), {
    view: location.hash.slice(1) || params.get('view') || 'hall',
    assets: pageAssets(),
    faultDemo: params.get('fault') === '1',
    paused: film || params.has('paused'),
    autostart: !film,
    preserveDrawingBuffer: film,
    startTime: params.has('t') ? Number(params.get('t')) : undefined,
    onProgress: text => { $('loading-text').textContent = text; }
  });
} catch (error) {
  $('loading-text').textContent = 'This browser could not draw the factory: ' + error.message;
  throw error;
}
window.gigafactory = factory;
$('loading').classList.add('done');
setTimeout(() => $('loading').remove(), 800);
$('plate-id').textContent = factory.plateId;
$('cell-name').textContent = factory.heroName;
$('handshake').innerHTML = factory.handshake.map(([name, text]) => `<li><b>${name}.</b> ${text}</li>`).join('');

if (film) {
  window.filmFrame = (t, move) => factory.filmFrame(t, move);
  window.filmMoves = Object.fromEntries(Object.entries(factory.moves).map(([k, m]) => [k, m.duration]));
  document.title = 'ready';
}

// Views.
const viewButtons = [...document.querySelectorAll('[data-view]')];
function showView(name) {
  factory.setView(name);
  viewButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === name)));
  buildLabels(name);
  try { history.replaceState(null, '', '#' + name); } catch { /* a sandboxed frame may refuse; the view has changed anyway */ }
}
viewButtons.forEach(b => b.addEventListener('click', () => showView(b.dataset.view)));
viewButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === factory.view)));
addEventListener('hashchange', () => { const name = location.hash.slice(1); if (factory.views[name] && name !== factory.view) showView(name); });

// Playback.
const play = $('play');
function setPlaying(p) { factory.setPlaying(p); play.textContent = p ? '❚❚' : '▶'; play.setAttribute('aria-label', p ? 'Pause' : 'Play'); }
play.addEventListener('click', () => setPlaying(!factory.playing));
setPlaying(factory.playing);
document.querySelectorAll('[data-speed]').forEach(b => b.addEventListener('click', () => {
  factory.setSpeed(Number(b.dataset.speed));
  document.querySelectorAll('[data-speed]').forEach(o => o.setAttribute('aria-pressed', String(o === b)));
}));
const faultButton = $('fault');
function setFault(on) {
  factory.setFaultDemo(on);
  faultButton.setAttribute('aria-pressed', String(on));
  faultButton.textContent = on ? 'Caught error shown · turn off' : 'Show a caught error';
  lastCount = -1;
}
faultButton.addEventListener('click', () => {
  const on = !factory.faultDemo;
  setFault(on);
  // Jump to just before the reader handoff so the error is seen straight away.
  if (on) { const s = factory.cells.segments.find(x => x.key === 'to-reader'); factory.setTime(factory.time + ((s.start - 1.2 - factory.heroCycleTime(factory.time)) % factory.cycle + factory.cycle) % factory.cycle); }
});
setFault(factory.faultDemo);
addEventListener('keydown', e => {
  if (e.target.closest('input, textarea')) return;
  if (e.key === ' ') { e.preventDefault(); setPlaying(!factory.playing); }
  const index = Number(e.key) - 1;
  if (index >= 0 && index < viewButtons.length) showView(viewButtons[index].dataset.view);
});

// Run record.
const events = $('events'), now = $('now'), journey = [...$('journey').children], clock = $('clock');
function renderRecord(cycleTime, segment) {
  const list = factory.story.events.concat(factory.faultDemo ? factory.story.faults : []).filter(e => e.t <= cycleTime).sort((a, b) => a.t - b.t);
  const cycleIndex = Math.floor(factory.time / factory.cycle);
  if (list.length !== lastCount || cycleIndex !== lastCycle) {
    lastCount = list.length; lastCycle = cycleIndex;
    events.innerHTML = list.map(e => `<li class="${e.kind}"><time>${mmss(e.t)}</time><span><span class="who">${e.actor}</span>${e.text}${e.step ? `<span class="step">${e.step}</span>` : ''}</span></li>`).join('');
    events.scrollTop = events.scrollHeight;
  }
  const robotHas = factory.cells.segmentAt(20, factory.time).key === 'await-pickup' && list.some(e => e.actor === factory.robotId && /Accepted/.test(e.text));
  const station = robotHas ? 6 : STATION_OF[segment.key] ?? 0;
  journey.forEach((li, i) => { li.className = i < station ? 'done' : i === station ? 'on' : ''; });
  now.textContent = robotHas ? `${factory.robotId} carries ${factory.plateId} to the outbound store.` : segment.label + '.';
  clock.textContent = `Cycle ${mmss(cycleTime)} / ${mmss(factory.cycle)}`;
}

// Labels.
// Labels are projected every frame. One that would collide with an earlier label is lifted above it;
// one that still collides, or would sit under a panel, is hidden for that frame.
const labelLayer = $('labels');
const panels = [...document.querySelectorAll('.panel')];
let labels = [], panelBoxes = [], panelsMeasured = 0;
function measureLabels() { for (const label of labels) { label.w = label.el.offsetWidth; label.h = label.el.offsetHeight; } }
function buildLabels(view) {
  labelLayer.innerHTML = '';
  labels = (factory.labelSets[view] || []).map(([text, position]) => {
    const el = document.createElement('div');
    el.className = 'label' + (['hall', 'overview', 'campus'].includes(view) ? ' big' : '');
    el.textContent = text;
    labelLayer.appendChild(el);
    return { el, position, w: 0, h: 0 };
  });
  measureLabels();
}
buildLabels(factory.view);
const projected = { x: 0, y: 0, visible: false };
const touches = (a, b, pad) => a.x < b.x + b.w + pad && a.x + a.w + pad > b.x && a.y < b.y + b.h + pad && a.y + a.h + pad > b.y;
function placeLabels() {
  const now = performance.now();
  if (now - panelsMeasured > 400) {
    panelBoxes = panels.map(p => { const r = p.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; });
    panelsMeasured = now;
  }
  const placed = [];
  for (const label of labels) {
    factory.project(label.position, projected);
    const box = { x: projected.x - label.w / 2, y: projected.y - label.h, w: label.w, h: label.h };
    let show = projected.visible;
    for (let tries = 0; show && tries < 3; tries++) {
      const other = placed.find(p => touches(box, p, 3));
      if (!other) break;
      box.y = other.y - box.h - 4;
    }
    if (show && (box.y < 0 || placed.some(p => touches(box, p, 3)) || panelBoxes.some(p => touches(box, p, 6)))) show = false;
    if (show) placed.push(box);
    label.el.style.opacity = show ? '1' : '0';
    if (show) label.el.style.transform = `translate(${box.x.toFixed(1)}px, ${box.y.toFixed(1)}px)`;
  }
}
addEventListener('resize', () => { panelsMeasured = 0; measureLabels(); });
factory.onEvent(event => {
  if (event.type !== 'frame') return;
  renderRecord(event.cycleTime, event.segment);
  placeLabels();
});
