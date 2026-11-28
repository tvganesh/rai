// Responsible AI Question Builder — UI prototype.
// The page edits a small JSON "spec"; the Python server compiles it to SQL (compiler.py) and runs it.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const clone = o => JSON.parse(JSON.stringify(o));
const EMPTY = { show: [], by: [], filters: {}, conditions: [], sort: null, top: null, calc: null };

let MODEL, D, MS, VALUES, LATEST, CALCS, MAP_STATES, ASK;
let spec = clone(EMPTY);
let display = "auto";
let tab = "chart";
let chartMeasure = null;
let last = null;            // last successful result
let past = [], future = [];
let drag = null;

/* ------------------------------------------------------------------ model helpers */
const srcLabel = s => MODEL.sources[s].label.toLowerCase();
const vlabel = (dim, v) => (D[dim].value_labels || {})[v] ?? v;
const sourcesOf = s => [...new Set(s.show.map(m => MS[m].source))];
function valuesFor(dim, s = spec) {
  const used = sourcesOf(s);
  const srcs = D[dim].sources.filter(x => !used.length || used.includes(x));
  const out = [];
  for (const x of srcs) for (const v of VALUES[dim][x] || []) if (!out.includes(v)) out.push(v);
  return out;
}
const isSingle = (dim, s = spec) => !!D[dim].single_unless_by && !s.by.includes(dim);
const lower1 = t => t ? t[0].toLowerCase() + t.slice(1) : t;
const calcOf = (s = spec) => (s.calc && CALCS[s.calc.type] ? s.calc : null);
const shareDims = (s = spec) => s.by.filter(d => !D[d].not_additive);
const effectiveBy = (s = spec) => s.by.filter(d => (s.filters[d] || []).length !== 1);
/* The years a change can compare, oldest first, and the defaults (model: rules.calculations.change). */
function changeYears(s = spec) {
  const ydim = CALCS.change.dimension;
  const srcs = sourcesOf(s).length ? sourcesOf(s) : D[ydim].sources;
  const sets = srcs.map(x => new Set(VALUES[ydim][x] || []));
  const years = [...sets[0]].filter(y => sets.every(st => st.has(y))).sort();
  const from = years.includes(CALCS.change.default_from) ? CALCS.change.default_from : years[0];
  return { years, from, to: years.at(-1) };
}
const calcFrom = (s = spec) => s.calc?.from || changeYears(s).from;
const calcTo = (s = spec) => s.calc?.to || changeYears(s).to;
const calcAcross = (s = spec) => (shareDims(s).includes(s.calc?.across) ? s.calc.across : shareDims(s)[0]);
/* Ratio: which number is divided by which (the same defaults as compiler.py: the first two in Show). */
const ratioOf = (s = spec) => (s.show.includes(s.calc?.of) ? s.calc.of : s.show[0]);
const ratioTo = (s = spec) => (s.show.includes(s.calc?.to) && s.calc.to !== ratioOf(s) ? s.calc.to : s.show.find(m => m !== ratioOf(s)));
const ratioPct = (s = spec) => s.calc?.as === "percent";
/* " (same state)": both figures of a ratio come from the same row (as compiler.ratio_row) */
const ratioRow = (s = spec) => (s.by.length && CALCS.ratio.row_template ? CALCS.ratio.row_template.replace("{by}", joinWords(s.by.map(d => D[d].by_phrase))) : "");
function ratioLabel(s = spec, row = true) {   // row = false in a title, which already says "by State"
  const a = MS[ratioOf(s)]?.label, b = MS[ratioTo(s)]?.label;
  return (ratioPct(s) ? CALCS.ratio.percent_template : CALCS.ratio.label_template).replace("{a}", a).replace("{b}", b).replace("{row}", row ? ratioRow(s) : "");
}
/* What a share is a % of: "the India total", "the total for all managements" */
const shareTotal = (s = spec) => D[calcAcross(s)]?.share_total || "the total";
/* A number's name in the current calculation: "Change in …", "Share of …", the ratio, or its own label. */
function mLabel(m, s = spec) {
  const c = calcOf(s);
  if (c?.type === "change") return `Change in ${lower1(MS[m].label)}`;
  if (c?.type === "share") return CALCS.share.label_template.replace("{label}", MS[m].label).replace("{total}", shareTotal(s));
  if (c?.type === "ratio" && m === ratioOf(s) && s.show.length > 1) return ratioLabel(s);
  return MS[m].label;
}
/* Unit of a condition on m: what the calculated column is measured in. */
function condUnit(m, s = spec) {
  const c = calcOf(s);
  if (c?.type === "change") { const u = CALCS.change.change[MS[m].format].unit; return u === "points" ? " points" : u; }
  if (c?.type === "share") return "%";
  if (c?.type === "ratio" && m === ratioOf(s)) return ratioPct(s) ? "%" : "";
  return MS[m].unit === "%" ? "%" : "";
}

/* Which fields can go where comes from the server (compiler.availability), so the rules live in one place.
   AVAIL[zone][fieldId] is null when allowed, otherwise the reason it isn't. */
let AVAIL = null;
const avail = (zone, id) => (AVAIL ? (AVAIL[zone] || {})[id] ?? null : null);
const withShow = (s, m) => { s = clone(s); if (!s.show.includes(m)) s.show.push(m); return s; };
const withBy = (s, d) => { s = clone(s); if (!s.by.includes(d)) s.by.push(d); return s; };
const withFilter = (s, d) => { s = clone(s); if (!s.filters[d]) s.filters[d] = []; return s; };
function removeFrom(s, zone, id) {
  s = clone(s);
  if (zone === "show") {
    s.show = s.show.filter(m => m !== id);
    s.conditions = s.conditions.filter(c => c.measure !== id);
    if (s.calc?.type === "ratio") {
      if (s.show.length < 2) s.calc = null;
      else { if (s.calc.of === id) delete s.calc.of; if (s.calc.to === id) delete s.calc.to; }
    }
  } else if (zone === "by") {
    s.by = s.by.filter(d => d !== id);
    if (s.calc?.across === id) delete s.calc.across;
  } else if (zone === "for") {
    if (id.startsWith("cond:")) s.conditions.splice(+id.slice(5), 1);
    else delete s.filters[id];
  }
  if (s.sort && !s.show.includes(s.sort.field) && !s.by.includes(s.sort.field)) s.sort = null;
  return s;
}
function canDrop(dr, zone) {
  if (!dr || dr.from === zone) return false;
  const base = dr.from ? removeFrom(spec, dr.from, dr.id) : spec;
  if (zone === "show") return dr.kind === "measure" && !base.show.includes(dr.id) && avail("show", dr.id) === null;
  if (zone === "by") return dr.kind === "dim" && !base.by.includes(dr.id) && avail("by", dr.id) === null;
  if (zone === "for") {
    if (dr.kind === "dim") return !(dr.id in base.filters) && avail("for", dr.id) === null;
    return avail("for", dr.id) === null;
  }
  return false;
}
function fieldState(kind, id) {
  if (kind === "measure") {
    if (spec.show.includes(id)) return { ok: true, used: "in Show" };
    const r = avail("show", id);
    return { ok: !r, reason: r };
  }
  const used = spec.by.includes(id) ? "in by" : id in spec.filters ? "filter" : "";
  const rBy = spec.by.includes(id) ? null : avail("by", id), rF = avail("for", id);
  return { ok: !rBy || !rF, reason: rBy && rF ? rBy : null, used };
}

/* ------------------------------------------------------------------ state changes */
function setSpec(next, { record = true } = {}) {
  if (record) { past.push(clone(spec)); if (past.length > 100) past.shift(); future = []; }
  spec = next;
  writeHash();
  render();
  scheduleRun();
}
function undo() { if (!past.length) return; future.push(clone(spec)); spec = past.pop(); writeHash(); render(); scheduleRun(); }
function redo() { if (!future.length) return; past.push(clone(spec)); spec = future.pop(); writeHash(); render(); scheduleRun(); }

function writeHash() {
  const payload = { ...spec, display };
  const h = spec.show.length || spec.by.length || Object.keys(spec.filters).length ? "#q=" + encodeURIComponent(JSON.stringify(payload)) : "";
  history.replaceState(null, "", location.pathname + h);
}
function readHash() {
  const m = location.hash.match(/^#q=(.*)$/);
  if (!m) return;
  try {
    const p = JSON.parse(decodeURIComponent(m[1]));
    spec = { ...clone(EMPTY), ...p };
    delete spec.display;
    display = p.display || "auto";
  } catch { /* ignore a broken link */ }
}

/* Apply an add from a drop or click. */
function addTo(zone, kind, id, from = null) {
  let base = from ? removeFrom(spec, from, id) : clone(spec);
  if (zone === "show") base = withShow(base, id);
  else if (zone === "by") base = withBy(base, id);
  else if (zone === "for") {
    if (kind === "dim") base = withFilter(base, id);
    else { base = withShow(base, id); base.conditions.push({ measure: id, op: ">", value: "" }); }
  }
  setSpec(base);
  if (zone === "for") {
    requestAnimationFrame(() => {
      // a category already in 'by' keeps its chip there; pick its values from that chip
      const chip = kind === "dim" ? ($(`#zone-for .chip[data-id="${id}"]`) || $(`#zone-by .chip[data-id="${id}"]`)) : $$("#zone-for .chip[data-cond]").pop();
      if (chip) kind === "dim" ? openValues(id, chip) : openCondition(+chip.dataset.cond, chip);
    });
  }
}
function clickField(kind, id) {
  if (kind === "measure") { if (!spec.show.includes(id) && avail("show", id) === null) addTo("show", kind, id); return; }
  if (!spec.by.includes(id) && avail("by", id) === null) addTo("by", kind, id);
  else if (!(id in spec.filters) && avail("for", id) === null) addTo("for", kind, id);
}

/* ------------------------------------------------------------------ library */
/* Library groups the person folded away (kept for this browser only). */
const LIB_CLOSED = new Set((() => { try { return JSON.parse(localStorage.getItem("libClosed") || "[]"); } catch { return []; } })());
document.addEventListener("toggle", e => {
  const g = e.target.closest?.(".lib-group");
  if (!g || $("#fieldSearch").value.trim()) return;
  if (g.open) LIB_CLOSED.delete(g.dataset.group); else LIB_CLOSED.add(g.dataset.group);
  try { localStorage.setItem("libClosed", JSON.stringify([...LIB_CLOSED])); } catch { /* private window */ }
}, true);
function renderLibrary() {
  const q = $("#fieldSearch").value.trim().toLowerCase();
  const match = o => !q || o.label.toLowerCase().includes(q) || (o.description || "").toLowerCase().includes(q);
  const field = (kind, id, o, src) => {
    if (!match(o)) return "";
    const st = fieldState(kind, id);
    const tip = (o.description || "") + (st.reason ? `\n\nCan't add now: ${st.reason}` : "");
    const srcs = o.sources || [o.source];
    const sc = srcs.includes("plfs") && srcs.includes("udise") ? "both" : srcs[0];
    return `<button type="button" class="field ${kind === "measure" ? "measure" : "dim"} s-${sc} ${st.ok ? "" : "off"} ${st.used ? "inuse" : ""}"
      draggable="${st.ok}" data-kind="${kind}" data-id="${id}" title="${esc(tip)}" aria-disabled="${!st.ok}">
      <span class="glyph" aria-hidden="true">${kind === "measure" ? "#" : "≡"}</span>
      <span class="flabel">${esc(o.label)}</span>${st.used ? `<span class="used">${st.used}</span>` : ""}</button>`;
  };
  const group = (title, dot, items) => {
    const html = items.join(""), n = items.filter(Boolean).length;
    const open = q || !LIB_CLOSED.has(title);   // a search opens every group
    return html ? `<details class="lib-group" data-group="${esc(title)}" ${open ? "open" : ""}><summary><h3><span class="sdot ${dot}"></span>${title}<span class="lib-n">${n}</span></h3></summary><div class="lib-list">${html}</div></details>` : "";
  };
  const measures = src => Object.entries(MS).filter(([, m]) => m.source === src).map(([id, m]) => field("measure", id, m));
  const dims = pred => Object.entries(D).filter(([, d]) => pred(d.sources)).map(([id, d]) => field("dim", id, d));
  const both = s => s.includes("plfs") && s.includes("udise");
  $("#library").innerHTML =
    group("Labour market numbers", "plfs", measures("plfs")) +
    group("School numbers", "udise", measures("udise")) +
    group("Categories in both", "both", dims(both)) +
    group("Labour market categories", "plfs", dims(s => !both(s) && s.includes("plfs"))) +
    group("School categories", "udise", dims(s => !both(s) && s.includes("udise")));
}

/* ------------------------------------------------------------------ zones */
function filterText(dim) {
  const vals = spec.filters[dim] || [];
  if (!vals.length) {
    if (spec.by.includes(dim)) return `${D[dim].label}: all`;
    return `${D[dim].label}: choose…`;
  }
  const first = vlabel(dim, vals[0]);
  return `${D[dim].label}: ${first}${vals.length > 1 ? ` +${vals.length - 1}` : ""}`;
}
let OPS = {};   // condition words, from semantic_model.json (rules.condition_ops)
function renderZones() {
  const chip = (cls, id, label, opts = {}) => `<span class="chip ${cls}" draggable="${opts.drag !== false}" data-id="${esc(id)}" data-zone="${opts.zone}" data-kind="${opts.kind}"
      ${opts.cond != null ? `data-cond="${opts.cond}"` : ""} title="${esc(opts.title || "")}">
      ${opts.src ? `<span class="src ${opts.src}" aria-hidden="true"></span>` : ""}
      <span class="clabel" tabindex="0" role="button">${esc(label)}</span>
      <button type="button" class="x" aria-label="Remove ${esc(label)}">×</button></span>`;
  const add = zone => `<button type="button" class="add-btn" data-add="${zone}">+ Add</button>`;
  const ph = t => `<span class="placeholder">${t}</span>`;

  $("#zone-show").innerHTML = (spec.show.length
    ? spec.show.map(m => chip("measure", m, MS[m].label, { zone: "show", kind: "measure", src: MS[m].source, title: MS[m].description })).join("")
    : ph("Drag a number here, such as Unemployment rate")) + add("show");

  $("#zone-by").innerHTML = (spec.by.length
    ? spec.by.map(d => {
        const n = (spec.filters[d] || []).length;
        return chip("dim", d, D[d].label + (n ? ` (${n} picked)` : ""), { zone: "by", kind: "dim", title: "Click to choose which values to include" });
      }).join("")
    : ph("Drag a category to split the results, such as State or Year")) + add("by");

  const filterDims = Object.keys(spec.filters).filter(d => !spec.by.includes(d));
  const conds = spec.conditions.map((c, i) => chip("filter" + (c.value === "" ? " empty" : ""), `cond:${i}`,
    `${mLabel(c.measure)} ${OPS[c.op]} ${c.value === "" ? "…" : c.value}${c.value !== "" ? condUnit(c.measure) : ""}`,
    { zone: "for", kind: "cond", cond: i, drag: false }));
  $("#zone-for").innerHTML = (filterDims.length || conds.length
    ? filterDims.map(d => chip("filter" + ((spec.filters[d] || []).length ? "" : " empty"), d, filterText(d), { zone: "for", kind: "dim", title: D[d].description })).join("") + conds.join("")
    : ph("Drag a category to narrow down, or a number to set a condition")) + add("for");
}

function renderControls() {
  const opts = [`<option value="">Automatic</option>`]
    .concat(spec.show.map(m => `<option value="${m}">${esc(mLabel(m))}</option>`))
    .concat(spec.by.map(d => `<option value="${d}">${esc(D[d].label)}</option>`));
  $("#sortField").innerHTML = opts.join("");
  $("#sortField").value = spec.sort?.field || "";
  const isMeasure = spec.sort && MS[spec.sort.field];
  $("#sortDir").hidden = !spec.sort;
  if (spec.sort) $("#sortDir").textContent = isMeasure ? (spec.sort.dir === "desc" ? "Highest first ↓" : "Lowest first ↑") : (spec.sort.dir === "desc" ? "Z → A" : "A → Z");
  $("#topN").value = spec.top || "";

  renderCalc();
  const dims = spec.by;
  const eff = effectiveBy();
  const types = [
    ["auto", "Auto", true],
    ["bar", "Bar", dims.length >= 1],
    ["line", "Line", dims.includes("year")],
    ["scatter", "Scatter", spec.show.length >= 2 && dims.length >= 1],
    ["map", "Map", mapPossible(eff)],
  ];
  if (!types.find(t => t[0] === display)?.[2]) display = "auto";
  $("#display").innerHTML = types.map(([id, label, ok]) =>
    `<button type="button" data-display="${id}" aria-pressed="${display === id}" ${ok ? "" : "disabled"}
      ${id === "map" && !ok ? `title="${esc(`Put State or Region in 'by' to show a map. One more category with up to ${MAX_MAPS()} values (such as Sex) gives one map per value.`)}"` : ""}>${label}</button>`).join("");

  $("#undoBtn").disabled = !past.length;
  $("#redoBtn").disabled = !future.length;
  $("#examples").hidden = spec.show.length > 0;
  $("#savedSection").hidden = spec.show.length > 0 || !SAVED.length;
  $("#saveBtn").disabled = !spec.show.length;
}

/* The Calculate control: none, change between two years, or share of a total. Which ones can be switched on
   comes from the server (AVAIL.calc), like the fields. */
function renderCalc() {
  const c = calcOf();
  const why = AVAIL?.calc || {};
  $("#calcType").innerHTML = `<option value="">None</option>` + Object.entries(CALCS).map(([k, cfg]) => {
    const r = c?.type === k ? null : why[k];
    return `<option value="${k}" ${c?.type === k ? "selected" : ""} ${r ? "disabled" : ""} title="${esc(r ? `Can't use now: ${r}` : cfg.description)}">${esc(cfg.label)}</option>`;
  }).join("");
  $("#calcType").title = c ? CALCS[c.type].description : "Compare two years, show each row as a share of a total, or divide one number by another.";
  const opts = $("#calcOpts"), note = $("#calcWhy");
  note.hidden = true;
  if (c?.type === "change") {
    const { years } = changeYears();
    const sel = (id, v) => `<select id="${id}">${years.map(y => `<option ${y === v ? "selected" : ""}>${y}</option>`).join("")}</select>`;
    opts.innerHTML = `<label class="ctl">from ${sel("calcFrom", calcFrom())}</label><label class="ctl">to ${sel("calcTo", calcTo())}</label>`;
  } else if (c?.type === "share") {
    const ok = shareDims();
    if (ok.length > 1) opts.innerHTML = `<label class="ctl">across <select id="calcAcross">${ok.map(d => `<option value="${d}" ${d === calcAcross() ? "selected" : ""}>${esc(D[d].label)}</option>`).join("")}</select></label>`;
    else if (ok.length) opts.innerHTML = `<span class="ctl">across ${esc(D[ok[0]].label)}</span>`;
    else { opts.innerHTML = ""; note.hidden = false; note.textContent = "Add a category to “by” to share the total across."; }
  } else if (c?.type === "ratio") {
    const pick = (id, v) => `<select id="${id}">${spec.show.map(m => `<option value="${m}" ${m === v ? "selected" : ""}>${esc(MS[m].label)}</option>`).join("")}</select>`;
    opts.innerHTML = `<label class="ctl">${pick("ratioOf", ratioOf())}</label><span class="ctl" aria-hidden="true">÷</span>` +
      `<label class="ctl"><span class="sr-only">divided by</span>${pick("ratioTo", ratioTo())}</label>` +
      `<label class="ctl"><select id="ratioAs"><option value="ratio">as a ratio</option><option value="percent" ${ratioPct() ? "selected" : ""}>as a %</option></select></label>`;
  } else opts.innerHTML = "";
}

/* ------------------------------------------------------------------ natural-language question */
const joinWords = (a, w = "and") => a.length <= 1 ? (a[0] || "") : a.slice(0, -1).join(", ") + ` ${w} ` + a.at(-1);
const plural = w => /(s|x|sh|ch)$/.test(w) ? w + "es" : w + "s";
function describe(s) {
  if (!s.show.length && !s.by.length && !Object.keys(s.filters).length) return null;
  const T = [];
  const t = (text, cls = "", tip = "") => T.push({ text, cls, tip });
  const ph = (d, v) => (D[d].phrases || {})[v] ?? vlabel(d, v);
  const src = sourcesOf(s);
  const cross = src.length > 1;
  const by = [...s.by];
  for (const [d, v] of Object.entries(s.filters)) if (D[d].single_unless_by && v.length > 1 && !by.includes(d)) by.push(d);
  for (const d of [...by]) if ((s.filters[d] || []).length === 1) by.splice(by.indexOf(d), 1);
  const cl = calcOf(s);
  // a share's 'across' category is the share itself ("each state's share"), not a breakdown or a filter
  const across = cl?.type === "share" ? calcAcross(s) : null;
  const acrossPicked = across ? (s.filters[across] || []) : [];
  if (across && by.includes(across)) by.splice(by.indexOf(across), 1);
  const short = (d, v) => String(vlabel(d, v)).replace(/\s*\(.*\)$/, "");
  const f = d => (d === across || by.includes(d) ? [] : (s.filters[d] || []));
  const mPhrase = m => MS[m].phrase || MS[m].label.toLowerCase();

  const plfsQualifier = () => {
    const sex = f("sex");
    t(" among ");
    if (sex.length === 1) t(ph("sex", sex[0]), "q-f"); else t("people");
    if (!by.includes("age_group")) {
      const a = f("age_group")[0];
      t(" ");
      if (a) t(ph("age_group", a), "q-f");
      else t(ph("age_group", D.age_group.default), "q-d", "Default age band. Drag Age group into 'for' to change it.");
    }
    const sg = f("social_group");
    if (sg.length) { t(" from the "); t(joinWords(sg), "q-f"); t(sg.length > 1 ? " groups" : " group"); }
    const ed = f("education");
    if (ed.length === 1) { t(" "); t(ph("education", ed[0]), "q-f"); }
    else if (ed.length > 1) { t(" with education level "); t(joinWords(ed.map(v => vlabel("education", v)), "or"), "q-f"); }
  };
  const udiseQualifier = () => {
    const mg = f("management"), st = f("school_type"), lv = f("school_level");
    const adj = [];
    if (mg.length) adj.push(joinWords(mg.map(v => ph("management", v)), "or"));
    if (st.length) adj.push(joinWords(st.map(v => ph("school_type", v)), "or"));
    if (lv.length) adj.push(joinWords(lv.map(v => ph("school_level", v)), "or"));
    if (adj.length) { t(" in "); t(adj.join(" "), "q-f"); t(" schools"); }
    else if (["management", "school_type", "school_level"].some(d => by.includes(d) || d === across)) t(" across schools");
    else { t(" in "); t("all schools", "q-d", "Totals across every school management and school type. Drag those categories into 'for' to narrow down."); }
  };
  const time = so => {
    if (cl?.type === "change") { t(" change between "); t(calcFrom(s), "q-f"); t(" and "); t(calcTo(s), "q-f"); return; }
    if (by.includes("year")) return;
    const yv = f("year").filter(v => (VALUES.year[so] || []).includes(v));
    t(" in ");
    if (yv.length) t(yv[0], "q-f");
    else t(LATEST[so], "q-d", `Latest ${MODEL.sources[so].label.toLowerCase()} data. Drag Year into 'for' to pick another year.`);
  };
  const place = () => {
    const area = f("sector");
    const areaWord = area.length === 1 ? area[0].toLowerCase() : null;
    if (!by.includes("state")) {
      const sv = f("state");
      t(" in ");
      if (sv.length) {
        if (areaWord) { t(`${areaWord} areas`, "q-f"); t(" of "); }
        t(sv.length <= 3 ? joinWords(sv) : `${sv.length} selected states`, "q-f");
      } else if (f("state_status").length) {
        if (areaWord) { t(`${areaWord} areas`, "q-f"); t(" of "); }
        t(joinWords(f("state_status").map(v => ph("state_status", v))), "q-f");
        if (f("region").length) { t(" of "); t(joinWords(f("region").map(v => ph("region", v))), "q-f"); }
      } else if (f("region").length) {
        if (areaWord) { t(areaWord, "q-f"); t(" "); }
        t(joinWords(f("region").map(v => ph("region", v))), "q-f");
      } else {
        if (areaWord) { t(areaWord, "q-f"); t(" "); }
        t("India", "q-d", "All of India. Drag State or Region into 'by' or 'for' to look at parts of India.");
      }
    } else {
      if (areaWord) { t(" in "); t(`${areaWord} areas`, "q-f"); }
      const ss = f("state_status");
      if (ss.length) { t(areaWord ? " of " : " in "); t(joinWords(ss.map(v => ph("state_status", v))), "q-f"); }
    }
  };

  const poss = w => w + (/s$/.test(w) ? "'" : "'s");
  if (cl?.type === "change") t("How did ");
  else if (across) {
    t("What was ");
    const names = acrossPicked.map(v => short(across, v));
    const of = ` of ${shareTotal(s)} of `;   // say what the % is of: "each state's share of the India total of …"
    if (names.length === 1) { t(poss(names[0]), "q-b"); t(" share" + of); }
    else if (names.length && names.length <= 3) { t("the shares of "); t(joinWords(names), "q-b"); t(" in" + of.slice(3)); }
    else { t(`each ${poss(D[across].by_phrase)} share`, "q-b"); t(of); }
  } else t("What was ");
  if (!src.length) {
    t("___", "q-blank", "Drag a number into Show to complete the question");
    place();
  } else {
    src.forEach((so, i) => {
      if (i) t(", alongside ");
      let ms = s.show.filter(m => MS[m].source === so);
      const ro = cl?.type === "ratio" ? ratioOf(s) : null, rt = ro && ratioTo(s);
      // a ratio reads as one number: "the ratio of A to B" (B stays listed with its own source if that differs)
      if (ro && MS[rt].source === MS[ro].source) ms = ms.filter(m => m !== rt);
      ms.forEach((m, j) => {
        if (j) t(j === ms.length - 1 ? " and " : ", ");
        if (m === ro) t(ratioPct(s) ? `${mPhrase(ro)} as a percentage of ${mPhrase(rt)}` : `the ratio of ${mPhrase(ro)} to ${mPhrase(rt)}`, "q-m");
        else t(mPhrase(m), "q-m");
      });
      if (so === "plfs") plfsQualifier(); else udiseQualifier();
      if (!cross) place();
      time(so);
    });
    if (cross) { const n = T.length; t(","); place(); if (T.length === n + 1) T.pop(); }
  }
  if (by.length) {
    const [first, ...rest] = by;
    const picked = s.filters[first] || [];
    t(", ");
    if (picked.length && picked.length <= 3) { t("for "); t(joinWords(picked.map(v => short(first, v))), "q-b"); }
    else if (picked.length) t(`for each of ${picked.length} selected ${plural(D[first].by_phrase)}`, "q-b");
    else t(`for each ${D[first].by_phrase}`, "q-b");
    if (rest.length) {
      t(", split by ");
      rest.forEach((d, i) => {
        if (i) t(i === rest.length - 1 ? " and " : ", ");
        const n = (s.filters[d] || []).length;
        t(D[d].by_phrase + (n ? `: ${joinWords(s.filters[d].map(v => short(d, v)))}` : ""), "q-b");
      });
    }
  }
  const conds = s.conditions.filter(c => c.value !== "" && c.value != null && s.show.includes(c.measure));
  if (conds.length) {
    t(", only where ");
    conds.forEach((c, i) => {
      if (i) t(i === conds.length - 1 ? " and " : ", ");
      const u = condUnit(c.measure, s);
      const v = MS[c.measure].format === "count" && (!cl || (cl.type === "ratio" && c.measure !== ratioOf(s))) ? Number(c.value).toLocaleString("en-IN") : c.value;
      const what = cl?.type === "change" ? `the change in ${mPhrase(c.measure)}` : cl?.type === "share" ? "the share"
        : cl?.type === "ratio" && c.measure === ratioOf(s) ? (ratioPct(s) ? "the percentage" : "the ratio") : mPhrase(c.measure);
      t(`${what} is ${OPS[c.op]} ${v}${u}`, "q-f");
    });
  }
  t("?");

  // ordering and limit, in the same paragraph
  const more = [];
  const sf = s.sort?.field, dir = s.sort?.dir;
  const mshort = m => lower1(mLabel(m, s));
  if (s.top) {
    if (sf && MS[sf]) more.push(`Top ${s.top}, ${dir === "desc" ? "highest" : "lowest"} ${mshort(sf)} first.`);
    else if (sf) more.push(`First ${s.top}, sorted by ${D[sf].by_phrase}${dir === "desc" ? " (Z to A)" : ""}.`);
    else if (by.includes("year") || !s.show.length) more.push(`First ${s.top} rows.`);
    else more.push(`Top ${s.top}, highest ${mshort(s.show[0])} first.`);
  } else if (sf && MS[sf]) more.push(`Sorted from ${dir === "desc" ? "highest to lowest" : "lowest to highest"} ${mshort(sf)}.`);
  else if (sf) more.push(`Sorted by ${D[sf].by_phrase}${dir === "desc" ? " (Z to A)" : ""}.`);

  if (more.length) t(" " + more.join(" "), "q-o");
  const html = T.map(x => x.cls ? `<span class="q ${x.cls}"${x.tip ? ` title="${esc(x.tip)}"` : ""}>${esc(x.text)}</span>` : esc(x.text)).join("");
  const text = T.map(x => x.text).join("");
  return { html, text, more: "" };
}
function renderQuestion() {
  const q = describe(spec);
  const el = $("#qText");
  if (!q) {
    el.className = "q-text placeholder";
    el.textContent = "Drag fields into the slots below, or pick an example, and your question will be written out here.";
    $("#qMore").textContent = "";
    $("#qKey").hidden = true;
    return;
  }
  el.className = "q-text";
  el.innerHTML = q.html;
  $("#qMore").textContent = q.more;
  $("#qKey").hidden = false;
}

function render() {
  renderLibrary();
  renderZones();
  renderControls();
  renderQuestion();
}

/* ------------------------------------------------------------------ popovers */
let popState = null;
function closePopover() {
  const p = $("#popover");
  if (p.hidden) return;
  p.hidden = true;
  if (popState && JSON.stringify(popState.before) !== JSON.stringify(spec)) {
    past.push(popState.before); future = [];
    // a filter left empty in 'for' is removed when the picker closes
    const d = popState.dim;
    if (d && d in spec.filters && !spec.filters[d].length && !spec.by.includes(d)) { delete spec.filters[d]; writeHash(); scheduleRun(); }
  } else if (popState?.dim && !spec.by.includes(popState.dim) && spec.filters[popState.dim]?.length === 0) {
    delete spec.filters[popState.dim]; writeHash(); scheduleRun();
  }
  if (popState?.cond != null && spec.conditions[popState.cond]?.value === "") {
    spec.conditions.splice(popState.cond, 1); writeHash(); scheduleRun();
  }
  popState = null;
  render();
}
function placePopover(anchor) {
  const p = $("#popover");
  p.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = p.offsetWidth;
  let left = r.left + window.scrollX;
  left = Math.min(left, window.scrollX + document.documentElement.clientWidth - w - 12);
  p.style.left = Math.max(12, left) + "px";
  p.style.top = r.bottom + window.scrollY + 6 + "px";
}
function liveUpdate(mut) {
  const next = clone(spec);
  mut(next);
  spec = next;
  writeHash();
  renderZones(); renderControls(); renderLibrary(); renderQuestion();
  scheduleRun();
}

function openValues(dim, anchor) {
  closePopover();
  popState = { before: clone(spec), dim };
  const d = D[dim];
  const vals = valuesFor(dim);
  const single = isSingle(dim);
  const sel = new Set(spec.filters[dim] || []);
  const p = $("#popover");
  const def = dim === "year" ? `Latest (${[...new Set(sourcesOf(spec).map(s => LATEST[s]))].join(" / ") || LATEST.plfs})` :
              d.default ? `${vlabel(dim, d.default)} (default)` : null;
  const inBy = spec.by.includes(dim);
  p.innerHTML = `
    <h3>${esc(d.label)}</h3>
    <p>${esc(single ? (d.description || "") : inBy ? "Pick the values to show as rows. None picked means all." : "Pick one or more. Several values are combined into one figure.")}</p>
    ${vals.length > 8 ? `<input type="search" id="popSearch" placeholder="Search ${esc(d.label.toLowerCase())}">` : ""}
    <div class="optlist" id="optlist">
      ${single && def ? `<label><input type="radio" name="pv" value="" ${sel.size ? "" : "checked"}> ${esc(def)}</label>` : ""}
      ${vals.map(v => `<label data-v="${esc(String(v).toLowerCase())}"><input type="${single ? "radio" : "checkbox"}" name="pv" value="${esc(v)}" ${sel.has(v) ? "checked" : ""}> ${esc(vlabel(dim, v))}</label>`).join("")}
    </div>
    <div class="pop-actions">
      <div class="left">${single ? "" : `<button type="button" class="linkish" id="pvAll">All</button><button type="button" class="linkish" id="pvNone">None</button>`}
        ${dim in spec.filters && !inBy ? `<button type="button" class="linkish" id="pvRemove">Remove filter</button>` : ""}</div>
      <button type="button" class="btn small" id="pvDone">Done</button>
    </div>`;
  placePopover(anchor);
  const apply = () => {
    const picked = $$("#optlist input:checked", p).map(i => i.value).filter(Boolean);
    liveUpdate(s => { s.filters[dim] = picked; if (!picked.length && inBy) delete s.filters[dim]; });
  };
  $$("#optlist input", p).forEach(i => i.addEventListener("change", apply));
  $("#popSearch", p)?.addEventListener("input", e => {
    const q = e.target.value.toLowerCase();
    $$("#optlist label[data-v]", p).forEach(l => { l.hidden = !l.dataset.v.includes(q); });
  });
  $("#pvAll", p)?.addEventListener("click", () => { $$("#optlist input", p).forEach(i => { if (!i.closest("label").hidden) i.checked = true; }); apply(); });
  $("#pvNone", p)?.addEventListener("click", () => { $$("#optlist input", p).forEach(i => (i.checked = false)); apply(); });
  $("#pvRemove", p)?.addEventListener("click", () => { liveUpdate(s => delete s.filters[dim]); closePopover(); });
  $("#pvDone", p).addEventListener("click", closePopover);
  ($("#popSearch", p) || $("#optlist input", p))?.focus();
}

/* Accepts "10", "10%", ">10", ">= 10 %", "more than 10", "1,00,000". Returns {op, value} or null. */
function parseCondition(txt) {
  const t = String(txt).trim().toLowerCase().replace(/[,%\s]+/g, " ").trim();
  if (!t) return { op: null, value: "" };
  const words = [["greater than or equal to", ">="], ["more than or equal to", ">="], ["at least", ">="], ["≥", ">="], [">=", ">="],
    ["less than or equal to", "<="], ["at most", "<="], ["≤", "<="], ["<=", "<="], ["more than", ">"], ["greater than", ">"],
    ["over", ">"], ["above", ">"], [">", ">"], ["less than", "<"], ["under", "<"], ["below", "<"], ["<", "<"], ["equal to", "="], ["==", "="], ["=", "="]];
  let op = null, rest = t;
  for (const [w, o] of words) if (rest.startsWith(w)) { op = o; rest = rest.slice(w.length).trim(); break; }
  rest = rest.replace(/ /g, "");
  if (!/^-?\d*\.?\d+$/.test(rest)) return null;
  return { op, value: Number(rest) };
}
function openCondition(i, anchor) {
  closePopover();
  popState = { before: clone(spec), cond: i };
  const c = spec.conditions[i];
  const p = $("#popover");
  p.innerHTML = `
    <h3>Condition</h3>
    <p>Keep only rows where the ${calcOf() ? `${CALCS[calcOf().type].label.toLowerCase()} matches` : "number matches"}.</p>
    <select id="cMeasure">${spec.show.map(m => `<option value="${m}" ${m === c.measure ? "selected" : ""}>${esc(mLabel(m))}</option>`).join("")}</select>
    <div class="cond-row">
      <select id="cOp">${Object.entries(OPS).map(([k, l]) => `<option value="${k}" ${k === c.op ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input type="text" inputmode="decimal" id="cVal" value="${esc(c.value)}" placeholder="e.g. 10" autocomplete="off">
    </div>
    <p id="cUnit"></p>
    ${spec.by.length ? "" : `<p class="pop-tip" id="cTip">Tip: with nothing in <b>by</b> there is one row (all of India), so a condition can only keep or hide it.
      ${["state", "year", "sector"].filter(d => avail("by", d) === null).map(d => `<button type="button" class="linkish" data-addby="${d}">Add ${esc(D[d].label)} to “by”</button>`).join(" · ")}</p>`}
    <div class="pop-actions"><div class="left"><button type="button" class="linkish" id="cRemove">Remove condition</button></div>
      <button type="button" class="btn small" id="cDone">Done</button></div>`;
  placePopover(anchor);
  const unit = (msg) => {
    const m = $("#cMeasure", p).value, u = MS[m].unit, cl = calcOf();
    const el = $("#cUnit", p);
    el.classList.toggle("bad", !!msg);
    let text = u === "%" ? "Unit: %. Type 10 for 10%." : `Unit: ${u}.`;
    if (cl?.type === "change") {
      const ch = CALCS.change.change[MS[m].format];
      text = ch.unit === "points" ? "Unit: percentage points. Type 2 for a rise of more than 2 points, or -2 with “less than” for a fall."
        : ch.unit === "%" ? "Unit: % change. Type 10 for a rise of more than 10%." : `Unit: change in ${u}.`;
    } else if (cl?.type === "share") text = "Unit: % of the total. Type 20 for 20%.";
    el.textContent = msg || text;
  };
  unit();
  const apply = () => {
    const parsed = parseCondition($("#cVal", p).value);
    if (!parsed) { unit("Type a number, like 10 or >10%."); return; }
    if (parsed.op) $("#cOp", p).value = parsed.op;
    liveUpdate(s => { s.conditions[i] = { measure: $("#cMeasure", p).value, op: $("#cOp", p).value, value: parsed.value }; });
    unit();
  };
  $$("[data-addby]", p).forEach(b => b.addEventListener("click", () => {
    const d = b.dataset.addby;
    liveUpdate(s => { if (!s.by.includes(d)) s.by.push(d); });
    $("#cTip", p).hidden = true;
  }));
  ["#cMeasure", "#cOp"].forEach(s => $(s, p).addEventListener("change", apply));
  $("#cVal", p).addEventListener("input", apply);
  $("#cVal", p).addEventListener("keydown", e => { if (e.key === "Enter") closePopover(); });
  $("#cRemove", p).addEventListener("click", () => { liveUpdate(s => s.conditions.splice(i, 1)); popState.cond = null; closePopover(); });
  $("#cDone", p).addEventListener("click", closePopover);
  $("#cVal", p).focus();
}

function openAddMenu(zone, anchor) {
  closePopover();
  popState = { before: clone(spec) };
  const items = [];
  const consider = (kind, id, o) => { if (canDrop({ kind, id, from: null }, zone)) items.push({ kind, id, label: o.label }); };
  if (zone !== "by") Object.entries(MS).forEach(([id, m]) => consider("measure", id, m));
  if (zone !== "show") Object.entries(D).forEach(([id, d]) => consider("dim", id, d));
  const p = $("#popover");
  p.innerHTML = `<h3>Add to ${zone === "for" ? "filters" : zone === "by" ? "“by”" : "Show"}</h3>
    ${items.length ? `<div class="optlist">${items.map(it => `<label><button type="button" class="linkish" data-k="${it.kind}" data-i="${it.id}">${it.kind === "measure" ? "#" : "≡"} ${esc(it.label)}</button></label>`).join("")}</div>`
      : `<p>Nothing else can be added here with the current question.</p>`}
    <div class="pop-actions"><span></span><button type="button" class="btn small ghost" id="addClose">Close</button></div>`;
  placePopover(anchor);
  $$(".optlist button", p).forEach(b => b.addEventListener("click", () => { popState = null; p.hidden = true; addTo(zone, b.dataset.k, b.dataset.i); }));
  $("#addClose", p).addEventListener("click", closePopover);
  $(".optlist button", p)?.focus();
}

/* ------------------------------------------------------------------ running queries */
let timer = null, seq = 0;
function scheduleRun() { clearTimeout(timer); timer = setTimeout(run, 120); }
async function run() {
  const my = ++seq;
  const body = $(".res-body");
  const noNumber = !spec.show.length;
  if (noNumber) {
    last = null;
    showEmpty("Your results will appear here", "Drag a number into <b>Show</b> to begin, or pick an example above.");
    $("#resTitle").textContent = "No question yet";
    $("#resNotes").innerHTML = ""; $("#resMeta").textContent = "";
  } else body.classList.add("loading");
  const payload = clone(spec);
  payload.conditions = payload.conditions.filter(c => c.value !== "" && c.value != null);
  try {
    const res = await fetch("/api/query", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const out = await res.json();
    if (my !== seq) return;
    body.classList.remove("loading");
    if (out.available) { AVAIL = out.available; renderLibrary(); }
    if (noNumber) { sqlMessage = "Drag a number into Show and the SQL will be built here."; updateSql(); return; }
    if (!res.ok) {
      last = null; sqlMessage = out.error; updateSql();
      showEmpty(out.kind === "spec" ? "This question can't be answered yet" : "Something went wrong", esc(out.error), true);
      return;
    }
    last = out; sqlMessage = null;
    renderResult();
  } catch (e) {
    if (my !== seq) return;
    body.classList.remove("loading");
    showEmpty("Can't reach the local server", "Start it with <code>.venv/bin/python query_builder/server.py</code> and reload.", true);
  }
}
function showEmpty(title, text, error = false) {
  $$(".pane").forEach(p => (p.hidden = true));
  const e = $("#empty");
  e.hidden = false;
  e.className = "empty" + (error ? " error" : "");
  const art = error ? "" : `<svg class="empty-art" viewBox="0 0 120 72" aria-hidden="true"><rect x="8" y="40" width="14" height="24" rx="3"/><rect x="30" y="26" width="14" height="38" rx="3"/><rect x="52" y="34" width="14" height="30" rx="3"/><rect x="74" y="14" width="14" height="50" rx="3"/><rect x="96" y="22" width="14" height="42" rx="3"/><path d="M15 34 L37 20 L59 28 L81 8 L103 16" fill="none" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  e.innerHTML = `<div>${art}<span class="etitle">${title}</span>${text}</div>`;
  if (error) { $("#resNotes").innerHTML = ""; $("#resMeta").textContent = ""; }
}

/* ------------------------------------------------------------------ result rendering */
function fmt(col, v) {
  if (v == null) return "–";
  if (col.kind === "dim") return vlabel(col.id, v);
  const dec = col.decimals ?? (MODEL.rules.formats[col.format] || {}).decimals ?? 2;
  const sign = col.role === "change" && v > 0 ? "+" : "";   // a change reads as a rise or a fall
  if (dec === 0) return sign + Math.round(v).toLocaleString("en-IN");
  return sign + Number(v).toFixed(dec);
}
const unitText = col => (col.unit === "%" ? "%" : col.unit === "points" ? " points" : "");
function titleFor(out) {
  const cl = out.calc;
  const ms = cl?.type === "ratio" ? [ratioLabel(spec, false), ...spec.show.filter(m => m !== ratioOf() && m !== ratioTo()).map(m => MS[m].label)]
    : spec.show.map(m => (cl ? lower1(MS[m].label) : MS[m].label));
  const dims = out.columns.filter(c => c.kind === "dim" && (spec.filters[c.id] || []).length !== 1).map(c => c.label);
  let t = ms.length > 2 ? ms.slice(0, -1).join(", ") + " and " + ms.at(-1) : ms.join(" and ");
  if (cl?.type === "change") t = `Change in ${t}, ${cl.from} to ${cl.to}`;
  else if (cl?.type === "share") t = `Share of ${shareTotal()}: ${t}`;
  if (dims.length) t += " by " + (dims.length > 2 ? dims.slice(0, -1).join(", ") + " and " + dims.at(-1) : dims.join(" and "));
  const parts = Object.entries(spec.filters).filter(([d, v]) => v.length && (!spec.by.includes(d) || v.length === 1))
    .map(([d, v]) => v.length > 2 ? `${D[d].label}: ${v.length} picked` : v.map(x => String(vlabel(d, x)).replace(/\s*\(.*\)$/, "")).join(" + "));
  return t + (parts.length ? " · " + parts.join(" · ") : "");
}
function renderResult() {
  const out = last;
  $("#empty").hidden = true;
  $("#resTitle").textContent = titleFor(out);
  $("#resNotes").innerHTML = out.notes.map(n => `<span class="note${/different|no year|approximate|includes/.test(n) ? " warn" : ""}">${esc(n)}</span>`).join("");
  $("#resMeta").textContent = `${out.rows.length.toLocaleString()} row${out.rows.length === 1 ? "" : "s"} · ${out.elapsed_ms} ms · ` +
    out.sources.map(s => `${s.label} (${s.table})`).join(" + ");
  const q = describe(spec);
  $("#sql").innerHTML = highlightSql((q ? `-- ${q.text}\n` : "") + out.sql + ";");
  updateSql();
  renderTable(out);
  if (!out.rows.length) {
    explainEmpty();
    return;
  }
  showTab(tab);
  renderChart(out);
}
async function explainEmpty() {
  const conds = spec.conditions.filter(c => c.value !== "" && c.value != null);
  if (!conds.length) { showEmpty("No rows match", "Try loosening a filter."); return; }
  const my = seq;
  showEmpty("No rows match your condition", "Checking the values…");
  try {
    const res = await fetch("/api/query", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...clone(spec), conditions: [], top: null }) });
    const out = await res.json();
    if (my !== seq || !res.ok) return;
    const c = conds[0];
    const idx = out.columns.findIndex(col => col.id === c.measure);
    const col = out.columns[idx];
    const unit = col.unit === "%" ? "%" : "";
    const vals = out.rows.map(r => r[idx]).filter(v => v != null);
    const rule = `${OPS[c.op]} ${c.value}${unit}`;
    let msg;
    if (out.rows.length === 1 && !spec.by.length) {
      msg = `${esc(MS[c.measure].label)} for all of India is <b>${esc(fmt(col, vals[0]))}${unit}</b>, which isn't ${esc(rule)}.<br>Add <b>State</b> (or another category) to <b>by</b> to see which ones are ${esc(rule)}.`;
    } else if (vals.length) {
      msg = `None of the ${out.rows.length} rows has ${esc(MS[c.measure].label.toLowerCase())} ${esc(rule)}. The values run from <b>${esc(fmt(col, Math.min(...vals)))}${unit}</b> to <b>${esc(fmt(col, Math.max(...vals)))}${unit}</b>.`;
    } else msg = "Try loosening a filter or condition.";
    showEmpty("No rows match your condition", `<span class="empty-msg">${msg}</span>`);
  } catch { /* keep the generic message */ }
}
function showTab(t) {
  tab = t;
  $$(".tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === t));
  $$(".pane").forEach(p => (p.hidden = p.dataset.pane !== t));
  if (last && !last.rows.length) $$(".pane").forEach(p => (p.hidden = true));
  if (t === "chart" && last) renderChart(last);
}
const FUNNEL = `<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M2 3h12l-4.6 5.4V13l-2.8 1.2V8.4z" fill="currentColor"/></svg>`;
function renderTable(out) {
  // a calculated question sorts on its calculated column (whose id is the number's id)
  const head = out.columns.map(c => {
    const key = c.measure || c.id;
    const sorted = spec.sort?.field === c.id;
    // a category column gets a filter button: it opens the same picker as the chip in 'by', so the filter is
    // part of the question (SQL, chart, map, sentence, saved questions and links all follow it)
    const n = c.kind === "dim" ? (spec.filters[c.id] || []).length : 0;
    const filter = c.kind === "dim" && spec.by.includes(c.id)
      ? `<button type="button" class="th-filter${n ? " on" : ""}" data-filter="${esc(c.id)}" aria-label="Filter ${esc(c.label)}${n ? ` (${n} picked)` : ""}"
          title="${esc(n ? `Showing ${n} of ${valuesFor(c.id).length} ${D[c.id].label.toLowerCase()} values. Click to change` : `Show only some ${D[c.id].label.toLowerCase()} values`)}">${FUNNEL}${n ? `<span>${n}</span>` : ""}</button>` : "";
    return `<th class="${c.kind === "measure" ? "num" : ""}" data-col="${key}" title="Sort by ${esc(c.measure && c.id !== key ? mLabel(key) : c.label)}">${esc(c.label)}${sorted ? (spec.sort.dir === "desc" ? " ↓" : " ↑") : ""}${filter}</th>`;
  }).join("");
  const body = out.rows.map(r => "<tr>" + r.map((v, i) => {
    const c = out.columns[i];
    return `<td class="${c.kind === "measure" ? "num" : ""} ${v == null ? "null" : ""}">${esc(fmt(c, v))}</td>`;
  }).join("") + "</tr>").join("");
  $("#table").innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
/* The numbers a chart is about: the calculated column of a calculation (change, share), not the values
   it was worked out from (which stay in the table and can still be picked under "Chart"). */
const primaryOf = out => out.columns.filter(c => c.kind === "measure" && c.role !== "value" && c.role !== "from" && c.role !== "to");
/* Maps: State or Region splits the rows, plus at most one other category with a few values, which gives one
   map per value (side by side, on one colour scale). */
const MAX_MAPS = () => MODEL.map?.max_maps || 6;
function valuesCount(d, s = spec) {
  if ((s.filters[d] || []).length) return s.filters[d].length;
  const srcs = sourcesOf(s).length ? sourcesOf(s) : D[d].sources;
  return new Set(srcs.flatMap(x => VALUES[d][x] || [])).size;
}
function mapPossible(eff) {
  if (!MODEL.map) return false;
  const geos = eff.filter(d => MODEL.map.dims.includes(d)), other = eff.filter(d => !MODEL.map.dims.includes(d));
  return geos.length === 1 && other.length <= 1 && (!other.length || valuesCount(other[0]) <= MAX_MAPS());
}
function mapLayout(out) {
  if (!MODEL.map) return null;
  const dims = out.columns.filter(c => c.kind === "dim");
  const distinct = c => new Set(out.rows.map(r => r[out.columns.indexOf(c)])).size;
  const varying = dims.filter(c => distinct(c) > 1);
  const cand = varying.length ? varying : dims;
  const geos = cand.filter(c => MODEL.map.dims.includes(c.id)), other = cand.filter(c => !MODEL.map.dims.includes(c.id));
  if (geos.length !== 1 || other.length > 1) return null;
  if (other.length && distinct(other[0]) > MAX_MAPS()) return null;
  return { geo: geos[0], facet: other[0] || null };
}
function chartKind(out) {
  const dims = out.columns.filter(c => c.kind === "dim").map(c => c.id);
  const nm = primaryOf(out).length;
  if (!dims.length) return "kpi";
  if (display === "map" && mapLayout(out)) return "map";
  if (display === "line" && dims.includes("year")) return "line";
  if (display === "scatter" && nm >= 2) return "scatter";
  if (display === "bar") return "bar";
  if (dims.includes("year")) return "line";
  return "bar";   // a scatter only when picked: it compares two numbers, which most questions don't ask
}
/* Straight-line (least-squares) fit through [x, y] points: slope b, intercept a, R², and the x range. */
function fitLine(pts) {
  pts = pts.filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
  const n = pts.length;
  if (n < 3) return null;
  const mx = pts.reduce((t, p) => t + p[0], 0) / n, my = pts.reduce((t, p) => t + p[1], 0) / n;
  let sxx = 0, sxy = 0, syy = 0;
  for (const [x, y] of pts) { sxx += (x - mx) ** 2; sxy += (x - mx) * (y - my); syy += (y - my) ** 2; }
  if (!sxx) return null;
  const b = sxy / sxx, xs = pts.map(p => p[0]);
  return { a: my - b * mx, b, r2: syy ? (sxy * sxy) / (sxx * syy) : 0, n, x0: Math.min(...xs), x1: Math.max(...xs) };
}
const fitWord = r2 => (r2 < 0.1 ? "almost no straight-line pattern" : r2 < 0.3 ? "a weak fit" : r2 < 0.6 ? "a moderate fit" : "a strong fit");
/* Counts the way they are read in India: 5.32 Cr, 42.1 L, 9,870 (the table uses the same grouping). */
function indianShort(v) {
  const a = Math.abs(v);
  if (a >= 1e7) return `${+(v / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${+(v / 1e5).toFixed(1)} L`;
  return Math.round(v).toLocaleString("en-IN");
}
const INDIAN_AXIS = "abs(datum.value) >= 1e7 ? format(datum.value / 1e7, '.3~') + ' Cr' : abs(datum.value) >= 1e5 ? format(datum.value / 1e5, '.3~') + ' L' : format(datum.value, ',')";
const YEAR_AXIS = "datum.value + '-' + slice('0' + ((datum.value + 1) % 100), -2)";   // 2011 -> "2011-12"
/* How much a number moves, in its own unit: "0.42 points", "3.1 L", "1.20" */
const plainName = c => MS[c.measure || c.id]?.label || c.label;   // "Worker population ratio", without "(%)"
const amountOf = (m, v) => (m.format === "count" ? indianShort(Math.abs(v)) : `${Math.abs(v).toFixed(2)}${m.format === "pct" ? " points" : ""}`);
let trendPref = null;   // the Trend line box: null = automatic (scatter, or a line chart with one line)

function renderChart(out) {
  const el = $("#chart");
  if (!out || !out.rows.length || tab !== "chart") return;
  const cols = out.columns;
  const dims = cols.filter(c => c.kind === "dim");
  const meas = cols.filter(c => c.kind === "measure");
  const primary = primaryOf(out);
  const kind = chartKind(out);
  $("#chartNote").hidden = true;
  $("#trendWrap").hidden = true;
  $("#pngBtn").hidden = kind === "kpi";

  // which measure to chart when there are several (bar/line/map); a calculation starts on its calculated column
  const wrap = $("#chartMeasureWrap");
  $("#barColourWrap").hidden = true;
  if (meas.length > 1 && (kind === "bar" || kind === "line" || kind === "map")) {
    if (!meas.find(m => m.id === chartMeasure)) chartMeasure = primary[0].id;
    $("#chartMeasure").innerHTML = meas.map(m => `<option value="${m.id}" ${m.id === chartMeasure ? "selected" : ""}>${esc(m.label)}</option>`).join("");
    wrap.hidden = false;
  } else { wrap.hidden = true; chartMeasure = primary[0]?.id; }

  if (kind === "kpi") {
    el.innerHTML = `<div class="kpis">${meas.map(m => `<div class="kpi${m.role === "change" ? " change" : ""}"><span>${esc(m.label)}</span><b>${esc(fmt(m, out.rows[0][cols.indexOf(m)]))}</b><small>${esc(m.unit === "%" ? "%" : m.unit)}</small></div>`).join("")}</div>`;
    return;
  }
  // rows -> objects with display labels for categories
  const values = out.rows.map(r => {
    const o = {};
    cols.forEach((c, i) => {
      o[c.id] = c.kind === "dim" ? vlabel(c.id, r[i]) : r[i];
      if (c.kind === "measure") {   // text for tooltips and bar labels: 5,32,19,990 and 5.32 Cr, not 53,219,990 and 53M
        o[c.id + "__txt"] = r[i] == null ? "–" : fmt(c, r[i]) + unitText(c);
        o[c.id + "__lbl"] = r[i] == null ? "" : c.format === "count" && c.role !== "change" ? indianShort(r[i]) : fmt(c, r[i]);
      }
    });
    return o;
  });
  const varying = dims.filter(d => new Set(values.map(v => v[d.id])).size > 1);
  const chartDims = varying.length ? varying : dims.slice(0, 1);
  const presentOf = id => { const p = new Set(values.map(v => v[id])); return domainFor(id).filter(v => p.has(v)); };
  const series = [1, 2, 3, 4, 5, 6, 7, 8].map(i => css(`--series-${i}`));
  const ink = css("--ink"), muted = css("--muted"), line = css("--line"), strong = css("--line-strong");
  // several categories on one axis or in one legend: a combined label, e.g. "2011-12 · SC", in row order
  const joined = (list, key) => {
    if (list.length === 1) return list[0];
    values.forEach(v => { v[key] = list.map(d => v[d.id]).join(" · "); });
    return { id: key, label: list.map(d => d.label).join(" · "), kind: "dim" };
  };
  const nOf = d => new Set(values.map(v => v[d.id])).size;
  const domainFor = id => {
    if (!D[id]) return [...new Set(values.map(v => v[id]))];
    const order = D[id].order || VALUES[id].plfs || VALUES[id].udise || [];
    const present = new Set(values.map(v => v[id]));
    const full = order.map(v => vlabel(id, v));
    return full.filter(v => present.has(v)).length === present.size ? full : [...present];
  };
  const fmtOf = m => (m.format === "count" ? "~s" : m.role === "ratio" ? ",.2~f" : ",.1~f");   // axis ticks: 60, 52.5 (no 60.0)
  const tooltip = cols.map(c => ({ field: c.kind === "measure" ? c.id + "__txt" : c.id, title: c.label, type: "nominal" }));
  const axisOf = (mm, extra = {}) => ({ ...(mm.format === "count" && mm.role !== "change" ? { labelExpr: INDIAN_AXIS } : { format: fmtOf(mm) }), tickCount: 6, ...extra });
  const config = {
    background: null, font: "-apple-system, BlinkMacSystemFont, SF Pro Text, Inter, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif",
    view: { stroke: null },
    axis: { labelColor: muted, titleColor: muted, gridColor: line, domainColor: strong, tickColor: strong, labelFontSize: 12, titleFontSize: 12, titleFontWeight: 500, labelLimit: 220 },
    legend: { labelColor: ink, titleColor: muted, labelFontSize: 12, titleFontSize: 12, orient: "top", symbolType: "circle" },
  };
  let vl;
  const m = meas.find(x => x.id === chartMeasure) || primary[0];
  // a change has a direction: two hues either side of a neutral grey at zero, on a symmetric scale
  if (kind === "map") { renderMap(out, m, el, config); return; }
  const diverging = id => divergingScale(values.map(v => v[id]));

  if (kind === "line") {
    // one line per combination of the other categories; past 8 colours, a category with few values (Area,
    // Sex) moves to the dash pattern so that colour + dash still tell every line apart
    const others = chartDims.filter(d => d.id !== "year");
    const combos = list => new Set(values.map(v => list.map(d => v[d.id]).join("|"))).size;
    let dash = null, colorDims = others;
    if (others.length > 1 && combos(others) > 8) {
      dash = [...others].sort((a, b) => nOf(a) - nOf(b))
        .find(d => nOf(d) <= 4 && combos(others.filter(x => x !== d)) <= 8) || null;
      if (dash) colorDims = others.filter(d => d !== dash);
    }
    const other = colorDims.length ? joined(colorDims, "__series") : null;
    const colorDomain = other ? domainFor(other.id) : null;
    const useColor = other && colorDomain.length <= 8;
    // years on a real time scale: 1999-00 to 2004-05 is five years apart, 2017-18 to 2018-19 one
    values.forEach(v => { v.__x = parseInt(v.year, 10); });
    const xs = [...new Set(values.map(v => v.__x))].sort((a, b) => a - b);
    const x = { field: "__x", type: "quantitative", title: null, scale: { domain: [xs[0] - 0.5, xs.at(-1) + 0.5], nice: false, zero: false },
                axis: { values: xs, labelExpr: YEAR_AXIS, labelAngle: 0, grid: false, labelOverlap: "greedy", labelFlush: false } };
    const color = useColor ? { field: other.id, type: "nominal", title: null, scale: { domain: colorDomain, range: series }, legend: { values: presentOf(other.id) } } : { value: series[0] };
    const lines = {
      mark: { type: "line", strokeWidth: 2, strokeCap: "round", strokeJoin: "round", point: { size: 64, filled: true, stroke: css("--surface"), strokeWidth: 2 } },
      encoding: {
        x, y: { field: m.id, type: "quantitative", title: m.label, axis: axisOf(m) },
        color,
        ...(other && !useColor ? { detail: { field: other.id } } : {}),
        ...(dash ? { strokeDash: { field: dash.id, type: "nominal", title: null, scale: { domain: domainFor(dash.id) }, legend: { values: presentOf(dash.id), symbolType: "stroke", symbolStrokeWidth: 2, symbolSize: 300, encode: { symbols: { update: { stroke: { value: ink } } } } } } } : {}),
        tooltip,
      },
    };
    // trend lines: one straight-line fit per line, dashed in the line's colour (not with dashed lines already)
    const groups = new Map();
    values.forEach(v => { const k = other ? v[other.id] : ""; if (!groups.has(k)) groups.set(k, []); groups.get(k).push([v.__x, v[m.id]]); });
    const trendAuto = groups.size === 1 && xs.length >= 3;
    const canTrend = !dash && xs.length >= 3 && m.role !== "change";
    showTrendBox(canTrend, trendAuto, dash ? "Trend lines are off when some lines are dashed." : xs.length < 3 ? "A trend needs at least three years." : "");
    const layers = [lines];
    if (canTrend && (trendPref ?? trendAuto)) {
      const rows = [], said = [];
      for (const [k, pts] of groups) {
        const f = fitLine(pts);
        if (!f) continue;
        const per = `${f.b >= 0 ? "+" : "−"}${amountOf(m, f.b)} a year`;
        for (const xx of [f.x0, f.x1]) rows.push({ __x: xx, __trend: f.a + f.b * xx, __slope: `${per} (R² ${f.r2.toFixed(2)})`, ...(other ? { [other.id]: k } : {}) });
        said.push({ k, f, per });
      }
      layers.push({
        data: { values: rows },
        mark: { type: "line", strokeWidth: 1.5, strokeDash: [6, 4], opacity: 0.9 },
        encoding: { x, y: { field: "__trend", type: "quantitative" }, color, ...(other && !useColor ? { detail: { field: other.id } } : {}),
                    tooltip: [...(other ? [{ field: other.id, title: other.label }] : []), { field: "__slope", title: "Trend" }] },
      });
      const span = `between ${values.find(v => v.__x === xs[0]).year} and ${values.find(v => v.__x === xs.at(-1)).year}`;
      if (said.length === 1) {
        const { f, per } = said[0];
        chartNote(`Trend line (dashed): ${plainName(m)} moved by about ${per} ${span}, as a straight line (R² = ${f.r2.toFixed(2)}, ${fitWord(f.r2)}${f.r2 < 0.3 ? "; the ups and downs matter more than the average" : ""}).`);
      } else if (said.length <= 4) {
        chartNote(`Trend lines (dashed), ${span}: ` + said.map(t => `${t.k} ${t.per} (R² ${t.f.r2.toFixed(2)})`).join("; ") + ".");
      } else chartNote(`Trend lines (dashed): straight-line fits ${span}. Hover a trend line for its slope.`);
    }
    vl = { width: "container", height: 320, layer: layers };
  } else if (kind === "scatter") {
    const [mx, my] = primary.length >= 2 ? primary : meas;
    const label = joined(chartDims, "__label");
    const X = { field: mx.id, type: "quantitative", title: mx.label, scale: { zero: false }, axis: axisOf(mx, { tickCount: 8 }) };
    const Y = { field: my.id, type: "quantitative", title: my.label, scale: { zero: false }, axis: axisOf(my) };
    // label sparingly: every point when there are few, otherwise the two highest and lowest on each axis
    const ok = values.filter(v => v[mx.id] != null && v[my.id] != null);
    if (ok.length <= 20) ok.forEach(v => { v.__lab = true; });
    else for (const id of [mx.id, my.id]) {
      const sorted = [...ok].sort((a, b) => a[id] - b[id]);
      [...sorted.slice(0, 2), ...sorted.slice(-2)].forEach(v => { v.__lab = true; });
    }
    const layers = [
      { mark: { type: "point", filled: true, size: 90, opacity: 0.9, stroke: css("--surface"), strokeWidth: 2 }, encoding: { x: X, y: Y, color: { value: series[0] }, tooltip } },
      { transform: [{ filter: "datum.__lab" }], mark: { type: "text", align: "left", dx: 8, fontSize: 11, color: muted }, encoding: { x: X, y: Y, text: { field: label.id } } },
    ];
    const f = fitLine(ok.map(v => [v[mx.id], v[my.id]]));
    showTrendBox(!!f, true, f ? "" : "A trend line needs at least three points.");
    if (f && (trendPref ?? true)) {
      const k = mx.format === "count" ? 1e5 : 1, unit = mx.format === "count" ? "1 lakh" : mx.format === "pct" ? "1 point" : "1";
      layers.unshift({
        data: { values: [f.x0, f.x1].map(xx => ({ [mx.id]: xx, [my.id]: f.a + f.b * xx })) },
        mark: { type: "line", strokeWidth: 1.5, strokeDash: [6, 4], color: muted }, encoding: { x: X, y: Y },
      });
      chartNote(`Trend line (dashed): for each ${unit} more ${lower1(plainName(mx))}, ${lower1(plainName(my))} is on average ${amountOf(my, f.b * k)} ${f.b >= 0 ? "higher" : "lower"} `
        + `(R² = ${f.r2.toFixed(2)}, ${fitWord(f.r2)}, ${f.n} ${f.n === 1 ? "point" : "points"}). It shows an association, not a cause.`);
    }
    vl = { width: "container", height: 380, layer: layers };
  } else {
    // bar: colour = the category with the fewest values (8 or fewer possible); every other category goes on
    // the axis, combined into one label when there are several, so no two rows share a bar
    let colorDim = null, axisDims = chartDims;
    if (chartDims.length >= 2) {
      colorDim = [...chartDims].sort((a, b) => nOf(a) - nOf(b)).find(d => domainFor(d.id).length <= 8) || null;
      if (colorDim) axisDims = chartDims.filter(d => d !== colorDim);
    }
    const axisDim = joined(axisDims, "__axis");
    const nAxis = new Set(values.map(v => v[axisDim.id])).size;
    const nColor = colorDim ? new Set(values.map(v => v[colorDim.id])).size : 1;
    const enc = {
      y: { field: axisDim.id, type: "nominal", title: null, sort: null },
      x: { field: m.id, type: "quantitative", title: m.label, axis: axisOf(m) },
      tooltip,
    };
    if (colorDim) {
      const dom = domainFor(colorDim.id);
      enc.color = { field: colorDim.id, type: "nominal", title: null, scale: { domain: dom, range: series }, legend: { values: presentOf(colorDim.id) } };
      enc.yOffset = { field: colorDim.id, sort: dom };
    } else {
      // one bar per category: colour by category (up to 8, fixed order so a value keeps its colour) or by value
      // a category with 8 or fewer possible values keeps a fixed colour per value; otherwise colour the bars
      // that are on screen (e.g. 7 states left after a condition)
      const fullDomain = domainFor(axisDim.id);
      const catDomain = fullDomain.length <= 8 ? fullDomain : presentOf(axisDim.id);
      const catOk = catDomain.length <= 8;
      const sel = $("#barColour");
      sel.querySelector('option[value="category"]').disabled = !catOk;
      sel.querySelector('option[value="category"]').textContent = catOk ? "By category" : "By category (8 or fewer bars)";
      $("#barColourWrap").hidden = false;
      sel.querySelector('option[value="value"]').textContent = m.role === "change" ? "By value (fall ↔ rise)" : "By value (light to dark)";
      let mode = barColour === "auto" ? (m.role === "change" ? "value" : catOk ? "category" : "value") : barColour;
      if (mode === "category" && !catOk) mode = "value";
      if (mode === "category") enc.color = { field: axisDim.id, type: "nominal", legend: null, scale: { domain: catDomain, range: series } };
      else if (mode === "value" && m.role === "change") enc.color = { field: m.id, type: "quantitative", legend: null, scale: diverging(m.id) };
      else if (mode === "value") enc.color = { field: m.id, type: "quantitative", legend: null, scale: { zero: false, range: [css("--seq-lo"), css("--seq-hi")] } };
      else enc.color = { value: series[0] };
    }
    const bars = { mark: { type: "bar", cornerRadiusEnd: 4, stroke: css("--surface"), strokeWidth: 2 }, encoding: enc };
    // value labels sit just past the end of each bar: to the right of rises, to the left of falls
    const labelFor = (test, align, dx) => ({
      transform: [{ filter: test }],
      mark: { type: "text", align, dx, fontSize: 11, color: muted },
      encoding: { y: enc.y, x: enc.x, text: { field: m.id + "__lbl", type: "nominal" } },
    });
    const f = `datum[${JSON.stringify(m.id)}]`;
    const labels = !colorDim && nAxis <= 30 ? [labelFor(`${f} == null || ${f} >= 0`, "left", 4), labelFor(`${f} < 0`, "right", -4)] : [];
    vl = { width: "container", height: { step: colorDim ? 10 * nColor + 6 : 24 }, layer: [bars, ...labels] };
  }
  vl.$schema = "https://vega.github.io/schema/vega-lite/v5.json";
  vl.data = { values };
  vl.config = config;
  vl.padding = { left: 4, right: 40, top: 8, bottom: 4 };
  embed(el, vl, "Chart");
}
function chartNote(text) { $("#chartNote").textContent = text; $("#chartNote").hidden = false; }
/* The Trend line box: shown for line and scatter charts; ticked by default where a trend is the point. */
function showTrendBox(can, auto, why) {
  const box = $("#trend");
  $("#trendWrap").hidden = false;
  box.disabled = !can;
  box.checked = can && (trendPref ?? auto);
  $("#trendWrap").title = why || "A dashed straight-line fit, with how well it fits (R²).";
}
/* Each render draws into a fresh element, so a slower earlier render (the map loads its boundaries
   asynchronously) can't land on top of a newer one; the previous view is cleaned up. */
let chartView = null;
function embed(el, vl, what) {
  const host = document.createElement("div");
  host.style.cssText = "display:block;width:100%";   // vega-embed makes its element inline-block, which would shrink to 0
  el.replaceChildren(host);
  if (chartView) { chartView.finalize(); chartView = null; }
  vegaEmbed(host, vl, { actions: false, renderer: "svg" })
    .then(r => { if (host.isConnected) chartView = r.view; else r.view.finalize(); })
    .catch(err => { if (host.isConnected) el.textContent = `${what} failed: ${err.message}`; });
}

/* ------------------------------------------------------------------ map */
/* A choropleth of India. Each state takes its row's value; with Region in 'by', every state takes its
   region's value. States with no value (not in the source, or not in the rows shown) get a dashed outline. */
/* Two hues either side of a neutral grey at zero, symmetric so equal rises and falls get equal colour. */
function divergingScale(nums) {
  const M = Math.max(...nums.filter(v => v != null).map(Math.abs)) || 1;
  return { domain: [-M, 0, M], range: [css("--div-neg"), css("--div-mid"), css("--div-pos")], interpolate: "lab" };
}
function renderMap(out, m, el, config) {
  const { geo, facet } = mapLayout(out);
  const gi = out.columns.indexOf(geo), mi = out.columns.indexOf(m), fi = facet ? out.columns.indexOf(facet) : -1;
  const nameToCode = {}, regionCodes = {};
  for (const st of MAP_STATES) {
    for (const n of st.names) nameToCode[n] = st.code;
    (regionCodes[st.region] ||= []).push(st.code);
  }
  const show = v => (v == null ? "no data" : fmt(m, v) + unitText(m));
  // one panel per value of the second category (in its usual order), or a single map
  let panelVals = [null];
  if (facet) {
    const present = new Set(out.rows.map(r => r[fi]));
    const order = D[facet.id].order || [];
    panelVals = [...present].sort((a, b) => ((order.indexOf(a) + 1) || 1e9) - ((order.indexOf(b) + 1) || 1e9));
  }
  const panels = panelVals.map(pv => {
    const per = {};
    for (const r of out.rows) {
      if (facet && r[fi] !== pv) continue;
      const codes = geo.id === "region" ? (regionCodes[r[gi]] || []) : [nameToCode[r[gi]]].filter(c => c != null);
      for (const code of codes) (per[code] ||= []).push({ label: vlabel(geo.id, r[gi]), v: r[mi] });
    }
    const rows = MAP_STATES.map(st => {
      const e = per[st.code] || [];
      return { code: st.code, state: st.name, region: st.region, v: e.length === 1 ? e[0].v : null,
        shown: !e.length ? "No data" : e.length === 1 ? show(e[0].v) : e.map(x => `${x.label}: ${show(x.v)}`).join(" · ") };
    });
    return { title: facet ? vlabel(facet.id, pv) : null, per, rows };
  });

  // one colour scale for every panel, so the same colour means the same value on each map
  const nums = panels.flatMap(p => p.rows.map(r => r.v)).filter(v => v != null);
  const scale = m.role === "change" ? divergingScale(nums)
    : { zero: false, domain: nums.length ? [Math.min(...nums), Math.max(...nums)] : undefined,
        range: [css("--seq-lo"), css("--seq-hi")], interpolate: "lab" };
  const tooltip = [{ field: "state", title: "State" }, ...(geo.id === "region" ? [{ field: "region", title: "Region" }] : []),
    { field: "shown", title: facet ? `${m.label}` : m.label }];
  const legend = { orient: facet ? "bottom" : "bottom-left", direction: facet ? "horizontal" : "vertical",
    gradientLength: facet ? 220 : 150, titleLimit: 280,
    labelExpr: `${m.role === "change" ? "(datum.value > 0 ? '+' : '') + " : ""}format(datum.value, '${m.format === "count" ? "~s" : m.role === "ratio" ? ",.2f" : ",.1f"}')` };
  const mapOf = rows => ({
    data: { url: MODEL.map.file, format: { type: "topojson", feature: MODEL.map.object } },
    transform: [{ lookup: `properties.${MODEL.map.key}`, from: { data: { values: rows }, key: "code", fields: ["state", "region", "v", "shown"] } }],
    projection: { type: "mercator" },
    layer: [
      { mark: { type: "geoshape", fill: css("--surface"), stroke: css("--line-strong"), strokeWidth: 0.8, strokeDash: [3, 2] }, encoding: { tooltip } },
      { transform: [{ filter: "datum.v != null" }],
        mark: { type: "geoshape", stroke: css("--surface"), strokeWidth: 0.8 },
        encoding: { color: { field: "v", type: "quantitative", title: m.label, scale, legend }, tooltip } },
    ],
  });
  const width = el.clientWidth || 600;
  let vl;
  if (!facet) {
    vl = { width: "container", height: Math.round(Math.min(680, Math.max(380, width * 1.05))), ...mapOf(panels[0].rows) };
  } else {
    const n = panels.length, gap = 20;
    const cols = Math.max(1, Math.min(n === 4 ? 2 : n, 3, Math.floor((width + gap) / (240 + gap))));
    const w = Math.floor((width - 8 - (cols - 1) * gap) / cols);
    vl = {
      columns: cols, spacing: gap,
      concat: panels.map(p => ({ width: w, height: Math.round(w * 1.05), title: p.title, ...mapOf(p.rows) })),
      resolve: { scale: { color: "shared" }, legend: { color: "shared" } },
    };
    config = { ...config, title: { anchor: "start", fontSize: 13, fontWeight: 600, color: css("--ink"), offset: 4 } };
  }
  vl = { $schema: "https://vega.github.io/schema/vega-lite/v5.json", ...vl, config, padding: { left: 4, right: 4, top: 8, bottom: 4 } };
  embed(el, vl, "Map");

  // notes under the map: states with no figure (with the reason, where the model gives one), and split codes
  const source = (MS[String(m.id).split("@")[0]] || {}).source;
  const missing = MAP_STATES.filter(st => panels.some(p => !(p.per[st.code] || []).length));
  const explained = (MODEL.map.no_data_notes || []).filter(n => (!n.sources || n.sources.includes(source)) &&
    missing.some(st => st.code === n.state_code));
  const plain = missing.filter(st => !explained.some(n => n.state_code === st.code));
  const onAll = st => panels.every(p => !(p.per[st.code] || []).length);
  const none = plain.filter(onAll).map(st => st.name), some = plain.filter(st => !onAll(st)).map(st => st.name);
  const split = MAP_STATES.filter(st => panels.some(p => (p.per[st.code] || []).length > 1)).map(st => st.name);
  const names = a => (a.length <= 4 ? joinWords(a) : `${a.length} states and UTs`);
  const bits = [];
  if (facet) bits.push(`One map per ${D[facet.id].by_phrase}, on the same colour scale.`);
  if (missing.length) bits.push("Dashed outline: no figure" + (spec.top ? ` (only the top ${spec.top} are shown)` : "") +
    (none.length ? ` for ${names(none)}` : "") + (some.length ? `${none.length ? "; " : " "}on some maps for ${names(some)}` : "") + ".");
  for (const n of explained) bits.push(n.text);
  if (split.length) bits.push(`${joinWords(split)} has two figures in the labour data (hover to see both), so it isn't coloured.`);
  bits.push(MODEL.map.attribution);
  $("#chartNote").textContent = bits.join(" ");
  $("#chartNote").hidden = false;
}

/* ------------------------------------------------------------------ SQL panel under the question */
let barColour = "auto";
let sqlMessage = "Drag a number into Show and the SQL will be built here.";
const SQL_KW = /\b(WITH|SELECT|FROM|WHERE|AND|OR|GROUP BY|ORDER BY|HAVING|LIMIT|AS|FULL JOIN|CROSS JOIN|JOIN|USING|IN|NOT|DESC|ASC|NULLS LAST|ON)\b/g;
const SQL_FN = /\b(sum|round|nullif|list_position|count|avg|min|max)\b(?=\()/g;
function highlightSql(sql) {
  return sql.split("\n").map(line => {
    if (line.trim().startsWith("--")) return `<span class="sq-cm">${esc(line)}</span>`;
    return line.split(/('(?:[^']|'')*'|"(?:[^"]|"")*")/).map((part, i) => {
      if (i % 2) return `<span class="${part[0] === "'" ? "sq-str" : "sq-id"}">${esc(part)}</span>`;
      return esc(part).replace(SQL_KW, '<span class="sq-kw">$1</span>').replace(SQL_FN, '<span class="sq-fn">$1</span>')
        .replace(/\b(\d+(?:\.\d+)?)\b/g, '<span class="sq-num">$1</span>');
    }).join("");
  }).join("\n");
}
function updateSql() {
  const pre = $("#qSql");
  if (!pre) return;
  if (last && !sqlMessage) pre.innerHTML = highlightSql(last.sql + ";");
  else pre.innerHTML = `<span class="sq-cm">-- ${esc(sqlMessage || "")}</span>`;
  $("#copySql2").disabled = !last || !!sqlMessage;
}
function setSqlOpen(open, remember = true) {
  $("#qSqlWrap").hidden = !open;
  const b = $("#sqlToggle");
  b.setAttribute("aria-pressed", open);
  b.textContent = open ? "Hide SQL" : "Show SQL";
  if (remember) { try { localStorage.setItem("rai.showSql", open ? "1" : "0"); } catch { /* storage unavailable */ } }
  updateSql();
}

/* ------------------------------------------------------------------ CSV */
function downloadCsv() {
  if (!last) return;
  const q = v => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const lines = [last.columns.map(c => q(c.label)).join(",")].concat(last.rows.map(r => r.map(q).join(",")));
  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = (titleFor(last).replace(/[^\w]+/g, "_").slice(0, 60) || "results") + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 1800);
}

/* ------------------------------------------------------------------ saved questions */
/* A shared library on the server (saved_questions.json). Each one is re-checked against the current model
   when listed; one that no longer runs shows why. */
let SAVED = [];
const specTags = s => {
  const tags = [...(s.show || []).map(m => MS[m]?.label || m), ...(s.by || []).map(d => "by " + (D[d]?.label || d))];
  if (s.calc?.type === "change") tags.push(`change ${s.calc.from || ""} → ${s.calc.to || ""}`.replace(/\s+→\s+$/, ""));
  else if (s.calc?.type === "share") tags.push("share of total");
  else if (s.calc?.type === "ratio") tags.push("ratio");
  return tags;
};
async function loadSaved() {
  try {
    const r = await fetch("/api/saved");
    SAVED = (await r.json()).questions || [];
  } catch { SAVED = []; }
  renderSaved();
}
function renderSaved() {
  $("#savedBtn").textContent = SAVED.length ? `Saved (${SAVED.length})` : "Saved";
  $("#savedGrid").innerHTML = SAVED.map(q => `<button type="button" class="example ${cardLook(q.spec).cls}${q.problem ? " broken" : ""}" data-saved="${esc(q.id)}"
      title="${esc(q.problem ? `Can't run now: ${q.problem}` : `Saved ${q.created}`)}"><span class="ex-top"><b>${esc(q.title)}</b>${cardLook(q.spec).icon}</span>
      <span class="tags">${specTags(q.spec).map(t => `<span class="tag">${esc(t)}</span>`).join("")}${q.problem ? `<span class="tag warn">needs fixing</span>` : ""}</span></button>`).join("");
  renderControls();
}
function openSaved(id) {
  const q = SAVED.find(x => x.id === id);
  if (!q) return;
  display = q.display || "auto";
  setSpec({ ...clone(EMPTY), ...clone(q.spec) });
  if (q.problem) toast("This saved question needs fixing: " + q.problem);
}
function openSaveDialog(anchor) {
  closePopover();
  popState = { before: clone(spec) };
  const p = $("#popover");
  const suggested = last ? titleFor(last) : (describe(spec)?.text || "");
  p.innerHTML = `<h3>Save this question</h3>
    <p>Saved questions are shared with everyone who uses this server, and kept in <code>saved_questions.json</code>.</p>
    <input type="text" id="saveTitle" maxlength="120" value="${esc(suggested.slice(0, 120))}" aria-label="Name">
    <p id="saveMsg" class="bad" hidden></p>
    <div class="pop-actions"><span></span><div class="left"><button type="button" class="btn small ghost" id="saveCancel">Cancel</button>
      <button type="button" class="btn small" id="saveDo">Save</button></div></div>`;
  placePopover(anchor);
  const input = $("#saveTitle", p);
  input.focus(); input.select();
  const save = async () => {
    const msg = $("#saveMsg", p);
    try {
      const r = await fetch("/api/saved", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: input.value, spec: { ...clone(spec), conditions: spec.conditions.filter(c => c.value !== "") }, display }) });
      const out = await r.json();
      if (!r.ok) { msg.textContent = out.error; msg.hidden = false; return; }
      closePopover();
      toast(`Saved “${out.title}”`);
      loadSaved();
    } catch { msg.textContent = "Can't reach the server."; msg.hidden = false; }
  };
  $("#saveDo", p).addEventListener("click", save);
  input.addEventListener("keydown", e => { if (e.key === "Enter") save(); });
  $("#saveCancel", p).addEventListener("click", closePopover);
}
function openSavedList(anchor) {
  closePopover();
  popState = { before: clone(spec) };
  const p = $("#popover");
  const draw = () => {
    p.innerHTML = `<h3>Saved questions</h3>
      ${SAVED.length ? `<div class="optlist saved-list">${SAVED.map(q => `<div class="saved-row" data-id="${esc(q.id)}">
          <button type="button" class="linkish saved-open" title="${esc(q.problem ? `Can't run now: ${q.problem}` : `Saved ${q.created}`)}">${esc(q.title)}${q.problem ? " ⚠" : ""}</button>
          <button type="button" class="x saved-del" aria-label="Delete ${esc(q.title)}">×</button></div>`).join("")}</div>`
        : `<p>Nothing saved yet. Build a question and press <b>Save</b>.</p>`}
      <div class="pop-actions"><span></span><button type="button" class="btn small ghost" id="savedClose">Close</button></div>`;
    $$(".saved-open", p).forEach(b => b.addEventListener("click", () => { const id = b.closest(".saved-row").dataset.id; popState = null; p.hidden = true; openSaved(id); }));
    $$(".saved-del", p).forEach(b => b.addEventListener("click", () => {
      const row = b.closest(".saved-row"), q = SAVED.find(x => x.id === row.dataset.id);
      row.innerHTML = `<span class="saved-confirm">Delete “${esc(q.title)}”?</span>
        <button type="button" class="linkish" data-yes>Delete</button><button type="button" class="linkish" data-no>Keep</button>`;
      $("[data-no]", row).addEventListener("click", draw);
      $("[data-yes]", row).addEventListener("click", async () => {
        await fetch(`/api/saved/${encodeURIComponent(q.id)}`, { method: "DELETE" });
        await loadSaved(); draw(); placePopover(anchor);
      });
    }));
    $("#savedClose", p).addEventListener("click", closePopover);
  };
  draw();
  placePopover(anchor);
}

/* ------------------------------------------------------------------ plain-English questions */
/* The server asks a language model (local Gemma through Ollama, or Claude) to fill in the slots (ask.py); the result is an ordinary spec, shown in the builder
   so it can be checked and changed like any other question. */
async function askModel(text) {
  const note = $("#askNote"), btn = $("#askBtn");
  const say = (msg, cls = "") => { note.hidden = !msg; note.className = "ask-note " + cls; note.textContent = msg; };
  if (!text.trim()) return;
  btn.disabled = true; btn.textContent = "Asking…";
  say(`${ASK.name || "The model"} is reading your question…`, "busy");
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    const out = await r.json();
    if (!r.ok) { say(out.error, "bad"); return; }
    if (!out.spec) { say(out.note, "bad"); return; }
    display = out.display || "auto";
    setSpec({ ...clone(EMPTY), ...out.spec });
    const bits = [];
    if (out.note) bits.push(out.note);
    if (out.problem) bits.push(`It still needs a change: ${out.problem}`);
    say((bits.join(" ") || "Done.") + " Check the question below; you can change any part of it.", out.problem ? "bad" : "");
  } catch { say("Can't reach the local server.", "bad"); }
  finally { btn.disabled = false; btn.textContent = "Ask"; }
}

/* Questions the model answered correctly in the last eval run (tools/eval_ask.py --write), grouped by topic.
   Picking one fills the box, to ask as it is or to change into a similar question first. */
async function loadTested() {
  const wrap = $("#askTestedWrap"), sel = $("#askTested");
  let t;
  try { const r = await fetch("tested_questions.json"); if (!r.ok) return; t = await r.json(); } catch { return; }
  if (!ASK.enabled || !(t.groups || []).length) return;
  sel.insertAdjacentHTML("beforeend", t.groups.map(g => `<optgroup label="${esc(g.group)}">${
    g.questions.map(q => `<option>${esc(q)}</option>`).join("")}</optgroup>`).join(""));
  $("#askTestedMeta").textContent = `${t.groups.reduce((n, g) => n + g.questions.length, 0)} questions checked with ${t.model}${t.date ? ` on ${t.date}` : ""}`;
  wrap.hidden = false;
  sel.addEventListener("change", () => {
    const q = sel.value;
    if (!q) return;
    const box = $("#askText");
    box.value = q; sel.value = "";
    box.focus(); box.setSelectionRange(q.length, q.length);
    const note = $("#askNote");
    note.hidden = false; note.className = "ask-note";
    note.textContent = "Press Ask to run it, or change it first: another state, year, group or number.";
  });
}

/* ------------------------------------------------------------------ the How to tab */
/* Two views: the builder and a beginner's guide. Recipes in the guide carry their question (data-try) and are
   loaded into the builder with "Try it". */
function showView(view) {
  const how = view === "how";
  $("#buildView").hidden = how; $("#howto").hidden = !how;
  $(".appbar-actions").hidden = how;
  $("#tabBuild").setAttribute("aria-selected", String(!how));
  $("#tabHow").setAttribute("aria-selected", String(how));
  scrollTo(0, 0);
  if (!how && last) renderChart(last);   // charts drawn while hidden have no width
}
function askStatusText() {
  if (!ASK.enabled) return `Typed questions are switched off on this server. ${ASK.reason || ""}`.trim();
  return ASK.local
    ? `On this server: ${ASK.name} (${ASK.model}), a local LLM running on this computer through Ollama.`
    : `On this server: ${ASK.name} (${ASK.model}) through the Anthropic API (an API key in .env, or an \`ant auth login\` sign-in).`;
}
function wireHowTo() {
  $("#htAskStatus").textContent = askStatusText();
  $("#tabBuild").addEventListener("click", () => showView("build"));
  $("#tabHow").addEventListener("click", () => showView("how"));
  $("#howLink").addEventListener("click", () => showView("how"));
  $("#howto").addEventListener("click", e => {
    const b = e.target.closest("[data-try]");
    if (!b) return;
    display = b.dataset.display || "auto";
    trendPref = b.dataset.trend ? true : null;
    showView("build");
    setSpec({ ...clone(EMPTY), ...JSON.parse(b.dataset.try) });
  });
}

/* ------------------------------------------------------------------ events */
function wire() {
  $("#fieldSearch").addEventListener("input", renderLibrary);

  // library: click + drag
  $("#library").addEventListener("click", e => {
    const f = e.target.closest(".field");
    if (!f || f.classList.contains("off")) return;
    clickField(f.dataset.kind, f.dataset.id);
  });
  document.addEventListener("dragstart", e => {
    const f = e.target.closest?.(".field, .chip");
    if (!f) return;
    if (f.classList.contains("field")) {
      if (f.classList.contains("off")) { e.preventDefault(); return; }
      drag = { kind: f.dataset.kind, id: f.dataset.id, from: null };
    } else {
      if (f.dataset.kind === "cond") { e.preventDefault(); return; }
      drag = { kind: f.dataset.kind, id: f.dataset.id, from: f.dataset.zone };
    }
    e.dataTransfer.setData("text/plain", drag.id);
    e.dataTransfer.effectAllowed = "copyMove";
    closePopover();
    document.body.classList.add("dragging");
    $$(".slot-body").forEach(z => { const zone = z.parentElement.dataset.zone; z.classList.toggle("can", canDrop(drag, zone)); z.classList.toggle("cannot", !canDrop(drag, zone)); });
  });
  document.addEventListener("dragend", () => {
    drag = null;
    document.body.classList.remove("dragging");
    $$(".slot-body").forEach(z => z.classList.remove("can", "cannot", "over"));
  });
  $$(".slot-body").forEach(z => {
    const zone = z.parentElement.dataset.zone;
    z.addEventListener("dragover", e => { if (canDrop(drag, zone)) { e.preventDefault(); z.classList.add("over"); } });
    z.addEventListener("dragleave", e => { if (!z.contains(e.relatedTarget)) z.classList.remove("over"); });
    z.addEventListener("drop", e => {
      e.preventDefault();
      z.classList.remove("over");
      if (canDrop(drag, zone)) { const d = drag; drag = null; addTo(zone, d.kind, d.id, d.from); }
    });
  });

  // chips: remove, open pickers, add menus
  $(".builder").addEventListener("click", e => {
    const add = e.target.closest("[data-add]");
    if (add) { openAddMenu(add.dataset.add, add); return; }
    const chip = e.target.closest(".chip");
    if (!chip) return;
    const { zone, id, kind } = chip.dataset;
    if (e.target.closest(".x")) { closePopover(); setSpec(removeFrom(spec, zone, id)); return; }
    if (kind === "cond") openCondition(+chip.dataset.cond, chip);
    else if (kind === "dim") openValues(id, chip);
  });
  $(".builder").addEventListener("keydown", e => {
    if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("clabel")) { e.preventDefault(); e.target.click(); }
  });
  document.addEventListener("mousedown", e => {
    const p = $("#popover");
    if (!p.hidden && !p.contains(e.target) && !e.target.closest(".chip, [data-add], [data-filter], #saveBtn, #savedBtn")) closePopover();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") closePopover();
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === "z" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) {
      e.preventDefault(); e.shiftKey ? redo() : undo();
    }
  });

  // controls
  $("#calcType").addEventListener("change", e => {
    const k = e.target.value;
    const calc = k === "change" ? { type: k, from: changeYears().from, to: changeYears().to }
      : k === "share" ? { type: k, ...(shareDims()[0] ? { across: shareDims()[0] } : {}) }
      : k === "ratio" ? { type: k, of: spec.show[0], to: spec.show[1] } : null;
    const next = { ...clone(spec), calc };
    // a condition is measured in the calculated number's units (points of change, % share), so old ones don't carry over
    if (next.conditions.some(c => c.value !== "")) { next.conditions = []; toast("Conditions removed: they now apply to the calculated number"); }
    setSpec(next);
  });
  $("#calcOpts").addEventListener("change", e => {
    if (e.target.id === "calcFrom" || e.target.id === "calcTo")
      setSpec({ ...clone(spec), calc: { ...spec.calc, from: $("#calcFrom").value, to: $("#calcTo").value } });
    else if (e.target.id === "calcAcross") setSpec({ ...clone(spec), calc: { ...spec.calc, across: e.target.value } });
    else if (e.target.id === "ratioOf" || e.target.id === "ratioTo") {
      let of = $("#ratioOf").value, to = $("#ratioTo").value;
      if (of === to) [of, to] = e.target.id === "ratioOf" ? [of, ratioOf()] : [ratioTo(), to];   // picking the other side swaps them
      setSpec({ ...clone(spec), calc: { ...spec.calc, of, to } });
    } else if (e.target.id === "ratioAs") {
      const next = { ...clone(spec), calc: { ...spec.calc, as: e.target.value } };
      // a condition on the ratio is in its units (a ratio or a %), so it doesn't carry over
      const of = ratioOf(), had = next.conditions.length;
      next.conditions = next.conditions.filter(c => c.measure !== of);
      if (next.conditions.length < had) toast("Condition on the ratio removed: its units changed");
      setSpec(next);
    }
  });
  $("#sortField").addEventListener("change", e => {
    const f = e.target.value;
    setSpec({ ...clone(spec), sort: f ? { field: f, dir: MS[f] ? "desc" : "asc" } : null });
  });
  $("#sortDir").addEventListener("click", () => setSpec({ ...clone(spec), sort: { ...spec.sort, dir: spec.sort.dir === "desc" ? "asc" : "desc" } }));
  $("#topN").addEventListener("change", e => setSpec({ ...clone(spec), top: e.target.value ? +e.target.value : null }));
  $("#display").addEventListener("click", e => {
    const b = e.target.closest("button[data-display]");
    if (!b || b.disabled) return;
    display = b.dataset.display; writeHash(); renderControls();
    if (tab !== "chart") showTab("chart"); else if (last) renderChart(last);
  });
  $$(".tabs button").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $("#chartMeasure").addEventListener("change", e => { chartMeasure = e.target.value; renderChart(last); });
  $("#barColour").addEventListener("change", e => { barColour = e.target.value; renderChart(last); });
  $("#trend").addEventListener("change", e => { trendPref = e.target.checked; renderChart(last); });
  $("#pngBtn").addEventListener("click", async () => {
    if (!chartView) return;
    const bg = chartView.background();
    chartView.background(css("--surface"));   // an opaque image, in the current theme
    try {
      const url = await chartView.toImageURL("png", 2);
      const a = Object.assign(document.createElement("a"), { href: url, download: ($("#resTitle").textContent.trim() || "chart").replace(/[^\w\- ]+/g, "").replace(/\s+/g, "_").slice(0, 80) + ".png" });
      a.click();
    } finally { chartView.background(bg); }
  });
  $("#sqlToggle").addEventListener("click", () => setSqlOpen($("#qSqlWrap").hidden));
  $("#copySql2").addEventListener("click", async () => {
    const text = last ? last.sql + ";" : "";
    if (!text) return;
    try { await navigator.clipboard.writeText(text); toast("SQL copied"); }
    catch { const r = document.createRange(); r.selectNodeContents($("#qSql")); getSelection().removeAllRanges(); getSelection().addRange(r); }
  });
  $("#table").addEventListener("click", e => {
    const fb = e.target.closest("[data-filter]");
    if (fb) { openValues(fb.dataset.filter, fb); return; }
    const th = e.target.closest("th[data-col]");
    if (!th) return;
    const f = th.dataset.col;
    const dir = spec.sort?.field === f ? (spec.sort.dir === "desc" ? "asc" : "desc") : MS[f] ? "desc" : "asc";
    setSpec({ ...clone(spec), sort: { field: f, dir } });
  });

  // app bar
  $("#undoBtn").addEventListener("click", undo);
  $("#redoBtn").addEventListener("click", redo);
  $("#clearBtn").addEventListener("click", () => { display = "auto"; setSpec(clone(EMPTY)); });
  $("#linkBtn").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(location.href); toast("Link copied"); }
    catch { prompt("Copy this link", location.href); }
  });
  $("#copySql").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(last ? last.sql + ";" : $("#sql").textContent); toast("SQL copied"); }
    catch { const r = document.createRange(); r.selectNodeContents($("#sql")); getSelection().removeAllRanges(); getSelection().addRange(r); }
  });
  $("#csvBtn").addEventListener("click", downloadCsv);
  $("#saveBtn").addEventListener("click", e => openSaveDialog(e.currentTarget));
  $("#savedBtn").addEventListener("click", e => openSavedList(e.currentTarget));
  $("#savedGrid").addEventListener("click", e => { const b = e.target.closest("[data-saved]"); if (b) openSaved(b.dataset.saved); });
  $("#askForm").addEventListener("submit", e => { e.preventDefault(); askModel($("#askText").value); });
  window.addEventListener("hashchange", () => { readHash(); render(); scheduleRun(); });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => last && renderChart(last));
  window.addEventListener("resize", () => { clearTimeout(wire.r); wire.r = setTimeout(() => last && renderChart(last), 150); });
}

/* A card's look: the sources its numbers come from (colour strip) and the chart it makes (icon). */
function cardLook(s) {
  const src = new Set((s.show || []).map(m => MS[m]?.source).filter(Boolean));
  const cls = src.size > 1 ? "c-both" : src.has("udise") ? "c-udise" : "c-plfs";
  const by = s.by || [];
  const kind = by.includes("year") ? "line" : by.some(d => ["state", "region"].includes(d)) && by.length === 1 ? "map" : (s.show || []).length >= 2 && by.length === 1 && !s.calc ? "pair" : "bar";
  const icons = {
    line: '<path d="M3 15l4-5 4 3 6-8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
    map: '<path d="M10 2.5c-3 0-5.5 2.3-5.5 5.3 0 4 5.5 9.7 5.5 9.7s5.5-5.7 5.5-9.7c0-3-2.5-5.3-5.5-5.3z" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="10" cy="7.8" r="2" fill="currentColor"/>',
    pair: '<rect x="3" y="9" width="4" height="8" rx="1" fill="currentColor"/><rect x="8" y="4" width="4" height="13" rx="1" fill="currentColor" opacity=".55"/><rect x="13" y="7" width="4" height="10" rx="1" fill="currentColor"/>',
    bar: '<rect x="3" y="4" width="12" height="3" rx="1.2" fill="currentColor"/><rect x="3" y="8.5" width="8" height="3" rx="1.2" fill="currentColor"/><rect x="3" y="13" width="14" height="3" rx="1.2" fill="currentColor"/>',
  };
  return { cls, icon: `<svg class="ex-icon" viewBox="0 0 20 20" aria-hidden="true">${icons[kind]}</svg>` };
}
function renderExamples() {
  $("#exampleGrid").innerHTML = MODEL.examples.map((ex, i) => {
    const s = ex.spec;
    const tags = [...s.show.map(m => MS[m].label), ...s.by.map(d => "by " + D[d].label)];
    if (s.calc?.type === "change") tags.push(`change ${s.calc.from} → ${s.calc.to}`);
    else if (s.calc?.type === "share") tags.push("share of total");
    else if (s.calc?.type === "ratio") tags.push("ratio");
    const look = cardLook(s);
    return `<button type="button" class="example ${look.cls}" data-ex="${i}"><span class="ex-top"><b>${esc(ex.title)}</b>${look.icon}</span><span class="tags">${tags.map(t => `<span class="tag">${esc(t)}</span>`).join("")}</span></button>`;
  }).join("");
  $("#exampleGrid").addEventListener("click", e => {
    const b = e.target.closest("[data-ex]");
    if (!b) return;
    display = "auto";
    setSpec({ ...clone(EMPTY), ...clone(MODEL.examples[+b.dataset.ex].spec) });
  });
}

/* ------------------------------------------------------------------ boot */
(async function init() {
  try {
    const r = await fetch("/api/model");
    const p = await r.json();
    MODEL = p.model; D = MODEL.dimensions; MS = MODEL.measures; VALUES = p.values; LATEST = p.latest_year;
    OPS = MODEL.rules.condition_ops;
    CALCS = MODEL.rules.calculations || {};
    MAP_STATES = p.map_states || [];
    ASK = p.ask || { enabled: false };
  } catch {
    document.body.innerHTML = `<div class="empty error" style="min-height:100vh"><div><span class="etitle">Can't reach the local server</span>Start it with <code>.venv/bin/python query_builder/server.py</code> and reload this page.</div></div>`;
    return;
  }
  readHash();
  let open = false;
  try { open = localStorage.getItem("rai.showSql") === "1"; } catch { /* storage unavailable */ }
  setSqlOpen(open, false);
  renderExamples();
  if (!ASK.enabled) {
    $("#askText").disabled = $("#askBtn").disabled = true;
    $("#askText").placeholder = "Typing a question isn't available on this server";
    $("#askNote").hidden = false; $("#askNote").className = "ask-note"; $("#askNote").textContent = ASK.reason || "";
  }
  wire();
  wireHowTo();
  loadTested();
  loadSaved();
  render();
  run();
})();
