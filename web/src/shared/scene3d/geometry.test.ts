import { describe, expect, it } from "vitest";
import {
  MAX_DRAWING_BUFFER_AREA, autoExaggeration, cssColor, depthTicks, eventRadii, exportScale, hexRgba, maxDepthKm, meshBuffers,
  niceScaleBar, orientFaces,
  sceneExtent, surfaceList, tileBounds, tilesForBox, tileUrl, vertexNormals
} from "./geometry";

// A unit square in the z = 0 plane made of two triangles, the second wound the other way.
const square = {
  x: [0, 1, 1, 0], y: [0, 0, 1, 1], z: [0, 0, 0, 0],
  i: [0, 0], j: [1, 3], k: [2, 2]
};

function faceNormalZ(pos: number[], tri: Uint32Array, f: number): number {
  const [a, b, c] = [tri[3 * f], tri[3 * f + 1], tri[3 * f + 2]];
  const e1 = [pos[3 * b] - pos[3 * a], pos[3 * b + 1] - pos[3 * a + 1]];
  const e2 = [pos[3 * c] - pos[3 * a], pos[3 * c + 1] - pos[3 * a + 1]];
  return e1[0] * e2[1] - e1[1] * e2[0];
}

describe("orientFaces", () => {
  it("turns a neighbour so both triangles wind the same way", () => {
    const tri = orientFaces(square.i, square.j, square.k);
    const pos = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0];
    expect(Math.sign(faceNormalZ(pos, tri, 0))).toBe(Math.sign(faceNormalZ(pos, tri, 1)));
    // Each shared edge now runs in opposite directions in the two triangles.
    expect(Array.from(tri.slice(0, 3))).toEqual([0, 1, 2]);
    expect(Array.from(tri.slice(3, 6)).sort()).toEqual([0, 2, 3]);
  });

  it("keeps the vertices of every triangle and handles separate pieces", () => {
    const tri = orientFaces([0, 4], [1, 5], [2, 6]);
    expect(Array.from(tri)).toEqual([0, 1, 2, 4, 5, 6]);
    expect(orientFaces([], [], []).length).toBe(0);
  });
});

describe("vertexNormals", () => {
  it("gives unit normals perpendicular to a flat surface", () => {
    const tri = orientFaces(square.i, square.j, square.k);
    const normals = vertexNormals([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], tri);
    for (let v = 0; v < 4; v++) {
      expect(Math.abs(normals[3 * v + 2])).toBeCloseTo(1, 6);
      expect(normals[3 * v]).toBeCloseTo(0, 6);
    }
    // All four agree; without orienting, the two faces cancel at the shared corner 0.
    const signs = [0, 1, 2, 3].map(v => Math.sign(normals[3 * v + 2]));
    expect(new Set(signs).size).toBe(1);
    const tilted = [0, 0, 0, 1, 0, 0.5, 1, 1, 0.5, 0, 1, 0];
    const raw = vertexNormals(tilted, new Uint32Array([0, 1, 2, 0, 3, 2]));
    const fixed = vertexNormals(tilted, orientFaces(square.i, square.j, square.k));
    expect(Math.hypot(raw[0], raw[1])).toBeLessThan(Math.hypot(fixed[0], fixed[1]));
  });

  it("points straight up for an unused vertex", () => {
    const normals = vertexNormals([0, 0, 0, 1, 0, 0, 0, 1, 0, 5, 5, 5], new Uint32Array([0, 1, 2]));
    expect(Array.from(normals.slice(9))).toEqual([0, 0, 1]);
  });
});

describe("meshBuffers", () => {
  const mesh = { x: [10, 11, 10], y: [20, 20, 21], z: [2, 2, 3], i: [0], j: [1], k: [2] };

  it("draws depth downward, exaggerated, in kilometres from the origin", () => {
    const buffers = meshBuffers(mesh, null, 4, [10, 20]);
    expect(Array.from(buffers.positions)).toEqual([0, 0, -8, 1, 0, -8, 0, 1, -12]);
    expect(Array.from(buffers.indices)).toEqual([0, 1, 2]);
  });

  it("uses lon/lat and metres on the map", () => {
    const buffers = meshBuffers(mesh, { lon: [-102, -101.99, -102], lat: [31, 31, 31.01] }, 2, [10, 20]);
    expect(Array.from(buffers.positions)).toEqual([-102, 31, -4000, -101.99, 31, -4000, -102, 31.01, -6000]);
  });

  it("shades with normals of the exaggerated surface", () => {
    const flat = meshBuffers(mesh, null, 1, [0, 0]).normals;
    const tall = meshBuffers(mesh, null, 10, [0, 0]).normals;
    expect(Math.abs(tall[2])).toBeLessThan(Math.abs(flat[2]));
  });
});

describe("scale helpers", () => {
  it("draws the depth about a third of the width, from 1x to 20x", () => {
    expect(autoExaggeration(80, 10)).toBe(3);
    expect(autoExaggeration(5, 10)).toBe(1);
    expect(autoExaggeration(2000, 1)).toBe(20);
    expect(autoExaggeration(80, 0)).toBe(1);
  });

  it("labels the depth in round steps, at most 6", () => {
    expect(depthTicks(10)).toEqual([0, 2, 4, 6, 8, 10]);
    expect(depthTicks(3)).toEqual([0, 0.5, 1, 1.5, 2, 2.5, 3]);
    expect(depthTicks(6)).toEqual([0, 1, 2, 3, 4, 5, 6]);
    expect(depthTicks(0)).toEqual([0]);
  });

  it("picks a round scale bar", () => {
    expect(niceScaleBar(10, 100)).toEqual({ km: 10, px: 100, label: "10 km" });
    expect(niceScaleBar(400, 100).label).toBe("0.20 km");
  });

  it("measures the scene and its depth", () => {
    const extent = sceneExtent([{ x: [1, 5], y: [2, 3], stations: { x: [0], y: [9] }, boundary: [{ x: [7], y: [1] }] }]);
    expect(extent).toEqual({ x0: 0, x1: 7, y0: 1, y1: 9 });
    expect(maxDepthKm([{ z: [0.4, 7.2] }])).toBe(8);
    expect(maxDepthKm([])).toBe(1);
  });
});

describe("tiles", () => {
  it("covers a box at the most detailed zoom within the tile budget", () => {
    const tiles = tilesForBox(-102.6, 31.4, -101.5, 32.4, 48);
    expect(tiles.length).toBeLessThanOrEqual(48);
    const z = tiles[0].z;
    const finer = tilesForBox(-102.6, 31.4, -101.5, 32.4, 48, z + 1, z + 1);
    expect(finer.length).toBeGreaterThan(48);
    const west = Math.min(...tiles.map(t => t.bounds[0]));
    const north = Math.max(...tiles.map(t => t.bounds[3]));
    expect(west).toBeLessThanOrEqual(-102.6);
    expect(north).toBeGreaterThanOrEqual(32.4);
  });

  it("gives tile corners and URLs", () => {
    const [w, s, e, n] = tileBounds(0, 0, 1);
    expect([w, e]).toEqual([-180, 0]);
    expect(s).toBeCloseTo(0, 9);
    expect(n).toBeCloseTo(85.0511, 3);
    expect(tileUrl("https://{s}.t.org/{z}/{x}/{y}.png", { x: 1, y: 2, z: 3, bounds: [0, 0, 0, 0] }))
      .toBe("https://a.t.org/3/1/2.png");
    expect(tileUrl("https://h/tile/{z}/{y}/{x}", { x: 1, y: 2, z: 3, bounds: [0, 0, 0, 0] }))
      .toBe("https://h/tile/3/2/1");
  });
});

describe("surfaces and legend", () => {
  const shell = (mw: number) => ({ iso_mw: mw, x: [0], y: [0], z: [0], i: [0], j: [0], k: [0], color: [1, 0, 0] });

  it("adds the selected mesh when it is not a shell, low Mw first", () => {
    const list = surfaceList(shell(1.75), [shell(2), shell(1.5)], { lon: [-100], lat: [30] });
    expect(list.map(s => s.iso_mw)).toEqual([1.5, 1.75, 2]);
    expect(list[1].lon).toEqual([-100]);
  });

  it("does not repeat a selected level that is already a shell, and skips empty meshes", () => {
    expect(surfaceList(shell(2), [shell(2)], null).length).toBe(1);
    expect(surfaceList({ empty: true, iso_mw: 9 }, null, null)).toEqual([]);
  });

  it("turns server colours into CSS", () => {
    expect(cssColor([1, 0.5, 0])).toBe("rgb(255,128,0)");
    expect(cssColor(undefined)).toBe("rgb(51,102,204)");
  });
});

describe("exportScale", () => {
  it("gives 1200 dpi when the browser can draw it", () => {
    expect(exportScale(300, 200, 1200, 16384)).toBe(12.5);
  });

  it("stays inside the drawing-buffer area and the largest side", () => {
    const f = exportScale(838, 516, 1200, 16384);
    expect(838 * f * 516 * f).toBeLessThanOrEqual(MAX_DRAWING_BUFFER_AREA);
    expect(f).toBeGreaterThan(8);
    expect(exportScale(2000, 100, 1200, 4096)).toBeCloseTo(4096 / 2000, 9);
    expect(exportScale(100000, 100000, 1200, 16384)).toBe(1);
  });
});

describe("3D map layers", () => {
  it("reads layer colours", () => {
    expect(hexRgba("#7a1f1f")).toEqual([122, 31, 31, 255]);
    expect(hexRgba("#143D73", 128)).toEqual([20, 61, 115, 128]);
    expect(hexRgba("red")).toEqual([40, 40, 40, 255]);
  });

  it("sizes events by magnitude", () => {
    expect(eventRadii([])).toEqual([]);
    expect(eventRadii([2, 2])).toEqual([7, 7]);
    expect(eventRadii([1, 2, 3])).toEqual([4, 8.5, 13]);
  });
});
