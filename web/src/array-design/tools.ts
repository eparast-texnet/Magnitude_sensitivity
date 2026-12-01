// Drawing tools and the input panels that change the drawings: weights, area
// outline, rectangle, focused area, mask brush, fixed stations, design box.

import type { LeafletMouseEvent } from "leaflet";
import { ROUTES, fileToB64, postJson } from "../shared/api";
import { parseStationCsv } from "../shared/csv";
import { canvas, toMap } from "./canvas-view";
import { aoiMode, brushRadius, byId, domain, explain, field, geoBounds, num, radio, readFocusSize, setStatus, tool } from "./dom";
import { M_LAT, Point, TEXAS, aoiBounds, insideGeo, mLon, rectRing } from "./logic";
import { M, applyBasemap, ensureMap, fitBox, syncMapDrag } from "./map-view";
import { applyAoiVisibility, applyAreaVisibility, applyFocusFields, refreshLists, render, resetDesignPanel } from "./render";
import { applyFocusToScenarios, showResult } from "./results";
import { AreaMode, S, dropDesign, useArea } from "./state";

function setFocusCenter(point: Point): void {
  const size = readFocusSize();
  if (size.shape === "ellipse") {
    if (!(size.rx > 0) || !(size.ry > 0)) { setStatus("Ellipse radii must be positive.", true); return; }
  } else if (!(size.radius > 0)) {
    setStatus("Radius must be positive.", true);
    return;
  }
  S.focus = Object.assign({ center: point.slice() }, size);
  setStatus("Focused area set. Median (Mw) / Max (Mw) uses the grid points inside it.");
  refreshLists();
  applyFocusToScenarios();
  render();
}

function addPoint(kind: string, point: Point): void {
  if (kind === "weight") {
    const sigma = num("sigma");
    const amplitude = num("amplitude");
    if (!(sigma > 0) || !(amplitude > 0)) { setStatus("Sigma and weight must be positive.", true); return; }
    if (S.area === "map") S.weights.push({ lon: point[0], lat: point[1], sigma, amplitude });
    else S.weights.push({ x: point[0], y: point[1], sigma, amplitude });
  } else if (kind === "aoi") {
    S.aoiDraft.push(point);
  } else if (kind === "fixed") {
    S.fixed.push(point);
  } else {
    return;
  }
  setStatus("");
  refreshLists();
  render();
}

export function onGeoClick(ev: LeafletMouseEvent): void {
  if (S.area !== "map" || tool() === "mask" || tool() === "rect") return;
  const point = [ev.latlng.lng, ev.latlng.lat];
  if (tool() === "focus") { setFocusCenter(point); return; }
  addPoint(tool(), point);
}

function finishBrush(): void {
  if (!S.painting) return;
  S.painting = false;
  if (S.brushDraft && S.brushDraft.points.length) S.brushes.push(S.brushDraft);
  S.brushDraft = null;
  refreshLists();
  render();
}
export function startRect(point: Point): void {
  S.rectDrawing = true;
  S.rectDraft = { a: point.slice(), b: point.slice() };
  render();
}
export function moveRect(point: Point): void {
  if (!S.rectDrawing || !S.rectDraft) return;
  S.rectDraft.b = point.slice();
  render();
}
function finishRect(): void {
  if (!S.rectDrawing) return;
  S.rectDrawing = false;
  const draft = S.rectDraft;
  S.rectDraft = null;
  if (!draft) { render(); return; }
  const ring = rectRing(draft.a, draft.b);
  const spanX = Math.abs(ring[1][0] - ring[0][0]);
  const spanY = Math.abs(ring[2][1] - ring[0][1]);
  const minSpan = S.area === "map" ? 0.02 : 100;
  if (spanX < minSpan || spanY < minSpan) { render(); return; }
  S.aoi = [ring];
  S.aoiDraft = [];
  dropDesign();
  applyAoiBounds();
  setStatus("Rectangle set. The grid now matches it.");
  refreshLists();
  render();
}
export function startBrush(point: Point): void {
  const radius = brushRadius();
  if (!(radius > 0)) { setStatus("Brush thickness must be positive.", true); return; }
  S.painting = true;
  S.brushDraft = { points: [point], radius };
  render();
}
export function extendBrush(point: Point): void {
  if (!S.painting || !S.brushDraft) return;
  const last = S.brushDraft.points[S.brushDraft.points.length - 1];
  const radius = S.brushDraft.radius;
  let moved;
  if (S.area === "map") {
    const lat0 = (point[1] + last[1]) / 2;
    moved = Math.hypot((point[0] - last[0]) * mLon(lat0), (point[1] - last[1]) * M_LAT);
  } else {
    moved = Math.hypot(point[0] - last[0], point[1] - last[1]);
  }
  if (moved < Math.max(radius * 0.15, 20)) return;
  S.brushDraft.points.push(point);
  render();
}

/** Make the design box match the outline, with a 2 % margin. */
function applyAoiBounds(): void {
  if (!S.aoi.length) return;
  S.gridMarked = true;
  const { xmin, xmax, ymin, ymax, padX, padY } = aoiBounds(S.aoi, S.area);
  if (S.area === "map") {
    field("west").value = (xmin - padX).toFixed(4);
    field("east").value = (xmax + padX).toFixed(4);
    field("south").value = (ymin - padY).toFixed(4);
    field("north").value = (ymax + padY).toFixed(4);
    fitBox(ymin - padY, xmin - padX, ymax + padY, xmax + padX);
  } else {
    field("xmin").value = String(Math.round(xmin - padX));
    field("xmax").value = String(Math.round(xmax + padX));
    field("ymin").value = String(Math.round(ymin - padY));
    field("ymax").value = String(Math.round(ymax + padY));
  }
}

/** Attach every tool and input listener. Called once from the page entry. */
export function initTools(): void {
  canvas.addEventListener("click", (ev) => {
    if (S.area !== "xy" || tool() === "mask" || tool() === "rect") return;
    const point = toMap(ev);
    if (tool() === "focus") { setFocusCenter(point); return; }
    addPoint(tool(), point);
  });
  canvas.addEventListener("mousedown", (ev) => {
    if (S.area !== "xy" || ev.button !== 0) return;
    if (tool() === "mask") startBrush(toMap(ev));
    else if (tool() === "rect") startRect(toMap(ev));
  });
  canvas.addEventListener("mousemove", (ev) => {
    if (S.area !== "xy") return;
    if (S.painting) extendBrush(toMap(ev));
    else if (S.rectDrawing) moveRect(toMap(ev));
  });
  window.addEventListener("mouseup", () => {
    finishBrush();
    finishRect();
  });

  byId("undo_stroke").addEventListener("click", () => {
    S.brushes.pop();
    refreshLists();
    render();
  });
  byId("clear_masks").addEventListener("click", () => {
    S.brushes = [];
    S.brushDraft = null;
    refreshLists();
    render();
  });
  byId("close_aoi").addEventListener("click", () => {
    if (S.aoiDraft.length < 3) { setStatus("The area needs at least 3 corners.", true); return; }
    dropDesign();
    S.aoi.push(S.aoiDraft.slice());
    S.aoiDraft = [];
    applyAoiBounds();
    setStatus("Area outline closed. The grid box now matches that outline.");
    refreshLists();
    render();
  });
  byId("undo_aoi").addEventListener("click", () => { S.aoiDraft.pop(); refreshLists(); render(); });
  byId("clear_aoi").addEventListener("click", () => {
    S.aoi = [];
    S.aoiDraft = [];
    dropDesign();
    refreshLists();
    render();
  });
  byId("clear_rect").addEventListener("click", () => {
    S.aoi = [];
    S.rectDraft = null;
    S.rectDrawing = false;
    dropDesign();
    refreshLists();
    render();
  });
  byId("clear_weights").addEventListener("click", () => { S.weights = []; refreshLists(); render(); });
  byId("clear_fixed").addEventListener("click", () => { S.fixed = []; refreshLists(); render(); });
  byId("example_btn").addEventListener("click", () => {
    dropDesign();
    if (S.area === "map") {
      S.weights = [
        { lon: -102.2, lat: 31.7, sigma: 80000, amplitude: 3 },
        { lon: -97.6, lat: 33.2, sigma: 50000, amplitude: 1 }
      ];
      field("sigma").value = "80000";
      setStatus("Example weights loaded on the Texas map: Permian Basin, weight 3, and north Texas, weight 1.");
    } else {
      const box = domain();
      const scale = Math.min(box.xmax - box.xmin, box.ymax - box.ymin) / 100000;
      S.weights = [
        { x: box.xmin + 30000 * scale, y: box.ymin + 30000 * scale, sigma: 15000 * scale, amplitude: 3 },
        { x: box.xmin + 70000 * scale, y: box.ymin + 70000 * scale, sigma: 10000 * scale, amplitude: 1 }
      ];
      field("sigma").value = String(Math.round(15000 * scale));
      setStatus("Example weights loaded: 30 km and 70 km from the southwest corner, in metres.");
    }
    refreshLists();
    render();
  });
  document.querySelectorAll<HTMLInputElement>('input[name="area_mode"]').forEach(el => {
    el.addEventListener("change", () => {
      if (!el.checked) return;
      useArea(el.value as AreaMode);
      applyAreaVisibility();
      refreshLists();
      if (S.result) showResult(S.result);
      else resetDesignPanel();
    });
  });
  document.querySelectorAll('input[name="basemap"]').forEach(el => {
    el.addEventListener("change", applyBasemap);
  });
  document.querySelectorAll('input[name="tool"]').forEach(el => {
    el.addEventListener("change", syncMapDrag);
  });
  byId("use_view").addEventListener("click", () => {
    if (!ensureMap() || !M.map) return;
    const b = M.map.getBounds();
    field("west").value = b.getWest().toFixed(4);
    field("east").value = b.getEast().toFixed(4);
    field("south").value = b.getSouth().toFixed(4);
    field("north").value = b.getNorth().toFixed(4);
    S.result = null;
    S.gridMarked = true;
    refreshLists();
    resetDesignPanel();
    render();
    setStatus("The design area now matches the current map view.");
  });
  byId("show_texas").addEventListener("click", () => {
    field("west").value = String(TEXAS.west);
    field("east").value = String(TEXAS.east);
    field("south").value = String(TEXAS.south);
    field("north").value = String(TEXAS.north);
    S.result = null;
    S.gridMarked = true;
    if (ensureMap()) fitBox(TEXAS.south, TEXAS.west, TEXAS.north, TEXAS.east);
    refreshLists();
    resetDesignPanel();
    render();
    setStatus("Design area set to Texas.");
  });
  ["west", "east", "south", "north"].forEach(id => {
    byId(id).addEventListener("change", () => {
      S.result = null;
      S.gridMarked = true;
      const box = geoBounds();
      if (M.map && box.west < box.east && box.south < box.north) {
        fitBox(box.south, box.west, box.north, box.east);
      }
      refreshLists();
      resetDesignPanel();
      render();
    });
  });
  ["xmin", "xmax", "ymin", "ymax"].forEach(id => {
    byId(id).addEventListener("change", () => { dropDesign(); refreshLists(); render(); });
  });

  document.querySelectorAll<HTMLInputElement>('input[name="aoi_mode"]').forEach(el => {
    el.addEventListener("change", () => {
      if (!el.checked) return;
      applyAoiVisibility();
      if (el.value !== "draw") S.aoiDraft = [];
      if (el.value !== "rectangle") { S.rectDrawing = false; S.rectDraft = null; }
      if (el.value === "draw") (radio("tool", "aoi") as HTMLInputElement).checked = true;
      if (el.value === "rectangle") (radio("tool", "rect") as HTMLInputElement).checked = true;
      syncMapDrag();
      render();
    });
  });
  byId("brush").addEventListener("input", () => {
    field("brush_range").value = field("brush").value;
  });
  byId("brush_range").addEventListener("input", () => {
    field("brush").value = field("brush_range").value;
  });
  byId("shp_file").addEventListener("change", async (ev) => {
    const input = ev.target as HTMLInputElement;
    const files = [...(input.files || [])];
    input.value = "";
    if (!files.length) return;
    setStatus("Reading the shapefile…");
    try {
      const parts: { name: string; b64: string }[] = [];
      for (const file of files) parts.push({ name: file.name, b64: await fileToB64(file) });
      const data = await postJson(ROUTES.arrayDesign.shapefile, { parts }, "Could not read the shapefile.");
      const target: AreaMode = data.geographic ? "map" : "xy";
      if (S.area !== target) {
        (radio("area_mode", target) as HTMLInputElement).checked = true;
        useArea(target);
        applyAreaVisibility();
      }
      (radio("aoi_mode", "shapefile") as HTMLInputElement).checked = true;
      applyAoiVisibility();
      S.aoi = data.rings;
      S.aoiDraft = [];
      dropDesign();
      applyAoiBounds();
      byId("shp_status").textContent = data.parts + (data.parts === 1 ? " outline" : " outlines") + " loaded.";
      setStatus(data.geographic
        ? "Shapefile loaded on the map. The grid box matches the outline."
        : "Shapefile loaded in metres. The grid box matches the outline.");
      refreshLists();
      render();
    } catch (err) {
      setStatus(explain(err), true);
      byId("shp_status").textContent = explain(err);
    }
  });
  byId("station_csv").addEventListener("change", async (ev) => {
    const input = ev.target as HTMLInputElement;
    const file = input.files && input.files[0];
    input.value = "";
    if (!file) return;
    try {
      const points = parseStationCsv(await file.text(), S.area);
      let outside = 0;
      points.forEach(p => {
        if (S.area === "map") {
          if (!insideGeo(p[0], p[1], geoBounds())) outside += 1;
        } else {
          const box = domain();
          if (p[0] < box.xmin || p[0] > box.xmax || p[1] < box.ymin || p[1] > box.ymax) outside += 1;
        }
        S.fixed.push(p);
      });
      dropDesign();
      refreshLists();
      render();
      setStatus("Loaded " + points.length + " fixed stations." + (outside ? " " + outside + " are outside the current area." : ""));
    } catch (err) {
      setStatus(explain(err), true);
    }
  });

  ["show_mask", "show_weight"].forEach(id => {
    byId(id).addEventListener("change", () => render());
  });
  document.querySelectorAll<HTMLInputElement>('input[name="focus_shape"]').forEach(el => {
    el.addEventListener("change", () => {
      if (!el.checked) return;
      applyFocusFields();
      refreshLists();
      applyFocusToScenarios();
      render();
    });
  });
  ["focus_radius", "focus_rx", "focus_ry", "focus_rotation"].forEach(id => {
    byId(id).addEventListener("input", () => {
      if (!S.focus) return;
      applyFocusFields();
      refreshLists();
      applyFocusToScenarios();
      render();
    });
  });
  byId("clear_focus").addEventListener("click", () => {
    S.focus = null;
    setStatus("Focused area cleared. Median (Mw) / Max (Mw) uses " + (S.result && S.result.area ? "the area outline." : "the whole design grid."));
    refreshLists();
    applyFocusToScenarios();
    render();
  });
}
