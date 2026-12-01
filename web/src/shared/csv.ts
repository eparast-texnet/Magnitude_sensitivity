// Station CSV handling done in the browser (array-design page).
// The deterministic page sends its CSV text to the server unparsed.

import { stationName } from "../array-design/logic";

export type AreaMode = "map" | "xy";

export function headerKey(cell: unknown): string {
  return String(cell).toLowerCase().replace(/\(.*?\)/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
}

/**
 * Read fixed-station coordinates from CSV text.
 * Map mode returns [longitude, latitude]; X–Y mode returns [east, north] in metres.
 */
export function parseStationCsv(text: string, area: AreaMode): number[][] {
  const lines = text.replace(/^﻿/, "").split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) throw new Error("The station file is empty.");
  const split = (line: string) => line.split(/[,;\t]/).map(cell => cell.trim().replace(/^"|"$/g, ""));
  const head = split(lines[0]);
  const numeric = head.length >= 2 && head.every(cell => cell !== "" && Number.isFinite(Number(cell)));
  const keys = head.map(headerKey);
  const find = (names: string[]) => keys.findIndex(key => names.some(name => key === name || key.startsWith(name + " ")));
  const latI = find(["latitude", "lat"]);
  const lonI = find(["longitude", "lon", "lng"]);
  let eastI = find(["easting", "east"]);
  let northI = find(["northing", "north"]);
  if (eastI < 0) eastI = find(["x"]);
  if (northI < 0) northI = find(["y"]);
  const hasLL = !numeric && latI >= 0 && lonI >= 0;
  const hasXY = !numeric && eastI >= 0 && northI >= 0;
  if (!numeric && !hasLL && !hasXY) {
    throw new Error("No latitude/longitude or east/north columns were found.");
  }
  if (area === "xy" && hasLL && !hasXY) {
    throw new Error("This file has latitude and longitude. Choose Map, then upload it again.");
  }
  const rows = numeric ? lines.map(split) : lines.slice(1).map(split);
  const points: number[][] = [];
  rows.forEach(row => {
    if (hasLL && (area === "map" || !hasXY)) {
      const lat = Number(row[latI]);
      const lon = Number(row[lonI]);
      if (Number.isFinite(lat) && Number.isFinite(lon)) points.push([lon, lat]);
    } else if (hasXY) {
      const x = Number(row[eastI]);
      const y = Number(row[northI]);
      if (Number.isFinite(x) && Number.isFinite(y)) points.push([x, y]);
    } else if (row.length >= 2) {
      const a = Number(row[0]);
      const b = Number(row[1]);
      if (!Number.isFinite(a) || !Number.isFinite(b)) return;
      if (area === "map") {
        if (Math.abs(a) <= 90 && Math.abs(b) <= 180) points.push([b, a]);
        else points.push([a, b]);
      } else points.push([a, b]);
    }
  });
  if (!points.length) throw new Error("No station coordinates were found. Use latitude and longitude, or east and north.");
  return points;
}

export interface DesignForCsv {
  stations: number[][];
  stations_ll?: number[][] | null;
  n_fixed: number;
}

/** CSV text of one design, as offered by "Download best design" and "Export selected design". */
export function designCsvText(design: DesignForCsv, mode: string): string {
  if (mode === "map" && design.stations_ll) {
    return "name,latitude,longitude,east_m,north_m,role\n" + design.stations_ll.map((ll, i) =>
      stationName(i, design.n_fixed) + "," + ll[0].toFixed(6) + "," + ll[1].toFixed(6) + "," +
      design.stations[i][0].toFixed(1) + "," + design.stations[i][1].toFixed(1) + "," +
      (i < design.n_fixed ? "fixed" : "new")
    ).join("\n");
  }
  return "name,east_m,north_m,role\n" + design.stations.map((p, i) =>
    stationName(i, design.n_fixed) + "," + p[0].toFixed(1) + "," + p[1].toFixed(1) + "," +
    (i < design.n_fixed ? "fixed" : "new")
  ).join("\n");
}
