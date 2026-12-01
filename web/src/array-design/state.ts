// Mutable state of the array-design page.
//
// Map mode and X–Y mode each keep their own drawings and result in a bucket.
// `S` holds the working copy for the mode on screen; `syncBucket` writes it
// back. This is the original page's set of top-level variables, unchanged.

import type { Json } from "../shared/api";
import type { Focus, Point } from "./logic";

export type AreaMode = "map" | "xy";

/** A weight is {lon, lat, …} in map mode and {x, y, …} in X–Y mode. */
export interface Weight {
  sigma: number;
  amplitude: number;
  lon?: number;
  lat?: number;
  x?: number;
  y?: number;
}
export interface Stroke { points: Point[]; radius: number }
export interface RectDraft { a: Point; b: Point }

export interface Bucket {
  weights: Weight[];
  brushes: Stroke[];
  aoi: Point[][];
  aoiDraft: Point[];
  fixed: Point[];
  focus: Focus | null;
  /** Answer of api/array-design/run, or null. */
  result: Json;
  shown: number;
}

export function blankState(): Bucket {
  return { weights: [], brushes: [], aoi: [], aoiDraft: [], fixed: [], focus: null, result: null, shown: 0 };
}

export const buckets: Record<AreaMode, Bucket> = { map: blankState(), xy: blankState() };

interface PageState extends Bucket {
  area: AreaMode;
  brushDraft: Stroke | null;
  painting: boolean;
  rectDraft: RectDraft | null;
  rectDrawing: boolean;
  gridMarked: boolean;
  /** Answer of api/array-design/sensitivity plus page-side fields, or null. */
  sensResult: Json;
}

export const S: PageState = {
  area: "map",
  weights: buckets.map.weights,
  brushes: buckets.map.brushes,
  aoi: buckets.map.aoi,
  aoiDraft: buckets.map.aoiDraft,
  fixed: buckets.map.fixed,
  focus: buckets.map.focus,
  result: buckets.map.result,
  shown: buckets.map.shown,
  brushDraft: null,
  painting: false,
  rectDraft: null,
  rectDrawing: false,
  gridMarked: false,
  sensResult: null,
};

export function syncBucket(): void {
  buckets[S.area] = {
    weights: S.weights, brushes: S.brushes, aoi: S.aoi, aoiDraft: S.aoiDraft,
    fixed: S.fixed, focus: S.focus, result: S.result, shown: S.shown
  };
}

export function useArea(next: AreaMode): void {
  syncBucket();
  S.area = next;
  const saved = buckets[next];
  S.weights = saved.weights;
  S.brushes = saved.brushes;
  S.aoi = saved.aoi;
  S.aoiDraft = saved.aoiDraft;
  S.fixed = saved.fixed;
  S.focus = saved.focus || null;
  S.result = saved.result;
  S.shown = saved.shown;
  S.brushDraft = null;
  S.painting = false;
  S.sensResult = null;
}

export function dropDesign(): void {
  S.result = null;
  S.sensResult = null;
}

/** The magnitude grid of the scenario on screen, or null. */
export function activeMw(): (number | null)[][] | null {
  if (!S.sensResult || !S.sensResult.grids) return null;
  return S.sensResult.grids[S.shown] || null;
}
