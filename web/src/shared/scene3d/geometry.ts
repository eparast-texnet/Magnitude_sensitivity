// Pure geometry for the 3D view. No deck.gl import here, so vitest runs it in node.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

/** Mesh sent by the server (kilometres; z is depth, positive down). */
export interface IsoMesh {
  x?: number[];
  y?: number[];
  z?: number[];
  i?: number[];
  j?: number[];
  k?: number[];
  color?: number[];
  iso_mw?: number;
  stations?: { x: number[]; y: number[] };
  boundary?: { x: number[]; y: number[] }[];
  names?: string[];
  empty?: boolean;
}

export interface LonLat { lon: number[]; lat: number[] }

/** Points of the 3D scene: x/y in the scene's kilometres (orbit view) and lon/lat (map view). */
export interface ScenePoints { x: number[]; y: number[]; lon: number[]; lat: number[] }

/** Catalog events: Ml, depth in km below the surface (null: not in the catalog), colour 0–1. */
export interface SceneEvents extends ScenePoints {
  ml: number[];
  depth: (number | null)[];
  color: number[][];
}

/** A shapefile layer drawn at the surface. */
export interface SceneLayer {
  label: string;
  color: string;                 // #rrggbb
  lines: ScenePoints[];
  points: ScenePoints | null;
}

/** What the deterministic tool draws in the 3D view besides the surfaces and stations. */
export interface SceneOverlay {
  events: SceneEvents | null;
  layers: SceneLayer[];
}

/** #rrggbb to [r, g, b, a] (0–255). Anything else is a dark grey. */
export function hexRgba(hex: string, alpha = 255): [number, number, number, number] {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex || "");
  if (!match) return [40, 40, 40, alpha];
  return [parseInt(match[1], 16), parseInt(match[2], 16), parseInt(match[3], 16), alpha];
}

/** Circle radius in pixels for each event: a larger magnitude, a larger circle (4 to 13 px). */
export function eventRadii(ml: number[]): number[] {
  if (!ml.length) return [];
  const low = Math.min(...ml), high = Math.max(...ml);
  if (high - low < 1e-6) return ml.map(() => 7);
  return ml.map(m => 4 + 9 * (m - low) / (high - low));
}

/** Longitude/latitude of the scene, sent next to the mesh in map runs (null otherwise). */
export interface SceneGeo {
  mesh: LonLat;
  stations: LonLat;
  boundary: LonLat[];
}

/** One nested isosurface: a packed mesh, plus lon/lat of its vertices in map runs. */
export interface Shell extends IsoMesh {
  lon?: number[];
  lat?: number[];
}

export interface Extent { x0: number; x1: number; y0: number; y1: number }

/** Interleaved xyz positions, smooth normals and triangle indices, ready for the GPU. */
export interface MeshBuffers {
  positions: Float64Array;
  normals: Float32Array;
  indices: Uint32Array;
}

/** Triangle indices of a packed mesh, with neighbouring triangles turned to wind the same way.
 * The server orders each cell's points around its own plane, so the winding of
 * one cell says nothing about the next; smooth normals need a common winding. */
export function orientFaces(i: number[], j: number[], k: number[]): Uint32Array {
  const count = Math.min(i.length, j.length, k.length);
  const tri = new Uint32Array(count * 3);
  let nv = 0;
  for (let f = 0; f < count; f++) {
    tri[3 * f] = i[f];
    tri[3 * f + 1] = j[f];
    tri[3 * f + 2] = k[f];
    nv = Math.max(nv, i[f] + 1, j[f] + 1, k[f] + 1);
  }
  const edgeFaces = new Map<number, number[]>();
  const edgeKey = (a: number, b: number) => (a < b ? a * nv + b : b * nv + a);
  for (let f = 0; f < count; f++) {
    for (let e = 0; e < 3; e++) {
      const key = edgeKey(tri[3 * f + e], tri[3 * f + (e + 1) % 3]);
      const list = edgeFaces.get(key);
      if (list) list.push(f);
      else edgeFaces.set(key, [f]);
    }
  }
  const hasDirected = (f: number, a: number, b: number) => {
    for (let e = 0; e < 3; e++) {
      if (tri[3 * f + e] === a && tri[3 * f + (e + 1) % 3] === b) return true;
    }
    return false;
  };
  const visited = new Uint8Array(count);
  const queue: number[] = [];
  for (let start = 0; start < count; start++) {
    if (visited[start]) continue;
    visited[start] = 1;
    queue.push(start);
    while (queue.length) {
      const f = queue.pop() as number;
      for (let e = 0; e < 3; e++) {
        const a = tri[3 * f + e];
        const b = tri[3 * f + (e + 1) % 3];
        for (const g of edgeFaces.get(edgeKey(a, b)) || []) {
          if (visited[g]) continue;
          // Neighbours wind the same way when they run along the shared edge in opposite directions.
          if (hasDirected(g, a, b)) {
            const swap = tri[3 * g + 1];
            tri[3 * g + 1] = tri[3 * g + 2];
            tri[3 * g + 2] = swap;
          }
          visited[g] = 1;
          queue.push(g);
        }
      }
    }
  }
  return tri;
}

/** Area-weighted vertex normals (unit length; straight up where a vertex has no area). */
export function vertexNormals(positions: ArrayLike<number>, tri: ArrayLike<number>): Float32Array {
  const n = Math.floor(positions.length / 3);
  const acc = new Float64Array(n * 3);
  for (let t = 0; t + 2 < tri.length; t += 3) {
    const a = tri[t] * 3, b = tri[t + 1] * 3, c = tri[t + 2] * 3;
    const e1x = positions[b] - positions[a], e1y = positions[b + 1] - positions[a + 1], e1z = positions[b + 2] - positions[a + 2];
    const e2x = positions[c] - positions[a], e2y = positions[c + 1] - positions[a + 1], e2z = positions[c + 2] - positions[a + 2];
    const nx = e1y * e2z - e1z * e2y;
    const ny = e1z * e2x - e1x * e2z;
    const nz = e1x * e2y - e1y * e2x;
    for (const v of [a, b, c]) {
      acc[v] += nx;
      acc[v + 1] += ny;
      acc[v + 2] += nz;
    }
  }
  const out = new Float32Array(n * 3);
  for (let v = 0; v < n; v++) {
    const x = acc[3 * v], y = acc[3 * v + 1], z = acc[3 * v + 2];
    const len = Math.hypot(x, y, z);
    if (len > 0) {
      out[3 * v] = x / len;
      out[3 * v + 1] = y / len;
      out[3 * v + 2] = z / len;
    } else {
      out[3 * v + 2] = 1;
    }
  }
  return out;
}

/** Default vertical exaggeration: the depth range drawn about a third as tall as the area is wide. */
export function autoExaggeration(horizontalKm: number, depthKm: number): number {
  if (!(depthKm > 0) || !(horizontalKm > 0)) return 1;
  return Math.max(1, Math.min(20, Math.round(horizontalKm / (3 * depthKm))));
}

/** Depth labels for the box: 0 down to the deepest level, at most 6 steps. */
export function depthTicks(maxDepthKm: number): number[] {
  if (!(maxDepthKm > 0)) return [0];
  let step = 20;
  for (const candidate of [0.5, 1, 2, 5, 10, 20]) {
    if (maxDepthKm / candidate <= 6) { step = candidate; break; }
  }
  const ticks: number[] = [];
  for (let d = 0; d <= maxDepthKm + 1e-9; d += step) ticks.push(Math.round(d * 1000) / 1000);
  return ticks;
}

/** A round scale-bar length near `targetPx` pixels. */
export function niceScaleBar(pxPerKm: number, targetPx: number): { km: number; px: number; label: string } {
  const perKm = Math.max(pxPerKm, 1e-6);
  const rawKm = targetPx / perKm;
  const step = Math.pow(10, Math.floor(Math.log10(Math.max(rawKm, 1e-6))));
  let km = step;
  for (const factor of [1, 2, 5, 10]) {
    const width = factor * step * perKm;
    if (width >= targetPx * 0.55 && width <= targetPx * 1.55) km = factor * step;
  }
  const label = (km >= 1 ? String(Math.round(km * 10) / 10) : km.toPrecision(2)) + " km";
  return { km, px: km * perKm, label };
}

/** Kilometre extent of everything in the scene (meshes, stations, outline). */
export function sceneExtent(meshes: IsoMesh[]): Extent {
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  const grow = (xs: number[] | undefined, ys: number[] | undefined) => {
    if (!xs || !ys) return;
    for (let n = 0; n < xs.length; n++) {
      x0 = Math.min(x0, xs[n]); x1 = Math.max(x1, xs[n]);
      y0 = Math.min(y0, ys[n]); y1 = Math.max(y1, ys[n]);
    }
  };
  for (const mesh of meshes) {
    grow(mesh.x, mesh.y);
    if (mesh.stations) grow(mesh.stations.x, mesh.stations.y);
    for (const ring of mesh.boundary || []) grow(ring.x, ring.y);
  }
  if (!isFinite(x0)) return { x0: 0, x1: 1, y0: 0, y1: 1 };
  return { x0, x1, y0, y1 };
}

/** Deepest point of any mesh, in km (at least 1 km, so the box always has a height). */
export function maxDepthKm(meshes: IsoMesh[]): number {
  let deepest = 0;
  for (const mesh of meshes) for (const z of mesh.z || []) deepest = Math.max(deepest, z);
  return Math.max(1, Math.ceil(deepest));
}

/** GPU buffers for one mesh.
 * Map view: [lon, lat, height in metres]. Orbit view: kilometres from `origin`.
 * Heights are negative below the surface and multiplied by `exaggeration`.
 * Normals are computed in the exaggerated kilometre frame, so the shading follows what is drawn. */
export function meshBuffers(mesh: IsoMesh, lonlat: LonLat | null, exaggeration: number,
                            origin: [number, number]): MeshBuffers {
  const xs = mesh.x || [], ys = mesh.y || [], zs = mesh.z || [];
  const n = xs.length;
  const indices = orientFaces(mesh.i || [], mesh.j || [], mesh.k || []);
  const metric = new Float64Array(n * 3);
  for (let v = 0; v < n; v++) {
    metric[3 * v] = xs[v] - origin[0];
    metric[3 * v + 1] = ys[v] - origin[1];
    metric[3 * v + 2] = -zs[v] * exaggeration;
  }
  const normals = vertexNormals(metric, indices);
  let positions = metric;
  if (lonlat) {
    positions = new Float64Array(n * 3);
    for (let v = 0; v < n; v++) {
      positions[3 * v] = lonlat.lon[v];
      positions[3 * v + 1] = lonlat.lat[v];
      positions[3 * v + 2] = -zs[v] * 1000 * exaggeration;
    }
  }
  return { positions, normals, indices };
}

// Web Mercator tiles -----------------------------------------------------------

export interface Tile { x: number; y: number; z: number; bounds: [number, number, number, number] }

function lonToTileX(lon: number, z: number): number {
  return ((lon + 180) / 360) * Math.pow(2, z);
}

function latToTileY(lat: number, z: number): number {
  const r = (Math.max(-85.0511, Math.min(85.0511, lat)) * Math.PI) / 180;
  return ((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * Math.pow(2, z);
}

function tileXToLon(x: number, z: number): number {
  return (x / Math.pow(2, z)) * 360 - 180;
}

function tileYToLat(y: number, z: number): number {
  const n = Math.PI - (2 * Math.PI * y) / Math.pow(2, z);
  return (180 / Math.PI) * Math.atan(Math.sinh(n));
}

/** West, south, east, north of a tile. */
export function tileBounds(x: number, y: number, z: number): [number, number, number, number] {
  return [tileXToLon(x, z), tileYToLat(y + 1, z), tileXToLon(x + 1, z), tileYToLat(y, z)];
}

/** The tiles covering a lon/lat box at the most detailed zoom that needs at most `maxTiles`. */
export function tilesForBox(west: number, south: number, east: number, north: number,
                            maxTiles = 48, maxZoom = 15, minZoom = 2): Tile[] {
  let chosen = minZoom;
  for (let z = maxZoom; z >= minZoom; z--) {
    const nx = Math.floor(lonToTileX(east, z)) - Math.floor(lonToTileX(west, z)) + 1;
    const ny = Math.floor(latToTileY(south, z)) - Math.floor(latToTileY(north, z)) + 1;
    if (nx * ny <= maxTiles) { chosen = z; break; }
  }
  const z = chosen;
  const tiles: Tile[] = [];
  const last = Math.pow(2, z) - 1;
  const xa = Math.max(0, Math.floor(lonToTileX(west, z))), xb = Math.min(last, Math.floor(lonToTileX(east, z)));
  const ya = Math.max(0, Math.floor(latToTileY(north, z))), yb = Math.min(last, Math.floor(latToTileY(south, z)));
  for (let y = ya; y <= yb; y++) {
    for (let x = xa; x <= xb; x++) tiles.push({ x, y, z, bounds: tileBounds(x, y, z) });
  }
  return tiles;
}

/** A tile URL from a template with {z}/{x}/{y} and an optional {s} subdomain. */
export function tileUrl(template: string, tile: Tile, subdomains = "abc"): string {
  const s = subdomains[(tile.x + tile.y) % subdomains.length];
  return template.replace("{s}", s).replace("{z}", String(tile.z))
    .replace("{x}", String(tile.x)).replace("{y}", String(tile.y));
}

// Legend -----------------------------------------------------------------------

/** CSS colour of a server colour (three numbers from 0 to 1). */
export function cssColor(rgb: number[] | undefined): string {
  const c = rgb && rgb.length >= 3 ? rgb : [0.2, 0.4, 0.8];
  return "rgb(" + c.slice(0, 3).map(v => Math.round(Math.max(0, Math.min(1, v)) * 255)).join(",") + ")";
}

/** Surfaces to draw: the shells, plus the selected mesh when it is not one of them. Low Mw first. */
export function surfaceList(mesh: IsoMesh | null | undefined, shells: Shell[] | null | undefined,
                            meshLonLat: LonLat | null): Shell[] {
  const list: Shell[] = (shells || []).filter(s => !s.empty && (s.i || []).length);
  const selected = mesh && !mesh.empty && (mesh.i || []).length ? mesh : null;
  if (selected && !list.some(s => sameLevel(s.iso_mw, selected.iso_mw))) {
    list.push(Object.assign({}, selected, meshLonLat ? { lon: meshLonLat.lon, lat: meshLonLat.lat } : {}));
  }
  return list.sort((a, b) => (a.iso_mw ?? 0) - (b.iso_mw ?? 0));
}

export function sameLevel(a: number | undefined, b: number | undefined): boolean {
  return a !== undefined && b !== undefined && Math.abs(a - b) < 1e-9;
}

// PNG export -------------------------------------------------------------------------

/** Browsers silently shrink a WebGL drawing buffer above about 2^25 pixels (Chrome: 4096 x 8192). */
export const MAX_DRAWING_BUFFER_AREA = 33554432;

/** Device pixels per CSS pixel for a figure of `cssW` x `cssH` at `dpi` (96 CSS px per inch),
 * reduced to fit the largest side and the largest area the browser draws. */
export function exportScale(cssW: number, cssH: number, dpi: number, maxSide: number,
                            maxArea = MAX_DRAWING_BUFFER_AREA): number {
  const want = dpi / 96;
  const side = maxSide / Math.max(cssW, cssH, 1);
  const area = Math.sqrt(maxArea / Math.max(cssW * cssH, 1));
  // A little below the area limit: the browser rounds the buffer size down.
  return Math.max(1, Math.min(want, side, area * 0.995));
}
