"use strict";
// All text goes in with textContent. The data is the JSON block above: nothing is fetched.
const data = JSON.parse(document.getElementById("data").textContent);
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";

function make(tag, attrs, ...children) {
  const svg = ["svg", "g", "rect", "line", "path", "circle", "text"].includes(tag);
  const node = svg ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  for (const c of children) node.append(c);
  return node;
}
const signed = (x, digits) => {
  const size = Math.abs(x).toFixed(digits);
  return (Number(size) === 0 ? "" : x < 0 ? "-" : "+") + size;
};

// -- tooltip ---------------------------------------------------------------------------------

const tip = $("tip");
function showTip(lines, x, y) {
  tip.replaceChildren();
  for (const [value, label, color] of lines) {
    const row = make("div");
    if (color) { const key = make("i"); key.style.borderColor = color; row.append(key); }
    row.append(make("b", {}, value), " " + label);
    tip.append(row);
  }
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - box.width - 8)) + "px";
  tip.style.top = Math.max(8, y - box.height - 12) + "px";
}
const hideTip = () => { tip.hidden = true; };

// -- numbers of the recorded run -------------------------------------------------------------

for (const [value, label] of [
  [data.counts.requests, "requests that changed something"],
  [data.counts.steps, "instrument steps"],
  [data.counts.star.toLocaleString("en-US"), "messages to the STARlet"],
  [data.counts.lines, "record lines, hash chain verified"]]) {
  $("counts").append(make("li", {}, make("b", {}, String(value)), make("span", {}, label)));
}

// -- the chart -------------------------------------------------------------------------------

const SERIES = [
  {key: "without", name: "Plate controls only", color: "#eb6834"},
  {key: "with", name: "With the dye check", color: "#2a78d6"}];

function drawChart() {
  // Drawn at its real width, so the text keeps its size on a phone.
  const W = Math.max(320, Math.min(760, $("chart").clientWidth || 760)), narrow = W < 560;
  const H = 300, left = 46, right = narrow ? 14 : 176, top = 14, bottom = 34;
  const x = (round) => left + (round - 1) * (W - left - right) / 2;
  const y = (v) => top + (0.1 - v) / 0.4 * (H - top - bottom);
  const svg = make("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label":
    "With plate controls only, the error in pEC50 stays near -0.18 after each of 3 rounds " +
    "while its band shrinks. With the dye check it stays near 0."});
  for (const v of [0.1, 0, -0.1, -0.2, -0.3]) {
    svg.append(make("line", {x1: left, x2: W - right, y1: y(v), y2: y(v),
      stroke: v === 0 ? "#9a9da1" : "#e3e3e1", "stroke-width": 1}));
    svg.append(make("text", {x: left - 8, y: y(v) + 4, "text-anchor": "end"},
      v === 0 ? "0" : signed(v, 1)));
  }
  for (const r of [1, 2, 3]) {
    svg.append(make("text", {x: x(r), y: H - 10,
      "text-anchor": r === 1 ? "start" : r === 3 ? "end" : "middle"},
    (narrow ? "round " : "after round ") + r));
  }
  for (const s of SERIES) {
    const points = data.chart[s.key];
    const up = points.map(([e, sd], i) => `${x(i + 1)},${y(e + 3 * sd)}`);
    const down = points.map(([e, sd], i) => `${x(i + 1)},${y(e - 3 * sd)}`).reverse();
    svg.append(make("path", {d: `M${up.join("L")}L${down.join("L")}Z`, fill: s.color,
      "fill-opacity": 0.12}));
    svg.append(make("path", {d: "M" + points.map(([e], i) => `${x(i + 1)},${y(e)}`).join("L"),
      fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round",
      "stroke-linecap": "round"}));
    points.forEach(([e], i) => svg.append(make("circle", {cx: x(i + 1), cy: y(e), r: 5,
      fill: s.color, stroke: "#ffffff", "stroke-width": 2})));
    const last = points[2];
    const end = Math.abs(last[0]) > 3 * last[1]
      ? `${signed(last[0], 2)}, ${(Math.abs(last[0]) / last[1]).toFixed(0)} sd off`
      : signed(last[0], 2);
    if (narrow) {
      svg.append(make("text", {x: x(3), y: y(last[0]) - 11, "text-anchor": "end"}, end));
    } else {
      svg.append(make("text", {x: x(3) + 14, y: y(last[0]) - 1, class: "name"}, s.name));
      svg.append(make("text", {x: x(3) + 14, y: y(last[0]) + 15}, end));
    }
    const key = make("i");
    key.style.borderColor = s.color;
    $("legend").append(make("span", {}, key, s.name));
  }
  const hair = make("line", {y1: top, y2: H - bottom, stroke: "#111111", "stroke-width": 1,
    visibility: "hidden"});
  svg.append(hair);
  const step = (W - left - right) / 2;
  for (const r of [1, 2, 3]) {
    const from = Math.max(0, x(r) - step / 2), to = Math.min(W, x(r) + step / 2);
    const hit = make("rect", {class: "hit", x: from, y: 0, width: to - from, height: H - bottom,
      tabindex: 0, role: "img", "aria-label": "after round " + r + ": " + SERIES.map((s) => {
        const [e, sd] = data.chart[s.key][r - 1];
        return `${s.name} ${signed(e, 2)}, sd ${sd.toFixed(3)}`;
      }).join("; ")});
    const show = () => {
      hair.setAttribute("x1", x(r)); hair.setAttribute("x2", x(r));
      hair.setAttribute("visibility", "visible");
      const box = svg.getBoundingClientRect();
      showTip([["After round " + r, ""]].concat(SERIES.map((s) => {
        const [e, sd] = data.chart[s.key][r - 1];
        return [`${signed(e, 2)} +/- ${sd.toFixed(3)}`, s.name, s.color];
      })), box.left + x(r) / W * box.width, box.top + box.height * 0.35);
    };
    const hide = () => { hair.setAttribute("visibility", "hidden"); hideTip(); };
    hit.addEventListener("pointermove", show);
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("focus", show);
    hit.addEventListener("blur", hide);
    svg.append(hit);
  }
  $("chart").append(svg);

  const body = [];
  for (const s of SERIES) {
    data.chart[s.key].forEach(([e, sd], i) => body.push([s.name, String(i + 1), signed(e, 3),
      sd.toFixed(3), (Math.abs(e) / sd).toFixed(1)]));
  }
  $("charttable").append(table(["Guard", "After round", "Error", "Model's sd", "Error / sd"],
    body.map((row) => row.map((text) => [text]))));
}

function table(head, rows) {
  const t = make("table", {class: "t"});
  t.append(make("thead", {}, make("tr", {}, ...head.map((h) => make("th", {}, h)))));
  t.append(make("tbody", {}, ...rows.map((row) => make("tr", {}, ...row.map(([text, cls]) =>
    make("td", cls ? {class: cls} : {}, text))))));
  return t;
}

// -- plate maps ------------------------------------------------------------------------------

const ROWS = "ABCDEFGHIJKLMNOP";
function mix(from, to, share) {
  const part = (hex, i) => parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16);
  return "rgb(" + [0, 1, 2].map((i) =>
    Math.round(part(from, i) + (part(to, i) - part(from, i)) * share)).join(",") + ")";
}
const MOST = 25;
const offColor = (v) => mix("#f0efec", v < 0 ? "#184f95" : "#b3312f",
  Math.min(1, Math.abs(v) / MOST));
const effectColor = (v) => mix("#eef4fc", "#0d366b", Math.min(1, Math.max(0, v / 100)));

function plateMap(map) {
  const dye = map.kind === "dye", size = 20, left = 40, top = 18;
  const svg = make("svg", {viewBox: `0 0 ${left + 24 * size} ${top + 16 * size}`, role: "img",
    "aria-label": dye ? "Plate map. The numbers are in the table below."
      : "Plate map of the effect in each well, from 0 to 100%."});
  for (const c of [1, 6, 12, 18, 24]) {
    svg.append(make("text", {x: left + (c - 0.5) * size, y: 12, "text-anchor": "middle"},
      String(c)));
  }
  for (let e = 1; e <= 8; e++) {
    svg.append(make("text", {x: left - 9, y: top + (2 * e - 1) * size + 4,
      "text-anchor": "end"}, String(e)));
  }
  const side = (dye ? map.element : "core") + "s 1 to 8";
  svg.append(make("text", {x: 9, y: top + 8 * size, "text-anchor": "middle",
    transform: `rotate(-90 9 ${top + 8 * size})`}, side[0].toUpperCase() + side.slice(1)));
  map.wells.forEach((value, i) => {
    const row = Math.floor(i / 24), column = i % 24, name = ROWS[row] + (column + 1);
    const cell = make("rect", {x: left + column * size + 1, y: top + row * size + 1,
      width: size - 2, height: size - 2, class: value === null ? "well hand" : "well"});
    if (value !== null) cell.setAttribute("fill", dye ? offColor(value) : effectColor(value));
    const part = dye ? map.element : "core", number = Math.floor(row / 2) + 1;
    const what = value === null ? ["by hand", name]
      : dye ? [signed(value, 1) + "%", `${name}, ${part} ${number}`]
        : [value + "% effect", `${name}, ${part} ${number}`];
    cell.addEventListener("pointermove", (event) => {
      cell.classList.add("on");
      showTip([what], event.clientX, event.clientY);
    });
    cell.addEventListener("pointerleave", () => { cell.classList.remove("on"); hideTip(); });
    svg.append(cell);
  });
  const scale = make("div", {class: "scale"});
  const bar = make("i");
  if (dye) {
    bar.style.background = "linear-gradient(90deg,#184f95,#f0efec,#b3312f)";
    scale.append("-25% or less", bar, "+25% or more",
      make("span", {}, make("u"), " pipetted by hand"));
  } else {
    bar.style.background = "linear-gradient(90deg,#eef4fc,#0d366b)";
    scale.append("no effect", bar, "full effect");
  }
  return make("div", {class: "map"}, svg, scale);
}

function drawPlate(map, why) {
  const box = $("plate");
  box.replaceChildren();
  if (!map) {
    box.append(make("h4", {}, "Plate"), make("p", {class: "none"}, why));
    return;
  }
  if (map.kind === "dye") {
    box.append(make("h4", {}, `${map.handler}: how far each well is from its volume`),
      plateMap(map));
    const head = [map.element].concat(map.volumes.map((v) => `${v} uL`));
    const rows = map.rows.map((r) => [r.ok ? [String(r.element)] : [`${r.element}: outside`, "out"]]
      .concat(r.cells.map(([e, cv, ok]) =>
        [`${signed(e, 0)}%, CV ${cv.toFixed(0)}%`, ok ? "" : "out"])));
    rows.push([["limit"]].concat(map.limits.map(([e, cv]) => [`+/-${e}%, CV ${cv}%`])));
    const numbers = table(head, rows);
    numbers.classList.add("plain");
    box.append(map.rows.length ? make("div", {class: "tablebox"}, numbers)
      : make("p", {class: "none"}, "The check stopped before it judged the handler."));
  } else {
    box.append(make("h4", {}, "Effect in each well"), plateMap(map));
    box.append(make("h4", {}, "What the model has learned so far, in pEC50"));
    box.append(make("p", {class: "small"}, "Each core compared with the average core, +/- the " +
      "model's sd."));
    box.append(make("div", {class: "tablebox"}, table(["Core", "Learned", "Really"],
      map.cores.map(([e, sd], i) => [[String(i + 1)], [`${signed(e, 2)} +/- ${sd.toFixed(2)}`],
        [signed(data.cores[i], 2)]]))));
  }
}

// -- the recorded run ------------------------------------------------------------------------

let at = 0;
const buttons = data.requests.map((r, i) => {
  const b = make("button", {class: "t", type: "button"},
    make("span", {class: "n"}, String(i + 1)), r.request);
  b.addEventListener("click", () => choose(i));
  $("requests").append(make("li", {}, b));
  return b;
});

function choose(i) {
  at = Math.max(0, Math.min(data.requests.length - 1, i));
  const r = data.requests[at];
  buttons.forEach((b, n) => b.setAttribute("aria-pressed", String(n === at)));
  $("pos").textContent = `${at + 1} of ${data.requests.length}`;
  $("back").disabled = at === 0;
  $("next").disabled = at === data.requests.length - 1;
  $("answer").textContent = r.answer;
  $("steps").replaceChildren();
  if (!r.steps.length) {
    $("steps").append(make("li", {}, make("span", {}, "Nothing. This request moved nothing.")));
  }
  for (const s of r.steps) {
    const li = make("li", {}, make("b", {}, s.step), " ", make("span", {},
      `${s.said} (${s.by}${s.sent
        ? `, ${s.sent.toLocaleString("en-US")} message${s.sent === 1 ? "" : "s"} sent` : ""})`));
    if (s.wire) li.append(make("br"), make("code", {}, s.wire));
    $("steps").append(li);
  }
  $("steps").parentElement.scrollTop = 0;
  drawPlate(r.map, r.no_map);
}
$("back").addEventListener("click", () => choose(at - 1));
$("next").addEventListener("click", () => choose(at + 1));
document.addEventListener("keydown", (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.target.closest(".tablebox")) return;
  if (event.key === "ArrowRight") choose(at + 1);
  else if (event.key === "ArrowLeft") choose(at - 1);
});
$("truth").textContent = `What was really wrong: ${data.truth}. "Confirmed" means that a ` +
  `simulated instrument's answer was read. "Witnessed" means that the simulated person says ` +
  `so. The arm always uses the same position: the track moves it to each instrument.`;

drawChart();
choose(0);
