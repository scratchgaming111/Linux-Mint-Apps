// Biblical World Atlas — Main Application Controller
import {
  CATEGORY_META, BOOK_NAMES, ERAS, JOURNEYS, STRUCTURES, formatMeasure, escapeHtml
} from "./bible-data-extras.js";
import { BiblicalMap2D } from "./map2d.js";
import { BiblicalGlobe3D } from "./globe3d.js";
import { BiblicalStructures3D } from "./structures3d.js";

const state = {
  places: [],
  geometries: null,
  worldTopo: null,
  sources: { count: 0, sources: [], attribution: "" },
  filtered: [],
  view: "map2d",
  activeCategories: new Set(Object.keys(CATEGORY_META)),
  testament: "all",
  book: "all",
  minVerses: 1,
  eraId: "none",
  journeyId: null,
  journeyStopIdx: 0,
  structId: "solomon_temple",
  measureUnit: "cubits",
  explorerTab: "places",
  explorerQuery: "",
  sortKey: "vCount",
  sortDir: -1,
};

let map2d, globe3d, structs3d;
let toastTimer = null;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

// ---------------- Boot & Data Load ----------------
async function boot() {
  const statusEl = document.getElementById("loadingStatus");
  try {
    statusEl.textContent = "Loading 1,342 biblical places, 1,501 geometries & 442 sources…";
    const [placesRes, geomRes, topoRes, srcRes] = await Promise.all([
      fetch("data/places.json"),
      fetch("data/geometries.geojson"),
      fetch("data/countries-110m.json"),
      fetch("data/sources.json"),
    ]);
    state.places = await placesRes.json();
    state.geometries = await geomRes.json();
    state.worldTopo = await topoRes.json();
    state.sources = await srcRes.json();

    populateControls();
    applyFilters(false);

    statusEl.textContent = "Initializing interactive 2D Atlas…";
    map2d = new BiblicalMap2D("map2d", {
      onSelectPlace: (p) => openPlaceDrawer(p),
      onSelectJourneyStop: (j, i) => updateJourneyHud(j, i),
    });
    await map2d.init(state.places, state.geometries, state.worldTopo);
    map2d.renderPlaces(state.filtered);
    map2d.setPresetView("holyland");

    // Lazy-init 3D views when first opened for instant startup
    globe3d = new BiblicalGlobe3D(
      document.getElementById("globeContainer"),
      document.getElementById("globeTooltip"),
      { onSelectPlace: (p) => openPlaceDrawer(p) }
    );
    structs3d = new BiblicalStructures3D(
      document.getElementById("structuresContainer"),
      document.getElementById("hotspotLayer"),
      { onSelectHotspot: (hs) => showHotspotDetail(hs) }
    );

    bindEvents();
    renderExplorerKpis();
    renderExplorerTable();

    document.getElementById("loadingScreen").classList.add("hidden");
  } catch (err) {
    console.error("Atlas boot failed:", err);
    statusEl.innerHTML = `<span style="color:#fb7185">Failed to load data: ${escapeHtml(err.message)}. Make sure you launched via <code>server.py</code>.</span>`;
  }
}

// ---------------- Controls Population ----------------
function populateControls() {
  // Category chips
  const catWrap = document.getElementById("categoryChips");
  catWrap.innerHTML = "";
  for (const [key, meta] of Object.entries(CATEGORY_META)) {
    const count = state.places.filter((p) => p.cat === key && p.lat != null).length;
    if (!count) continue;
    const btn = document.createElement("button");
    btn.className = "chip active";
    btn.dataset.cat = key;
    btn.innerHTML = `<span class="chip-dot" style="background:${meta.color}"></span>${meta.label} <span style="opacity:.6">${count}</span>`;
    btn.addEventListener("click", () => {
      if (state.activeCategories.has(key)) {
        state.activeCategories.delete(key);
        btn.classList.remove("active");
      } else {
        state.activeCategories.add(key);
        btn.classList.add("active");
      }
      applyFilters(true);
    });
    catWrap.appendChild(btn);
  }

  // Book select
  const bookSel = document.getElementById("bookSelect");
  const presentBooks = new Set();
  state.places.forEach((p) => p.books.forEach((b) => presentBooks.add(b)));
  Object.entries(BOOK_NAMES).forEach(([code, label]) => {
    if (!presentBooks.has(code)) return;
    const opt = document.createElement("option");
    opt.value = code;
    opt.textContent = label;
    bookSel.appendChild(opt);
  });

  // Journey lists (2D & 3D)
  ["journeyList2d", "journeyList3d"].forEach((wrapId) => {
    const wrap = document.getElementById(wrapId);
    wrap.innerHTML = "";
    JOURNEYS.forEach((j) => {
      const item = document.createElement("div");
      item.className = "journey-item";
      item.dataset.jid = j.id;
      item.innerHTML = `
        <div class="journey-swatch" style="background:${j.color}"></div>
        <div class="journey-info">
          <div class="journey-name">${escapeHtml(j.name)}</div>
          <div class="journey-sub">${escapeHtml(j.era)} · ${escapeHtml(j.ref)} · ${j.stops.length} stops</div>
        </div>`;
      item.addEventListener("click", () => selectJourney(j.id));
      wrap.appendChild(item);
    });
  });

  // Era timeline stops (2D) & select (3D)
  const eraWrap = document.getElementById("eraStops2d");
  const globeEraSel = document.getElementById("globeEraSelect");
  eraWrap.innerHTML = "";
  globeEraSel.innerHTML = "";
  ERAS.forEach((era) => {
    const btn = document.createElement("button");
    btn.className = `era-btn${era.id === "none" ? " active" : ""}`;
    btn.dataset.era = era.id;
    btn.textContent = era.short;
    btn.addEventListener("click", () => selectEra(era.id));
    eraWrap.appendChild(btn);

    const opt = document.createElement("option");
    opt.value = era.id;
    opt.textContent = `${era.short} — ${era.title}`;
    globeEraSel.appendChild(opt);
  });

  // Structures cards
  const stList = document.getElementById("structuresList");
  stList.innerHTML = "";
  STRUCTURES.forEach((s) => {
    const card = document.createElement("div");
    card.className = `struct-card${s.id === state.structId ? " active" : ""}`;
    card.dataset.sid = s.id;
    card.innerHTML = `
      <div class="struct-card-top">
        <span class="struct-card-name">${escapeHtml(s.name)}</span>
        <span class="struct-card-ref">${escapeHtml(s.ref.split(";")[0])}</span>
      </div>
      <div class="struct-card-desc">${escapeHtml(s.subtitle)} · ${escapeHtml(s.era)}</div>`;
    card.addEventListener("click", () => selectStructure(s.id));
    stList.appendChild(card);
  });
  updateStructureInfo(STRUCTURES[0]);
}

// ---------------- Filtering ----------------
function applyFilters(refreshViews = true) {
  state.filtered = state.places.filter((p) => {
    if (!state.activeCategories.has(p.cat)) return false;
    if (p.vCount < state.minVerses) return false;
    if (state.testament === "ot" && !p.ot) return false;
    if (state.testament === "nt" && !p.nt) return false;
    if (state.testament === "both" && !(p.ot && p.nt)) return false;
    if (state.book !== "all" && !p.books.includes(state.book)) return false;
    return true;
  });

  const geocodedCount = state.filtered.filter((p) => p.lat != null).length;
  document.getElementById("visibleCountPill").textContent = `${geocodedCount.toLocaleString()} places`;

  if (refreshViews) {
    if (map2d && map2d.map) map2d.renderPlaces(state.filtered);
    if (globe3d && globe3d.scene) globe3d.renderPlaces(state.filtered);
  }
}

// ---------------- View Switching ----------------
let globeInited = false;
let structsInited = false;

async function switchView(view) {
  state.view = view;
  document.querySelectorAll(".view-tab").forEach((t) => t.classList.toggle("active", t.dataset.view === view));
  document.querySelectorAll(".view-pane").forEach((p) => p.classList.toggle("active", p.id === `view-${view}`));

  if (globe3d) globe3d.stop();
  if (structs3d) structs3d.stop();

  if (view === "map2d") {
    map2d.resize();
  } else if (view === "globe3d") {
    if (!globeInited) {
      globeInited = true;
      await globe3d.init(state.filtered);
      if (state.eraId !== "none") globe3d.setEra(state.eraId);
      if (state.journeyId) {
        const j = JOURNEYS.find((x) => x.id === state.journeyId);
        if (j) globe3d.setJourney(j);
      }
    }
    globe3d.start();
  } else if (view === "structures3d") {
    if (!structsInited) {
      structsInited = true;
      structs3d.init();
    }
    structs3d.start();
  } else if (view === "explorer") {
    renderExplorerTable();
  }
}

// ---------------- Era & Journey Selection ----------------
async function selectEra(eraId) {
  state.eraId = eraId;
  const era = ERAS.find((e) => e.id === eraId) || ERAS[0];
  document.querySelectorAll("#eraStops2d .era-btn").forEach((b) => b.classList.toggle("active", b.dataset.era === eraId));
  document.getElementById("globeEraSelect").value = eraId;
  document.getElementById("eraTitle2d").textContent = era.title;
  document.getElementById("eraDate2d").textContent = era.date;
  document.getElementById("eraDesc2d").textContent = era.desc;
  if (map2d && map2d.map) await map2d.setEra(eraId);
  if (globe3d && globe3d.scene) await globe3d.setEra(eraId);
}

function selectJourney(jid) {
  state.journeyId = jid;
  state.journeyStopIdx = 0;
  document.querySelectorAll(".journey-item").forEach((el) => el.classList.toggle("active", el.dataset.jid === jid));
  const j = JOURNEYS.find((x) => x.id === jid) || null;
  if (map2d && map2d.map) map2d.setJourney(j);
  if (globe3d && globe3d.scene) globe3d.setJourney(j);
  if (!j) {
    document.getElementById("journeyHud").classList.remove("open");
  }
}

function updateJourneyHud(j, idx) {
  state.journeyStopIdx = idx;
  const stop = j.stops[idx];
  document.getElementById("journeyHud").classList.add("open");
  document.getElementById("jhEra").textContent = `${j.era} · Stop ${idx + 1} of ${j.stops.length}`;
  document.getElementById("jhTitle").textContent = j.name;
  document.getElementById("jhStopTitle").textContent = `${idx + 1}. ${stop.name}`;
  document.getElementById("jhStopDesc").textContent = stop.desc;
  document.getElementById("jhRef").textContent = stop.ref;
}

// ---------------- 3D Structures Selection ----------------
function selectStructure(sid) {
  state.structId = sid;
  const spec = STRUCTURES.find((s) => s.id === sid);
  if (!spec) return;
  document.querySelectorAll(".struct-card").forEach((c) => c.classList.toggle("active", c.dataset.sid === sid));
  document.getElementById("hotspotDetail").classList.remove("open");
  updateStructureInfo(spec);
  if (structs3d && structs3d.scene) structs3d.loadStructure(sid);
}

function updateStructureInfo(spec) {
  document.getElementById("stName").textContent = spec.name;
  document.getElementById("stSubtitle").textContent = `${spec.subtitle} (${spec.era})`;
  document.getElementById("stRef").textContent = spec.ref.split(";")[0];
  document.getElementById("stSummary").textContent = spec.summary;

  const u = state.measureUnit;
  const grid = document.getElementById("stDimsGrid");
  if (spec.id === "new_jerusalem") {
    const l = u === "meters" ? "2,220 km" : u === "feet" ? "1,380 mi" : "12,000 stadia";
    grid.innerHTML = `
      <div class="dim-box"><div class="dim-val">${l}</div><div class="dim-lbl">Length</div></div>
      <div class="dim-box"><div class="dim-val">${l}</div><div class="dim-lbl">Width</div></div>
      <div class="dim-box"><div class="dim-val">${l}</div><div class="dim-lbl">Height</div></div>`;
  } else {
    grid.innerHTML = `
      <div class="dim-box"><div class="dim-val">${formatMeasure(spec.lengthCubits, u)}</div><div class="dim-lbl">Length</div></div>
      <div class="dim-box"><div class="dim-val">${formatMeasure(spec.widthCubits, u)}</div><div class="dim-lbl">Width</div></div>
      <div class="dim-box"><div class="dim-val">${formatMeasure(spec.heightCubits, u)}</div><div class="dim-lbl">Height</div></div>`;
  }

  document.getElementById("stMaterials").innerHTML = spec.materials
    .map((m) => `<span class="badge info">${escapeHtml(m)}</span>`)
    .join("");
}

function showHotspotDetail(hs) {
  document.getElementById("hsTitle").textContent = `${hs.num}. ${hs.title}`;
  document.getElementById("hsRef").textContent = hs.ref;
  document.getElementById("hsDesc").textContent = hs.desc;
  document.getElementById("hotspotDetail").classList.add("open");
}

// ---------------- Place Detail Drawer ----------------
function openPlaceDrawer(p) {
  const meta = CATEGORY_META[p.cat] || CATEGORY_META.other;
  document.getElementById("drName").textContent = p.name;
  document.getElementById("drSub").textContent = `${meta.label}${p.modernName ? " · Modern: " + p.modernName : ""}`;

  const confClass = p.conf >= 500 ? "ok" : p.conf >= 200 ? "warn" : "err";
  const confLabel = p.conf >= 500 ? "High confidence" : p.conf >= 200 ? "Moderate / debated" : p.conf > 0 ? "Uncertain" : "Unlocated";
  const testBadges = [
    p.ot ? `<span class="badge info">Old Testament</span>` : "",
    p.nt ? `<span class="badge purple">New Testament</span>` : "",
  ].join("");

  let photoHtml = "";
  if (p.img && p.img.url) {
    photoHtml = `
      <div>
        <img class="drawer-photo" src="${escapeHtml(p.img.url)}" alt="${escapeHtml(p.name)}" loading="lazy" onerror="this.parentElement.style.display='none'" />
        <div class="drawer-photo-credit">${escapeHtml(p.img.desc || p.name)} · Photo: <a href="${escapeHtml(p.img.creditUrl || "#")}" target="_blank" rel="noopener">${escapeHtml(p.img.credit || "Wikimedia Commons")}</a> (${escapeHtml(p.img.license || "CC")})</div>
      </div>`;
  }

  const versesHtml = (p.verses || []).length
    ? `<div class="verse-chips">${p.verses.map((v) => `<span class="verse-chip">${escapeHtml(v.ref)}</span>`).join("")}</div>` +
      (p.vCount > p.verses.length ? `<div style="font-size:11px;color:#94a3b8;margin-top:5px">+ ${p.vCount - p.verses.length} more Scripture references</div>` : "")
    : `<div style="color:#94a3b8;font-size:12px">No indexed verses.</div>`;

  const altsHtml = (p.alts || []).length
    ? `<div class="panel-card"><h3 class="panel-title">Alternate Identifications</h3>${p.alts.map((a) => `<div style="display:flex;justify-content:space-between;font-size:12px;padding:3px 0;border-bottom:1px solid rgba(45,51,72,.5)"><span>${escapeHtml(a.modernName)}</span><span class="mono" style="color:#fbbf24">score ${a.score}</span></div>`).join("")}</div>`
    : "";

  const links = [];
  if (p.links?.wikidata) links.push(`<a class="btn sm" target="_blank" rel="noopener" href="https://www.wikidata.org/wiki/${encodeURIComponent(p.links.wikidata)}">Wikidata</a>`);
  if (p.slug) links.push(`<a class="btn sm" target="_blank" rel="noopener" href="https://www.openbible.info/geo/ancient/${encodeURIComponent(p.id)}/${encodeURIComponent(p.slug)}">OpenBible.info</a>`);
  if (p.lat != null) {
    links.push(`<button class="btn sm primary" id="drFly2d">Focus 2D</button>`);
    links.push(`<button class="btn sm" id="drFly3d">Focus 3D</button>`);
  }

  document.getElementById("drBody").innerHTML = `
    ${photoHtml}
    <div style="display:flex;flex-wrap:wrap;gap:5px">
      <span class="badge ${confClass}">${confLabel}${p.conf ? ` (${p.conf})` : ""}</span>
      <span class="badge warn">${p.vCount} verse${p.vCount === 1 ? "" : "s"}</span>
      ${testBadges}
      ${p.hasGeom ? `<span class="badge info">Mapped Polygon/Path</span>` : ""}
    </div>

    <div class="btn-row">${links.join("")}</div>

    <div class="panel-card">
      <h3 class="panel-title">Geographic Details</h3>
      <div class="kv-grid">
        <span class="kv-key">Coordinates</span><span class="kv-val mono">${p.lat != null ? `${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}` : "Not geocoded"}</span>
        <span class="kv-key">Types</span><span class="kv-val">${escapeHtml((p.types || []).join(", "))}</span>
        <span class="kv-key">Modern ID</span><span class="kv-val">${escapeHtml(p.modernName || "—")}</span>
        <span class="kv-key">Books (${p.books.length})</span><span class="kv-val">${escapeHtml(p.books.slice(0, 10).map((b) => BOOK_NAMES[b] || b).join(", "))}${p.books.length > 10 ? "…" : ""}</span>
        ${(p.altNames || []).length ? `<span class="kv-key">Alt Names</span><span class="kv-val">${escapeHtml(p.altNames.join(", "))}</span>` : ""}
      </div>
    </div>

    ${p.comment ? `<div class="panel-card"><h3 class="panel-title">Scholarly Note</h3><div style="font-size:12px;color:#cbd5e1">${escapeHtml(p.comment)}</div></div>` : ""}
    ${altsHtml}

    <div class="panel-card">
      <h3 class="panel-title">Key Scripture Mentions</h3>
      ${versesHtml}
    </div>
  `;

  document.getElementById("drFly2d")?.addEventListener("click", () => {
    switchView("map2d");
    map2d.flyToPlace(p, 10);
  });
  document.getElementById("drFly3d")?.addEventListener("click", async () => {
    await switchView("globe3d");
    globe3d.flyToPlace(p);
  });

  document.getElementById("detailDrawer").classList.add("open");
}

// ---------------- Data Explorer ----------------
function renderExplorerKpis() {
  const located = state.places.filter((p) => p.lat != null).length;
  const geomCount = state.geometries?.features?.length || 0;
  const structCount = state.places.filter((p) => p.cat === "structure").length;
  const bookSet = new Set();
  state.places.forEach((p) => p.books.forEach((b) => bookSet.add(b)));

  const items = [
    { val: state.places.length.toLocaleString(), lbl: "Total Biblical Places" },
    { val: located.toLocaleString(), lbl: "Geocoded Coordinates" },
    { val: geomCount.toLocaleString(), lbl: "Rivers / Regions Shapes" },
    { val: `${structCount} + ${STRUCTURES.length}`, lbl: "Sites + 3D Structures" },
    { val: state.sources.count.toLocaleString(), lbl: "Scholarly Sources" },
    { val: bookSet.size, lbl: "Bible Books Indexed" },
  ];
  document.getElementById("explorerKpis").innerHTML = items
    .map((x) => `<div class="kpi-card"><div class="kpi-val">${x.val}</div><div class="kpi-lbl">${x.lbl}</div></div>`)
    .join("");
}

function getExplorerRows() {
  const q = state.explorerQuery.trim().toLowerCase();
  if (state.explorerTab === "sources") {
    return state.sources.sources.filter((s) =>
      !q || s.name.toLowerCase().includes(q) || (s.contributors || []).join(" ").toLowerCase().includes(q)
    );
  }
  let rows = state.places;
  if (state.explorerTab === "structures") {
    rows = rows.filter((p) => p.cat === "structure");
  }
  if (q) {
    rows = rows.filter((p) =>
      p.name.toLowerCase().includes(q) ||
      (p.modernName || "").toLowerCase().includes(q) ||
      (p.types || []).join(" ").toLowerCase().includes(q) ||
      (p.books || []).some((b) => (BOOK_NAMES[b] || b).toLowerCase().includes(q)) ||
      (p.verses || []).some((v) => v.ref.toLowerCase().includes(q))
    );
  }
  const key = state.sortKey;
  const dir = state.sortDir;
  return [...rows].sort((a, b) => {
    const va = a[key] ?? "";
    const vb = b[key] ?? "";
    if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
    return String(va).localeCompare(String(vb)) * dir;
  });
}

function renderExplorerTable() {
  const thead = document.getElementById("explorerThead");
  const tbody = document.getElementById("explorerTbody");
  const rows = getExplorerRows();

  if (state.explorerTab === "sources") {
    thead.innerHTML = `<tr><th>Source Title</th><th>Year</th><th>Type</th><th>Contributors</th></tr>`;
    tbody.innerHTML = rows.slice(0, 450).map((s) => `
      <tr>
        <td style="font-weight:600;color:#f8fafc">${escapeHtml(s.name)}</td>
        <td class="mono">${escapeHtml(s.year || "—")}</td>
        <td><span class="badge info">${escapeHtml(s.type || "ref")}</span></td>
        <td style="color:#94a3b8">${escapeHtml((s.contributors || []).join(", ") || "—")}</td>
      </tr>`).join("");
    return;
  }

  thead.innerHTML = `
    <tr>
      <th data-sort="name">Ancient Place</th>
      <th data-sort="cat">Category</th>
      <th data-sort="modernName">Modern ID</th>
      <th>Testament</th>
      <th data-sort="vCount">Verses</th>
      <th data-sort="conf">Confidence</th>
      <th>Coordinates</th>
    </tr>`;
  thead.querySelectorAll("th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const k = th.dataset.sort;
      if (state.sortKey === k) state.sortDir *= -1;
      else { state.sortKey = k; state.sortDir = k === "name" ? 1 : -1; }
      renderExplorerTable();
    });
  });

  tbody.innerHTML = rows.slice(0, 600).map((p) => {
    const meta = CATEGORY_META[p.cat] || CATEGORY_META.other;
    const tLabel = p.ot && p.nt ? "OT & NT" : p.ot ? "OT" : p.nt ? "NT" : "—";
    const confCls = p.conf >= 500 ? "ok" : p.conf >= 200 ? "warn" : "err";
    return `
      <tr data-pid="${p.id}">
        <td style="font-weight:600;color:#f8fafc">${escapeHtml(p.name)}</td>
        <td><span class="badge info" style="border-color:${meta.color}40;color:${meta.color}">${escapeHtml(meta.label)}</span></td>
        <td style="color:#cbd5e1">${escapeHtml(p.modernName || "—")}</td>
        <td class="mono">${tLabel}</td>
        <td class="mono" style="color:#fbbf24">${p.vCount}</td>
        <td><span class="badge ${confCls}">${p.conf || "—"}</span></td>
        <td class="mono" style="color:#94a3b8">${p.lat != null ? `${p.lat.toFixed(3)}, ${p.lng.toFixed(3)}` : "Unlocated"}</td>
      </tr>`;
  }).join("");

  tbody.querySelectorAll("tr[data-pid]").forEach((tr) => {
    tr.addEventListener("click", () => {
      const p = state.places.find((x) => x.id === tr.dataset.pid);
      if (p) openPlaceDrawer(p);
    });
  });
}

function downloadFile(name, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  URL.revokeObjectURL(url);
  toast(`Exported ${name}`);
}

// ---------------- Event Bindings ----------------
function bindEvents() {
  // View tabs
  document.querySelectorAll(".view-tab").forEach((btn) =>
    btn.addEventListener("click", () => switchView(btn.dataset.view))
  );

  // Region presets (2D)
  document.querySelectorAll("#regionPresets2d .chip").forEach((btn) =>
    btn.addEventListener("click", () => {
      document.querySelectorAll("#regionPresets2d .chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      map2d.setPresetView(btn.dataset.preset);
    })
  );

  // Basemap & Layer toggles
  document.getElementById("basemapSelect").addEventListener("change", (e) => map2d.setBasemap(e.target.value));
  document.getElementById("toggleGeoms").addEventListener("change", (e) => map2d.setGeometriesVisible(e.target.checked));
  document.getElementById("toggleTribes").addEventListener("change", (e) => map2d.setTribesVisible(e.target.checked));

  // Category reset toggle
  document.getElementById("catActionReset").addEventListener("click", () => {
    const allOn = state.activeCategories.size === Object.keys(CATEGORY_META).length;
    if (allOn) {
      state.activeCategories.clear();
      document.querySelectorAll("#categoryChips .chip").forEach((c) => c.classList.remove("active"));
      document.getElementById("catActionReset").textContent = "show all";
    } else {
      Object.keys(CATEGORY_META).forEach((k) => state.activeCategories.add(k));
      document.querySelectorAll("#categoryChips .chip").forEach((c) => c.classList.add("active"));
      document.getElementById("catActionReset").textContent = "all";
    }
    applyFilters(true);
  });

  // Scripture filters
  document.getElementById("testamentSelect").addEventListener("change", (e) => {
    state.testament = e.target.value; applyFilters(true);
  });
  document.getElementById("bookSelect").addEventListener("change", (e) => {
    state.book = e.target.value; applyFilters(true);
  });
  document.getElementById("minVersesRange").addEventListener("input", (e) => {
    state.minVerses = Number(e.target.value);
    document.getElementById("minVersesVal").textContent = e.target.value;
    applyFilters(true);
  });

  // Journey controls
  document.getElementById("clearJourneyBtn").addEventListener("click", () => selectJourney(null));
  document.getElementById("clearGlobeJourney").addEventListener("click", () => selectJourney(null));
  document.getElementById("jhCloseBtn").addEventListener("click", () => selectJourney(null));
  document.getElementById("jhPrevBtn").addEventListener("click", () => {
    const j = JOURNEYS.find((x) => x.id === state.journeyId);
    if (!j) return;
    const idx = (state.journeyStopIdx - 1 + j.stops.length) % j.stops.length;
    updateJourneyHud(j, idx);
    map2d.focusJourneyStop(idx);
  });
  document.getElementById("jhNextBtn").addEventListener("click", () => {
    const j = JOURNEYS.find((x) => x.id === state.journeyId);
    if (!j) return;
    const idx = (state.journeyStopIdx + 1) % j.stops.length;
    updateJourneyHud(j, idx);
    map2d.focusJourneyStop(idx);
  });

  // Globe controls
  document.querySelectorAll("#globeTexBtns .chip").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#globeTexBtns .chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      globe3d.setTextureMode(b.dataset.tex);
    })
  );
  document.getElementById("toggleGlobeRotate").addEventListener("change", (e) => globe3d.setAutoRotate(e.target.checked));
  document.querySelectorAll("#globePresets .chip").forEach((b) =>
    b.addEventListener("click", () => globe3d.flyToLatLng(Number(b.dataset.lat), Number(b.dataset.lng), Number(b.dataset.dist)))
  );
  document.getElementById("globeEraSelect").addEventListener("change", (e) => selectEra(e.target.value));

  // Structures controls
  document.getElementById("toggleCutaway").addEventListener("change", (e) => structs3d.setCutaway(e.target.checked));
  document.getElementById("toggleHotspots").addEventListener("change", (e) => structs3d.setHotspotsVisible(e.target.checked));
  document.getElementById("unitSelect").addEventListener("change", (e) => {
    state.measureUnit = e.target.value;
    const spec = STRUCTURES.find((s) => s.id === state.structId);
    if (spec) updateStructureInfo(spec);
  });
  document.querySelectorAll("#moodBtns .chip").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#moodBtns .chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      structs3d.setMood(b.dataset.mood);
    })
  );
  document.querySelectorAll("#structCamBtns .chip").forEach((b) =>
    b.addEventListener("click", () => structs3d.setCameraPreset(b.dataset.cam))
  );
  document.getElementById("hsCloseBtn").addEventListener("click", () => document.getElementById("hotspotDetail").classList.remove("open"));

  // Drawer close
  document.getElementById("drClose").addEventListener("click", () => document.getElementById("detailDrawer").classList.remove("open"));

  // Global search dropdown
  const gs = document.getElementById("globalSearch");
  const dd = document.getElementById("searchDropdown");
  gs.addEventListener("input", () => {
    const q = gs.value.trim().toLowerCase();
    if (!q) { dd.classList.remove("open"); return; }
    const hits = [];
    // Search 3D structures first
    STRUCTURES.filter((s) => s.name.toLowerCase().includes(q) || s.ref.toLowerCase().includes(q))
      .slice(0, 3)
      .forEach((s) => hits.push({ kind: "struct", s }));
    // Then biblical places
    state.places.filter((p) =>
      p.name.toLowerCase().includes(q) ||
      (p.modernName || "").toLowerCase().includes(q) ||
      (p.altNames || []).some((n) => n.toLowerCase().includes(q))
    ).slice(0, 14).forEach((p) => hits.push({ kind: "place", p }));

    if (!hits.length) {
      dd.innerHTML = `<div class="search-item"><span class="search-item-meta">No matches for "${escapeHtml(q)}"</span></div>`;
    } else {
      dd.innerHTML = hits.map((h) => {
        if (h.kind === "struct") {
          return `<div class="search-item" data-sid="${h.s.id}">
            <div><div class="search-item-name">🏛 ${escapeHtml(h.s.name)}</div><div class="search-item-meta">3D Structure · ${escapeHtml(h.s.ref)}</div></div>
            <span class="badge warn">3D Model</span></div>`;
        }
        const meta = CATEGORY_META[h.p.cat] || CATEGORY_META.other;
        return `<div class="search-item" data-pid="${h.p.id}">
          <div><div class="search-item-name">${escapeHtml(h.p.name)}</div><div class="search-item-meta">${escapeHtml(meta.label)}${h.p.modernName ? " · " + escapeHtml(h.p.modernName) : ""}</div></div>
          <span class="badge info">${h.p.vCount}v</span></div>`;
      }).join("");
      dd.querySelectorAll(".search-item").forEach((el) => {
        el.addEventListener("click", async () => {
          dd.classList.remove("open");
          if (el.dataset.sid) {
            await switchView("structures3d");
            selectStructure(el.dataset.sid);
          } else if (el.dataset.pid) {
            const p = state.places.find((x) => x.id === el.dataset.pid);
            if (p) {
              openPlaceDrawer(p);
              if (state.view === "globe3d") globe3d.flyToPlace(p);
              else { await switchView("map2d"); map2d.flyToPlace(p, 10); }
            }
          }
        });
      });
    }
    dd.classList.add("open");
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".global-search-wrap")) dd.classList.remove("open");
  });

  // Data Explorer controls
  document.querySelectorAll("#explorerTabBtns .chip").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#explorerTabBtns .chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.explorerTab = b.dataset.tab;
      renderExplorerTable();
    })
  );
  document.getElementById("explorerSearch").addEventListener("input", (e) => {
    state.explorerQuery = e.target.value;
    renderExplorerTable();
  });
  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    const rows = getExplorerRows();
    if (state.explorerTab === "sources") {
      const csv = ["Name,Year,Type,Contributors", ...rows.map((s) => `"${(s.name || "").replace(/"/g,'""')}",${s.year || ""},${s.type || ""},"${(s.contributors||[]).join("; ")}"`)].join("\n");
      downloadFile("biblical-sources.csv", csv, "text/csv");
    } else {
      const csv = ["Name,Category,ModernID,Testament,Verses,Confidence,Lat,Lng", ...rows.map((p) => `"${p.name.replace(/"/g,'""')}",${p.cat},"${(p.modernName||"").replace(/"/g,'""')}",${p.ot&&p.nt?"OT+NT":p.ot?"OT":p.nt?"NT":""},${p.vCount},${p.conf},${p.lat??""},${p.lng??""}`)].join("\n");
      downloadFile("biblical-places.csv", csv, "text/csv");
    }
  });
  document.getElementById("exportJsonBtn").addEventListener("click", () => {
    const rows = getExplorerRows();
    downloadFile(`biblical-${state.explorerTab}.json`, JSON.stringify(rows, null, 2), "application/json");
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") {
      if (e.key === "Escape") { e.target.blur(); dd.classList.remove("open"); }
      return;
    }
    if (e.key === "/") { e.preventDefault(); gs.focus(); }
    else if (e.key === "Escape") { document.getElementById("detailDrawer").classList.remove("open"); }
    else if (e.key === "1") switchView("map2d");
    else if (e.key === "2") switchView("globe3d");
    else if (e.key === "3") switchView("structures3d");
    else if (e.key === "4") switchView("explorer");
  });
}

boot();
