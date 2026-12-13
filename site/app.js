// Fills the page from two files the publishing workflow writes:
//   data/self.json     Moses's Verdict on its own source (moses judge --json)
//   data/metrics.json  every Benchmark project's shares (evals/benchmark/metrics.json)
// Without them (opened from disk), the page keeps its placeholders.

const TABLETS = ["Complexity", "Duplication", "ErrorHandling", "ModuleDesign", "Clarity", "Hygiene", "Tests"];
const SVG = "http://www.w3.org/2000/svg";

const pct = (share) => {
  const value = share * 100;
  return (value < 1 ? value.toFixed(2) : value.toFixed(1)) + "%";
};
const fmt = (n) => n.toLocaleString("en-GB");

function el(name, attrs = {}, parent) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (parent) parent.appendChild(node);
  return node;
}

function setSelf(key, text) {
  document.querySelectorAll(`[data-self="${key}"]`).forEach((node) => { node.textContent = text; });
}

async function load(path) {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

// ---------- Moses on itself

function fillSelf(verdict, repos) {
  const tablets = Object.fromEntries(verdict.tablets.map((t) => [t.name, t]));
  setSelf("headline", `Score ${verdict.score.toFixed(1)}/100   Grade ${verdict.grade}`);

  const table = document.querySelector('[data-self="tablets"]');
  table.innerHTML = "";
  for (const name of TABLETS) {
    const t = tablets[name];
    if (!t) continue;
    const row = table.insertRow();
    const label = row.insertCell();
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.background = `var(--t-${name.toLowerCase()})`;
    label.append(swatch, name);
    const score = row.insertCell();
    score.className = "num";
    score.textContent = t.score.toFixed(1);
    const share = row.insertCell();
    share.className = "num";
    share.textContent = `${pct(t.flagged_share)} flagged`;
  }

  const commit = (verdict.meta.commit || "").slice(0, 7);
  setSelf("meta", `Moses judging its own source${commit ? ` at commit ${commit}` : ""}. Recomputed each time the site is published.`);
  setSelf("files", fmt(verdict.overview.file_count));
  setSelf("violations", fmt(verdict.violations.length));

  const clarity = tablets.Clarity;
  setSelf("statements", fmt(clarity.population.size));
  setSelf("clarity-flagged", fmt(clarity.population.flagged));
  setSelf("clarity-size", fmt(clarity.population.size));
  setSelf("clarity-share", pct(clarity.flagged_share));
  setSelf("clarity-score", clarity.score.toFixed(1));
  if (repos) {
    const beaten = repos.filter((r) => r.tablets.Clarity > clarity.flagged_share).length;
    setSelf("clarity-beats", String(beaten));
  }
  setSelf("score", verdict.score.toFixed(1));
  setSelf("grade", verdict.grade);

  const marker = document.querySelector('[data-self="grade-marker"]');
  marker.style.left = `${verdict.score}%`;
  marker.hidden = false;
  setSelf("grade-marker-label", `Moses ${verdict.score.toFixed(1)}`);
  setSelf("footer", `The numbers for Moses on this page come from judging commit ${commit || "unknown"} when the site was published.`);
}

// ---------- Tooltip shared by both charts

function tooltipFor(chart) {
  const tip = document.createElement("div");
  tip.className = "tooltip";
  tip.setAttribute("role", "status");
  chart.appendChild(tip);
  return {
    show(target, html) {
      const box = target.getBoundingClientRect();
      const frame = chart.getBoundingClientRect();
      tip.innerHTML = html;
      tip.style.left = `${box.left + box.width / 2 - frame.left}px`;
      tip.style.top = `${box.top - frame.top}px`;
      tip.classList.add("on");
    },
    hide() { tip.classList.remove("on"); },
  };
}

// ---------- The Benchmark strip plot

// Charts are drawn at the width they are shown at, so their text stays
// readable on a phone rather than being scaled down with the drawing.
function widthOf(chart) { return Math.max(320, Math.min(chart.clientWidth || 760, 980)); }
const narrow = (width) => width < 560;

function beeswarm(points, radius) {
  // Place each dot on the row's line, nudged up or down just enough not to
  // overlap a dot already placed: a deterministic beeswarm.
  const placed = [];
  const offsets = [0, -1, 1, -2, 2, -3, 3];
  for (const p of [...points].sort((a, b) => a.x - b.x)) {
    for (const k of offsets) {
      const dy = k * radius * 1.7;
      const clash = placed.some((q) => Math.abs(q.x - p.x) < radius * 1.9 && Math.abs(q.dy - dy) < radius * 1.7);
      if (!clash) { placed.push({ ...p, dy }); break; }
    }
  }
  return placed;
}

function drawBenchmark(repos, verdict) {
  const chart = document.getElementById("benchmark-chart");
  chart.innerHTML = "";
  const tip = tooltipFor(chart);
  const width = widthOf(chart);
  const STRIP = { width, label: narrow(width) ? 100 : 128, right: narrow(width) ? 40 : 74, row: 62, top: 14 };
  const self = verdict ? Object.fromEntries(verdict.tablets.map((t) => [t.name, t])) : {};
  const plotLeft = STRIP.label;
  const plotRight = STRIP.width - STRIP.right;
  const height = STRIP.top + TABLETS.length * STRIP.row + 8;
  const svg = el("svg", { viewBox: `0 0 ${STRIP.width} ${height}`, role: "img",
    "aria-label": "For each Tablet, the flagged share of each of the 80 Benchmark projects, with Moses marked. The table below gives the numbers." });

  TABLETS.forEach((name, i) => {
    const y = STRIP.top + i * STRIP.row + STRIP.row / 2 - 6;
    const shares = repos.map((r) => r.tablets[name]).filter((s) => s !== null && s !== undefined);
    const mine = self[name] ? self[name].flagged_share : null;
    const max = Math.min(1, Math.max(...shares, mine ?? 0) * 1.04) || 1;
    const x = (s) => plotLeft + (s / max) * (plotRight - plotLeft);

    el("text", { x: 0, y: y + 5, class: "row-label" }, svg).textContent = name;
    el("line", { x1: plotLeft, x2: plotRight, y1: y, y2: y, class: "baseline" }, svg);
    el("text", { x: plotLeft, y: y + 26, class: "axis-label" }, svg).textContent = "0%";
    el("text", { x: plotRight, y: y + 26, "text-anchor": "end", class: "axis-label" }, svg).textContent = pct(max);

    const points = repos
      .filter((r) => r.tablets[name] !== null && r.tablets[name] !== undefined)
      .map((r) => ({ x: x(r.tablets[name]), repo: r }));
    for (const p of beeswarm(points, 4.5)) {
      const dot = el("circle", { cx: p.x, cy: y + p.dy, r: 4.5, class: "repo" }, svg);
      const hit = el("circle", { cx: p.x, cy: y + p.dy, r: 9, class: "hit" }, svg);
      const html = `<b>${p.repo.name}</b>, a ${p.repo.kind}<br>${name}: ${pct(p.repo.tablets[name])} flagged`;
      hit.addEventListener("pointerenter", () => { dot.classList.add("hot"); tip.show(dot, html); });
      hit.addEventListener("pointerleave", () => { dot.classList.remove("hot"); tip.hide(); });
    }

    if (mine !== null) {
      const cx = x(mine);
      const r = 8;
      const diamond = el("path", { d: `M${cx} ${y - r} L${cx + r} ${y} L${cx} ${y + r} L${cx - r} ${y} Z`, class: "self" }, svg);
      const hit = el("circle", { cx, cy: y, r: 11, class: "hit" }, svg);
      const html = `<b>Moses</b><br>${name}: ${pct(mine)} flagged, scores ${self[name].score.toFixed(1)}`;
      hit.addEventListener("pointerenter", () => tip.show(diamond, html));
      hit.addEventListener("pointerleave", () => tip.hide());
      el("text", { x: STRIP.width, y: y + 5, "text-anchor": "end", class: "row-value" }, svg).textContent = self[name].score.toFixed(1);
    }
  });
  if (verdict) {
    el("text", { x: STRIP.width, y: 4, "text-anchor": "end", class: "axis-label" }, svg).textContent = narrow(width) ? "Moses" : "Moses scores";
  }
  chart.prepend(svg);

  // The same numbers as a table
  const table = document.getElementById("benchmark-table");
  const median = (xs) => { const s = [...xs].sort((a, b) => a - b); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  table.innerHTML = "<thead><tr><th>Tablet</th><th class='num'>Best project</th><th class='num'>Median project</th><th class='num'>Worst project</th><th class='num'>Moses</th><th class='num'>Moses scores</th></tr></thead>";
  const body = table.createTBody();
  for (const name of TABLETS) {
    const shares = repos.map((r) => r.tablets[name]).filter((s) => s !== null && s !== undefined);
    const row = body.insertRow();
    row.insertCell().textContent = name;
    for (const value of [Math.min(...shares), median(shares), Math.max(...shares)]) {
      const cell = row.insertCell(); cell.className = "num"; cell.textContent = pct(value);
    }
    const mine = row.insertCell(); mine.className = "num"; mine.textContent = self[name] ? pct(self[name].flagged_share) : "—";
    const score = row.insertCell(); score.className = "num"; score.textContent = self[name] ? self[name].score.toFixed(1) : "—";
  }
}

// ---------- The worked example: before and after, per Tablet

function drawExample(rows) {
  const chart = document.getElementById("example-chart");
  const tip = tooltipFor(chart);
  const width = widthOf(chart), label = narrow(widthOf(chart)) ? 100 : 128, right = 92, row = 34, top = 26;
  const height = top + rows.length * row + 4;
  const x = (score) => label + (score / 100) * (width - label - right);
  const svg = el("svg", { viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": "Tablet scores before and after the two iterations: Complexity 28.2 to 34.8, Duplication 91.7 to 95.3, ErrorHandling 93.0 to 93.1, ModuleDesign 85.9 to 85.8, Clarity 86.5 to 87.5, Hygiene 70.3 to 70.2, Tests 89.0 to 89.0." });

  for (const tick of [0, 25, 50, 75, 100]) {
    el("line", { x1: x(tick), x2: x(tick), y1: top - 10, y2: height - 4, class: "grid" }, svg);
    el("text", { x: x(tick), y: top - 14, "text-anchor": "middle", class: "axis-label" }, svg).textContent = String(tick);
  }
  rows.forEach(([name, before, after], i) => {
    const y = top + i * row + row / 2;
    el("text", { x: 0, y: y + 5, class: "row-label" }, svg).textContent = name;
    if (Math.abs(after - before) > 0.3) {
      el("line", { x1: x(before), x2: x(after), y1: y, y2: y, class: "link" }, svg);
    }
    el("circle", { cx: x(before), cy: y, r: 6, class: "before" }, svg);
    const dot = el("circle", { cx: x(after), cy: y, r: 6, class: "after" }, svg);
    const change = after - before;
    const sign = change > 0 ? "+" : change < 0 ? "−" : "±";
    el("text", { x: width, y: y + 5, "text-anchor": "end", class: "row-value" }, svg)
      .textContent = `${after.toFixed(1)}  ${sign}${Math.abs(change).toFixed(1)}`;
    const hit = el("rect", { x: label, y: y - row / 2, width: width - label - right, height: row, class: "hit" }, svg);
    hit.addEventListener("pointerenter", () => tip.show(dot, `<b>${name}</b><br>${before.toFixed(1)} before, ${after.toFixed(1)} after`));
    hit.addEventListener("pointerleave", () => tip.hide());
  });
  chart.appendChild(svg);
}

// ---------- Contents: mark the section being read

function trackSections() {
  const links = new Map([...document.querySelectorAll(".contents a[href^='#']")].map((a) => [a.getAttribute("href").slice(1), a]));
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      links.forEach((a) => a.removeAttribute("aria-current"));
      links.get(entry.target.id)?.setAttribute("aria-current", "true");
    }
  }, { rootMargin: "-30% 0px -60% 0px" });
  links.forEach((_, id) => { const section = document.getElementById(id); if (section) observer.observe(section); });
}

async function main() {
  drawExample(window.EXAMPLE);
  trackSections();
  const [verdict, repos] = await Promise.all([
    load("data/self.json").catch(() => null),
    load("data/metrics.json").catch(() => null),
  ]);
  if (verdict) fillSelf(verdict, repos);
  if (repos) drawBenchmark(repos, verdict);
}

main();
