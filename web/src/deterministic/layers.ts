// Map layers panel: add shapefiles, tick or remove them, save and load them as a file.
//
// The layers live in this browser (localStorage), not on the server, so users of a
// hosted tool never see each other's layers. Every run or view request carries the
// ticked layers; the server only reads shapefiles and draws what it is sent.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

import { ROUTES, postJson } from "../shared/api";
import { downloadText } from "../shared/png-export";
import { byId, explainFetch, fileParts, setStatus } from "./dom";
import {
  MAX_DRAWN, type LayerRequest, type MapLayer, cleanLayer, drawnLayers, drawnSignature,
  layerFile, newId, nextColor, parseLayerFile,
} from "./layer-file";

const STORE_KEY = "magsens.deterministic.layers.v1";

let layers: MapLayer[] = [];
let changed: () => void = () => {};

export function checkedLayers(): LayerRequest[] {
  return drawnLayers(layers);
}
export function layersSignature(): string {
  return drawnSignature(layers);
}

function remember(): void {
  try {
    localStorage.setItem(STORE_KEY, layerFile(layers));
  } catch {
    setStatus("These layers are too large for the browser to remember. Use Save layers to keep them.", true);
  }
}

function restore(): void {
  try {
    const text = localStorage.getItem(STORE_KEY);
    if (text) layers = parseLayerFile(JSON.parse(text));
  } catch {
    layers = [];
  }
}

function update(next: MapLayer[], redraw: boolean): void {
  layers = next;
  remember();
  renderList();
  if (redraw) changed();
}

function renderList(): void {
  const list = byId("layer_list");
  list.replaceChildren(...layers.map(layer => {
    const row = document.createElement("li");
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = layer.on;
    box.addEventListener("change", () => toggle(layer.id, box.checked));
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.background = layer.color;
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = layer.label;
    name.title = layer.label;
    label.append(box, swatch, name);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "secondary";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => {
      update(layers.filter(l => l.id !== layer.id), layer.on);
      setStatus("Layer “" + layer.label + "” removed.");
    });
    row.append(label, remove);
    return row;
  }));
}

function toggle(id: string, on: boolean): void {
  if (on && layers.filter(l => l.on).length >= MAX_DRAWN) {
    renderList();
    setStatus("At most " + MAX_DRAWN + " layers can be drawn at once. Untick another first.", true);
    return;
  }
  update(layers.map(l => (l.id === id ? { ...l, on } : l)), true);
}

async function addLayer(): Promise<void> {
  const labelInput = byId<HTMLInputElement>("layer_label");
  const files = byId<HTMLInputElement>("layer_files");
  const label = labelInput.value.trim();
  if (!label) {
    setStatus("Type a legend label for this layer.", true);
    return;
  }
  if (!files.files || !files.files.length) {
    setStatus("Choose the shapefile parts (.shp, .shx, .dbf and .prj).", true);
    return;
  }
  const btn = byId<HTMLButtonElement>("layer_add");
  btn.disabled = true;
  setStatus("Reading the shapefile…");
  try {
    const data = await postJson(ROUTES.deterministic.layer, { shapefile: await fileParts(files) }, "Could not read the shapefile");
    const on = layers.filter(l => l.on).length < MAX_DRAWN;
    const layer = cleanLayer({ id: newId(), label, color: nextColor(layers), on, lines: data.lines, points: data.points }, layers.length);
    if (!layer) throw new Error("The shapefile has nothing to draw.");
    labelInput.value = "";
    files.value = "";
    update([...layers, layer], on);
    setStatus("Layer “" + label + "” added (" + data.n_vertices + " line vertices, " + data.n_points + " points)" +
      (on ? "." : ", unticked: " + MAX_DRAWN + " layers are already drawn."));
  } catch (err) {
    setStatus(explainFetch(err), true);
  } finally {
    btn.disabled = false;
  }
}

async function loadFile(file: File): Promise<void> {
  try {
    const loaded = parseLayerFile(JSON.parse(await file.text()));
    let drawn = 0;
    for (const layer of loaded) {
      if (layer.on && ++drawn > MAX_DRAWN) layer.on = false;
    }
    update(loaded, true);
    setStatus(loaded.length + " layer" + (loaded.length === 1 ? "" : "s") + " loaded from " + file.name + ".");
  } catch (err) {
    setStatus(err instanceof SyntaxError ? "This file is not a map-layers file." : explainFetch(err), true);
  }
}

/** Fill the panel from the browser's storage and attach its buttons. `onChange` redraws the map. */
export function initLayers(onChange: () => void): void {
  changed = onChange;
  restore();
  renderList();
  byId("layer_add").addEventListener("click", addLayer);
  byId("layers_save").addEventListener("click", () => {
    if (!layers.length) {
      setStatus("There are no layers to save.", true);
      return;
    }
    downloadText("map_layers.json", layerFile(layers), "application/json");
    setStatus("Layers saved.");
  });
  byId("layers_load").addEventListener("click", () => byId("layers_file").click());
  byId<HTMLInputElement>("layers_file").addEventListener("change", ev => {
    const input = ev.target as HTMLInputElement;
    const file = input.files && input.files[0];
    input.value = "";
    if (file) loadFile(file);
  });
}
