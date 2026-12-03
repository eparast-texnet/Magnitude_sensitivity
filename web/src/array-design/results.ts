// Results: the designs table, magnitude-sensitivity scenarios, the focused-area
// statistics, the station optimizer and the 3D isosurface.

import { Json, ROUTES, jobSnapshot, postJson } from "../shared/api";
import { designCsvText } from "../shared/csv";
import { mountIso, selectIsoLevel } from "../shared/scene3d";
import { downloadText } from "../shared/png-export";
import { aoiMode, byId, domain, explain, field, geoBounds, num, projectSlug, setStatus } from "./dom";
import {
  FocusSpec, bestScenarioIndex, cloneScenarios, focusKey as keyOf, focusMetres as metresOf,
  ratioText, stationName, thinnedAxes,
} from "./logic";
import { render, syncSensChrome } from "./render";
import { S, syncBucket } from "./state";

/** The focused area in grid metres, or null when none is set. */
export function focusMetres(): FocusSpec | null {
  const box = (S.result && S.result.bounds) ? S.result.bounds : geoBounds();
  return metresOf(S.focus, S.area, box);
}
function focusKey(): string {
  return keyOf(focusMetres());
}
function attachFocus<T extends Record<string, unknown>>(payload: T): T {
  const spec = focusMetres();
  if (spec) (payload as Record<string, unknown>).focus = spec;
  return payload;
}

/** East and north axes of the magnitude grid on screen. */
export function viewAxes(): { x: number[]; y: number[] } | null {
  const result = S.result;
  const sensResult = S.sensResult;
  if (sensResult && sensResult.view_x && sensResult.view_y) {
    return { x: sensResult.view_x, y: sensResult.view_y };
  }
  if (!result || !sensResult || !sensResult.grids) return null;
  const grid = sensResult.grids.find((item: Json) => item && item.length && item[0]);
  if (!grid || !result.x || !result.y) return null;
  const ny = grid.length;
  const nx = grid[0].length;
  return thinnedAxes(result.x, result.y, nx, ny);
}

function relabelScenarios(): void {
  const pick = document.getElementById("scenario_pick") as HTMLSelectElement | null;
  const sensResult = S.sensResult;
  if (pick && sensResult && pick.options.length === (sensResult.scenarios || []).length) {
    sensResult.scenarios.forEach((scenario: Json, index: number) => {
      const mark = sensResult.best === index ? " (lowest max)" : "";
      pick.options[index].text = "Scenario " + (index + 1) + mark + " — " + ratioText(scenario);
    });
  }
}

// Median / Max for a new focus come from the server on the full grid.
// The map in the page is thinned, so it is not used for these numbers.
let focusStatsSeq = 0;
let focusStatsTimer: ReturnType<typeof setTimeout> | null = null;
export function applyFocusToScenarios(): void {
  const sensResult = S.sensResult;
  if (!sensResult || !sensResult.baseScenarios) return;
  if (focusStatsTimer) { clearTimeout(focusStatsTimer); focusStatsTimer = null; }
  focusStatsSeq += 1;
  const key = focusKey();
  if (key === (sensResult.statKey || "")) {
    sensResult.pending = false;
    sensResult.scenarios = cloneScenarios(sensResult.baseScenarios);
    sensResult.best = bestScenarioIndex(sensResult.scenarios);
    relabelScenarios();
    return;
  }
  const seq = focusStatsSeq;
  sensResult.pending = true;
  setStatus("Updating Median (Mw) / Max (Mw)…");
  focusStatsTimer = setTimeout(() => { focusStatsTimer = null; fetchFocusStats(seq); }, 350);
}
async function fetchFocusStats(seq: number): Promise<void> {
  const result = S.result;
  const target = S.sensResult;
  if (!result || !target) return;
  const payload = Object.assign({
    x: result.x, y: result.y, weight: result.weight, area: result.area || null,
    designs: result.designs.map((design: Json) => ({ stations: design.stations })),
    stats_only: true
  }, target.physics || sensPayload());
  attachFocus(payload);
  try {
    const data = await postJson(ROUTES.arrayDesign.sensitivity, payload, "Could not update Median / Max");
    if (seq !== focusStatsSeq || target !== S.sensResult) return;
    target.scenarios = data.scenarios;
    target.best = data.best;
    target.pending = false;
    relabelScenarios();
    setStatus(S.focus ? "Median (Mw) / Max (Mw) updated for the focused area." : "Median (Mw) / Max (Mw) updated.");
  } catch (err) {
    if (seq !== focusStatsSeq || target !== S.sensResult) return;
    target.scenarios = target.scenarios.map(() => ({ median: null, maximum: null, ratio: null, empty: true }));
    target.pending = false;
    relabelScenarios();
    setStatus(explain(err), true);
  }
  render();
}

export function showResult(data: Json): void {
  S.result = data;
  S.shown = data.best;
  S.sensResult = null;
  syncSensChrome();
  syncBucket();
  const pick = byId<HTMLSelectElement>("design_pick");
  pick.innerHTML = data.designs.map((d: Json, i: number) =>
    "<option value=\"" + i + "\">Design " + (i + 1) + (i === data.best ? " (best)" : "") + " — " + d.azimuth.toFixed(0) + "°</option>"
  ).join("");
  pick.value = String(S.shown);
  const passed = data.designs.filter((d: Json) => d.meets_azimuth).length;
  let centerText = "";
  if (data.mode === "map" && data.center_ll) {
    centerText = " Center latitude " + data.center_ll[0].toFixed(3) + ", longitude " + data.center_ll[1].toFixed(3) + ".";
  } else {
    centerText = " Center " + Math.round(data.center[0]) + " m east, " + Math.round(data.center[1]) + " m north.";
  }
  byId("stats").textContent =
    "Designs: " + data.designs.length + ". Meeting the azimuth criterion: " + passed +
    ". Best azimuth " + data.designs[data.best].azimuth.toFixed(1) + "°." + centerText;
  const rows = data.designs.map((d: Json, i: number) =>
    "<tr><td>" + (i + 1) + "</td><td>" + d.azimuth.toFixed(1) + "</td><td>" + (d.meets_azimuth ? "yes" : "no") +
    "</td><td>" + d.stations.length + "</td></tr>"
  ).join("");
  const best = data.designs[data.best];
  const href = "data:text/csv;charset=utf-8," + encodeURIComponent(designCsvText(best, data.mode));
  byId("export_design").hidden = false;
  byId("table_wrap").innerHTML =
    "<p><a href=\"" + href + "\" download=\"" + projectSlug() + "_best.csv\">Download best design</a></p>" +
    "<table><thead><tr><th>Design</th><th>Azimuth (°)</th><th>Meets criterion</th><th>Stations</th></tr></thead><tbody>" +
    rows + "</tbody></table>";
  byId("log").textContent = data.log;
  refreshMoveList();
  render();
}

function selectScenario(index: number): void {
  S.shown = index;
  const designPick = byId<HTMLSelectElement>("design_pick");
  if (designPick.options.length) designPick.value = String(index);
  const scenarioPick = byId<HTMLSelectElement>("scenario_pick");
  if (scenarioPick.options.length) scenarioPick.value = String(index);
  syncBucket();
  refreshMoveList();
  render();
}

function showScenarios(data: Json): void {
  if (focusStatsTimer) { clearTimeout(focusStatsTimer); focusStatsTimer = null; }
  focusStatsSeq += 1;
  S.sensResult = data;
  S.sensResult.baseScenarios = cloneScenarios(data.scenarios);
  S.sensResult.statKey = focusKey();
  const pick = byId<HTMLSelectElement>("scenario_pick");
  pick.innerHTML = data.scenarios.map((scenario: Json, i: number) =>
    "<option value=\"" + i + "\">Scenario " + (i + 1) + (i === data.best ? " (lowest max)" : "") +
    " — " + ratioText(scenario) + "</option>"
  ).join("");
  byId("plot_bar").hidden = false;
  selectScenario(data.best);
  const best = data.scenarios[data.best];
  setStatus("Magnitude maps ready. Lowest maximum Mw is scenario " + (data.best + 1) + ": " +
    best.median.toFixed(2) + " / " + best.maximum.toFixed(2) + " = " + ratioText(best) + ".");
}

export function refreshMoveList(): void {
  const box = byId("optimize_box");
  const result = S.result;
  if (!result || !result.designs || !result.designs[S.shown]) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const design = result.designs[S.shown];
  const nFixed = design.n_fixed || 0;
  let html = "";
  for (let i = nFixed; i < design.stations.length; i++) {
    html += "<label><input type=\"checkbox\" class=\"move_sta\" value=\"" + i + "\"> " + stationName(i, nFixed) + "</label>";
  }
  byId("move_list").innerHTML = html || "<span class=\"hint\">This design has no proposed stations to move.</span>";
  document.querySelectorAll<HTMLInputElement>(".move_sta").forEach(el => {
    el.addEventListener("change", () => {
      const picked = [...document.querySelectorAll(".move_sta:checked")];
      if (picked.length > 2) {
        el.checked = false;
        byId("opt_status").textContent = "Move 1 or 2 stations at a time.";
        byId("opt_status").className = "hint error";
      }
    });
  });
}

export function sensPayload(): Record<string, number> {
  return {
    u: num("sens_u"), rho: num("sens_rho"), vp: num("sens_vp"), vs: num("sens_vs"),
    q: num("sens_q"), k: num("sens_k"), stress: num("sens_stress"),
    depth: num("sens_depth"), k_sta: num("sens_ksta")
  };
}
function waitMs(ms: number): Promise<void> { return new Promise(resolve => setTimeout(resolve, ms)); }

function applyOptimized(data: Json): void {
  const result = S.result;
  const design = result.designs[S.shown];
  design.stations = data.stations;
  if (data.stations_ll) design.stations_ll = data.stations_ll;
  if (!S.sensResult) {
    S.sensResult = {
      scenarios: result.designs.map(() => ({ median: null, maximum: null, ratio: null })),
      grids: result.designs.map(() => null),
      vmin: data.vmin, vmax: data.vmax, best: S.shown,
      physics: sensPayload()
    };
  }
  const sensResult = S.sensResult;
  sensResult.grids[S.shown] = data.grid;
  sensResult.scenarios[S.shown] = { median: data.median, maximum: data.maximum, ratio: data.ratio };
  // The other scenarios already hold numbers for the current focus, so they become the new baseline.
  sensResult.baseScenarios = cloneScenarios(sensResult.scenarios);
  sensResult.statKey = focusKey();
  sensResult.best = bestScenarioIndex(sensResult.scenarios);
  if (data.view_x && data.view_y) {
    sensResult.view_x = data.view_x;
    sensResult.view_y = data.view_y;
  }
  if (Number.isFinite(sensResult.vmin)) sensResult.vmin = Math.min(sensResult.vmin, data.vmin);
  else sensResult.vmin = data.vmin;
  if (Number.isFinite(sensResult.vmax)) sensResult.vmax = Math.max(sensResult.vmax, data.vmax);
  else sensResult.vmax = data.vmax;
  const pick = byId<HTMLSelectElement>("scenario_pick");
  if (!pick.options.length) {
    pick.innerHTML = result.designs.map((_d: Json, i: number) => "<option value=\"" + i + "\">Scenario " + (i + 1) + "</option>").join("");
  }
  relabelScenarios();
  byId("plot_bar").hidden = false;
  pick.value = String(S.shown);
  render();
  refreshMoveList();
}

let fillingIso = false;
async function loadVolume(): Promise<void> {
  const note = byId("iso_status");
  const result = S.result;
  if (!result || !result.designs || !result.designs[S.shown]) {
    note.textContent = "Run a design first.";
    note.className = "hint error";
    return;
  }
  const btn = byId<HTMLButtonElement>("iso_btn");
  btn.disabled = true;
  note.className = "hint";
  note.textContent = "Calculating the magnitude volume…";
  const design = result.designs[S.shown];
  const payload: Record<string, unknown> = Object.assign({
    x: result.x, y: result.y, weight: result.weight, area: result.area || null,
    stations: design.stations, n_fixed: design.n_fixed,
    // The nested isosurfaces come with the volume; Map mode also sends the bounds for the 3D map.
    shells: true, mode: result.mode || "xy"
  }, sensPayload());
  if (result.mode === "map" && result.bounds) Object.assign(payload, result.bounds);
  const iso = byId<HTMLSelectElement>("iso_mw");
  if (iso.value !== "") payload.iso_mw = Number(iso.value);
  try {
    const data = await postJson(ROUTES.arrayDesign.volume, payload, "Could not build the 3D view");
    if (iso.dataset.ready !== "1") {
      fillingIso = true;
      iso.innerHTML = data.iso_levels.map((value: number) => "<option value=\"" + value + "\">" + value + "</option>").join("");
      iso.value = String(data.iso_mw);
      iso.dataset.ready = "1";
      fillingIso = false;
    }
    await mountIso(byId("iso_view"), data.mesh, { geo: data.geo, shells: data.shells });
    note.textContent = data.mesh.empty
      ? "No surface at Mw " + data.iso_mw + ". Choose another value."
      : "Surface at Mw " + data.iso_mw + ". Drag to rotate. Scroll to zoom.";
  } catch (err) {
    note.textContent = explain(err);
    note.className = "hint error";
  } finally {
    btn.disabled = false;
  }
}

/** Attach the listeners of the results panels. Called once from the page entry. */
export function initResults(): void {
  byId("design_pick").addEventListener("change", () => {
    selectScenario(Number(byId<HTMLSelectElement>("design_pick").value));
  });
  byId("scenario_pick").addEventListener("change", () => {
    selectScenario(Number(byId<HTMLSelectElement>("scenario_pick").value));
  });
  byId("sens_open").addEventListener("click", () => {
    const result = S.result;
    if (!result) { setStatus("Run a design first.", true); return; }
    byId("sens_status").textContent = S.focus
      ? result.designs.length + " scenarios. The colormap covers the design grid. Median / Max uses the focused area."
      : result.designs.length + " scenarios. The colormap covers the design grid. Set a focused area to limit Median / Max.";
    byId("sens_modal").hidden = false;
  });
  byId("sens_close").addEventListener("click", () => {
    byId("sens_modal").hidden = true;
  });
  byId("sens_modal").addEventListener("click", (ev) => {
    if ((ev.target as HTMLElement).id === "sens_modal") byId("sens_modal").hidden = true;
  });
  byId("run_scenarios").addEventListener("click", async () => {
    const result = S.result;
    if (!result) return;
    const btn = byId<HTMLButtonElement>("run_scenarios");
    const note = byId("sens_status");
    btn.disabled = true;
    note.textContent = "Running all scenarios…";
    note.className = "hint";
    const physics = sensPayload();
    const payload = Object.assign({
      x: result.x, y: result.y, weight: result.weight, area: result.area || null,
      designs: result.designs.map((design: Json) => ({ stations: design.stations }))
    }, physics);
    attachFocus(payload);
    try {
      const data = await postJson(ROUTES.arrayDesign.sensitivity, payload, "Magnitude run failed");
      byId("sens_modal").hidden = true;
      data.physics = physics;
      showScenarios(data);
    } catch (err) {
      note.textContent = explain(err);
      note.className = "hint error";
    } finally {
      btn.disabled = false;
    }
  });
  byId("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (S.aoiDraft.length) { setStatus("Close the area you are drawing, or undo its points, before running.", true); return; }
    if (S.rectDrawing) { setStatus("Release the mouse to finish the rectangle.", true); return; }
    if ((aoiMode() === "draw" || aoiMode() === "rectangle" || aoiMode() === "shapefile") && !S.aoi.length) {
      const need = aoiMode() === "rectangle" ? "Drag a rectangle on the map first."
        : aoiMode() === "shapefile" ? "Upload a shapefile first."
        : "Draw the area and close it first.";
      setStatus(need, true);
      return;
    }
    const btn = byId<HTMLButtonElement>("run_btn");
    btn.disabled = true;
    setStatus("Running designs…");
    const payload = {
      mode: S.area,
      spacing: num("spacing"),
      weights: S.weights, fixed: S.fixed,
      brushes: S.brushes,
      aoi: (aoiMode() === "box") ? [] : S.aoi,
      n_new: num("n_new"), min_distance: num("min_distance"), n_iter: num("n_iter"),
      min_azimuth: num("min_azimuth"), seed: field("seed").value
    };
    if (S.area === "map") Object.assign(payload, geoBounds());
    else Object.assign(payload, domain());
    try {
      const data = await postJson(ROUTES.arrayDesign.run, payload, "Run failed");
      showResult(data);
      setStatus("Finished.");
    } catch (err) {
      setStatus(explain(err), true);
      byId("log").textContent = explain(err);
    } finally {
      btn.disabled = false;
    }
  });
  byId("export_design").addEventListener("click", () => {
    const result = S.result;
    if (!result || !result.designs || !result.designs[S.shown]) {
      setStatus("Run a design first.", true);
      return;
    }
    downloadText(projectSlug() + "_design_" + (S.shown + 1) + ".csv", designCsvText(result.designs[S.shown], result.mode), "text/csv");
    setStatus("Exported design " + (S.shown + 1) + ".");
  });
  byId("opt_btn").addEventListener("click", async () => {
    const result = S.result;
    if (!result || !result.designs || !result.designs[S.shown]) return;
    const move = [...document.querySelectorAll<HTMLInputElement>(".move_sta:checked")].map(el => Number(el.value));
    const note = byId("opt_status");
    if (move.length < 1 || move.length > 2) {
      note.textContent = "Choose 1 or 2 proposed stations.";
      note.className = "hint error";
      return;
    }
    const btn = byId<HTMLButtonElement>("opt_btn");
    btn.disabled = true;
    note.className = "hint";
    note.textContent = "Starting the search…";
    const design = result.designs[S.shown];
    const payload: Record<string, unknown> = Object.assign({
      x: result.x, y: result.y, weight: result.weight, area: result.area || null,
      stations: design.stations, n_fixed: design.n_fixed, move,
      min_distance: num("min_distance"), iterations: num("opt_iter"), mode: result.mode
    }, sensPayload());
    const radiusText = field("opt_radius").value.trim();
    if (radiusText) payload.radius = Number(radiusText);
    if (result.mode === "map" && result.bounds) Object.assign(payload, result.bounds);
    attachFocus(payload);
    try {
      const started = await postJson(ROUTES.arrayDesign.optimize, payload, "Could not start the search");
      let data: Json;
      for (;;) {
        data = await jobSnapshot(started.job);
        if (data.state === "running") {
          note.textContent = "Searching " + (data.step || 0) + " of " + (data.total || started.total) + ". Improvements kept: " + (data.accepted || 0) + ".";
          await waitMs(500);
          continue;
        }
        break;
      }
      if (!data.ok || data.state === "error") throw new Error(data.error || "The search failed");
      applyOptimized(data);
      note.className = "hint";
      const reach = data.radius ? " within " + Math.round(data.radius) + " m of the design location." : ".";
      note.textContent = data.improved
        ? "Kept " + data.accepted + " improvement" + (data.accepted === 1 ? "" : "s") + reach + " Median (Mw) / Max (Mw) is now " +
          data.median.toFixed(2) + " / " + data.maximum.toFixed(2) + " = " + ratioText(data) + "."
        : "Finished " + (data.total || data.step) + " tries inside the search radius. None lowered the maximum Mw, so the stations stayed in place.";
    } catch (err) {
      note.textContent = explain(err);
      note.className = "hint error";
    } finally {
      btn.disabled = false;
    }
  });
  byId("iso_btn").addEventListener("click", loadVolume);
  byId("iso_mw").addEventListener("change", () => {
    if (fillingIso) return;
    // A level that is one of the volume's shells is shown at once; any other asks the server.
    const level = Number(byId<HTMLSelectElement>("iso_mw").value);
    if (selectIsoLevel(document.getElementById("iso_view"), level)) {
      const note = byId("iso_status");
      note.className = "hint";
      note.textContent = "Surface at Mw " + level + ".";
      return;
    }
    loadVolume();
  });
}
