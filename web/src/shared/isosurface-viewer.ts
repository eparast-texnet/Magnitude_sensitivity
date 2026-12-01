// WebGL isosurface viewer shared by the deterministic and array-design pages.
// The two original pages carried byte-identical copies of this code.

import { pngWithDpi } from "./png-export";

/** Mesh sent by the server (kilometres; z is depth, positive down). */
export interface IsoMesh {
  x?: number[];
  y?: number[];
  z?: number[];
  i?: number[];
  j?: number[];
  k?: number[];
  color?: number[];
  stations?: { x: number[]; y: number[] };
  boundary?: { x: number[]; y: number[] }[];
  names?: string[];
  empty?: boolean;
}

interface Camera { yaw: number; pitch: number; dist: number; panX: number; panY: number }
type Pixel = [number, number];

/** The container element keeps the viewer state between mounts (camera, last frame). */
export interface IsoContainer extends HTMLElement {
  _cam?: Camera;
  _fitBox?: { x0: number; x1: number; y0: number; y1: number; z0: number; z1: number };
  _unitsPerKm?: number;
  _scaleInfo?: { km: number; px: number; label: string };
  _frameSize?: { w: number; h: number; bufferW?: number; bufferH?: number };
  _northDir?: number[];
  _labelPixels?: Pixel[];
  _mesh?: IsoMesh;
  _draw?: (exportW?: number, exportH?: number) => void;
  _export?: () => Promise<{ blob: Blob; dpi: number }>;
}

export function mountIso(host: HTMLElement, mesh: IsoMesh | null | undefined): void {
  const container = host as IsoContainer;
  const camera: Camera = container._cam || { yaw: -0.8, pitch: 0.55, dist: 2.6, panX: 0, panY: 0 };
  container._cam = camera;
  container.innerHTML = "";
  const hasSurface = mesh && mesh.i && mesh.i.length;
  const hasStations = mesh && mesh.stations && mesh.stations.x && mesh.stations.x.length;
  const hasBoundary = mesh && mesh.boundary && mesh.boundary.length;
  if (!mesh || (!hasSurface && !hasStations && !hasBoundary)) {
    const note = document.createElement("p");
    note.className = "hint";
    note.textContent = "No surface at this Mw. Choose another value.";
    container.appendChild(note);
    return;
  }
  const canvas = document.createElement("canvas");
  container.appendChild(canvas);
  const note = document.createElement("p");
  note.id = "iso_note";
  note.className = "hint";
  note.textContent = "Drag to rotate. Scroll to zoom. Shift-drag or right-drag to pan.";
  container.appendChild(note);
  const arrow = document.createElement("div");
  arrow.id = "north_arrow";
  arrow.innerHTML = '<svg viewBox="0 0 46 64"><g id="north_rot"><text x="23" y="13" text-anchor="middle" font-size="14" font-weight="700" fill="#1c2830">N</text><polygon points="23,16 32,48 23,41 14,48" fill="#1c2830"/></g></svg>';
  container.appendChild(arrow);
  const scaleBox = document.createElement("div");
  scaleBox.id = "map_scale";
  scaleBox.innerHTML = '<div class="bar"></div><span></span>';
  container.appendChild(scaleBox);
  const glMaybe = canvas.getContext("webgl", { antialias: true, alpha: false, preserveDrawingBuffer: true });
  if (!glMaybe) {
    note.textContent = "This browser cannot draw the rotating surface.";
    return;
  }
  const gl: WebGLRenderingContext = glMaybe;
  const vs = `
    attribute vec3 aPos;
    attribute vec3 aNrm;
    uniform mat4 uMvp;
    uniform mat3 uN;
    varying vec3 vN;
    void main() {
      vN = uN * aNrm;
      gl_Position = uMvp * vec4(aPos, 1.0);
    }`;
  const fs = `
    precision mediump float;
    varying vec3 vN;
    uniform vec3 uColor;
    void main() {
      vec3 n = normalize(vN);
      float shade = 0.38 + 0.62 * abs(dot(n, normalize(vec3(0.35, 0.75, 0.45))));
      gl_FragColor = vec4(uColor * shade, 1.0);
    }`;
  function shader(type: number, source: string): WebGLShader {
    const item = gl.createShader(type) as WebGLShader;
    gl.shaderSource(item, source);
    gl.compileShader(item);
    return item;
  }
  const program = gl.createProgram() as WebGLProgram;
  gl.attachShader(program, shader(gl.VERTEX_SHADER, vs));
  gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(program);
  gl.useProgram(program);
  const positions: number[] = [];
  const normals: number[] = [];
  const mi = mesh.i || [], mj = mesh.j || [], mk = mesh.k || [];
  const mx = mesh.x || [], my = mesh.y || [], mz = mesh.z || [];
  const ntri = hasSurface ? mi.length : 0;
  for (let t = 0; t < ntri; t++) {
    const ids = [mi[t], mj[t], mk[t]];
    const p = ids.map(id => [mx[id], my[id], -mz[id]]);
    const e1 = [p[1][0] - p[0][0], p[1][1] - p[0][1], p[1][2] - p[0][2]];
    const e2 = [p[2][0] - p[0][0], p[2][1] - p[0][1], p[2][2] - p[0][2]];
    let nrm = [
      e1[1] * e2[2] - e1[2] * e2[1],
      e1[2] * e2[0] - e1[0] * e2[2],
      e1[0] * e2[1] - e1[1] * e2[0]
    ];
    const len = Math.hypot(nrm[0], nrm[1], nrm[2]) || 1;
    nrm = nrm.map(v => v / len);
    for (let k = 0; k < 3; k++) {
      positions.push(p[k][0], p[k][1], p[k][2]);
      normals.push(nrm[0], nrm[1], nrm[2]);
    }
  }
  const stationRaw: number[] = [];
  if (hasStations && mesh.stations) {
    for (let i = 0; i < mesh.stations.x.length; i++) stationRaw.push(mesh.stations.x[i], mesh.stations.y[i], 0);
  }
  const lineRaw: number[] = [];
  const lineRanges: [number, number][] = [];
  if (hasBoundary && mesh.boundary) {
    for (const ring of mesh.boundary) {
      const start = lineRaw.length / 3;
      for (let i = 0; i < ring.x.length; i++) lineRaw.push(ring.x[i], ring.y[i], 0);
      if (lineRaw.length / 3 - start >= 2) lineRanges.push([start, lineRaw.length / 3 - start]);
    }
  }
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  function grow(list: number[]) {
    for (let i = 0; i < list.length; i += 3) {
      x0 = Math.min(x0, list[i]); x1 = Math.max(x1, list[i]);
      y0 = Math.min(y0, list[i + 1]); y1 = Math.max(y1, list[i + 1]);
      z0 = Math.min(z0, list[i + 2]); z1 = Math.max(z1, list[i + 2]);
    }
  }
  grow(positions);
  grow(stationRaw);
  grow(lineRaw);
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, cz = (z0 + z1) / 2;
  const scale = 2 / Math.max(x1 - x0, y1 - y0, z1 - z0, 1e-6);
  function frame(list: number[]) {
    for (let i = 0; i < list.length; i += 3) {
      list[i] = (list[i] - cx) * scale;
      list[i + 1] = (list[i + 1] - cy) * scale;
      list[i + 2] = (list[i + 2] - cz) * scale;
    }
  }
  frame(positions);
  const mark = Math.max(x1 - x0, y1 - y0, 1) * 0.012;
  const stationPos: number[] = [];
  const stationCenters: number[][] = [];
  for (let i = 0; i < stationRaw.length; i += 3) {
    const x = stationRaw[i], y = stationRaw[i + 1];
    stationCenters.push([(x - cx) * scale, (y - cy) * scale, (0 - cz) * scale]);
    const tri = [
      [x, y - mark, 0],
      [x - mark * 0.75, y + mark * 0.55, 0],
      [x + mark * 0.75, y + mark * 0.55, 0]
    ];
    for (const p of tri) stationPos.push((p[0] - cx) * scale, (p[1] - cy) * scale, (p[2] - cz) * scale);
  }
  frame(lineRaw);
  let bx0 = Infinity, bx1 = -Infinity, by0 = Infinity, by1 = -Infinity, bz0 = Infinity, bz1 = -Infinity;
  function growFramed(list: number[]) {
    for (let i = 0; i < list.length; i += 3) {
      bx0 = Math.min(bx0, list[i]); bx1 = Math.max(bx1, list[i]);
      by0 = Math.min(by0, list[i + 1]); by1 = Math.max(by1, list[i + 1]);
      bz0 = Math.min(bz0, list[i + 2]); bz1 = Math.max(bz1, list[i + 2]);
    }
  }
  growFramed(positions);
  growFramed(stationPos);
  growFramed(lineRaw);
  container._fitBox = { x0: bx0, x1: bx1, y0: by0, y1: by1, z0: bz0, z1: bz1 };
  container._unitsPerKm = scale;
  const posBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(positions), gl.STATIC_DRAW);
  const nrmBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, nrmBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(normals), gl.STATIC_DRAW);
  const flatVs = "attribute vec3 aPos; uniform mat4 uMvp; void main(){ gl_Position = uMvp * vec4(aPos, 1.0); }";
  const flatFs = "precision mediump float; uniform vec3 uColor; void main(){ gl_FragColor = vec4(uColor, 1.0); }";
  const flatProg = gl.createProgram() as WebGLProgram;
  gl.attachShader(flatProg, shader(gl.VERTEX_SHADER, flatVs));
  gl.attachShader(flatProg, shader(gl.FRAGMENT_SHADER, flatFs));
  gl.linkProgram(flatProg);
  const staBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, staBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(stationPos), gl.STATIC_DRAW);
  const lineBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lineRaw), gl.STATIC_DRAW);
  const aPos = gl.getAttribLocation(program, "aPos");
  const aNrm = gl.getAttribLocation(program, "aNrm");
  function bindAttrib(loc: number, buf: WebGLBuffer | null) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
  }
  function mat4Multiply(a: Float32Array, b: Float32Array): Float32Array {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
      }
    }
    return o;
  }
  function perspective(fovy: number, aspect: number, near: number, far: number): Float32Array {
    const f = 1 / Math.tan(fovy / 2);
    const o = new Float32Array(16);
    o[0] = f / aspect;
    o[5] = f;
    o[10] = (far + near) / (near - far);
    o[11] = -1;
    o[14] = (2 * far * near) / (near - far);
    return o;
  }
  function viewOf(dist: number, panX: number, panY: number) {
    const cp = Math.cos(camera.pitch), sp = Math.sin(camera.pitch);
    const cyaw = Math.cos(camera.yaw), syaw = Math.sin(camera.yaw);
    const eye = [dist * cp * syaw + panX, dist * cp * cyaw + panY, dist * sp];
    const center = [panX, panY, 0];
    let fx = center[0] - eye[0], fy = center[1] - eye[1], fz = center[2] - eye[2];
    const fl = Math.hypot(fx, fy, fz) || 1;
    fx /= fl; fy /= fl; fz /= fl;
    const worldUp = [0, 0, 1];
    let rx = fy * worldUp[2] - fz * worldUp[1];
    let ry = fz * worldUp[0] - fx * worldUp[2];
    let rz = fx * worldUp[1] - fy * worldUp[0];
    let rl = Math.hypot(rx, ry, rz);
    if (rl < 1e-6) {
      rx = fy; ry = -fx; rz = 0;
      rl = Math.hypot(rx, ry, rz) || 1;
    }
    rx /= rl; ry /= rl; rz /= rl;
    const ux = ry * fz - rz * fy, uy = rz * fx - rx * fz, uz = rx * fy - ry * fx;
    const view = new Float32Array([
      rx, ux, -fx, 0,
      ry, uy, -fy, 0,
      rz, uz, -fz, 0,
      -(rx * eye[0] + ry * eye[1] + rz * eye[2]),
      -(ux * eye[0] + uy * eye[1] + uz * eye[2]),
      fx * eye[0] + fy * eye[1] + fz * eye[2],
      1
    ]);
    return { view, rx, ry, fx, fy };
  }
  function projectPoint(mvp: Float32Array, x: number, y: number, z: number, width: number, height: number): Pixel | null {
    const px = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
    const py = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
    const pw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
    if (!(pw > 0)) return null;
    const inv = 1 / pw;
    return [(px * inv * 0.5 + 0.5) * width, (1 - (py * inv * 0.5 + 0.5)) * height];
  }
  function modelFits(dist: number, width: number, height: number): boolean {
    const box = container._fitBox;
    if (!box || !isFinite(box.x0)) return true;
    const built = viewOf(dist, 0, 0);
    const proj = perspective(Math.PI / 4, width / height, 0.05, 200);
    const mvp = mat4Multiply(proj, built.view);
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const x of [box.x0, box.x1]) {
      for (const y of [box.y0, box.y1]) {
        for (const z of [box.z0, box.z1]) {
          const point = projectPoint(mvp, x, y, z, width, height);
          if (!point) return false;
          minX = Math.min(minX, point[0]); maxX = Math.max(maxX, point[0]);
          minY = Math.min(minY, point[1]); maxY = Math.max(maxY, point[1]);
        }
      }
    }
    const mx = width * 0.1, my = height * 0.12;
    return minX >= mx && maxX <= width - mx && minY >= my && maxY <= height - my;
  }
  function draw(exportW?: number, exportH?: number) {
    const cssW = container.clientWidth || 640;
    const cssH = container.clientHeight || 560;
    const exporting = !!(exportW && exportH);
    const dpr = exporting ? 1 : (window.devicePixelRatio || 1);
    canvas.width = Math.max(2, Math.floor((exporting ? (exportW as number) : cssW) * dpr));
    canvas.height = Math.max(2, Math.floor((exporting ? (exportH as number) : cssH) * dpr));
    if (gl.drawingBufferWidth && (gl.drawingBufferWidth !== canvas.width || gl.drawingBufferHeight !== canvas.height)) {
      canvas.width = gl.drawingBufferWidth;
      canvas.height = gl.drawingBufferHeight;
    }
    const bw = gl.drawingBufferWidth || canvas.width;
    const bh = gl.drawingBufferHeight || canvas.height;
    gl.viewport(0, 0, bw, bh);
    const savedCam = exporting ? { dist: camera.dist, panX: camera.panX, panY: camera.panY } : null;
    if (exporting) {
      camera.panX = 0;
      camera.panY = 0;
      let lo = 0.8, hi = 30;
      if (!modelFits(hi, bw, bh)) hi = 60;
      for (let step = 0; step < 18; step++) {
        const mid = (lo + hi) / 2;
        if (modelFits(mid, bw, bh)) hi = mid;
        else lo = mid;
      }
      camera.dist = hi;
    }
    gl.clearColor(0.956, 0.968, 0.973, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    const built = viewOf(camera.dist, camera.panX, camera.panY);
    const view = built.view;
    const rx = built.rx, ry = built.ry;
    const proj = perspective(Math.PI / 4, bw / bh, 0.05, 200);
    const mvp = mat4Multiply(proj, view);
    gl.useProgram(program);
    bindAttrib(aPos, posBuf);
    bindAttrib(aNrm, nrmBuf);
    gl.uniformMatrix4fv(gl.getUniformLocation(program, "uMvp"), false, mvp);
    const nmat = new Float32Array([view[0], view[1], view[2], view[4], view[5], view[6], view[8], view[9], view[10]]);
    gl.uniformMatrix3fv(gl.getUniformLocation(program, "uN"), false, nmat);
    gl.uniform3fv(gl.getUniformLocation(program, "uColor"), (mesh as IsoMesh).color || [0.2, 0.4, 0.8]);
    if (positions.length) gl.drawArrays(gl.TRIANGLES, 0, positions.length / 3);
    gl.disable(gl.DEPTH_TEST);
    gl.useProgram(flatProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(flatProg, "uMvp"), false, mvp);
    const flatPos = gl.getAttribLocation(flatProg, "aPos");
    gl.uniform3f(gl.getUniformLocation(flatProg, "uColor"), 0.08, 0.1, 0.12);
    if (lineRaw.length) {
      gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
      gl.enableVertexAttribArray(flatPos);
      gl.vertexAttribPointer(flatPos, 3, gl.FLOAT, false, 0, 0);
      for (const range of lineRanges) gl.drawArrays(gl.LINE_STRIP, range[0], range[1]);
    }
    if (stationPos.length) {
      gl.bindBuffer(gl.ARRAY_BUFFER, staBuf);
      gl.enableVertexAttribArray(flatPos);
      gl.vertexAttribPointer(flatPos, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.TRIANGLES, 0, stationPos.length / 3);
    }
    gl.enable(gl.DEPTH_TEST);
    const outW = exporting ? bw : cssW;
    const outH = exporting ? bh : cssH;
    const project = (x: number, y: number, z: number): Pixel => projectPoint(mvp, x, y, z, outW, outH) || [outW / 2, outH / 2];
    const origin = project(0, 0, 0);
    const northPt = project(0, container._unitsPerKm || scale, 0);
    const ndx = northPt[0] - origin[0];
    const ndy = northPt[1] - origin[1];
    const northSpin = document.getElementById("north_rot");
    const northLen = Math.hypot(ndx, ndy);
    if (northSpin && northLen > 4) {
      northSpin.setAttribute("transform", "rotate(" + (Math.atan2(ndx, -ndy) * 180 / Math.PI) + " 23 42)");
    }
    arrow.style.opacity = northLen > 4 ? "1" : "0.35";
    let hx = rx, hy = ry;
    let ground = Math.hypot(hx, hy);
    if (ground < 1e-4) { hx = 1; hy = 0; ground = 1; }
    hx /= ground;
    hy /= ground;
    const units = container._unitsPerKm || scale;
    const oneKm = project(hx * units, hy * units, 0);
    const pxPerKm = Math.max(Math.hypot(oneKm[0] - origin[0], oneKm[1] - origin[1]), 1e-3);
    const targetPx = Math.max(80, outW * 0.16);
    const rawKm = targetPx / pxPerKm;
    const step = Math.pow(10, Math.floor(Math.log10(Math.max(rawKm, 1e-6))));
    let barKm = step;
    for (const factor of [1, 2, 5, 10]) {
      const trial = factor * step;
      const width = trial * pxPerKm;
      if (width >= targetPx * 0.55 && width <= targetPx * 1.55) barKm = trial;
    }
    const barPx = Math.max(40, barKm * pxPerKm);
    const barLabel = (barKm >= 1 ? String(Math.round(barKm * 10) / 10) : barKm.toPrecision(2)) + " km";
    if (!exporting) {
      const bar = scaleBox.querySelector(".bar") as HTMLElement;
      const label = scaleBox.querySelector("span") as HTMLElement;
      bar.style.width = barPx + "px";
      label.textContent = barLabel;
    }
    container._scaleInfo = { km: barKm, px: barPx, label: barLabel };
    container._frameSize = { w: outW, h: outH, bufferW: bw, bufferH: bh };
    container._northDir = [northPt[0] - origin[0], northPt[1] - origin[1]];
    container._labelPixels = stationCenters.map(point => project(point[0], point[1], point[2]));
    if (savedCam) {
      camera.dist = savedCam.dist;
      camera.panX = savedCam.panX;
      camera.panY = savedCam.panY;
    }
    if (!exporting) placeIsoLabels(container, mesh as IsoMesh, container._labelPixels, cssW, cssH);
  }
  draw();
  let dragging = false;
  let lastX = 0, lastY = 0, button = 0;
  canvas.addEventListener("pointerdown", (ev) => {
    dragging = true;
    button = ev.button;
    lastX = ev.clientX;
    lastY = ev.clientY;
    canvas.setPointerCapture(ev.pointerId);
  });
  canvas.addEventListener("pointermove", (ev) => {
    if (!dragging) return;
    const dx = ev.clientX - lastX;
    const dy = ev.clientY - lastY;
    lastX = ev.clientX;
    lastY = ev.clientY;
    if (button === 2 || ev.shiftKey) {
      camera.panX += dx * 0.004;
      camera.panY -= dy * 0.004;
    } else {
      camera.yaw += dx * 0.008;
      camera.pitch = Math.max(-1.2, Math.min(1.2, camera.pitch + dy * 0.008));
    }
    draw();
  });
  canvas.addEventListener("pointerup", () => { dragging = false; });
  canvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
  canvas.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    camera.dist = Math.max(0.6, Math.min(12, camera.dist * Math.exp(ev.deltaY * 0.001)));
    draw();
  }, { passive: false });
  container._mesh = mesh;
  container._draw = draw;
  container._export = () => exportIsoPng(container);
}

function placeIsoLabels(container: IsoContainer, mesh: IsoMesh, pixels: Pixel[], cssW: number, cssH: number): void {
  let layer = container.querySelector<HTMLElement>(".iso-labels");
  if (!layer) {
    layer = document.createElement("div");
    layer.className = "iso-labels";
    layer.style.cssText = "position:absolute;inset:0;pointer-events:none;overflow:hidden;";
    container.appendChild(layer);
  }
  const names = (mesh && mesh.names) || [];
  if (!names.length) {
    layer.innerHTML = "";
    return;
  }
  const escapes: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };
  layer.innerHTML = names.map((name, index) => {
    const point = pixels[index];
    if (!point || !name) return "";
    const x = Math.max(0, Math.min(cssW - 8, point[0] + 8));
    const y = Math.max(12, Math.min(cssH - 4, point[1] - 4));
    return "<span style=\"position:absolute;left:" + x + "px;top:" + y + "px;transform:translateY(-100%);font:700 11px sans-serif;color:#102030;background:rgba(255,255,255,0.88);padding:0 3px;border-radius:3px;white-space:nowrap\">" +
      String(name).replace(/[&<>]/g, ch => escapes[ch]) + "</span>";
  }).join("");
}

/** Render the mounted surface at 1200 dpi (or the largest the graphics card allows). */
export async function exportIsoPng(host: HTMLElement): Promise<{ blob: Blob; dpi: number }> {
  const container = host as IsoContainer;
  if (!container._draw) throw new Error("Show the 3D surface first.");
  const cssW = container.clientWidth || 800;
  const cssH = container.clientHeight || 560;
  // After a mount with no surface the canvas is gone; the original page failed
  // on the first use of it below, and so does this (kept as is).
  const canvas = container.querySelector("canvas") as HTMLCanvasElement;
  const gl = canvas && canvas.getContext("webgl");
  const maxTex = gl ? (gl.getParameter(gl.MAX_TEXTURE_SIZE) || 4096) : 4096;
  const viewMax = gl ? (gl.getParameter(gl.MAX_VIEWPORT_DIMS) || [maxTex, maxTex]) : [maxTex, maxTex];
  const maxSide = Math.min(maxTex, viewMax[0] || maxTex, viewMax[1] || maxTex);
  const wantW = Math.round(cssW / 96 * 1200);
  const wantH = Math.round(cssH / 96 * 1200);
  const fit = Math.min(1, maxSide / wantW, maxSide / wantH);
  const pixelW = Math.max(2, Math.round(wantW * fit));
  const pixelH = Math.max(2, Math.round(wantH * fit));
  container._draw(pixelW, pixelH);
  const size = container._frameSize || { w: canvas.width, h: canvas.height };
  const shot = document.createElement("canvas");
  shot.width = size.w;
  shot.height = size.h;
  const ctx = shot.getContext("2d") as CanvasRenderingContext2D;
  ctx.drawImage(canvas, 0, 0, canvas.width, canvas.height, 0, 0, shot.width, shot.height);
  const names = (container._mesh && container._mesh.names) || [];
  const pixels = container._labelPixels || [];
  const textPx = Math.max(18, Math.round(shot.width / 120));
  const gap = Math.max(4, Math.round(shot.width * 0.004));
  ctx.font = "bold " + textPx + "px sans-serif";
  ctx.textAlign = "left";
  ctx.textBaseline = "bottom";
  names.forEach((name, index) => {
    const point = pixels[index];
    if (!point || !name) return;
    if (point[0] < 0 || point[1] < 0 || point[0] > shot.width || point[1] > shot.height) return;
    const text = String(name);
    const x = point[0] + gap;
    const y = point[1] - gap;
    const width = ctx.measureText(text).width;
    ctx.fillStyle = "rgba(255,255,255,0.94)";
    ctx.fillRect(x - textPx * 0.2, y - textPx * 1.15, width + textPx * 0.45, textPx * 1.35);
    ctx.fillStyle = "#102030";
    ctx.fillText(text, x, y);
  });
  const scale = container._scaleInfo || { km: 1, px: 80, label: "1 km" };
  const u = Math.max(1, shot.width / 900);
  const margin = Math.round(28 * u);
  const barW = Math.max(24, scale.px);
  const barY = shot.height - margin - Math.round(16 * u);
  ctx.fillStyle = "rgba(255,255,255,0.94)";
  ctx.fillRect(margin - 8 * u, barY - 26 * u, barW + 16 * u, 44 * u);
  ctx.fillStyle = "#1c2830";
  ctx.fillRect(margin, barY, barW, Math.max(4, 4 * u));
  ctx.font = "bold " + Math.round(14 * u) + "px sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  ctx.fillText(scale.label, margin + barW / 2, barY - 4 * u);
  const dir = container._northDir || [0, -1];
  const ang = Math.atan2(dir[0], -dir[1]);
  ctx.save();
  ctx.translate(shot.width - margin - 10 * u, margin + 34 * u);
  ctx.rotate(ang);
  ctx.beginPath();
  ctx.moveTo(0, 26 * u);
  ctx.lineTo(0, 10 * u);
  ctx.strokeStyle = "#1c2830";
  ctx.lineWidth = Math.max(2, 1.8 * u);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(-7 * u, 12 * u);
  ctx.lineTo(7 * u, 12 * u);
  ctx.closePath();
  ctx.fillStyle = "#1c2830";
  ctx.fill();
  ctx.font = "bold " + Math.round(16 * u) + "px sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "bottom";
  ctx.fillText("N", 0, -2);
  ctx.restore();
  container._draw();
  const blob = await new Promise<Blob | null>(resolve => shot.toBlob(resolve, "image/png"));
  const dpi = Math.max(1, Math.round(1200 * fit));
  return { blob: await pngWithDpi(blob as Blob, dpi), dpi: dpi };
}

/** The export function of a mounted viewer, or undefined before the first surface. */
export function isoExporter(host: HTMLElement | null): (() => Promise<{ blob: Blob; dpi: number }>) | undefined {
  return host ? (host as IsoContainer)._export : undefined;
}
