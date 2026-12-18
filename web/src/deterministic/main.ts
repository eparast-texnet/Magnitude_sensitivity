// Deterministic page: station file, area, noise, velocity/source and grid inputs.

import "../styles/deterministic.css";
import { Json, ROUTES, checkHealth, postJson } from "../shared/api";
import { UNREACHABLE, byId, checkedValue, explainFetch, fileParts, setStatus, val } from "./dom";
import { checkedLayers, initLayers, layersSignature } from "./layers";
import { hasRun, markLayersSent, refreshView, showPlots } from "./results";

const EXAMPLE = `station,easting,northing
S1,4000,5000
S2,12000,5000
S3,4000,12000
S4,12000,12000
S5,8000,8000
`;
let csvText = "";
let eventsText = "";
let preview: Json = null;

function formData(text: string): Record<string, unknown> {
  const data: Record<string, unknown> = { csv_text: text };
  for (const el of document.querySelectorAll<HTMLInputElement | HTMLSelectElement>("#form [name]")) {
    if (el.type === "radio" && !(el as HTMLInputElement).checked) continue;
    if (el.type === "checkbox") data[el.name] = (el as HTMLInputElement).checked;
    else if (el.type !== "file") data[el.name] = el.value;
  }
  return data;
}
function showAoi(): void {
  const mode = checkedValue("aoi_mode");
  byId("square_fields").hidden = mode !== "square";
  byId("latlon_fields").hidden = mode !== "latlon";
  byId("shp_fields").hidden = mode !== "shapefile";
  byId("alpha_field").hidden = mode === "square";
}
function showView(): void {
  const mode = checkedValue("view_mode");
  const three = mode === "3d";
  byId("d3_fields").hidden = !three;
  byId("d2_hint").hidden = three;
  byId("depth_label").textContent = three
    ? "Plan-view depth (m)"
    : "Calculation depth (m)";
}

async function readPreview(text: string): Promise<void> {
  const body = {
    csv_text: text,
    utm_zone: val("utm_zone"),
    utm_letter: val("utm_letter"),
    coord_mode: checkedValue("coord_mode")
  };
  // Forget the old summary first, so "Fill area" never uses another file's extent.
  preview = null;
  let data: Json;
  try {
    data = await postJson(ROUTES.deterministic.preview, body, "Could not read the station file");
  } catch (err) {
    byId("file_info").textContent = "The station file could not be read with these settings.";
    throw err;
  }
  preview = data;
  const sel = byId<HTMLSelectElement>("noise_column");
  const previous = sel.value;
  sel.innerHTML = "";
  for (const name of data.noise_columns) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    sel.appendChild(opt);
  }
  if (previous) sel.value = previous;
  byId("file_info").textContent =
    data.n_stations + " stations, coordinates: " + data.coord_mode +
    (data.noise_columns.length ? ". Noise columns: " + data.noise_columns.join(", ") : ". No noise column found.");
}

// The filled box is rounded outward, so the stations on its edges stay inside it.
function roundDown(value: number, digits: number): string {
  const f = 10 ** digits;
  return (Math.floor(value * f) / f).toFixed(digits);
}
function roundUp(value: number, digits: number): string {
  const f = 10 ** digits;
  return (Math.ceil(value * f) / f).toFixed(digits);
}

function setField(id: string, value: string): void {
  byId<HTMLInputElement | HTMLSelectElement>(id).value = value;
}

document.querySelectorAll('input[name="aoi_mode"]').forEach(el => {
  el.addEventListener("change", showAoi);
});
document.querySelectorAll('input[name="view_mode"]').forEach(el => {
  el.addEventListener("change", showView);
});
// The summary depends on how the coordinates are read, so read the file again when that changes.
async function refreshPreview(): Promise<void> {
  if (!csvText) return;
  try {
    await readPreview(csvText);
    setStatus("");
  } catch (err) {
    setStatus(explainFetch(err), true);
  }
}
document.querySelectorAll('input[name="coord_mode"]').forEach(el => {
  el.addEventListener("change", refreshPreview);
});
byId("utm_zone").addEventListener("change", refreshPreview);
byId("utm_letter").addEventListener("change", refreshPreview);
showAoi();
showView();

// Display settings: after a run they redraw the map without running again.
function redrawIfRun(): void {
  if (hasRun()) refreshView();
}
byId("station_labels").addEventListener("change", redrawIfRun);
document.querySelectorAll('input[name="map_style"]').forEach(el => {
  el.addEventListener("change", redrawIfRun);
});
initLayers(redrawIfRun);

const EVENTS_HINT = byId("events_info").textContent || "";
function setEvents(text: string, note: string): void {
  eventsText = text;
  byId("events_info").textContent = note;
  byId("events_clear").hidden = !text;
}
byId<HTMLInputElement>("events_file").addEventListener("change", async (ev) => {
  const file = ((ev.target as HTMLInputElement).files || [])[0];
  if (!file) {
    setEvents("", EVENTS_HINT);
    return;
  }
  setEvents(await file.text(), "Event catalog: " + file.name + ". It is drawn on the next run.");
});
function showTexnet(open: boolean): void {
  byId("texnet_fields").hidden = !open;
  byId("texnet_open").hidden = open;
}
byId("texnet_open").addEventListener("click", () => showTexnet(true));
byId("texnet_cancel").addEventListener("click", () => showTexnet(false));
byId("texnet_get").addEventListener("click", async () => {
  const button = byId<HTMLButtonElement>("texnet_get");
  button.disabled = true;
  setStatus("Fetching events from the TexNet catalog…");
  try {
    const data = await postJson(ROUTES.deterministic.catalog, {
      min_magnitude: val("texnet_min_mag"),
      start_date: val("texnet_start") || null,
      end_date: val("texnet_end") || null,
    }, "Could not import the TexNet catalog.");
    byId<HTMLInputElement>("events_file").value = "";
    setEvents(data.csv, data.note + " It is drawn on the next run.");
    showTexnet(false);
    setStatus(data.n_events + " events imported from the TexNet catalog.");
  } catch (err) {
    setStatus(explainFetch(err), true);
  } finally {
    button.disabled = false;
  }
});
byId("events_clear").addEventListener("click", () => {
  byId<HTMLInputElement>("events_file").value = "";
  setEvents("", EVENTS_HINT);
  setStatus("Catalog removed. Run again to take the events off the map.");
});
checkHealth().catch(function () {
  setStatus(UNREACHABLE, true);
});

byId<HTMLInputElement>("stations_file").addEventListener("change", async (ev) => {
  const file = ((ev.target as HTMLInputElement).files || [])[0];
  if (!file) return;
  csvText = await file.text();
  setStatus("Reading " + file.name + "…");
  try {
    await readPreview(csvText);
    setStatus("");
  } catch (err) {
    setStatus(explainFetch(err), true);
  }
});

byId("example_btn").addEventListener("click", async () => {
  csvText = EXAMPLE;
  byId<HTMLInputElement>("stations_file").value = "";
  (document.querySelector('input[name="aoi_mode"][value="square"]') as HTMLInputElement).checked = true;
  // Auto reads the example as easting/northing and still reads a lat/lon file chosen afterwards.
  (document.querySelector('input[name="coord_mode"][value="auto"]') as HTMLInputElement).checked = true;
  showAoi();
  setField("east_min", "0");
  setField("east_max", "20");
  setField("north_min", "0");
  setField("north_max", "20");
  setField("area_units", "km");
  try {
    await readPreview(csvText);
    setStatus("Example array loaded (5 stations, 0–20 km).");
  } catch (err) {
    setStatus(explainFetch(err), true);
  }
});

byId("fit_btn").addEventListener("click", () => {
  if (!preview || !preview.extent) {
    setStatus(csvText
      ? "The station file could not be read with these settings. Check the coordinate choice."
      : "Load a station file first.", true);
    return;
  }
  const ex = preview.extent;
  const units = val("area_units");
  const scale = units === "km" ? 1000 : (units === "miles" ? 1609.344 : 1);
  if (ex.east_min_m != null) {
    setField("east_min", roundDown(ex.east_min_m / scale, 3));
    setField("east_max", roundUp(ex.east_max_m / scale, 3));
    setField("north_min", roundDown(ex.north_min_m / scale, 3));
    setField("north_max", roundUp(ex.north_max_m / scale, 3));
  }
  if (ex.lon_min != null) {
    setField("lon_min", roundDown(ex.lon_min, 4));
    setField("lon_max", roundUp(ex.lon_max, 4));
    setField("lat_min", roundDown(ex.lat_min, 4));
    setField("lat_max", roundUp(ex.lat_max, 4));
  }
  setStatus("Area fields filled from the station extent.");
});

byId("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!csvText) {
    setStatus("Choose a station CSV, or load the example array.", true);
    return;
  }
  const btn = byId<HTMLButtonElement>("run_btn");
  btn.disabled = true;
  setStatus("Running…");
  byId("log").textContent = "Running…";
  try {
    const payload = formData(csvText);
    // A 3D run also returns the nested isosurfaces, so the page can switch levels without asking again.
    payload.shells = true;
    payload.events_csv = eventsText;
    payload.overlays = checkedLayers();
    const layersSent = layersSignature();
    const mode = checkedValue("aoi_mode");
    if (mode === "shapefile") {
      const parts = await fileParts(byId<HTMLInputElement>("shp_files"));
      payload.shapefile = parts;
      if (!parts.length) {
        throw new Error("Choose the shapefile parts (.shp, .shx, .dbf, and .prj).");
      }
    }
    const data = await postJson(ROUTES.deterministic.run, payload, "Run failed");
    markLayersSent(layersSent);
    showPlots(data);
    const s = data.stats;
    const depthNote = s.view_mode === "3d" ? " Depth levels: " + s.n_depth + "." : "";
    byId("stats").innerHTML =
      '<p class="hint">Stations used: ' + s.n_stations +
      '. Grid: ' + s.nx + ' × ' + s.ny +
      '. Mw ' + s.mw_min.toFixed(2) + ' to ' + s.mw_max.toFixed(2) +
      ' (median ' + s.mw_median.toFixed(2) + ').' + depthNote + '</p>';
    byId("log").textContent = data.log;
    setStatus("Finished.");
  } catch (err) {
    setStatus(explainFetch(err), true);
    byId("log").textContent = explainFetch(err);
  } finally {
    btn.disabled = false;
  }
});
