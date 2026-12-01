// Small DOM helpers of the deterministic page.

import { errorText } from "../shared/api";

/** Shown when the server cannot be reached at all. */
export const UNREACHABLE =
  "The calculation program is not answering. Start the tool with python -m magnitude_sensitivity and leave it running, then reload this page.";

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  return document.getElementById(id) as T;
}
export function val(id: string): string {
  return byId<HTMLInputElement | HTMLSelectElement>(id).value;
}
export function checkedValue(name: string): string {
  return (document.querySelector('input[name="' + name + '"]:checked') as HTMLInputElement).value;
}
export function setStatus(text?: string, isError?: boolean): void {
  const el = byId("status");
  el.textContent = text || "";
  el.className = isError ? "error" : "";
}
export function explainFetch(err: unknown): string {
  return errorText(err, UNREACHABLE);
}
