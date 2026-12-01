// Pure numeric helpers of the array-design page. No DOM, no state.
//
// These mirror the server-side science (array_design/scoring.py and friends)
// and were ported line for line from the original page: same arithmetic, same
// tolerances. Do not "tidy" them; a change here must match a change in Python.

export const TEXAS = { west: -106.65, east: -93.51, south: 25.84, north: 36.5 };
/** Metres per degree of latitude. */
export const M_LAT = 111132;

export type Point = number[];
export interface Domain { xmin: number; xmax: number; ymin: number; ymax: number }
export interface GeoBox { west: number; east: number; south: number; north: number }
export interface XyWeight { x: number; y: number; sigma: number; amplitude: number }
export interface MapWeight { lon: number; lat: number; sigma: number; amplitude: number }
export interface Focus {
  center: Point;
  shape: string;
  radius: number;
  rx: number;
  ry: number;
  rotation: number;
}
/** A focused area in grid metres, as sent to the server. */
export interface FocusSpec { x: number; y: number; rx: number; ry: number; rotation: number }
export interface ScenarioStats {
  median: number | null;
  maximum: number | null;
  ratio?: number | null;
  empty?: boolean;
}

/** Metres per degree of longitude at this latitude. */
export function mLon(lat: number): number { return 111320 * Math.cos(lat * Math.PI / 180); }

/** "Hot" colour ramp of the weight preview, t in 0..1. */
export function hot(t: number): [number, number, number] {
  t = Math.max(0, Math.min(1, t));
  let r = 0, g = 0, b = 0;
  if (t < 0.36) r = t / 0.36;
  else if (t < 0.72) { r = 1; g = (t - 0.36) / 0.36; }
  else { r = 1; g = 1; b = (t - 0.72) / 0.28; }
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

/** Colour ramp of the magnitude maps, t in 0..1. */
export function mwColor(t: number): [number, number, number] {
  t = Math.max(0, Math.min(1, t));
  let r, g, b;
  if (t < 0.5) {
    const u = t / 0.5;
    r = Math.round(30 + 180 * u);
    g = Math.round(70 + 170 * u);
    b = Math.round(210 * (1 - u) + 40);
  } else {
    const u = (t - 0.5) / 0.5;
    r = Math.round(210 + 45 * u);
    g = Math.round(240 * (1 - u));
    b = Math.round(40 * (1 - u));
  }
  return [r, g, b];
}

/** Preview weight field on a 90 × 90 grid in X–Y metres (the page's `localWeight`). */
export function localWeight(box: Domain, weights: XyWeight[]): number[][] {
  const n = 90;
  const field: number[][] = [];
  for (let j = 0; j < n; j++) {
    const y = box.ymin + (j + 0.5) / n * (box.ymax - box.ymin);
    const row: number[] = [];
    for (let i = 0; i < n; i++) {
      const x = box.xmin + (i + 0.5) / n * (box.xmax - box.xmin);
      let value = 0;
      for (const w of weights) {
        const dx = x - w.x;
        const dy = y - w.y;
        value += w.amplitude * Math.exp(-(dx * dx + dy * dy) / (2 * w.sigma * w.sigma));
      }
      row.push(value);
    }
    field.push(row);
  }
  return field;
}

/** Preview weight field on a 90 × 90 grid over a longitude/latitude box (the page's `previewGeo`). */
export function previewGeo(box: GeoBox, weights: MapWeight[]): number[][] {
  const lat0 = (box.south + box.north) / 2;
  const mx = mLon(lat0);
  const n = 90;
  const field: number[][] = [];
  for (let j = 0; j < n; j++) {
    const lat = box.south + (j + 0.5) / n * (box.north - box.south);
    const y = (lat - box.south) * M_LAT;
    const row: number[] = [];
    for (let i = 0; i < n; i++) {
      const lon = box.west + (i + 0.5) / n * (box.east - box.west);
      const x = (lon - box.west) * mx;
      let value = 0;
      for (const w of weights) {
        const dx = x - (w.lon - box.west) * mx;
        const dy = y - (w.lat - box.south) * M_LAT;
        value += w.amplitude * Math.exp(-(dx * dx + dy * dy) / (2 * w.sigma * w.sigma));
      }
      row.push(value);
    }
    field.push(row);
  }
  return field;
}

/** 72-point outline of the focused area, in the coordinates of `area`. */
export function focusRing(focus: Focus | null, area: "map" | "xy"): Point[] {
  if (!focus || !focus.center) return [];
  const rx = focus.shape === "ellipse" ? focus.rx : focus.radius;
  const ry = focus.shape === "ellipse" ? focus.ry : focus.radius;
  if (!(rx > 0) || !(ry > 0)) return [];
  const rot = ((focus.shape === "ellipse" ? focus.rotation : 0) || 0) * Math.PI / 180;
  const cosine = Math.cos(rot);
  const sine = Math.sin(rot);
  const ring: Point[] = [];
  for (let i = 0; i < 72; i++) {
    const angle = 2 * Math.PI * i / 72;
    const ex = rx * Math.cos(angle);
    const ny = ry * Math.sin(angle);
    const east = ex * cosine - ny * sine;
    const north = ex * sine + ny * cosine;
    if (area === "map") {
      ring.push([
        focus.center[0] + east / mLon(focus.center[1]),
        focus.center[1] + north / M_LAT
      ]);
    } else {
      ring.push([focus.center[0] + east, focus.center[1] + north]);
    }
  }
  return ring;
}

/**
 * The focused area in grid metres. In map mode `box` is the design box whose
 * south-west corner is the grid origin; in X–Y mode it is not used.
 */
export function focusMetres(focus: Focus | null, area: "map" | "xy", box: GeoBox | null): FocusSpec | null {
  if (!focus || !focus.center) return null;
  const rx = focus.shape === "ellipse" ? Number(focus.rx) : Number(focus.radius);
  const ry = focus.shape === "ellipse" ? Number(focus.ry) : Number(focus.radius);
  if (!(rx > 0) || !(ry > 0)) return null;
  let x, y;
  if (area === "map") {
    const b = box as GeoBox;
    const lat0 = (b.south + b.north) / 2;
    x = (focus.center[0] - b.west) * mLon(lat0);
    y = (focus.center[1] - b.south) * M_LAT;
  } else {
    x = focus.center[0];
    y = focus.center[1];
  }
  return {
    x, y, rx, ry,
    rotation: focus.shape === "ellipse" ? (Number(focus.rotation) || 0) : 0
  };
}

/** Identity of a focused area, rounded to 0.1 m / 0.1°. Empty when there is none. */
export function focusKey(spec: FocusSpec | null): string {
  if (!spec) return "";
  return [spec.x, spec.y, spec.rx, spec.ry, spec.rotation].map(v => Number(v).toFixed(1)).join(",");
}

export function pointInFocus(x: number, y: number, spec: FocusSpec): boolean {
  const rot = spec.rotation * Math.PI / 180;
  const cosine = Math.cos(rot);
  const sine = Math.sin(rot);
  const dx = x - spec.x;
  const dy = y - spec.y;
  const xr = cosine * dx + sine * dy;
  const yr = -sine * dx + cosine * dy;
  return (xr / spec.rx) * (xr / spec.rx) + (yr / spec.ry) * (yr / spec.ry) <= 1;
}

/** True when `candidate` beats `current`: lower maximum Mw, then lower median (1e-4 tolerance). */
export function layoutBetter(candidate: ScenarioStats | null | undefined, current: ScenarioStats | null | undefined): boolean {
  if (!candidate || candidate.maximum == null || !Number.isFinite(candidate.maximum)) return false;
  if (!current || current.maximum == null || !Number.isFinite(current.maximum)) return true;
  if (candidate.maximum < current.maximum - 1e-4) return true;
  if (Math.abs(candidate.maximum - current.maximum) <= 1e-4 && (candidate.median as number) < (current.median as number) - 1e-4) return true;
  return false;
}

export function bestScenarioIndex(scenarios: (ScenarioStats | null | undefined)[] | null | undefined): number {
  let best = 0;
  (scenarios || []).forEach((scenario, index) => {
    if (index === 0 || layoutBetter(scenario, (scenarios as (ScenarioStats | null | undefined)[])[best])) best = index;
  });
  return best;
}

export function cloneScenarios<T extends object>(list: T[] | null | undefined): T[] {
  return (list || []).map(item => Object.assign({}, item));
}

export function ratioText(scenario: { ratio?: number | null } | null | undefined): string {
  if (!scenario || scenario.ratio == null) return "—";
  return scenario.ratio.toFixed(2);
}

/** F01, F02, … for fixed stations and S01, S02, … for proposed ones. */
export function stationName(index: number, nFixed: number): string {
  if (index < nFixed) return "F" + String(index + 1).padStart(2, "0");
  return "S" + String(index - nFixed + 1).padStart(2, "0");
}

/** Corner ring of the rectangle spanned by two points. */
export function rectRing(a: Point, b: Point): Point[] {
  const x0 = Math.min(a[0], b[0]);
  const x1 = Math.max(a[0], b[0]);
  const y0 = Math.min(a[1], b[1]);
  const y1 = Math.max(a[1], b[1]);
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}

export function insideGeo(lon: number, lat: number, box: GeoBox): boolean {
  return lon >= box.west && lon <= box.east && lat >= box.south && lat <= box.north;
}

/** Scale-bar length for the exported figure. */
export function niceKm(spanKm: number): number {
  const target = Math.max(spanKm / 5, 1e-6);
  const power = 10 ** Math.floor(Math.log10(target));
  for (const factor of [1, 2, 5, 10]) {
    if (factor * power >= target * 0.6) return factor * power;
  }
  return 10 * power;
}

/** Scale bar of the on-screen plan view: length in km, width in pixels, and its label. */
export function planScaleBar(metresPerPixel: number): { barKm: number; barPx: number; label: string } {
  const targetPx = 120;
  const rawKm = metresPerPixel * targetPx / 1000;
  const step = 10 ** Math.floor(Math.log10(Math.max(rawKm, 1e-6)));
  let barKm = step;
  for (const factor of [1, 2, 5, 10]) {
    const trial = factor * step;
    const width = trial * 1000 / metresPerPixel;
    if (width >= targetPx * 0.55 && width <= targetPx * 1.7) barKm = trial;
  }
  const barPx = Math.max(36, barKm * 1000 / metresPerPixel);
  return { barKm, barPx, label: (barKm >= 1 ? String(Math.round(barKm * 10) / 10) : barKm.toPrecision(2)) + " km" };
}

/**
 * Axes of the thinned magnitude grid when the server did not send them:
 * the same stride rule the server uses (at most 8000 cells).
 */
export function thinnedAxes(x: number[], y: number[], nx: number, ny: number): { x: number[]; y: number[] } {
  let stride = 1;
  while (Math.ceil(y.length / stride) * Math.ceil(x.length / stride) > 8000 && stride < Math.max(x.length, y.length)) {
    stride += 1;
  }
  return {
    x: x.filter((_, index) => index % stride === 0).slice(0, nx),
    y: y.filter((_, index) => index % stride === 0).slice(0, ny)
  };
}

/** Bounding box of the outline rings with the 2 % padding used for the grid box. */
export function aoiBounds(aoi: Point[][], area: "map" | "xy"): { xmin: number; xmax: number; ymin: number; ymax: number; padX: number; padY: number } {
  let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
  aoi.forEach(ring => ring.forEach(p => {
    xmin = Math.min(xmin, p[0]); xmax = Math.max(xmax, p[0]);
    ymin = Math.min(ymin, p[1]); ymax = Math.max(ymax, p[1]);
  }));
  const padX = Math.max((xmax - xmin) * 0.02, area === "map" ? 0.01 : 100);
  const padY = Math.max((ymax - ymin) * 0.02, area === "map" ? 0.01 : 100);
  return { xmin, xmax, ymin, ymax, padX, padY };
}

/** File-name stem made from the project name. */
export function projectSlug(rawName: string): string {
  const raw = rawName.trim();
  const slug = raw.replace(/[^\w\-]+/g, "_").replace(/^_+|_+$/g, "");
  return slug || "array_design";
}
