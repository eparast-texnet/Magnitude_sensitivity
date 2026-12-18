// Typed fetch client for the magnitude_sensitivity API.
//
// Every address is RELATIVE to the page ("api/..."), never "/api/...": the same
// build is served at http://127.0.0.1:8765/ and under a portal path prefix.

/** Server JSON is loosely shaped; the pages read the fields they need. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Json = any;

export const ROUTES = {
  health: "api/health",
  deterministic: {
    preview: "api/deterministic/preview",
    run: "api/deterministic/run",
    view: "api/deterministic/view",
    figure: "api/deterministic/figure",
    layer: "api/deterministic/layer",
    catalog: "api/deterministic/catalog",
  },
  arrayDesign: {
    run: "api/array-design/run",
    shapefile: "api/array-design/shapefile",
    sensitivity: "api/array-design/sensitivity",
    optimize: "api/array-design/optimize",
    volume: "api/array-design/volume",
    job: "api/array-design/job",
  },
} as const;

const JSON_HEADERS = { "Content-Type": "application/json" };

/**
 * POST a JSON body and return the parsed answer.
 * A failed calculation comes back as HTTP 400 with {ok:false,error:"..."};
 * that error text (or `fallback` when it is missing) is thrown.
 */
export async function postJson(path: string, body: unknown, fallback: string): Promise<Json> {
  const res = await fetch(path, { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) });
  const data: Json = await res.json();
  if (!data.ok) throw new Error(data.error || fallback);
  return data;
}

/** GET and parse JSON without looking at "ok" (job snapshots carry a state instead). */
export async function getJson(path: string): Promise<Json> {
  const res = await fetch(path);
  return res.json();
}

/** POST a JSON body and return the PNG the server answers with. */
export async function postForPng(path: string, body: unknown, fallback: string): Promise<Blob> {
  const res = await fetch(path, { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(body) });
  if (!res.ok || (res.headers.get("content-type") || "").indexOf("png") < 0) {
    const data: Json = await res.json();
    throw new Error(data.error || fallback);
  }
  return res.blob();
}

/** Rejects when the server does not answer the health check. */
export function checkHealth(): Promise<void> {
  return fetch(ROUTES.health).then((res) => {
    if (!res.ok) throw new Error("health");
  });
}

/** Snapshot of one optimizer job. The id is an opaque string. */
export function jobSnapshot(id: string): Promise<Json> {
  return getJson(ROUTES.arrayDesign.job + "?id=" + encodeURIComponent(id));
}

/**
 * Text for an error. A browser network failure is replaced by `unreachable`,
 * which tells the user how to start the program.
 */
export function errorText(err: unknown, unreachable: string): string {
  const e = err as { message?: string } | null | undefined;
  const message = e && e.message ? e.message : String(err);
  if (message === "Failed to fetch" || message.indexOf("NetworkError") >= 0) {
    return unreachable;
  }
  return message;
}

/** Base64 of a file, built in 32 kB pieces so large files do not overflow the call stack. */
export async function fileToB64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + step) as unknown as number[]);
  }
  return btoa(binary);
}
