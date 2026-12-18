// Entry point of the 3D view for the pages. deck.gl is large (about 250 kB gzipped),
// so it is fetched the first time a 3D view is shown, not with the page: a 2D run
// never loads it.
//
// Use or modification of this software must cite this repository.
// See LICENSE and CITATION.cff.

import type { IsoMesh, SceneOptions } from "./viewer";

export type { IsoMesh, SceneGeo, SceneOptions, SceneOverlay, Shell } from "./viewer";

type ViewerModule = typeof import("./viewer");

let viewer: ViewerModule | null = null;
let loading: Promise<ViewerModule> | null = null;

function loadViewer(): Promise<ViewerModule> {
  if (!loading) {
    loading = import("./viewer").then(module => (viewer = module));
    // A failed download (e.g. the server went away) may be retried on the next mount.
    loading.catch(() => { loading = null; });
  }
  return loading;
}

/** Show `mesh` (the selected level) with the run's shells, stations and outline. */
export async function mountIso(host: HTMLElement, mesh: IsoMesh | null | undefined, options: SceneOptions = {}): Promise<void> {
  const module = await loadViewer();
  module.mountIso(host, mesh, options);
}

/** Highlight another Mw level without asking the server, when the shells include it. */
export function selectIsoLevel(host: HTMLElement | null, level: number): boolean {
  return viewer ? viewer.selectIsoLevel(host, level) : false;
}

/** Update the per-station hover lines. */
export function setStationInfo(host: HTMLElement | null, info: (string | null)[] | null): void {
  viewer?.setStationInfo(host, info);
}

/** The export function of a mounted viewer, or undefined before the first surface. */
export function isoExporter(host: HTMLElement | null): (() => Promise<{ blob: Blob; dpi: number }>) | undefined {
  return viewer ? viewer.isoExporter(host) : undefined;
}
