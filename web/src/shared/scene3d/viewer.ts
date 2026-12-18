// 3D view of the isosurfaces, shared by the deterministic and array-design pages (deck.gl).
//
// Map view: lon/lat on a Web Mercator map, depth below a see-through background map.
// Orbit view: kilometres, free rotation (also from the side and from below).
// Runs without geography (square area, XY design) have the orbit view only.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

import { AmbientLight, Deck, DirectionalLight, LightingEffect, MapView, OrbitView, WebMercatorViewport } from "@deck.gl/core";
import type { Layer, PickingInfo, View } from "@deck.gl/core";
import { BitmapLayer, ColumnLayer, LineLayer, PathLayer, ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import { pngWithDpi } from "../png-export";
import { BASEMAPS, DEFAULT_BASEMAP, basemapSource, loadBasemap } from "./basemap";
import type { LoadedTile } from "./basemap";
import {
  autoExaggeration, cssColor, depthTicks, eventRadii, exportScale, hexRgba, maxDepthKm, meshBuffers, niceScaleBar,
  sameLevel, sceneExtent, surfaceList
} from "./geometry";
import type { Extent, IsoMesh, MeshBuffers, SceneGeo, SceneOverlay, ScenePoints, Shell } from "./geometry";
import { IsoMeshLayer } from "./iso-mesh-layer";
import "./scene3d.css";

export type { IsoMesh, SceneGeo, SceneOverlay, Shell } from "./geometry";

export interface SceneOptions {
  /** Lon/lat of the scene (map runs). Undefined keeps the previous value. */
  geo?: SceneGeo | null;
  /** Nested isosurfaces. Undefined keeps the previous ones (same run). */
  shells?: Shell[] | null;
  /** One hover line per station (e.g. its Mw at the depth on show), or null. */
  stationInfo?: (string | null)[] | null;
  /** Station names next to the pins (default true). Hover still names a station. */
  labels?: boolean;
  /** Catalog events and shapefile layers. Undefined keeps the previous ones. */
  overlay?: SceneOverlay | null;
}

type ViewKind = "map" | "orbit";
type Rgba = [number, number, number, number];

interface Settings {
  view: ViewKind;
  exaggeration: number | null;   // null: automatic
  basemap: string;               // a BASEMAPS key, or "none"
  basemapOpacity: number;
  shellOpacity: number;
  hidden: number[];              // Mw levels switched off in the legend
  hiddenOverlay: string[];       // "events" or "layer:<label>", switched off in the legend
}

interface SceneState {
  deck: Deck<View[]> | null;
  failed: boolean;
  root: HTMLElement;
  stage: HTMLElement;
  toolbar: HTMLElement;
  legend: HTMLElement;
  arrow: HTMLElement;
  scale: HTMLElement;
  credit: HTMLElement;
  hint: HTMLElement;
  tooltip: HTMLElement;
  empty: HTMLElement;
  settings: Settings;
  mesh: IsoMesh | null;
  geo: SceneGeo | null;
  shells: Shell[] | null;
  stationInfo: (string | null)[] | null;
  labels: boolean;
  overlay: SceneOverlay | null;
  signature: string;
  viewState: Record<string, unknown> | null;
  tiles: LoadedTile[];
  tileKey: string;
  buffers: Map<string, MeshBuffers>;
  scaleInfo: { km: number; px: number; label: string };
  northAngle: number;
  afterRender: (() => void) | null;
  pendingLayers: number;
}

interface Host extends HTMLElement { _scene3d?: SceneState }

const MATERIAL = { ambient: 0.42, diffuse: 0.68, shininess: 28, specularColor: [48, 48, 48] };
const LIGHTING = new LightingEffect({
  ambient: new AmbientLight({ color: [255, 255, 255], intensity: 1.0 }),
  key: new DirectionalLight({ color: [255, 255, 255], intensity: 0.9, direction: [-1, -2, -3] }),
  fill: new DirectionalLight({ color: [255, 255, 255], intensity: 0.45, direction: [2, 1, 1] })
});
const INK: Rgba = [28, 40, 48, 255];

// Every live viewer. A page that replaces its result panel leaves the old viewer
// detached; its WebGL context is released when the next viewer is made.
const viewers = new Set<SceneState>();

function releaseDetached(): void {
  for (const state of viewers) {
    if (!state.root.isConnected) {
      state.deck?.finalize();
      state.deck = null;
      viewers.delete(state);
    }
  }
}

// Public API -----------------------------------------------------------------------

/** Show `mesh` (the selected Mw level) with the run's shells, stations and outline. */
export function mountIso(host: HTMLElement, mesh: IsoMesh | null | undefined, options: SceneOptions = {}): void {
  const state = ensureState(host as Host);
  state.mesh = mesh || null;
  if (options.geo !== undefined) state.geo = options.geo;
  if (options.shells !== undefined) state.shells = options.shells;
  if (options.stationInfo !== undefined) state.stationInfo = options.stationInfo;
  if (options.labels !== undefined) state.labels = options.labels;
  if (options.overlay !== undefined) state.overlay = options.overlay;
  if (!state.geo && state.settings.view === "map") state.settings.view = "orbit";
  if (state.geo && !state.viewState && state.settings.view === "orbit" && !state.signature) state.settings.view = "map";
  const signature = sceneSignature(state);
  if (signature !== state.signature) {
    // A new run: fit the camera and start over with automatic exaggeration.
    state.signature = signature;
    state.viewState = null;
    state.settings.exaggeration = null;
    state.settings.hidden = [];
    if (state.geo) state.settings.view = "map";
  }
  state.buffers.clear();
  renderScene(state);
}

/** Highlight another Mw level without asking the server, when the shells include it. */
export function selectIsoLevel(host: HTMLElement | null, level: number): boolean {
  const state = host ? (host as Host)._scene3d : undefined;
  if (!state || !state.shells) return false;
  const shell = state.shells.find(s => sameLevel(s.iso_mw, level));
  if (!shell) return false;
  const base = state.mesh || {};
  state.mesh = Object.assign({}, shell, {
    stations: base.stations, names: base.names, boundary: base.boundary
  });
  state.settings.hidden = state.settings.hidden.filter(h => !sameLevel(h, level));
  renderScene(state);
  return true;
}

/** Update the per-station hover lines (e.g. after the depth on show changed). */
export function setStationInfo(host: HTMLElement | null, info: (string | null)[] | null): void {
  const state = host ? (host as Host)._scene3d : undefined;
  if (state) state.stationInfo = info;
}

/** The export function of a mounted viewer, or undefined before the first surface. */
export function isoExporter(host: HTMLElement | null): (() => Promise<{ blob: Blob; dpi: number }>) | undefined {
  const state = host ? (host as Host)._scene3d : undefined;
  if (!state || !state.deck || state.failed) return undefined;
  return () => exportPng(state);
}

// Set-up ---------------------------------------------------------------------------

function ensureState(host: Host): SceneState {
  if (host._scene3d && host.contains(host._scene3d.root)) return host._scene3d;
  host.innerHTML = "";
  releaseDetached();
  const root = el("div", "s3d");
  const toolbar = el("div", "s3d-toolbar");
  const stage = el("div", "s3d-stage");
  const legend = el("div", "s3d-legend");
  const arrow = el("div", "s3d-north");
  arrow.innerHTML = '<svg viewBox="0 0 46 64" aria-hidden="true"><g class="s3d-north-rot"><text x="23" y="13" text-anchor="middle" font-size="14" font-weight="700" fill="#1c2830">N</text><polygon points="23,16 32,48 23,41 14,48" fill="#1c2830"/></g></svg>';
  const scale = el("div", "s3d-scale");
  scale.innerHTML = '<div class="bar"></div><span></span>';
  const credit = el("div", "s3d-credit");
  const hint = el("p", "s3d-hint");
  const tooltip = el("div", "s3d-tooltip");
  tooltip.hidden = true;
  const empty = el("p", "s3d-empty");
  empty.hidden = true;
  stage.append(legend, arrow, scale, credit, hint, tooltip, empty);
  root.append(toolbar, stage);
  host.appendChild(root);
  const previous = host._scene3d;
  const state: SceneState = {
    deck: null, failed: false, root, stage, toolbar, legend, arrow, scale, credit, hint, tooltip, empty,
    settings: previous ? previous.settings : {
      view: "orbit", exaggeration: null, basemap: DEFAULT_BASEMAP,
      basemapOpacity: 0.75, shellOpacity: 0.45, hidden: [], hiddenOverlay: []
    },
    mesh: null, geo: null, shells: null, stationInfo: null, labels: true, overlay: null, signature: "",
    viewState: null, tiles: [], tileKey: "", buffers: new Map(),
    scaleInfo: { km: 1, px: 80, label: "1 km" }, northAngle: 0, afterRender: null, pendingLayers: 0
  };
  host._scene3d = state;
  viewers.add(state);
  return state;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  return node;
}

function createDeck(state: SceneState): Deck<View[]> | null {
  if (state.deck || state.failed) return state.deck;
  try {
    state.deck = new Deck<View[]>({
      parent: state.stage as HTMLDivElement,
      width: "100%",
      height: "100%",
      controller: true,
      effects: [LIGHTING],
      useDevicePixels: true,
      layers: [],
      onViewStateChange: ({ viewState }) => {
        state.viewState = viewState as Record<string, unknown>;
        state.deck?.setProps({ viewState: viewState as never });
        return viewState;
      },
      onHover: (info: PickingInfo) => showTooltip(state, info),
      onAfterRender: () => {
        updateOverlays(state);
        const done = state.afterRender;
        if (done) { state.afterRender = null; done(); }
      },
      onError: (error: Error) => {
        // WebGL2 missing or lost: say so instead of leaving a blank box.
        state.failed = true;
        showEmpty(state, "This browser cannot draw the 3D view (WebGL2 is needed).");
        console.error(error);
      }
    });
    const canvas = state.stage.querySelector("canvas");
    if (canvas) {
      canvas.classList.add("s3d-canvas");
      canvas.addEventListener("contextmenu", event => event.preventDefault());
    }
  } catch (error) {
    state.failed = true;
    showEmpty(state, "This browser cannot draw the 3D view (WebGL2 is needed).");
    console.error(error);
  }
  return state.deck;
}

// Scene ----------------------------------------------------------------------------

function surfaces(state: SceneState): Shell[] {
  return surfaceList(state.mesh, state.shells, state.geo ? state.geo.mesh : null);
}

function overlayMesh(state: SceneState): IsoMesh {
  return state.mesh || (state.shells && state.shells[0]) || {};
}

function sceneSignature(state: SceneState): string {
  const extent = sceneExtent([overlayMesh(state)]);
  return [extent.x0, extent.x1, extent.y0, extent.y1].map(v => v.toFixed(3)).join(",") + (state.geo ? "|geo" : "");
}

interface Frame {
  kind: ViewKind;
  extent: Extent;
  spanKm: number;
  depthKm: number;
  exaggeration: number;
  origin: [number, number];          // km, orbit view
  lonlat: [number, number, number, number] | null;  // west, south, east, north (map view)
}

function sceneFrame(state: SceneState): Frame {
  const all = [overlayMesh(state), ...surfaces(state)];
  const extent = sceneExtent(all);
  const spanKm = Math.max(extent.x1 - extent.x0, extent.y1 - extent.y0, 1e-3);
  const depthKm = maxDepthKm(all);
  const exaggeration = state.settings.exaggeration ?? autoExaggeration(spanKm, depthKm);
  let lonlat: Frame["lonlat"] = null;
  if (state.geo) {
    let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
    const grow = (lon: number[] = [], lat: number[] = []) => {
      for (let i = 0; i < lon.length; i++) {
        w = Math.min(w, lon[i]); e = Math.max(e, lon[i]);
        s = Math.min(s, lat[i]); n = Math.max(n, lat[i]);
      }
    };
    grow(state.geo.mesh.lon, state.geo.mesh.lat);
    grow(state.geo.stations.lon, state.geo.stations.lat);
    for (const ring of state.geo.boundary) grow(ring.lon, ring.lat);
    for (const shell of state.shells || []) grow(shell.lon, shell.lat);
    if (isFinite(w)) lonlat = [w, s, e, n];
  }
  return {
    kind: state.settings.view === "map" && lonlat ? "map" : "orbit",
    extent, spanKm, depthKm, exaggeration,
    origin: [(extent.x0 + extent.x1) / 2, (extent.y0 + extent.y1) / 2],
    lonlat
  };
}

/** A point of the scene in the current view's coordinates. x/y: km (orbit) or lon/lat (map); depth in km. */
function at(frame: Frame, x: number, y: number, depthKm: number): [number, number, number] {
  if (frame.kind === "map") return [x, y, -depthKm * 1000 * frame.exaggeration];
  return [x - frame.origin[0], y - frame.origin[1], -depthKm * frame.exaggeration];
}

function renderScene(state: SceneState): void {
  const list = surfaces(state);
  const base = overlayMesh(state);
  const hasStations = !!(base.stations && base.stations.x.length);
  const hasBoundary = !!(base.boundary && base.boundary.length);
  if (!list.length && !hasStations && !hasBoundary) {
    showEmpty(state, "No surface at this Mw. Choose another value.");
    state.deck?.setProps({ layers: [] });
    return;
  }
  state.empty.hidden = true;
  const deck = createDeck(state);
  if (!deck) return;
  const frame = sceneFrame(state);
  buildToolbar(state, frame, list);
  buildLegend(state, frame, list);
  if (frame.kind === "map") ensureTiles(state, frame);
  state.credit.textContent = frame.kind === "map" && state.settings.basemap !== "none"
    ? (basemapSource(state.settings.basemap)?.attribution || "") : "";
  state.hint.textContent = frame.kind === "map"
    ? "Drag to move. Right-drag or Ctrl-drag to tilt and turn. Scroll to zoom."
    : "Drag to rotate. Right-drag or Shift-drag to pan. Scroll to zoom.";
  const view = frame.kind === "map"
    ? new MapView({ id: "map", controller: { dragRotate: true }, farZMultiplier: 4, nearZMultiplier: 0.05 })
    : new OrbitView({ id: "orbit", controller: true, orbitAxis: "Z" });
  if (!state.viewState || state.viewState.__kind !== frame.kind) state.viewState = fitView(state, frame);
  deck.setProps({ views: [view], viewState: state.viewState as never, layers: buildLayers(state, frame, list) });
}

function fitView(state: SceneState, frame: Frame): Record<string, unknown> {
  const width = Math.max(state.stage.clientWidth, 200);
  const height = Math.max(state.stage.clientHeight, 200);
  if (frame.kind === "map" && frame.lonlat) {
    const [w, s, e, n] = frame.lonlat;
    const fitted = new WebMercatorViewport({ width, height }).fitBounds([[w, s], [e, n]], { padding: Math.min(width, height) * 0.12 });
    return {
      __kind: "map", longitude: fitted.longitude, latitude: fitted.latitude,
      zoom: fitted.zoom - 0.35, pitch: 55, bearing: -20, maxPitch: 85, minZoom: 3, maxZoom: 17
    };
  }
  const height3d = frame.depthKm * frame.exaggeration;
  const span = Math.max(frame.spanKm, height3d);
  return {
    __kind: "orbit", target: [0, 0, -height3d / 2], rotationX: 30, rotationOrbit: -30,
    minRotationX: -89, maxRotationX: 89,
    zoom: Math.log2(Math.min(width, height) / (span * 1.7)), minZoom: -12, maxZoom: 12
  };
}

function buildLayers(state: SceneState, frame: Frame, list: Shell[]): Layer[] {
  const { settings } = state;
  const base = overlayMesh(state);
  const geoFor = (shell: Shell) => {
    if (frame.kind !== "map") return null;
    if (shell.lon && shell.lat) return { lon: shell.lon, lat: shell.lat };
    return state.geo ? state.geo.mesh : null;
  };
  const selected = state.mesh && !state.mesh.empty ? state.mesh.iso_mw : undefined;
  const layers: Layer[] = [];
  const opaque: Layer[] = [];
  const glass: Layer[] = [];
  list.forEach((shell, index) => {
    if (settings.hidden.some(h => sameLevel(h, shell.iso_mw))) return;
    const key = index + "|" + frame.kind + "|" + frame.exaggeration;
    let buffers = state.buffers.get(key);
    if (!buffers) {
      buffers = meshBuffers(shell, geoFor(shell), frame.exaggeration, frame.origin);
      state.buffers.set(key, buffers);
    }
    const isSelected = list.length === 1 || sameLevel(shell.iso_mw, selected);
    const color = (shell.color || [0.2, 0.4, 0.8]).slice(0, 3);
    const layer = new IsoMeshLayer({
      // One id per view: a layer's 64-bit position setting is fixed when it is made.
      id: "shell-" + shell.iso_mw + "-" + frame.kind,
      mesh: buffers,
      color: [color[0], color[1], color[2], isSelected ? 1 : settings.shellOpacity],
      material: MATERIAL,
      pickable: true,
      parameters: isSelected
        ? { cullMode: "none" }
        : { cullMode: "none", depthWriteEnabled: false },
      ...(frame.kind === "map" ? { coordinateSystem: "lnglat" } : { coordinateSystem: "cartesian" })
    } as never) as unknown as Layer;
    (isSelected ? opaque : glass).push(layer);
  });
  // The map plate first, as the ground of reference: it does not hide what lies below it,
  // so the surfaces stay readable however light the map is ("x-ray" view of the subsurface).
  if (frame.kind === "map" && settings.basemap !== "none") {
    for (const loaded of state.tiles) {
      layers.push(new BitmapLayer({
        id: "tile-" + settings.basemap + "-" + loaded.tile.z + "-" + loaded.tile.x + "-" + loaded.tile.y,
        image: loaded.image as never,
        bounds: loaded.tile.bounds,
        opacity: settings.basemapOpacity,
        parameters: { depthWriteEnabled: false, depthCompare: "always", cullMode: "none" }
      }) as unknown as Layer);
    }
  }
  const [box, depthLabels] = boxLayers(state, frame);
  // Opaque surface next, then the events (hidden only by the opaque surface), then the
  // see-through surfaces, the larger (higher Mw) behind the smaller.
  layers.push(box, ...opaque, ...eventLayers(state, frame), ...glass.reverse());
  // Map layers and labels last, so nothing covers them.
  layers.push(...mapLayers(state, frame), depthLabels, ...surfaceLayers(state, frame, base));
  return layers;
}

function overlayOn(state: SceneState, key: string): boolean {
  return !state.settings.hiddenOverlay.includes(key);
}

/** Positions of overlay points in the current view (map: lon/lat, orbit: km). */
function overlayPositions(frame: Frame, pts: ScenePoints, depth?: (number | null)[]): [number, number, number][] {
  const useLonLat = frame.kind === "map";
  return pts.x.map((x, i) => at(frame, useLonLat ? pts.lon[i] : x, useLonLat ? pts.lat[i] : pts.y[i], (depth && depth[i]) || 0));
}

/** Catalog events as circles at their hypocentre depth, coloured on the map's Ml scale. */
function eventLayers(state: SceneState, frame: Frame): Layer[] {
  const events = state.overlay && state.overlay.events;
  if (!events || !events.x.length || !overlayOn(state, "events")) return [];
  const positions = overlayPositions(frame, events, events.depth);
  const radii = eventRadii(events.ml);
  const data = positions.map((position, i) => ({
    position, radius: radii[i], ml: events.ml[i], depth: events.depth[i],
    color: [...events.color[i].slice(0, 3).map(c => Math.round(c * 255)), 235]
  })).sort((a, b) => a.ml - b.ml);
  return [new ScatterplotLayer({
    id: "events-" + frame.kind,
    data,
    getPosition: (d: { position: number[] }) => d.position as [number, number, number],
    getRadius: (d: { radius: number }) => d.radius,
    radiusUnits: "pixels",
    billboard: true,
    stroked: true,
    getFillColor: (d: { color: number[] }) => d.color as [number, number, number, number],
    getLineColor: [20, 26, 32, 230],
    getLineWidth: 1,
    lineWidthUnits: "pixels",
    pickable: true,
    coordinateSystem: frame.kind === "map" ? "lnglat" : "cartesian"
  } as never) as unknown as Layer];
}

/** Shapefile layers at the surface: lines, polygon edges and points, in their legend colour. */
function mapLayers(state: SceneState, frame: Frame): Layer[] {
  const layers: Layer[] = [];
  const coordinateSystem = frame.kind === "map" ? "lnglat" : "cartesian";
  (state.overlay ? state.overlay.layers : []).forEach((item, n) => {
    if (!overlayOn(state, "layer:" + item.label)) return;
    const color = hexRgba(item.color);
    if (item.lines.length) {
      layers.push(new PathLayer({
        id: "maplayer-lines-" + n + "-" + frame.kind,
        data: item.lines.map(line => ({ path: overlayPositions(frame, line), label: item.label })),
        getPath: (d: { path: number[][] }) => d.path as never,
        getColor: color, getWidth: 2.5, widthUnits: "pixels", jointRounded: true, capRounded: true,
        pickable: true, parameters: { depthCompare: "always" }, coordinateSystem
      } as never) as unknown as Layer);
    }
    if (item.points && item.points.x.length) {
      layers.push(new ScatterplotLayer({
        id: "maplayer-points-" + n + "-" + frame.kind,
        data: overlayPositions(frame, item.points).map(position => ({ position, label: item.label })),
        getPosition: (d: { position: number[] }) => d.position as [number, number, number],
        getRadius: 4, radiusUnits: "pixels", billboard: true, stroked: true,
        getFillColor: color, getLineColor: [255, 255, 255, 255], getLineWidth: 1, lineWidthUnits: "pixels",
        pickable: true, parameters: { depthCompare: "always" }, coordinateSystem
      } as never) as unknown as Layer);
    }
  });
  return layers;
}

/** Legend rows for the events and the shapefile layers, after the isosurface rows. */
function overlayLegendRows(state: SceneState): { key: string; text: string; color: string; kind: "circle" | "line" }[] {
  const rows: { key: string; text: string; color: string; kind: "circle" | "line" }[] = [];
  const events = state.overlay && state.overlay.events;
  if (events && events.x.length) {
    rows.push({ key: "events", text: "Catalog events (" + events.x.length + ", Ml)", color: "#f0c020", kind: "circle" });
  }
  for (const item of state.overlay ? state.overlay.layers : []) {
    rows.push({ key: "layer:" + item.label, text: item.label, color: item.color, kind: item.lines.length ? "line" : "circle" });
  }
  return rows;
}

function cornerPoints(frame: Frame): [number, number][] {
  if (frame.kind === "map" && frame.lonlat) {
    const [w, s, e, n] = frame.lonlat;
    return [[w, s], [e, s], [e, n], [w, n]];
  }
  const { x0, x1, y0, y1 } = frame.extent;
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}

/** Box from the surface down to the deepest level, with depth labels at one corner. */
function boxLayers(state: SceneState, frame: Frame): Layer[] {
  const corners = cornerPoints(frame);
  const deepest = frame.depthKm;
  const segments: { from: number[]; to: number[]; strong: boolean }[] = [];
  for (let c = 0; c < 4; c++) {
    const [x, y] = corners[c];
    const [nx, ny] = corners[(c + 1) % 4];
    segments.push({ from: at(frame, x, y, 0), to: at(frame, nx, ny, 0), strong: true });
    segments.push({ from: at(frame, x, y, deepest), to: at(frame, nx, ny, deepest), strong: false });
    segments.push({ from: at(frame, x, y, 0), to: at(frame, x, y, deepest), strong: false });
  }
  const ticks = depthTicks(deepest);
  const [tx, ty] = corners[0];
  const tickLen = frame.kind === "map" && frame.lonlat ? (frame.lonlat[2] - frame.lonlat[0]) * 0.015 : frame.spanKm * 0.015;
  for (const depth of ticks) {
    segments.push({ from: at(frame, tx, ty, depth), to: at(frame, tx - tickLen, ty, depth), strong: true });
  }
  const coordinateSystem = frame.kind === "map" ? "lnglat" : "cartesian";
  return [
    new LineLayer({
      id: "box",
      data: segments,
      getSourcePosition: (d: { from: number[] }) => d.from as [number, number, number],
      getTargetPosition: (d: { to: number[] }) => d.to as [number, number, number],
      getColor: (d: { strong: boolean }) => (d.strong ? [40, 52, 60, 200] : [40, 52, 60, 110]),
      getWidth: (d: { strong: boolean }) => (d.strong ? 1.6 : 1),
      widthUnits: "pixels",
      coordinateSystem
    } as never) as unknown as Layer,
    new TextLayer({
      id: "depth-labels",
      data: ticks.map(depth => ({ depth, position: at(frame, tx - tickLen * 1.6, ty, depth) })),
      getPosition: (d: { position: number[] }) => d.position as [number, number, number],
      getText: (d: { depth: number }) => d.depth + " km",
      getSize: 12,
      getColor: INK,
      getTextAnchor: "end",
      getAlignmentBaseline: "center",
      fontFamily: "system-ui, sans-serif",
      fontWeight: 600,
      characterSet: "auto",
      background: true,
      getBackgroundColor: [255, 255, 255, 200],
      backgroundPadding: [3, 1],
      parameters: { depthCompare: "always" },
      coordinateSystem
    } as never) as unknown as Layer
  ];
}

/** Outline, station pins and names, at the surface (above the background map). */
function surfaceLayers(state: SceneState, frame: Frame, base: IsoMesh): Layer[] {
  const coordinateSystem = frame.kind === "map" ? "lnglat" : "cartesian";
  const layers: Layer[] = [];
  const ringsKm = base.boundary || [];
  const rings = frame.kind === "map" && state.geo
    ? state.geo.boundary.map(r => r.lon.map((lon, i) => [lon, r.lat[i], 0]))
    : ringsKm.map(r => r.x.map((x, i) => at(frame, x, r.y[i], 0)));
  if (rings.length) {
    layers.push(new PathLayer({
      id: "outline", data: rings, getPath: (d: number[][]) => d as never,
      getColor: [20, 26, 32, 230], getWidth: 2, widthUnits: "pixels",
      parameters: { depthCompare: "always" }, coordinateSystem
    } as never) as unknown as Layer);
  }
  const st = base.stations;
  if (!st || !st.x.length) return layers;
  const names = base.names || [];
  const stations = st.x.map((x, i) => ({
    index: i,
    name: names[i] || "Station " + (i + 1),
    position: frame.kind === "map" && state.geo
      ? [state.geo.stations.lon[i], state.geo.stations.lat[i], 0]
      : at(frame, x, st.y[i], 0)
  }));
  const unit = frame.kind === "map" ? 1000 : 1;   // metres per km on the map, km in the orbit view
  const radius = frame.spanKm * 0.007 * unit;
  const height = frame.spanKm * 0.045 * unit;
  layers.push(new ColumnLayer({
    id: "stations",
    data: stations,
    diskResolution: 3,
    angle: 90,
    radius,
    extruded: true,
    getPosition: (d: { position: number[] }) => d.position as [number, number, number],
    getElevation: height,
    getFillColor: [32, 36, 44, 255],
    material: MATERIAL,
    pickable: true,
    coordinateSystem
  } as never) as unknown as Layer);
  if (!state.labels) return layers;
  layers.push(new TextLayer({
    id: "station-names",
    data: stations,
    getPosition: (d: { position: number[] }) => [d.position[0], d.position[1], height] as [number, number, number],
    getText: (d: { name: string }) => d.name,
    getSize: 12,
    getColor: [16, 32, 48, 255],
    getPixelOffset: [6, -6],
    getTextAnchor: "start",
    getAlignmentBaseline: "bottom",
    fontFamily: "system-ui, sans-serif",
    fontWeight: 700,
    characterSet: "auto",
    background: true,
    getBackgroundColor: [255, 255, 255, 225],
    backgroundPadding: [3, 1],
    parameters: { depthCompare: "always" },
    coordinateSystem
  } as never) as unknown as Layer);
  return layers;
}

function ensureTiles(state: SceneState, frame: Frame): void {
  const source = basemapSource(state.settings.basemap);
  if (!source || !frame.lonlat) {
    state.tiles = [];
    state.tileKey = "";
    return;
  }
  const [w, s, e, n] = frame.lonlat;
  const padX = (e - w) * 0.12 + 0.01, padY = (n - s) * 0.12 + 0.01;
  const box: [number, number, number, number] = [w - padX, s - padY, e + padX, n + padY];
  const key = source.key + "|" + box.map(v => v.toFixed(4)).join(",");
  if (key === state.tileKey) return;
  state.tileKey = key;
  state.tiles = [];
  loadBasemap(source, box, loaded => {
    if (state.tileKey !== key) return;   // the source or area changed meanwhile
    state.tiles.push(loaded);
    scheduleLayers(state);
  });
}

/** Rebuild the layers once per frame while tiles arrive. */
function scheduleLayers(state: SceneState): void {
  if (state.pendingLayers) return;
  state.pendingLayers = requestAnimationFrame(() => {
    state.pendingLayers = 0;
    if (!state.deck) return;
    const frame = sceneFrame(state);
    state.deck.setProps({ layers: buildLayers(state, frame, surfaces(state)) });
  });
}

// Controls and overlays --------------------------------------------------------------

function buildToolbar(state: SceneState, frame: Frame, list: Shell[]): void {
  const s = state.settings;
  const parts: string[] = [];
  if (state.geo) {
    parts.push('<span class="s3d-group" role="group" aria-label="View">' +
      '<button type="button" data-view="map" class="' + (frame.kind === "map" ? "on" : "") + '">Map</button>' +
      '<button type="button" data-view="orbit" class="' + (frame.kind === "orbit" ? "on" : "") + '">Orbit</button></span>');
  }
  parts.push('<label>Depth ×<input type="range" data-set="exaggeration" min="1" max="20" step="1" value="' +
    frame.exaggeration + '"><output>' + frame.exaggeration + '</output></label>');
  if (frame.kind === "map") {
    parts.push('<label>Map<select data-set="basemap">' +
      BASEMAPS.map(b => '<option value="' + b.key + '"' + (b.key === s.basemap ? " selected" : "") + ">" + b.label + "</option>").join("") +
      '<option value="none"' + (s.basemap === "none" ? " selected" : "") + ">None</option></select></label>");
    if (s.basemap !== "none") {
      parts.push('<label>Map opacity<input type="range" data-set="basemapOpacity" min="0" max="1" step="0.05" value="' + s.basemapOpacity + '"></label>');
    }
  }
  if (list.length > 1) {
    parts.push('<label>Other surfaces<input type="range" data-set="shellOpacity" min="0.05" max="0.9" step="0.05" value="' + s.shellOpacity + '"></label>');
  }
  parts.push('<button type="button" data-action="reset">Reset view</button>');
  state.toolbar.innerHTML = parts.join("");
  state.toolbar.querySelectorAll<HTMLButtonElement>("button[data-view]").forEach(button => {
    button.addEventListener("click", () => {
      s.view = button.dataset.view as ViewKind;
      renderScene(state);
    });
  });
  state.toolbar.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-set]").forEach(input => {
    const name = input.dataset.set as keyof Settings;
    const live = input instanceof HTMLInputElement;
    input.addEventListener(live ? "input" : "change", () => {
      if (name === "basemap") s.basemap = input.value;
      else if (name === "exaggeration") {
        s.exaggeration = Number(input.value);
        const out = input.parentElement?.querySelector("output");
        if (out) out.textContent = input.value;
        state.buffers.clear();
        // Keep the camera on the same part of the (now taller or flatter) box.
        if (state.viewState && state.viewState.__kind === "orbit") {
          const height3d = sceneFrame(state).depthKm * Number(input.value);
          state.viewState = Object.assign({}, state.viewState, { target: [0, 0, -height3d / 2] });
        }
      } else if (name === "basemapOpacity") s.basemapOpacity = Number(input.value);
      else if (name === "shellOpacity") s.shellOpacity = Number(input.value);
      if (name === "basemap") renderScene(state);
      else redrawLayers(state);
    });
  });
  state.toolbar.querySelector("[data-action=reset]")?.addEventListener("click", () => {
    state.viewState = null;
    renderScene(state);
  });
}

function redrawLayers(state: SceneState): void {
  if (!state.deck) return;
  const frame = sceneFrame(state);
  buildLegend(state, frame, surfaces(state));
  state.deck.setProps({ viewState: state.viewState as never, layers: buildLayers(state, frame, surfaces(state)) });
}

function buildLegend(state: SceneState, frame: Frame, list: Shell[]): void {
  const extra = overlayLegendRows(state);
  if (!list.length && !extra.length) {
    state.legend.hidden = true;
    return;
  }
  state.legend.hidden = false;
  const selected = state.mesh && !state.mesh.empty ? state.mesh.iso_mw : undefined;
  const rows = list.slice().reverse().map(shell => {
    const level = shell.iso_mw ?? 0;
    const on = !state.settings.hidden.some(h => sameLevel(h, level));
    const mark = list.length === 1 || sameLevel(level, selected) ? " s3d-selected" : "";
    return '<label class="s3d-row' + mark + '"><input type="checkbox" data-level="' + level + '"' + (on ? " checked" : "") +
      '><span class="sw" style="background:' + cssColor(shell.color) + '"></span>Mw ' + level.toFixed(1) + "</label>";
  });
  state.legend.innerHTML = (rows.length ? '<div class="s3d-legend-title">Isosurface</div>' + rows.join("") : "") +
    '<div class="s3d-legend-note">Depth ×' + frame.exaggeration + "</div>";
  if (extra.length) {
    const title = el("div", "s3d-legend-title");
    title.textContent = "On the map";
    const note = state.legend.querySelector(".s3d-legend-note");
    state.legend.insertBefore(title, note);
    for (const row of extra) {
      const label = el("label", "s3d-row");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = overlayOn(state, row.key);
      box.addEventListener("change", () => {
        const hidden = state.settings.hiddenOverlay.filter(k => k !== row.key);
        if (!box.checked) hidden.push(row.key);
        state.settings.hiddenOverlay = hidden;
        redrawLayers(state);
      });
      const swatch = el("span", row.kind === "circle" ? "sw s3d-sw-dot" : "sw s3d-sw-line");
      swatch.style.background = row.color;
      const text = document.createElement("span");
      text.textContent = row.text;
      label.append(box, swatch, text);
      state.legend.insertBefore(label, note);
    }
  }
  state.legend.querySelectorAll<HTMLInputElement>("input[data-level]").forEach(input => {
    input.addEventListener("change", () => {
      const level = Number(input.dataset.level);
      const hidden = state.settings.hidden.filter(h => !sameLevel(h, level));
      if (!input.checked) hidden.push(level);
      state.settings.hidden = hidden;
      redrawLayers(state);
    });
  });
}

function showEmpty(state: SceneState, message: string): void {
  state.empty.textContent = message;
  state.empty.hidden = false;
  state.legend.hidden = true;
}

function showTooltip(state: SceneState, info: PickingInfo): void {
  const tip = state.tooltip;
  const id = info.layer ? info.layer.id : "";
  let text = "";
  if (id.startsWith("shell-")) {
    text = "Mw " + parseFloat(id.slice(6)).toFixed(1) + " isosurface";
  } else if (id.startsWith("events-") && info.object) {
    const event = info.object as { ml: number; depth: number | null };
    text = "Catalog event, Ml " + event.ml.toFixed(2) + "\n" +
      (event.depth == null ? "No depth in the catalog: drawn at the surface" : "Depth " + event.depth.toFixed(1) + " km");
  } else if (id.startsWith("maplayer-") && info.object) {
    text = (info.object as { label: string }).label;
  } else if (id === "stations" && info.object) {
    const station = info.object as { index: number; name: string };
    const extra = state.stationInfo ? state.stationInfo[station.index] : null;
    text = station.name + (extra ? "\n" + extra : "");
  }
  if (!text) {
    tip.hidden = true;
    return;
  }
  tip.textContent = text;
  tip.hidden = false;
  tip.style.left = Math.min(info.x + 14, state.stage.clientWidth - 160) + "px";
  tip.style.top = Math.max(info.y - 10, 4) + "px";
}

/** North arrow and scale bar, measured at the middle of the scene's surface. */
function updateOverlays(state: SceneState): void {
  const deck = state.deck;
  if (!deck) return;
  const viewport = deck.getViewports()[0];
  if (!viewport) return;
  const frame = sceneFrame(state);
  // Measure along a tenth of the scene (not 1 km, which can be a pixel or two wide).
  const stepKm = Math.max(frame.spanKm / 10, 1e-3);
  let centre: number[], east: number[], north: number[];
  if (frame.kind === "map" && frame.lonlat) {
    const lon = (frame.lonlat[0] + frame.lonlat[2]) / 2, lat = (frame.lonlat[1] + frame.lonlat[3]) / 2;
    const kmLon = stepKm / (111.32 * Math.cos(lat * Math.PI / 180)), kmLat = stepKm / 111.132;
    centre = viewport.project([lon, lat, 0]);
    east = viewport.project([lon + kmLon, lat, 0]);
    north = viewport.project([lon, lat + kmLat, 0]);
  } else {
    centre = viewport.project([0, 0, 0]);
    east = viewport.project([stepKm, 0, 0]);
    north = viewport.project([0, stepKm, 0]);
  }
  const nx = north[0] - centre[0], ny = north[1] - centre[1];
  const northLen = Math.hypot(nx, ny);
  state.northAngle = Math.atan2(nx, -ny);
  const rot = state.arrow.querySelector(".s3d-north-rot");
  if (rot && northLen > 2) rot.setAttribute("transform", "rotate(" + (state.northAngle * 180 / Math.PI) + " 23 42)");
  state.arrow.style.opacity = northLen > 2 ? "1" : "0.35";
  const pxPerKm = Math.max(Math.hypot(east[0] - centre[0], east[1] - centre[1]), northLen) / stepKm;
  const cssW = state.stage.clientWidth || 640;
  state.scaleInfo = niceScaleBar(pxPerKm, Math.max(80, cssW * 0.16));
  const bar = state.scale.querySelector(".bar") as HTMLElement;
  const label = state.scale.querySelector("span") as HTMLElement;
  bar.style.width = Math.max(24, state.scaleInfo.px) + "px";
  label.textContent = state.scaleInfo.label;
}

// PNG export -------------------------------------------------------------------------

function nextRender(state: SceneState): Promise<void> {
  return new Promise(resolve => {
    let settled = false;
    const finish = () => { if (!settled) { settled = true; resolve(); } };
    state.afterRender = finish;
    state.deck?.redraw("export");
    setTimeout(finish, 4000);
  });
}

/** Render the view at 1200 dpi (or the largest the graphics card allows), with its legend. */
async function exportPng(state: SceneState): Promise<{ blob: Blob; dpi: number }> {
  const deck = state.deck;
  if (!deck) throw new Error("Show the 3D surface first.");
  const cssW = state.stage.clientWidth || 800;
  const cssH = state.stage.clientHeight || 560;
  const device = (deck as unknown as { device?: { limits?: { maxTextureDimension2D?: number }; gl?: WebGL2RenderingContext } }).device;
  const gl = device?.gl;
  const maxSide = Math.min(device?.limits?.maxTextureDimension2D || 4096, 16384);
  let factor = exportScale(cssW, cssH, 1200, maxSide);
  state.tooltip.hidden = true;
  try {
    const canvas = deck.getCanvas() as HTMLCanvasElement;
    for (let attempt = 0; attempt < 3; attempt++) {
      deck.setProps({ useDevicePixels: factor });
      await nextRender(state);
      await nextRender(state);
      // The browser may still have drawn into a smaller buffer than the canvas: shrink and redraw.
      const drawn = gl ? gl.drawingBufferWidth : canvas.width;
      if (drawn >= canvas.width - 1) break;
      factor = Math.max(1, factor * (drawn / canvas.width) * 0.99);
    }
    const shot = document.createElement("canvas");
    shot.width = canvas.width;
    shot.height = canvas.height;
    const ctx = shot.getContext("2d") as CanvasRenderingContext2D;
    ctx.fillStyle = "#f4f7f8";
    ctx.fillRect(0, 0, shot.width, shot.height);
    ctx.drawImage(canvas, 0, 0);
    drawExportOverlays(state, ctx, shot.width / cssW, shot.width, shot.height);
    const blob = await new Promise<Blob | null>(resolve => shot.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("The browser could not encode the 3D figure.");
    const dpi = Math.max(1, Math.min(1200, Math.round(96 * shot.width / cssW)));
    return { blob: await pngWithDpi(blob, dpi), dpi };
  } finally {
    // Back to screen resolution; luma resizes on the next frame, so ask for one.
    deck.setProps({ useDevicePixels: true });
    deck.redraw("export done");
  }
}

function drawExportOverlays(state: SceneState, ctx: CanvasRenderingContext2D, u: number, width: number, height: number): void {
  const margin = 14 * u;
  ctx.textBaseline = "middle";
  // Legend, top left.
  const list = surfaces(state).filter(s => !state.settings.hidden.some(h => sameLevel(h, s.iso_mw))).reverse();
  const extra = overlayLegendRows(state).filter(row => overlayOn(state, row.key));
  if (list.length || extra.length) {
    const rowH = 20 * u;
    ctx.font = "400 " + Math.round(12 * u) + "px sans-serif";
    const widest = Math.max(0, ...extra.map(row => ctx.measureText(row.text).width));
    const boxW = Math.max(128 * u, widest + 40 * u);
    const boxH = (list.length + 2 + (extra.length ? extra.length + 1 : 0)) * rowH + 8 * u;
    ctx.fillStyle = "rgba(255,255,255,0.92)";
    ctx.fillRect(margin, margin, boxW, boxH);
    ctx.fillStyle = "#1c2830";
    ctx.font = "700 " + Math.round(12 * u) + "px sans-serif";
    ctx.textAlign = "left";
    if (list.length) ctx.fillText("Isosurface", margin + 8 * u, margin + rowH * 0.7);
    const selected = state.mesh && !state.mesh.empty ? state.mesh.iso_mw : undefined;
    list.forEach((shell, n) => {
      const y = margin + rowH * (n + 1.7);
      ctx.fillStyle = cssColor(shell.color);
      ctx.fillRect(margin + 8 * u, y - 6 * u, 16 * u, 12 * u);
      ctx.fillStyle = "#1c2830";
      const strong = list.length === 1 || sameLevel(shell.iso_mw, selected);
      ctx.font = (strong ? "700 " : "400 ") + Math.round(12 * u) + "px sans-serif";
      ctx.fillText("Mw " + (shell.iso_mw ?? 0).toFixed(1), margin + 30 * u, y);
    });
    let next = list.length + 1.7;
    if (extra.length) {
      ctx.font = "700 " + Math.round(12 * u) + "px sans-serif";
      ctx.fillText("On the map", margin + 8 * u, margin + rowH * next);
      next += 1;
      ctx.font = "400 " + Math.round(12 * u) + "px sans-serif";
      for (const row of extra) {
        const y = margin + rowH * next;
        ctx.fillStyle = row.color;
        if (row.kind === "circle") {
          ctx.beginPath();
          ctx.arc(margin + 16 * u, y, 5 * u, 0, 2 * Math.PI);
          ctx.fill();
        } else {
          ctx.fillRect(margin + 8 * u, y - 1.5 * u, 16 * u, 3 * u);
        }
        ctx.fillStyle = "#1c2830";
        ctx.fillText(row.text, margin + 30 * u, y);
        next += 1;
      }
    }
    ctx.font = "400 " + Math.round(11 * u) + "px sans-serif";
    ctx.fillText("Depth ×" + sceneFrame(state).exaggeration, margin + 8 * u, margin + rowH * next);
  }
  // Scale bar, bottom left.
  const barW = Math.max(24, state.scaleInfo.px) * u;
  const barY = height - margin - 16 * u;
  ctx.fillStyle = "rgba(255,255,255,0.94)";
  ctx.fillRect(margin, barY - 24 * u, barW + 16 * u, 38 * u);
  ctx.fillStyle = "#1c2830";
  ctx.fillRect(margin + 8 * u, barY, barW, Math.max(3, 3 * u));
  ctx.font = "700 " + Math.round(12 * u) + "px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(state.scaleInfo.label, margin + 8 * u + barW / 2, barY - 10 * u);
  // North arrow, top right.
  ctx.save();
  ctx.translate(width - margin - 18 * u, margin + 34 * u);
  ctx.rotate(state.northAngle);
  ctx.beginPath();
  ctx.moveTo(0, -10 * u);
  ctx.lineTo(9 * u, 22 * u);
  ctx.lineTo(0, 15 * u);
  ctx.lineTo(-9 * u, 22 * u);
  ctx.closePath();
  ctx.fillStyle = "#1c2830";
  ctx.fill();
  ctx.font = "700 " + Math.round(14 * u) + "px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("N", 0, -20 * u);
  ctx.restore();
  // Background map credit, bottom right.
  const credit = state.credit.textContent || "";
  if (credit) {
    ctx.font = "400 " + Math.round(10 * u) + "px sans-serif";
    ctx.textAlign = "right";
    const w = ctx.measureText(credit).width;
    ctx.fillStyle = "rgba(255,255,255,0.85)";
    ctx.fillRect(width - margin - w - 8 * u, height - margin - 14 * u, w + 8 * u, 16 * u);
    ctx.fillStyle = "#1c2830";
    ctx.fillText(credit, width - margin - 4 * u, height - margin - 6 * u);
  }
}
