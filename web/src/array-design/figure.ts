// 1200 dpi figure downloads: the plan map (drawn here on a canvas) and the
// 3D isosurface (drawn by the shared viewer).

import { isoExporter } from "../shared/scene3d";
import { pngWithDpi, saveBlob } from "../shared/png-export";
import { paintMw } from "./canvas-view";
import { byId, domain, explain, field, geoBounds, setStatus } from "./dom";
import { M_LAT, Point, focusRing, mLon, mwColor, niceKm, stationName } from "./logic";
import { viewAxes } from "./results";
import { S, activeMw } from "./state";

interface Frame {
  xmin: number; ymin: number; xmax: number; ymax: number;
  fromLonLat(lon: number, lat: number): [number, number];
}

function mapFrameMetres(): Frame {
  if (S.area === "map") {
    const box = (S.result && S.result.bounds) ? S.result.bounds : geoBounds();
    const lat0 = (box.south + box.north) / 2;
    const mx = mLon(lat0);
    return {
      xmin: 0, ymin: 0,
      xmax: Math.abs(box.east - box.west) * mx,
      ymax: Math.abs(box.north - box.south) * M_LAT,
      fromLonLat(lon, lat) { return [(lon - box.west) * mx, (lat - box.south) * M_LAT]; }
    };
  }
  const box = domain();
  return {
    xmin: box.xmin, ymin: box.ymin, xmax: box.xmax, ymax: box.ymax,
    fromLonLat(x, y) { return [x, y]; }
  };
}

function renderMapFigure(): Promise<Blob> {
  const result = S.result;
  const sensResult = S.sensResult;
  const frame = mapFrameMetres();
  const spanX = Math.max(frame.xmax - frame.xmin, 1);
  const spanY = Math.max(frame.ymax - frame.ymin, 1);
  const dpi = 1200;
  const shot = document.createElement("canvas");
  shot.width = 8 * dpi;
  shot.height = 7 * dpi;
  const g = shot.getContext("2d");
  if (!g) throw new Error("This browser cannot build a 1200 dpi figure.");
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, shot.width, shot.height);
  const plotL = 0.72 * dpi;
  const plotT = 0.55 * dpi;
  const plotR = shot.width - 1.2 * dpi;
  const plotB = shot.height - 0.62 * dpi;
  const plotW = plotR - plotL;
  const plotH = plotB - plotT;
  const fit = Math.min(plotW / spanX, plotH / spanY);
  const usedW = spanX * fit;
  const usedH = spanY * fit;
  const ox = plotL + (plotW - usedW) / 2;
  const oy = plotT + (plotH - usedH) / 2;
  const xy = (x: number, y: number): [number, number] => [
    ox + (x - frame.xmin) * fit,
    oy + usedH - (y - frame.ymin) * fit
  ];
  const lonLatToM = (p: Point) => frame.fromLonLat(p[0], p[1]);
  g.save();
  g.beginPath();
  g.rect(ox, oy, usedW, usedH);
  g.clip();
  const mw = activeMw();
  if (mw && sensResult) {
    const painted = paintMw(mw, sensResult.vmin, sensResult.vmax, false);
    const axes = viewAxes();
    let x0 = frame.xmin, x1 = frame.xmax, y0 = frame.ymin, y1 = frame.ymax;
    if (axes && axes.x && axes.x.length && axes.y && axes.y.length) {
      const dx = axes.x.length > 1 ? axes.x[1] - axes.x[0] : spanX;
      const dy = axes.y.length > 1 ? axes.y[1] - axes.y[0] : spanY;
      x0 = axes.x[0] - dx / 2;
      x1 = axes.x[axes.x.length - 1] + dx / 2;
      y0 = axes.y[0] - dy / 2;
      y1 = axes.y[axes.y.length - 1] + dy / 2;
    }
    const topLeft = xy(x0, y1);
    const bottomRight = xy(x1, y0);
    g.drawImage(painted, topLeft[0], topLeft[1], bottomRight[0] - topLeft[0], bottomRight[1] - topLeft[1]);
  } else {
    g.fillStyle = "#f4f7f8";
    g.fillRect(ox, oy, usedW, usedH);
  }
  g.lineWidth = Math.max(2, dpi / 220);
  if (S.aoi.length) {
    g.strokeStyle = "#0c5c4c";
    S.aoi.forEach(ring => {
      if (!ring || ring.length < 2) return;
      g.beginPath();
      ring.forEach((p, i) => {
        const q = xy.apply(null, lonLatToM(p));
        if (i === 0) g.moveTo(q[0], q[1]); else g.lineTo(q[0], q[1]);
      });
      g.closePath();
      g.stroke();
    });
  }
  const focusPts = focusRing(S.focus, S.area);
  if (focusPts.length >= 3) {
    g.beginPath();
    focusPts.forEach((p, i) => {
      const q = xy.apply(null, lonLatToM(p));
      if (i === 0) g.moveTo(q[0], q[1]); else g.lineTo(q[0], q[1]);
    });
    g.closePath();
    g.setLineDash([14 * dpi / 96, 9 * dpi / 96]);
    g.strokeStyle = "#1d4ed8";
    g.stroke();
    g.setLineDash([]);
  }
  const design = result && result.designs && result.designs[S.shown];
  const fixed = S.fixed;
  const nFixed: number = design ? design.n_fixed : fixed.length;
  g.font = "bold " + Math.round(9 * dpi / 72) + "px sans-serif";
  g.textBaseline = "bottom";
  g.lineJoin = "round";
  const nameAt = (q: number[], text: string) => {
    const x = q[0] + dpi / 140;
    const y = q[1] - dpi / 180;
    g.lineWidth = Math.max(4, dpi / 260);
    g.strokeStyle = "#ffffff";
    g.strokeText(text, x, y);
    g.fillStyle = "#102030";
    g.fillText(text, x, y);
  };
  const square = (q: number[]) => {
    const s = dpi / 90;
    g.fillStyle = "#e23b3b";
    g.fillRect(q[0] - s, q[1] - s, s * 2, s * 2);
    g.strokeStyle = "#ffffff";
    g.lineWidth = Math.max(2, dpi / 400);
    g.strokeRect(q[0] - s, q[1] - s, s * 2, s * 2);
  };
  const triangleMark = (q: number[]) => {
    const s = dpi / 70;
    g.beginPath();
    g.moveTo(q[0], q[1] - s);
    g.lineTo(q[0] - s * 0.8, q[1] + s * 0.55);
    g.lineTo(q[0] + s * 0.8, q[1] + s * 0.55);
    g.closePath();
    g.fillStyle = "#1d4ed8";
    g.fill();
    g.strokeStyle = "#ffffff";
    g.lineWidth = Math.max(2, dpi / 400);
    g.stroke();
  };
  if (design) {
    design.stations.forEach((p: Point, i: number) => {
      const q = xy(p[0], p[1]);
      if (i < nFixed) square(q);
      else triangleMark(q);
      nameAt(q, stationName(i, nFixed));
    });
  } else {
    fixed.forEach((p, i) => {
      const q = xy.apply(null, lonLatToM(p));
      square(q);
      nameAt(q, stationName(i, fixed.length));
    });
  }
  g.restore();
  g.strokeStyle = "#1c2830";
  g.lineWidth = Math.max(2, dpi / 400);
  g.strokeRect(ox, oy, usedW, usedH);
  if (mw && sensResult && Number.isFinite(sensResult.vmin) && Number.isFinite(sensResult.vmax)) {
    const barX = ox + usedW + 0.16 * dpi;
    const barW = 0.22 * dpi;
    const steps = Math.round(usedH);
    for (let y = 0; y < steps; y++) {
      const color = mwColor(1 - y / Math.max(steps - 1, 1));
      g.fillStyle = "rgb(" + color[0] + "," + color[1] + "," + color[2] + ")";
      g.fillRect(barX, oy + y, barW, 1);
    }
    g.fillStyle = "#102030";
    g.font = "bold " + Math.round(11 * dpi / 72) + "px sans-serif";
    g.textAlign = "center";
    g.textBaseline = "bottom";
    g.fillText("Mw", barX + barW / 2, oy - 0.06 * dpi);
    g.font = Math.round(10 * dpi / 72) + "px sans-serif";
    g.textAlign = "left";
    g.textBaseline = "middle";
    const mid = (sensResult.vmin + sensResult.vmax) / 2;
    g.fillText(sensResult.vmax.toFixed(2), barX + barW + 0.06 * dpi, oy);
    g.fillText(mid.toFixed(2), barX + barW + 0.06 * dpi, oy + usedH / 2);
    g.fillText(sensResult.vmin.toFixed(2), barX + barW + 0.06 * dpi, oy + usedH);
  }
  const spanKm = spanX / 1000;
  const barKm = niceKm(spanKm);
  const barPx = barKm * 1000 * fit;
  const sx = ox + 0.12 * dpi;
  const sy = oy + usedH - 0.16 * dpi;
  g.fillStyle = "rgba(255,255,255,0.92)";
  g.fillRect(sx - 0.06 * dpi, sy - 0.22 * dpi, barPx + 0.12 * dpi, 0.32 * dpi);
  g.fillStyle = "#102030";
  g.fillRect(sx, sy, barPx, Math.max(4, dpi / 160));
  g.font = "bold " + Math.round(10 * dpi / 72) + "px sans-serif";
  g.textAlign = "center";
  g.textBaseline = "bottom";
  const kmText = (barKm >= 1 ? String(Math.round(barKm * 10) / 10) : barKm.toPrecision(2)) + " km";
  g.fillText(kmText, sx + barPx / 2, sy - 0.02 * dpi);
  const nx = ox + usedW - 0.22 * dpi;
  const head = 0.07 * dpi;
  const shaftTop = oy + 0.08 * dpi;
  g.beginPath();
  g.moveTo(nx, oy + 0.42 * dpi);
  g.lineTo(nx, shaftTop + head);
  g.strokeStyle = "#102030";
  g.lineWidth = Math.max(2, dpi / 350);
  g.stroke();
  g.beginPath();
  g.moveTo(nx, shaftTop);
  g.lineTo(nx - head * 0.65, shaftTop + head);
  g.lineTo(nx + head * 0.65, shaftTop + head);
  g.closePath();
  g.fill();
  g.font = "bold " + Math.round(12 * dpi / 72) + "px sans-serif";
  g.textAlign = "center";
  g.textBaseline = "bottom";
  g.fillText("N", nx, shaftTop - 0.01 * dpi);
  g.font = Math.round(11 * dpi / 72) + "px sans-serif";
  g.textBaseline = "top";
  g.fillText(S.area === "map" ? "East (km)" : "Easting (km)", ox + usedW / 2, oy + usedH + 0.08 * dpi);
  g.save();
  g.translate(ox - 0.1 * dpi, oy + usedH / 2);
  g.rotate(-Math.PI / 2);
  g.textAlign = "center";
  g.textBaseline = "bottom";
  g.fillText(S.area === "map" ? "North (km)" : "Northing (km)", 0, 0);
  g.restore();
  return new Promise((resolve, reject) => {
    shot.toBlob(blob => blob ? resolve(blob) : reject(new Error("Could not encode the figure.")), "image/png");
  });
}

function figureStem(): string {
  const project = (field("project_name").value || "array_design").trim() || "array_design";
  return project.replace(/[^\w.-]+/g, "_");
}

async function downloadMapFigure(): Promise<void> {
  const btn = byId<HTMLButtonElement>("download_map");
  btn.disabled = true;
  setStatus("Preparing the 1200 dpi map…");
  try {
    const blob = await pngWithDpi(await renderMapFigure(), 1200);
    const safe = figureStem();
    saveBlob(blob, safe + "_map_1200dpi.png");
    setStatus("Map figure downloaded at 1200 dpi.");
  } catch (err) {
    setStatus(explain(err), true);
  } finally {
    btn.disabled = false;
  }
}

async function downloadIsoFigure(): Promise<void> {
  const view = document.getElementById("iso_view");
  const btn = byId<HTMLButtonElement>("download_iso");
  const exporter = isoExporter(view);
  if (!view || !exporter) {
    setStatus("Show the 3D surface first.", true);
    return;
  }
  btn.disabled = true;
  setStatus("Preparing the 1200 dpi 3D figure…");
  try {
    const exported = await exporter();
    const safe = figureStem();
    saveBlob(exported.blob, safe + "_3d_" + exported.dpi + "dpi.png");
    setStatus(exported.dpi >= 1200
      ? "3D figure downloaded at 1200 dpi."
      : "3D figure downloaded at " + exported.dpi + " dpi, the highest this graphics card can draw.");
  } catch (err) {
    setStatus(explain(err), true);
  } finally {
    btn.disabled = false;
  }
}

/** Attach the download listeners. Called once from the page entry. */
export function initFigure(): void {
  byId("download_map").addEventListener("click", downloadMapFigure);
  byId("download_iso").addEventListener("click", downloadIsoFigure);
}
