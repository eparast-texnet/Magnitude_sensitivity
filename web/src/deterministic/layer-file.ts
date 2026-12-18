// Map layers of the deterministic page: the stored form and the saved-file format.
// No DOM here, so vitest can check it.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

/** One shapefile layer. lines/points are [lon, lat]; the server sends them already thinned. */
export interface MapLayer {
  id: string;
  label: string;
  color: string;
  on: boolean;
  lines: number[][][];
  points: number[][];
}

/** What a run or view request carries for a ticked layer. */
export interface LayerRequest {
  label: string;
  color: string;
  lines: number[][][];
  points: number[][];
}

/** The same colours, in the same order, as LAYER_COLORS in deterministic/layers.py. */
export const LAYER_COLORS = [
  "#7a1f1f", "#143d73", "#0e6b3c", "#6b3fa0",
  "#8a4b08", "#0e6168", "#8a2f6b", "#3d4a12",
];
/** The server draws at most this many layers at once (MAX_LAYERS in layers.py). */
export const MAX_DRAWN = 12;
export const FILE_VERSION = 1;

const HEX = /^#[0-9a-fA-F]{6}$/;

export function newId(): string {
  return Math.random().toString(36).slice(2, 10);
}

/** The first colour not used yet, or the next in turn when all are used. */
export function nextColor(layers: MapLayer[]): string {
  const used = new Set(layers.map(l => l.color.toLowerCase()));
  return LAYER_COLORS.find(c => !used.has(c)) || LAYER_COLORS[layers.length % LAYER_COLORS.length];
}

function isPair(value: unknown): value is number[] {
  return Array.isArray(value) && value.length >= 2 &&
    Number.isFinite(value[0]) && Number.isFinite(value[1]);
}

/** A layer from a file or from the browser's storage, or null when it is not one. */
export function cleanLayer(raw: unknown, index: number): MapLayer | null {
  if (!raw || typeof raw !== "object") return null;
  const item = raw as Record<string, unknown>;
  const label = String(item.label ?? "").trim().slice(0, 80);
  if (!label) return null;
  const lines = (Array.isArray(item.lines) ? item.lines : [])
    .filter((line): line is unknown[] => Array.isArray(line))
    .map(line => line.filter(isPair).map(p => [p[0], p[1]]))
    .filter(line => line.length >= 2);
  const points = (Array.isArray(item.points) ? item.points : []).filter(isPair).map(p => [p[0], p[1]]);
  if (!lines.length && !points.length) return null;
  const color = typeof item.color === "string" && HEX.test(item.color)
    ? item.color : LAYER_COLORS[index % LAYER_COLORS.length];
  const id = typeof item.id === "string" && /^[A-Za-z0-9_-]{1,32}$/.test(item.id) ? item.id : newId();
  return { id, label, color, on: item.on !== false, lines, points };
}

/** Layers from a saved file ({version: 1, layers: [...]}). Throws when it is not one. */
export function parseLayerFile(data: unknown): MapLayer[] {
  const file = data as { version?: unknown; layers?: unknown } | null;
  if (!file || typeof file !== "object" || !Array.isArray(file.layers) || file.version !== FILE_VERSION) {
    throw new Error("This file is not a map-layers file.");
  }
  const layers = file.layers.map(cleanLayer).filter((l): l is MapLayer => l !== null);
  const seen = new Set<string>();
  for (const layer of layers) {
    if (seen.has(layer.id)) layer.id = newId();
    seen.add(layer.id);
  }
  return layers;
}

export function layerFile(layers: MapLayer[]): string {
  return JSON.stringify({ version: FILE_VERSION, layers }, null, 1);
}

/** The ticked layers as a request sends them. */
export function drawnLayers(layers: MapLayer[]): LayerRequest[] {
  return layers.filter(l => l.on).map(l => ({ label: l.label, color: l.color, lines: l.lines, points: l.points }));
}

/** Changes when what is drawn changes; equal strings mean the server already has it. */
export function drawnSignature(layers: MapLayer[]): string {
  return JSON.stringify(layers.filter(l => l.on).map(l => [l.id, l.label, l.color]));
}
