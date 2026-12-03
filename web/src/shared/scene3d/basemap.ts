// Background map for the 3D map view: raster tiles drawn as a see-through plate at the surface.
//
// Tiles load through <img> elements (crossOrigin="anonymous"), not fetch: the
// portal's Content-Security-Policy allows these hosts in img-src only, and
// CORS-clean images keep the canvas exportable as PNG. Every host below sends
// Access-Control-Allow-Origin: *.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

import { tileUrl, tilesForBox } from "./geometry";
import type { Tile } from "./geometry";

export interface BasemapSource {
  key: string;
  label: string;
  url: string;
  maxZoom: number;
  attribution: string;
}

/** A Content-Security-Policy must allow these hosts in img-src. */
export const BASEMAPS: BasemapSource[] = [
  {
    key: "usgs-topo", label: "Topographic (USGS)", maxZoom: 16,
    url: "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}",
    attribution: "USGS The National Map"
  },
  {
    key: "usgs-imagery", label: "Imagery (USGS)", maxZoom: 16,
    url: "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}",
    attribution: "USGS The National Map: orthoimagery"
  },
  {
    key: "osm", label: "Street (OpenStreetMap)", maxZoom: 19,
    url: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: "© OpenStreetMap contributors"
  },
  {
    key: "esri", label: "Satellite (Esri)", maxZoom: 19,
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Tiles © Esri"
  }
];

export const DEFAULT_BASEMAP = "usgs-topo";

export function basemapSource(key: string): BasemapSource | undefined {
  return BASEMAPS.find(source => source.key === key);
}

export interface LoadedTile { tile: Tile; image: HTMLImageElement }

const cache = new Map<string, Promise<HTMLImageElement | null>>();

function loadImage(url: string): Promise<HTMLImageElement | null> {
  let pending = cache.get(url);
  if (!pending) {
    pending = new Promise(resolve => {
      const image = new Image();
      image.crossOrigin = "anonymous";
      image.decoding = "async";
      image.onload = () => resolve(image);
      // Offline, blocked or missing: the plate simply has a hole there.
      image.onerror = () => { cache.delete(url); resolve(null); };
      image.src = url;
    });
    cache.set(url, pending);
  }
  return pending;
}

/** Load the tiles of `source` that cover a lon/lat box. Calls `onTile` as each arrives. */
export function loadBasemap(source: BasemapSource, box: [number, number, number, number],
                            onTile: (loaded: LoadedTile) => void, maxTiles = 48): Tile[] {
  const tiles = tilesForBox(box[0], box[1], box[2], box[3], maxTiles, source.maxZoom);
  for (const tile of tiles) {
    loadImage(tileUrl(source.url, tile)).then(image => {
      if (image) onTile({ tile, image });
    });
  }
  return tiles;
}
