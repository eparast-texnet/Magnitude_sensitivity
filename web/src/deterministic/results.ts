// Result panel of the deterministic page: plan image, 3D surface, downloads.

import { Json, ROUTES, postForPng, postJson } from "../shared/api";
import { isoExporter, mountIso, selectIsoLevel, setStationInfo } from "../shared/scene3d";
import { saveBlob } from "../shared/png-export";
import { byId, checkedValue, explainFetch, setStatus } from "./dom";
import { checkedLayers, layersSignature } from "./layers";

let currentRun: string | null = null;
let stationsUrl = "";
// The map layers the server last received for this run, so a view request sends them only when they change.
let layersSent = "";

export function hasRun(): boolean {
  return currentRun !== null;
}
export function markLayersSent(signature: string): void {
  layersSent = signature;
}
function stationLabelsOn(): boolean {
  return byId<HTMLInputElement>("station_labels").checked;
}

/** The "Stations in the area" table: Mw at each station for the depth on show. */
function showStationTable(stations: Json[], depthM: number): void {
  // mw is null for a station beyond the calculated grid (area filter off).
  const rows = stations.slice(0, 25).map((r: Json) =>
    '<tr><td>' + r.name + '</td><td>' + r.noise.toExponential(2) + '</td><td>' +
    (r.mw == null ? "—" : r.mw.toFixed(2)) + '</td></tr>'
  ).join("");
  let more = stations.length > 25 ? '<p class="hint">Showing 25 of ' + stations.length + '.</p>' : "";
  if (stations.some((r: Json) => r.mw == null)) {
    more += '<p class="hint">— : the station is outside the calculated area, so the map has no Mw there.</p>';
  }
  // stations_url is relative to the page and is used as given; the query defeats the browser cache.
  byId("table_wrap").innerHTML =
    '<p><a href="' + stationsUrl + "?t=" + Date.now() + '">Download station table</a></p>' +
    '<table><thead><tr><th>Station</th><th>u (m/s)</th><th>Mw at station (' + metres(depthM) + ' m)</th></tr></thead><tbody>' +
    rows + '</tbody></table>' + more;
}

/** Hover line of each station in the 3D view: its Mw at the depth on show. */
function stationLines(stations: Json[] | undefined, depthM: number): (string | null)[] | null {
  if (!stations) return null;
  return stations.map((r: Json) => r.mw == null ? "Outside the calculated area" : "Mw " + r.mw.toFixed(2) + " at " + metres(depthM) + " m");
}

/** Say so when the chosen isosurface level does not cross the volume. */
function showIsoNote(data: Json): void {
  const note = document.getElementById("iso_msg");
  if (!note) return;
  const empty = !!(data.mesh && data.mesh.empty);
  note.hidden = !empty;
  if (!empty) return;
  const range = data.volume_mw;
  note.textContent = range
    ? "No surface at Mw " + data.iso_mw + ": the volume runs from Mw " + range.min.toFixed(2) +
      " to " + range.max.toFixed(2) + ". Choose a level in that range."
    : "No surface at Mw " + data.iso_mw + ". Choose another level.";
}

/** Depths are shown to the metre. A coarsened depth step gives levels such as
 * 1477.8918800354004 m; the option keeps the exact value, only the label is rounded. */
function metres(value: number | string): string {
  return String(Math.round(Number(value)));
}

function optionList(values: (number | string)[], selected: number | string,
                    label: (value: number | string) => string = String): string {
  return values.map(value => {
    const on = Math.abs(Number(value) - Number(selected)) < 1e-6 ? " selected" : "";
    return "<option value=\"" + value + "\"" + on + ">" + label(value) + "</option>";
  }).join("");
}

export function showPlots(data: Json): void {
  currentRun = data.run_id;
  stationsUrl = data.stations_url;
  showStationTable(data.stations, data.depth_m);
  const three = data.stats.view_mode === "3d";
  const depthOptions = optionList(data.depths, data.depth_m, metres);
  // plan_url is relative to the page ("api/deterministic/results/<id>/mw.png") and is used as given.
  let html = '<div class="plot-block"><label for="result_depth">Depth (m)</label><select id="result_depth">' +
    depthOptions + '</select><img id="plan_img" alt="Plan view" src="' + data.plan_url + "?t=" + Date.now() + '">' +
    '<div class="actions"><button type="button" class="secondary" id="download_plan">Download plan (1200 dpi)</button></div></div>';
  if (three) {
    html += '<div class="plot-block"><label for="result_iso">Isosurface Mw</label><select id="result_iso">' +
      optionList(data.iso_levels, data.iso_mw) + '</select><p id="iso_msg" class="hint" hidden></p><div id="iso_view"></div>' +
      '<div class="actions"><button type="button" class="secondary" id="download_iso">Download 3D (1200 dpi)</button></div></div>';
  }
  byId("maps").innerHTML = html;
  byId("result_depth").addEventListener("change", refreshView);
  byId("download_plan").addEventListener("click", downloadPlan);
  if (three) {
    byId("result_iso").addEventListener("change", changeIso);
    mountIso(byId("iso_view"), data.mesh, {
      geo: data.geo, shells: data.shells, stationInfo: stationLines(data.stations, data.depth_m),
      labels: stationLabelsOn(), overlay: data.scene_layers || null
    }).catch(err => setStatus("Could not load the 3D view: " + explainFetch(err), true));
    showIsoNote(data);
    byId("download_iso").addEventListener("click", downloadIso);
  }
}

async function downloadPlan(): Promise<void> {
  if (!currentRun) return;
  const btn = byId<HTMLButtonElement>("download_plan");
  btn.disabled = true;
  setStatus("Preparing the 1200 dpi plan…");
  try {
    const body = { run_id: currentRun, depth: byId<HTMLSelectElement>("result_depth").value };
    const blob = await postForPng(ROUTES.deterministic.figure, body, "Could not build the figure");
    saveBlob(blob, "magnitude_sensitivity_1200dpi.png");
    setStatus("Plan figure downloaded at 1200 dpi.");
  } catch (err) {
    setStatus(explainFetch(err), true);
  } finally {
    btn.disabled = false;
  }
}

async function downloadIso(): Promise<void> {
  const view = document.getElementById("iso_view");
  const btn = byId<HTMLButtonElement>("download_iso");
  const exporter = isoExporter(view);
  if (!view || !exporter) {
    setStatus("Show the 3D surface first.", true);
    return;
  }
  btn.disabled = true;
  setStatus("Preparing the 1200 dpi 3D figure…");
  try {
    const exported = await exporter();
    saveBlob(exported.blob, "magnitude_isosurface_" + exported.dpi + "dpi.png");
    setStatus(exported.dpi >= 1200
      ? "3D figure downloaded at 1200 dpi."
      : "3D figure downloaded at " + exported.dpi + " dpi, the highest this graphics card can draw.");
  } catch (err) {
    setStatus(explainFetch(err), true);
  } finally {
    btn.disabled = false;
  }
}

/** A level that is one of the run's shells is shown at once; any other asks the server. */
function changeIso(): void {
  const level = Number(byId<HTMLSelectElement>("result_iso").value);
  if (selectIsoLevel(document.getElementById("iso_view"), level)) {
    const note = document.getElementById("iso_msg");
    if (note) note.hidden = true;
    return;
  }
  refreshView();
}

/** Redraw the run's figures for the depth, level and display settings on the page. */
export async function refreshView(): Promise<void> {
  const body: Record<string, unknown> = {
    run_id: currentRun,
    depth: byId<HTMLSelectElement>("result_depth").value,
    station_labels: stationLabelsOn(),
    map_style: checkedValue("map_style")
  };
  const iso = document.getElementById("result_iso") as HTMLSelectElement | null;
  if (iso) body.iso_mw = iso.value;
  const layers = layersSignature();
  if (layers !== layersSent) body.overlays = checkedLayers();
  setStatus("Updating the figure…");
  try {
    const data = await postJson(ROUTES.deterministic.view, body, "Could not update the figure");
    layersSent = layers;
    byId<HTMLImageElement>("plan_img").src = data.plan_url + "?t=" + Date.now();
    const view = document.getElementById("iso_view");
    if (view && data.mesh) {
      // The shells belong to the run and do not change with the depth or level: keep them.
      await mountIso(view, data.mesh, {
        geo: data.geo, stationInfo: stationLines(data.stations, data.depth_m), labels: stationLabelsOn(),
        overlay: data.scene_layers || null
      });
      showIsoNote(data);
    } else if (view && data.stations) {
      setStationInfo(view, stationLines(data.stations, data.depth_m));
    }
    if (data.stations) showStationTable(data.stations, data.depth_m);
    if (data.stats && data.stats.mw_min != null) {
      const line = document.querySelector("#stats .hint");
      if (line) {
        line.textContent = (line.textContent || "").replace(/Mw [-0-9.]+ to [-0-9.]+ \(median [-0-9.]+\)/,
          "Mw " + data.stats.mw_min.toFixed(2) + " to " + data.stats.mw_max.toFixed(2) +
          " (median " + data.stats.mw_median.toFixed(2) + ")");
      }
    }
    setStatus("Finished.");
  } catch (err) {
    setStatus(explainFetch(err), true);
  }
}
