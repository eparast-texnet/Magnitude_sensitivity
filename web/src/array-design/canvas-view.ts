// X–Y metres view: the 720 × 720 canvas, and the off-screen images
// (weight field, magnitude map) that the Leaflet view also uses.

import { domain, showMask, showWeight } from "./dom";
import { Point, XyWeight, focusRing, hot, localWeight, mwColor, rectRing, stationName } from "./logic";
import { S, Stroke, activeMw } from "./state";

export const canvas = document.getElementById("map") as HTMLCanvasElement;
export const ctx = canvas.getContext("2d") as CanvasRenderingContext2D;

type MouseAt = { clientX: number; clientY: number };

export function toMap(ev: MouseAt): Point {
  const box = domain();
  const r = canvas.getBoundingClientRect();
  const u = (ev.clientX - r.left) / r.width;
  const v = (ev.clientY - r.top) / r.height;
  return [box.xmin + u * (box.xmax - box.xmin), box.ymax - v * (box.ymax - box.ymin)];
}
export function toPix(x: number, y: number): Point {
  const box = domain();
  const u = (x - box.xmin) / (box.xmax - box.xmin);
  const v = (box.ymax - y) / (box.ymax - box.ymin);
  return [u * canvas.width, v * canvas.height];
}
function strokePoly(points: Point[], color: string, width: number, close: boolean): void {
  if (points.length < 2) return;
  ctx.beginPath();
  points.forEach((p, i) => {
    const q = toPix(p[0], p[1]);
    if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]);
  });
  if (close) ctx.closePath();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}
function fillPoly(points: Point[], color: string): void {
  if (points.length < 3) return;
  ctx.beginPath();
  points.forEach((p, i) => {
    const q = toPix(p[0], p[1]);
    if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]);
  });
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}
function triangle(x: number, y: number, color: string): void {
  const p = toPix(x, y);
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(p[0], p[1] + 7);
  ctx.lineTo(p[0] - 6, p[1] - 5);
  ctx.lineTo(p[0] + 6, p[1] - 5);
  ctx.closePath();
  ctx.fill();
}

/** Weight field as an image; row 0 of the field is the south edge. */
export function paintField(field: number[][], transparent: boolean): HTMLCanvasElement {
  const ny = field.length;
  const nx = field[0].length;
  const image = ctx.createImageData(nx, ny);
  let peak = 0;
  for (const row of field) for (const v of row) if (v > peak) peak = v;
  peak = peak || 1;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const t = Math.max(0, field[j][i]) / peak;
      const color = hot(t);
      const pix = ((ny - 1 - j) * nx + i) * 4;
      image.data[pix] = color[0];
      image.data[pix + 1] = color[1];
      image.data[pix + 2] = color[2];
      image.data[pix + 3] = transparent ? (t < 0.03 ? 0 : Math.round(70 + 150 * Math.min(1, t))) : 255;
    }
  }
  const off = document.createElement("canvas");
  off.width = nx;
  off.height = ny;
  (off.getContext("2d") as CanvasRenderingContext2D).putImageData(image, 0, 0);
  return off;
}

/** Magnitude grid as an image; cells with no value stay transparent. */
export function paintMw(field: (number | null)[][], vmin: number, vmax: number, transparent: boolean): HTMLCanvasElement {
  const ny = field.length;
  const nx = field[0].length;
  const span = (vmax - vmin) || 1;
  const image = ctx.createImageData(nx, ny);
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const value = field[j][i];
      const pix = ((ny - 1 - j) * nx + i) * 4;
      if (value == null || !Number.isFinite(value)) {
        image.data[pix + 3] = 0;
        continue;
      }
      const color = mwColor((value - vmin) / span);
      image.data[pix] = color[0];
      image.data[pix + 1] = color[1];
      image.data[pix + 2] = color[2];
      image.data[pix + 3] = transparent ? 185 : 255;
    }
  }
  const off = document.createElement("canvas");
  off.width = nx;
  off.height = ny;
  (off.getContext("2d") as CanvasRenderingContext2D).putImageData(image, 0, 0);
  return off;
}

export function redraw(): void {
  const result = S.result;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#1a1a1a";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const mw = activeMw();
  const wantWeight = showWeight();
  const field: number[][] | null = (mw || !wantWeight) ? null : ((result && result.weight) ? result.weight : (S.weights.length ? localWeight(domain(), S.weights as XyWeight[]) : null));
  ctx.imageSmoothingEnabled = true;
  if (mw) ctx.drawImage(paintMw(mw, S.sensResult.vmin, S.sensResult.vmax, false), 0, 0, canvas.width, canvas.height);
  else if (field && field.length) ctx.drawImage(paintField(field, false), 0, 0, canvas.width, canvas.height);
  drawCanvasAoi();
  drawCanvasFocus();
  if (showMask()) drawCanvasBrushes();
  if (wantWeight) {
    S.weights.forEach(w => {
      const q = toPix(w.x as number, w.y as number);
      ctx.strokeStyle = "rgba(255,255,255,0.85)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(q[0], q[1], 8, 0, Math.PI * 2);
      ctx.stroke();
    });
  }
  ctx.font = "12px sans-serif";
  ctx.textBaseline = "bottom";
  const fixed = S.fixed;
  const labelFixed = fixed.length <= 40;
  fixed.forEach((p, i) => {
    const q = toPix(p[0], p[1]);
    ctx.fillStyle = "#e23b3b";
    ctx.fillRect(q[0] - 5, q[1] - 5, 10, 10);
    if (labelFixed) {
      ctx.fillStyle = "#f4f7f8";
      ctx.fillText(stationName(i, fixed.length), q[0] + 8, q[1] - 2);
    }
  });
  if (result && result.designs && result.designs[S.shown]) {
    const design = result.designs[S.shown];
    design.stations.forEach((p: Point, i: number) => {
      if (i < design.n_fixed) return;
      triangle(p[0], p[1], "#1d4ed8");
      const q = toPix(p[0], p[1]);
      ctx.fillStyle = "#dbe7ff";
      ctx.fillText(stationName(i, design.n_fixed), q[0] + 8, q[1] - 2);
    });
    if (result.center) {
      const c = toPix(result.center[0], result.center[1]);
      ctx.strokeStyle = "#ffffff";
      ctx.beginPath();
      ctx.moveTo(c[0] - 6, c[1]); ctx.lineTo(c[0] + 6, c[1]);
      ctx.moveTo(c[0], c[1] - 6); ctx.lineTo(c[0], c[1] + 6);
      ctx.stroke();
    }
  }
}
function brushPixelsCanvas(radius: number): number {
  const box = domain();
  const span = Math.max(box.xmax - box.xmin, 1);
  return Math.max(2, (2 * radius) / span * canvas.width);
}
function strokeCanvasBrush(stroke: Stroke | null): void {
  if (!stroke || !stroke.points.length) return;
  ctx.strokeStyle = "rgba(180, 40, 40, 0.45)";
  ctx.fillStyle = "rgba(180, 40, 40, 0.45)";
  ctx.lineWidth = brushPixelsCanvas(stroke.radius);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  if (stroke.points.length === 1) {
    const q = toPix(stroke.points[0][0], stroke.points[0][1]);
    ctx.beginPath();
    ctx.arc(q[0], q[1], ctx.lineWidth / 2, 0, Math.PI * 2);
    ctx.fill();
    return;
  }
  ctx.beginPath();
  stroke.points.forEach((p, i) => {
    const q = toPix(p[0], p[1]);
    if (i === 0) ctx.moveTo(q[0], q[1]); else ctx.lineTo(q[0], q[1]);
  });
  ctx.stroke();
}
function drawCanvasBrushes(): void {
  S.brushes.forEach(strokeCanvasBrush);
  if (S.brushDraft && S.area === "xy") strokeCanvasBrush(S.brushDraft);
}
function drawCanvasAoi(): void {
  ctx.strokeStyle = "#0c5c4c";
  ctx.fillStyle = "rgba(12, 92, 76, 0.12)";
  ctx.lineWidth = 2;
  S.aoi.forEach(ring => { fillPoly(ring, "rgba(12, 92, 76, 0.12)"); strokePoly(ring, "#0c5c4c", 2, true); });
  if (S.rectDraft) {
    fillPoly(rectRing(S.rectDraft.a, S.rectDraft.b), "rgba(12, 92, 76, 0.12)");
    strokePoly(rectRing(S.rectDraft.a, S.rectDraft.b), "#0c5c4c", 2, true);
  }
  strokePoly(S.aoiDraft, "#0c5c4c", 2, false);
  S.aoiDraft.forEach(p => {
    const q = toPix(p[0], p[1]);
    ctx.fillStyle = "#0c5c4c";
    ctx.fillRect(q[0] - 3, q[1] - 3, 6, 6);
  });
}
function drawCanvasFocus(): void {
  const ring = focusRing(S.focus, S.area);
  if (ring.length < 3 || !S.focus) return;
  fillPoly(ring, "rgba(29, 78, 216, 0.12)");
  strokePoly(ring, "#1d4ed8", 2, true);
  const q = toPix(S.focus.center[0], S.focus.center[1]);
  ctx.strokeStyle = "#1d4ed8";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(q[0] - 6, q[1]); ctx.lineTo(q[0] + 6, q[1]);
  ctx.moveTo(q[0], q[1] - 6); ctx.lineTo(q[0], q[1] + 6);
  ctx.stroke();
}
