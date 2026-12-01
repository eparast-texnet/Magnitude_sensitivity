// Save project / Load project: a local JSON file, format version 1.

import { downloadText } from "../shared/png-export";
import { aoiMode, byId, explain, field, geoBounds, projectSlug, radio, setStatus } from "./dom";
import { ensureMap, fitBox } from "./map-view";
import { applyAoiVisibility, applyAreaVisibility, applyFocusFields, refreshLists, render, resetDesignPanel } from "./render";
import { Bucket, S, buckets, syncBucket } from "./state";

/** Form fields stored in a project file. */
const PROJECT_FIELDS = ["west", "east", "south", "north", "xmin", "xmax", "ymin", "ymax", "spacing", "sigma", "amplitude", "min_azimuth", "n_new", "min_distance", "n_iter", "seed", "brush", "focus_radius", "focus_rx", "focus_ry", "focus_rotation"];

type SavedBucket = Partial<Pick<Bucket, "weights" | "brushes" | "aoi" | "fixed" | "focus">> | null | undefined;

interface ProjectFile {
  version: number;
  name?: string;
  area?: string;
  gridMarked?: boolean;
  aoiMode?: string;
  fields?: Record<string, string>;
  map?: SavedBucket;
  xy?: SavedBucket;
}

function saveProject(): void {
  syncBucket();
  const fields: Record<string, string> = {};
  PROJECT_FIELDS.forEach(id => {
    fields[id] = field(id).value;
  });
  const pack = (source: Bucket) => ({
    weights: source.weights, brushes: source.brushes, aoi: source.aoi, fixed: source.fixed, focus: source.focus || null
  });
  const name = field("project_name").value.trim();
  const data = { version: 1, name, area: S.area, gridMarked: S.gridMarked, aoiMode: aoiMode(), fields, map: pack(buckets.map), xy: pack(buckets.xy) };
  downloadText(projectSlug() + ".json", JSON.stringify(data, null, 2), "application/json");
  setStatus(name ? "Saved project “" + name + "”." : "Project saved.");
}

function applyProject(data: ProjectFile | null): void {
  if (!data || data.version !== 1) throw new Error("This file is not an array-design project.");
  const restore = (saved: SavedBucket): Bucket => ({
    weights: (saved && saved.weights) || [], brushes: (saved && saved.brushes) || [],
    aoi: (saved && saved.aoi) || [], aoiDraft: [], fixed: (saved && saved.fixed) || [],
    focus: (saved && saved.focus) || null, result: null, shown: 0
  });
  buckets.map = restore(data.map);
  buckets.xy = restore(data.xy);
  S.area = data.area === "xy" ? "xy" : "map";
  const saved = buckets[S.area];
  S.weights = saved.weights;
  S.brushes = saved.brushes;
  S.aoi = saved.aoi;
  S.aoiDraft = [];
  S.fixed = saved.fixed;
  S.focus = saved.focus || null;
  S.result = null;
  S.shown = 0;
  S.sensResult = null;
  S.gridMarked = !!data.gridMarked;
  field("project_name").value = data.name || "";
  Object.entries(data.fields || {}).forEach(([id, value]) => {
    const el = document.getElementById(id) as HTMLInputElement | null;
    if (el) el.value = value;
  });
  const areaRadio = radio("area_mode", S.area);
  if (areaRadio) areaRadio.checked = true;
  const modeRadio = radio("aoi_mode", data.aoiMode || "box");
  if (modeRadio) modeRadio.checked = true;
  if (S.focus && S.focus.shape) {
    const shapeRadio = radio("focus_shape", S.focus.shape);
    if (shapeRadio) shapeRadio.checked = true;
  }
  applyFocusFields();
  applyAoiVisibility();
  applyAreaVisibility();
  if (S.area === "map" && S.gridMarked && ensureMap()) {
    const box = geoBounds();
    if (box.west < box.east && box.south < box.north) fitBox(box.south, box.west, box.north, box.east);
  }
  refreshLists();
  resetDesignPanel();
  render();
  setStatus("Project loaded.");
}

/** Attach the Save / Load listeners. Called once from the page entry. */
export function initProject(): void {
  byId("save_project").addEventListener("click", saveProject);
  byId("load_project").addEventListener("click", () => byId("project_file").click());
  byId("project_file").addEventListener("change", async (ev) => {
    const input = ev.target as HTMLInputElement;
    const file = input.files && input.files[0];
    input.value = "";
    if (!file) return;
    try {
      applyProject(JSON.parse(await file.text()));
    } catch (err) {
      setStatus(explain(err), true);
    }
  });
}
