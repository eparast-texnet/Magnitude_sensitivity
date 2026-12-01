// Drawing the current state: the view, the Mw badge and scale, the plan
// furniture (north arrow, scale bar), the side lists and panel visibility.

import { canvas, redraw } from "./canvas-view";
import { aoiMode, byId, domain, focusShape, readFocusSize } from "./dom";
import { mLon, mwColor, planScaleBar, ratioText } from "./logic";
import { M, ensureMap, renderGeo } from "./map-view";
import { refreshMoveList } from "./results";
import { S, Weight, syncBucket } from "./state";
import type { Point } from "./logic";

export function render(): void {
  if (S.area === "map") renderGeo();
  else redraw();
  updateBadge();
  updatePlanFurniture();
}

function updateBadge(): void {
  const badge = byId("mw_badge");
  const sensResult = S.sensResult;
  if (!sensResult || !sensResult.scenarios || !sensResult.scenarios[S.shown]) {
    badge.hidden = true;
    updateScale();
    return;
  }
  const scenario = sensResult.scenarios[S.shown];
  badge.hidden = false;
  const where = S.focus ? "in the focused area"
    : (S.result && S.result.area ? "inside the area outline" : "on the design grid");
  if (sensResult.pending) {
    badge.innerHTML = "<div class=\"cap\">Median (Mw) / Max (Mw) " + where + "</div><strong>Updating…</strong>";
  } else if (scenario.empty || scenario.median == null || scenario.maximum == null) {
    badge.innerHTML = "<div class=\"cap\">Median (Mw) / Max (Mw) " + where + "</div><strong>No grid points inside</strong>";
  } else {
    badge.innerHTML = "<div class=\"cap\">Median (Mw) / Max (Mw) " + where + "</div><strong>" +
      scenario.median.toFixed(2) + " / " + scenario.maximum.toFixed(2) + " = " + ratioText(scenario) + "</strong>";
  }
  updateScale();
}

function updateScale(): void {
  const box = byId("mw_scale");
  const sensResult = S.sensResult;
  if (!sensResult || !Number.isFinite(sensResult.vmin) || !Number.isFinite(sensResult.vmax)) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const bar = byId<HTMLCanvasElement>("mw_bar");
  const g = bar.getContext("2d") as CanvasRenderingContext2D;
  const height = bar.height;
  for (let y = 0; y < height; y++) {
    const color = mwColor(1 - y / (height - 1));
    g.fillStyle = "rgb(" + color[0] + "," + color[1] + "," + color[2] + ")";
    g.fillRect(0, y, bar.width, 1);
  }
  const mid = (sensResult.vmin + sensResult.vmax) / 2;
  byId("mw_ticks").innerHTML =
    "<div>" + sensResult.vmax.toFixed(2) + "</div><div>" + mid.toFixed(2) + "</div><div>" + sensResult.vmin.toFixed(2) + "</div>";
}

export function updatePlanFurniture(): void {
  const box = document.getElementById("plan_scale");
  const north = document.getElementById("plan_north");
  if (!box || !north) return;
  let metresPerPixel = 1;
  if (S.area === "map" && M.map) {
    const size = M.map.getSize();
    const bounds = M.map.getBounds();
    const lat = (bounds.getSouth() + bounds.getNorth()) / 2;
    metresPerPixel = Math.abs(bounds.getEast() - bounds.getWest()) * mLon(lat) / Math.max(size.x, 1);
  } else {
    const limits = domain();
    const width = canvas.getBoundingClientRect().width || canvas.width || 1;
    metresPerPixel = Math.abs(limits.xmax - limits.xmin) / Math.max(width, 1);
  }
  const bar = planScaleBar(metresPerPixel);
  (box.querySelector(".bar") as HTMLElement).style.width = bar.barPx + "px";
  (box.querySelector("span") as HTMLElement).textContent = bar.label;
}

function weightLabel(w: Weight): string {
  const place = S.area === "map"
    ? (w.lat as number).toFixed(3) + ", " + (w.lon as number).toFixed(3)
    : Math.round(w.x as number) + " m east, " + Math.round(w.y as number) + " m north";
  return place + ", sigma " + w.sigma + " m, amplitude " + w.amplitude;
}
function fixedLabel(p: Point): string {
  return S.area === "map"
    ? p[1].toFixed(3) + ", " + p[0].toFixed(3)
    : Math.round(p[0]) + " m east, " + Math.round(p[1]) + " m north";
}
function focusLabel(): string {
  const focus = S.focus;
  if (!focus || !focus.center) return "No focused area.";
  const place = S.area === "map"
    ? focus.center[1].toFixed(3) + ", " + focus.center[0].toFixed(3)
    : Math.round(focus.center[0]) + " m east, " + Math.round(focus.center[1]) + " m north";
  if (focus.shape === "ellipse") {
    return "Ellipse at " + place + ", " + Math.round(focus.rx) + " m east by " + Math.round(focus.ry) +
      " m north, rotation " + (focus.rotation || 0) + "°.";
  }
  return "Circle at " + place + ", radius " + Math.round(focus.radius) + " m.";
}

export function refreshLists(): void {
  byId("weight_list").innerHTML = S.weights.map((w, i) =>
    "<li>Weight " + (i + 1) + ": " + weightLabel(w) + "</li>"
  ).join("") || "<li>None yet. Click the view in Add weight mode, or load the example.</li>";
  byId("mask_list").innerHTML = S.brushes.map((stroke, i) =>
    "<li>Stroke " + (i + 1) + ": " + Math.round(stroke.radius) + " m, " + stroke.points.length + " points</li>"
  ).join("") || "<li>No brush strokes.</li>";
  const aoiList = document.getElementById("aoi_list");
  if (aoiList) {
    aoiList.innerHTML = S.aoi.map((ring, i) =>
      "<li>Outline " + (i + 1) + ": " + ring.length + " corners</li>"
    ).join("") || "<li>No closed outline yet.</li>";
  }
  const rectList = document.getElementById("rect_list");
  if (rectList) {
    rectList.innerHTML = S.aoi.length
      ? "<li>Rectangle set. Drag again to replace it.</li>"
      : "<li>No rectangle yet.</li>";
  }
  const listed = S.fixed.slice(0, 8).map((p, i) =>
    "<li>Fixed " + (i + 1) + ": " + fixedLabel(p) + "</li>"
  ).join("");
  const more = S.fixed.length > 8 ? "<li>and " + (S.fixed.length - 8) + " more</li>" : "";
  byId("fixed_list").innerHTML = (listed + more) || "<li>No fixed stations.</li>";
  const focusList = document.getElementById("focus_list");
  if (focusList) {
    focusList.innerHTML = S.focus && S.focus.center
      ? "<li>" + focusLabel() + "</li>"
      : "<li>No focused area. Median / Max uses " + (S.result && S.result.area ? "the area outline" : "the whole design grid") + ".</li>";
  }
  syncSensChrome();
  refreshMoveList();
  syncBucket();
}

export function applyAreaVisibility(): void {
  const mapOn = S.area === "map";
  byId("map_fields").hidden = !mapOn;
  byId("xy_fields").hidden = mapOn;
  byId("geo_wrap").hidden = !mapOn;
  byId("xy_wrap").hidden = mapOn;
  byId("basemap_choices").hidden = !mapOn;
  const host = byId(mapOn ? "geo_wrap" : "xy_wrap");
  host.appendChild(byId("mw_badge"));
  host.appendChild(byId("mw_scale"));
  host.appendChild(byId("plan_north"));
  host.appendChild(byId("plan_scale"));
  byId("view_hint").textContent = mapOn
    ? "Street map or satellite, opening on Texas. Draw points or a rectangle anywhere on the map. A green box appears after you set the design area. Drag with Brush mask to block stations. Blue triangles are new stations and red squares are fixed stations."
    : "East increases to the right and north increases upward, in metres. Drag with Draw rectangle to set the area, or with Brush mask to block stations. Blue triangles are new stations and red squares are fixed stations.";
  if (mapOn) ensureMap();
  render();
}

export function applyAoiVisibility(): void {
  const mode = aoiMode();
  byId("aoi_draw_tools").hidden = mode !== "draw";
  byId("aoi_rect_tools").hidden = mode !== "rectangle";
  byId("aoi_shp_tools").hidden = mode !== "shapefile";
  byId("aoi_tool_label").hidden = mode !== "draw";
  byId("rect_tool_label").hidden = mode !== "rectangle";
}

export function syncSensChrome(): void {
  byId("sens_open").hidden = !S.result;
  if (!S.sensResult) {
    byId("plot_bar").hidden = true;
    byId("mw_badge").hidden = true;
    byId("mw_scale").hidden = true;
  }
}

export function resetDesignPanel(): void {
  S.sensResult = null;
  syncSensChrome();
  byId("export_design").hidden = true;
  byId("design_pick").innerHTML = "";
  byId("stats").textContent = "";
  byId("table_wrap").textContent = "Run a design to compare azimuthal coverage.";
  byId("log").textContent = S.area === "map"
    ? "The map opens on Texas. Draw weights and masked zones, then run."
    : "Set the east and north limits in metres, draw weights and masked zones, then run.";
}

/** Show the radius fields of the chosen focus shape and copy them into the focused area. */
export function applyFocusFields(): void {
  const ellipse = focusShape() === "ellipse";
  byId("focus_circle_fields").hidden = !ellipse ? false : true;
  byId("focus_ellipse_fields").hidden = !ellipse;
  const focus = S.focus;
  if (!focus) return;
  const size = readFocusSize();
  focus.shape = size.shape;
  focus.radius = size.radius;
  focus.rx = size.rx;
  focus.ry = size.ry;
  focus.rotation = size.rotation;
}
