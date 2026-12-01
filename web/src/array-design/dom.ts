// Form readers and status line of the array-design page.

import { errorText } from "../shared/api";
import { Domain, GeoBox, projectSlug as slugOf } from "./logic";

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}
export function field(id: string): HTMLInputElement {
  return document.getElementById(id) as HTMLInputElement;
}
export function num(id: string): number { return Number(field(id).value); }
function checked(name: string): string {
  return (document.querySelector('input[name="' + name + '"]:checked') as HTMLInputElement).value;
}
export function radio(name: string, value: string): HTMLInputElement | null {
  return document.querySelector('input[name="' + name + '"][value="' + value + '"]');
}
export function tool(): string { return checked("tool"); }
export function aoiMode(): string { return checked("aoi_mode"); }
export function focusShape(): string { return checked("focus_shape"); }
export function brushRadius(): number {
  const value = num("brush");
  return value > 0 ? value : 1000;
}
export function domain(): Domain {
  return { xmin: num("xmin"), xmax: num("xmax"), ymin: num("ymin"), ymax: num("ymax") };
}
export function geoBounds(): GeoBox {
  return { west: num("west"), east: num("east"), south: num("south"), north: num("north") };
}
export function showMask(): boolean { return field("show_mask").checked; }
export function showWeight(): boolean { return field("show_weight").checked; }
export function readFocusSize(): { shape: string; radius: number; rx: number; ry: number; rotation: number } {
  return {
    shape: focusShape(),
    radius: num("focus_radius"),
    rx: num("focus_rx"),
    ry: num("focus_ry"),
    rotation: num("focus_rotation") || 0
  };
}
export function projectSlug(): string {
  return slugOf(field("project_name").value);
}
export function setStatus(text?: string, bad?: boolean): void {
  const el = byId("status");
  el.textContent = text || "";
  el.className = bad ? "error" : "";
}
export function explain(err: unknown): string {
  return errorText(err, "The design program is not answering. Start the tool with python -m magnitude_sensitivity and leave it running, then reload this page.");
}
