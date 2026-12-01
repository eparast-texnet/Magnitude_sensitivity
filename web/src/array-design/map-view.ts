// Map view: Leaflet (bundled from npm, no CDN) with street and satellite tiles.

import * as L from "leaflet";
import "leaflet/dist/leaflet.css";
import iconUrl from "leaflet/dist/images/marker-icon.png";
import iconRetinaUrl from "leaflet/dist/images/marker-icon-2x.png";
import shadowUrl from "leaflet/dist/images/marker-shadow.png";

import { paintField, paintMw } from "./canvas-view";
import { geoBounds, setStatus, showMask, showWeight, tool } from "./dom";
import { MapWeight, TEXAS, focusRing, mLon, previewGeo, rectRing, stationName } from "./logic";
import { render, updatePlanFurniture } from "./render";
import { S, Stroke, activeMw } from "./state";
import { extendBrush, moveRect, onGeoClick, startBrush, startRect } from "./tools";

// Leaflet finds its default marker images from the stylesheet address, which
// does not survive bundling. Point it at the bundled copies instead. (The page
// itself draws stations with divIcon and never shows a default marker.)
delete (L.Icon.Default.prototype as unknown as { _getIconUrl?: unknown })._getIconUrl;
L.Icon.Default.mergeOptions({ iconUrl, iconRetinaUrl, shadowUrl });

/** External tile servers. A Content-Security-Policy must allow these hosts in img-src. */
const STREET_TILES = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const SATELLITE_TILES = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";

interface MapParts {
  map: L.Map | null;
  street: L.TileLayer | null;
  sat: L.TileLayer | null;
  group: L.LayerGroup | null;
}
export const M: MapParts = { map: null, street: null, sat: null, group: null };

type LatLng = [number, number];

function markerIcon(kind: "fixed" | "new", name: string): L.DivIcon {
  const mark = kind === "fixed"
    ? '<div style="width:10px;height:10px;background:#e23b3b;border:1px solid #fff"></div>'
    : '<div style="width:0;height:0;border-left:6px solid transparent;border-right:6px solid transparent;border-top:11px solid #1d4ed8"></div>';
  const label = name ? '<span class="sta-name">' + name + '</span>' : "";
  const size: [number, number] = kind === "fixed" ? [10, 10] : [12, 11];
  return L.divIcon({ className: "", html: mark + label, iconSize: size, iconAnchor: [size[0] / 2, kind === "fixed" ? 5 : 4] });
}
function brushPixels(radius: number): number {
  if (!M.map) return 8;
  const size = M.map.getSize();
  const bounds = M.map.getBounds();
  const lat0 = (bounds.getSouth() + bounds.getNorth()) / 2;
  const metresWide = Math.max((bounds.getEast() - bounds.getWest()) * mLon(lat0), 1);
  return Math.max(3, radius * 2 / metresWide * size.x);
}
function geoBrushLayer(stroke: Stroke): L.Layer {
  const latlngs = stroke.points.map(p => [p[1], p[0]] as LatLng);
  if (latlngs.length === 1) {
    return L.circle(latlngs[0], {
      radius: stroke.radius, color: "#ff4d4d", weight: 1,
      fillColor: "#b42828", fillOpacity: 0.35, interactive: false
    });
  }
  return L.polyline(latlngs, {
    color: "#ff4d4d", weight: brushPixels(stroke.radius), opacity: 0.72,
    lineCap: "round", lineJoin: "round", interactive: false
  });
}

export function renderGeo(): void {
  const geoGroup = M.group;
  if (!geoGroup) return;
  geoGroup.clearLayers();
  const result = S.result;
  const live = geoBounds();
  const mw = activeMw();
  const wantWeight = showWeight();
  const field: number[][] | null = (mw || !wantWeight) ? null : ((result && result.weight) ? result.weight : (S.weights.length ? previewGeo(geoBounds(), S.weights as MapWeight[]) : null));
  const overlayBox = (result && result.bounds) ? result.bounds : live;
  if (mw) {
    const url = paintMw(mw, S.sensResult.vmin, S.sensResult.vmax, true).toDataURL("image/png");
    L.imageOverlay(url, [[overlayBox.south, overlayBox.west], [overlayBox.north, overlayBox.east]], {
      opacity: 0.9, interactive: false
    }).addTo(geoGroup);
  } else if (field && field.length) {
    const url = paintField(field, true).toDataURL("image/png");
    L.imageOverlay(url, [[overlayBox.south, overlayBox.west], [overlayBox.north, overlayBox.east]], {
      opacity: 0.9, interactive: false
    }).addTo(geoGroup);
  }
  if (S.gridMarked) {
    L.rectangle([[live.south, live.west], [live.north, live.east]], {
      color: "#0c5c4c", weight: 2, fill: false, interactive: false
    }).addTo(geoGroup);
  }
  S.aoi.forEach(ring => {
    L.polygon(ring.map(p => [p[1], p[0]] as LatLng), {
      color: "#0c5c4c", weight: 2, fillColor: "#0c5c4c", fillOpacity: 0.08, interactive: false
    }).addTo(geoGroup);
  });
  if (S.rectDraft) {
    const ring = rectRing(S.rectDraft.a, S.rectDraft.b);
    L.polygon(ring.map(p => [p[1], p[0]] as LatLng), {
      color: "#0c5c4c", weight: 2, dashArray: "6 4", fillColor: "#0c5c4c", fillOpacity: 0.08, interactive: false
    }).addTo(geoGroup);
  }
  if (S.aoiDraft.length) {
    L.polyline(S.aoiDraft.map(p => [p[1], p[0]] as LatLng), { color: "#0c5c4c", weight: 2, interactive: false }).addTo(geoGroup);
    S.aoiDraft.forEach(p => L.circleMarker([p[1], p[0]], {
      radius: 4, color: "#0c5c4c", fillColor: "#0c5c4c", fillOpacity: 1, interactive: false
    }).addTo(geoGroup));
  }
  const focusPts = focusRing(S.focus, S.area);
  if (focusPts.length >= 3 && S.focus) {
    L.polygon(focusPts.map(p => [p[1], p[0]] as LatLng), {
      color: "#1d4ed8", weight: 2, dashArray: "7 5", fillColor: "#1d4ed8", fillOpacity: 0.08, interactive: false
    }).addTo(geoGroup);
    L.circleMarker([S.focus.center[1], S.focus.center[0]], {
      radius: 4, color: "#1d4ed8", weight: 2, fillColor: "#ffffff", fillOpacity: 1, interactive: false
    }).addTo(geoGroup);
  }
  if (showMask()) {
    S.brushes.forEach(stroke => geoBrushLayer(stroke).addTo(geoGroup));
    if (S.brushDraft && S.area === "map") geoBrushLayer(S.brushDraft).addTo(geoGroup);
  }
  if (wantWeight) {
    S.weights.forEach(w => L.circleMarker([w.lat as number, w.lon as number], {
      radius: 7, color: "#ffffff", weight: 2, fillColor: "#f4c430", fillOpacity: 0.9, interactive: false
    }).addTo(geoGroup));
  }
  const fixed = S.fixed;
  const labelFixed = fixed.length <= 40;
  fixed.forEach((p, i) => L.marker([p[1], p[0]], {
    icon: markerIcon("fixed", labelFixed ? stationName(i, fixed.length) : ""), interactive: false
  }).addTo(geoGroup));
  if (result && result.designs && result.designs[S.shown] && result.designs[S.shown].stations_ll) {
    const design = result.designs[S.shown];
    design.stations_ll.forEach((p: LatLng, i: number) => {
      if (i < design.n_fixed) return;
      L.marker(p, { icon: markerIcon("new", stationName(i, design.n_fixed)), interactive: false }).addTo(geoGroup);
    });
    if (result.center_ll) {
      L.circleMarker(result.center_ll, {
        radius: 5, color: "#ffffff", weight: 2, fillOpacity: 0, interactive: false
      }).addTo(geoGroup);
    }
  }
}

export function ensureMap(): boolean {
  if (typeof L === "undefined") {
    // Cannot happen now that the map library is part of the page bundle; kept from the original page.
    setStatus("The map library did not load. Check the network connection, or use X–Y metres.", true);
    return false;
  }
  if (!M.map) {
    const leafletMap = L.map("geo_map");
    M.map = leafletMap;
    M.street = L.tileLayer(STREET_TILES, {
      maxZoom: 19, attribution: "&copy; OpenStreetMap"
    });
    M.sat = L.tileLayer(SATELLITE_TILES, {
      maxZoom: 19, attribution: "Tiles &copy; Esri"
    });
    M.street.addTo(leafletMap);
    M.group = L.layerGroup().addTo(leafletMap);
    leafletMap.on("click", onGeoClick);
    leafletMap.on("mousedown", (ev: L.LeafletMouseEvent) => {
      if (S.area !== "map") return;
      if (ev.originalEvent && ev.originalEvent.button !== 0) return;
      const point = [ev.latlng.lng, ev.latlng.lat];
      if (tool() === "mask") startBrush(point);
      else if (tool() === "rect") startRect(point);
    });
    leafletMap.on("mousemove", (ev: L.LeafletMouseEvent) => {
      if (S.area !== "map") return;
      const point = [ev.latlng.lng, ev.latlng.lat];
      if (S.painting) extendBrush(point);
      else if (S.rectDrawing) moveRect(point);
    });
    leafletMap.on("zoomend", () => { if (S.area === "map" && !S.painting) render(); });
    leafletMap.on("moveend", () => { if (S.area === "map") updatePlanFurniture(); });
    leafletMap.fitBounds([[TEXAS.south, TEXAS.west], [TEXAS.north, TEXAS.east]]);
  }
  const map = M.map;
  setTimeout(() => map.invalidateSize(), 80);
  return true;
}

export function applyBasemap(): void {
  const leafletMap = M.map;
  if (!leafletMap || !M.street || !M.sat) return;
  const satellite = (document.querySelector('input[name="basemap"]:checked') as HTMLInputElement).value === "satellite";
  if (satellite) {
    if (leafletMap.hasLayer(M.street)) leafletMap.removeLayer(M.street);
    M.sat.addTo(leafletMap);
  } else {
    if (leafletMap.hasLayer(M.sat)) leafletMap.removeLayer(M.sat);
    M.street.addTo(leafletMap);
  }
  if (leafletMap.hasLayer(M.street)) M.street.bringToBack();
  if (leafletMap.hasLayer(M.sat)) M.sat.bringToBack();
}

export function syncMapDrag(): void {
  if (!M.map) return;
  const current = tool();
  if (current === "mask" || current === "rect") M.map.dragging.disable();
  else M.map.dragging.enable();
}

/** Fit the map to a longitude/latitude box. */
export function fitBox(south: number, west: number, north: number, east: number): void {
  if (M.map) M.map.fitBounds([[south, west], [north, east]]);
}
