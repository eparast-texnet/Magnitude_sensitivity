import { describe, expect, it } from "vitest";
import {
  M_LAT, aoiBounds, bestScenarioIndex, cloneScenarios, focusKey, focusMetres, focusRing, hot, insideGeo,
  layoutBetter, localWeight, mLon, mwColor, niceKm, planScaleBar, pointInFocus, previewGeo, projectSlug,
  ratioText, rectRing, stationName, thinnedAxes,
} from "./logic";

describe("layoutBetter", () => {
  it("prefers a lower maximum beyond the 1e-4 tolerance", () => {
    expect(layoutBetter({ maximum: 1.0, median: 0.9 }, { maximum: 1.001, median: 0.1 })).toBe(true);
    expect(layoutBetter({ maximum: 1.001, median: 0.1 }, { maximum: 1.0, median: 0.9 })).toBe(false);
  });
  it("treats maxima within 1e-4 as tied and then compares the median", () => {
    expect(layoutBetter({ maximum: 1.00005, median: 0.5 }, { maximum: 1.0, median: 0.6 })).toBe(true);
    expect(layoutBetter({ maximum: 0.99995, median: 0.6 }, { maximum: 1.0, median: 0.5 })).toBe(false);
  });
  it("needs the median to be lower by more than 1e-4 on a tie", () => {
    expect(layoutBetter({ maximum: 1.0, median: 0.49995 }, { maximum: 1.0, median: 0.5 })).toBe(false);
    expect(layoutBetter({ maximum: 1.0, median: 0.4998 }, { maximum: 1.0, median: 0.5 })).toBe(true);
    expect(layoutBetter({ maximum: 1.0, median: 0.5 }, { maximum: 1.0, median: 0.5 })).toBe(false);
  });
  it("never accepts a candidate without a finite maximum", () => {
    expect(layoutBetter(null, { maximum: 1, median: 1 })).toBe(false);
    expect(layoutBetter({ maximum: null, median: 0 }, { maximum: 1, median: 1 })).toBe(false);
    expect(layoutBetter({ maximum: NaN, median: 0 }, { maximum: 1, median: 1 })).toBe(false);
    expect(layoutBetter({ maximum: Infinity, median: 0 }, null)).toBe(false);
  });
  it("accepts any finite candidate over a missing current layout", () => {
    expect(layoutBetter({ maximum: 5, median: 5 }, null)).toBe(true);
    expect(layoutBetter({ maximum: 5, median: 5 }, { maximum: null, median: null })).toBe(true);
  });
});

describe("bestScenarioIndex", () => {
  it("returns 0 for an empty or missing list", () => {
    expect(bestScenarioIndex([])).toBe(0);
    expect(bestScenarioIndex(null)).toBe(0);
  });
  it("picks the lowest maximum, then the lowest median", () => {
    expect(bestScenarioIndex([
      { maximum: 1.2, median: 0.5 }, { maximum: 1.0, median: 0.7 }, { maximum: 1.0, median: 0.6 }, { maximum: 1.1, median: 0.1 },
    ])).toBe(2);
  });
  it("keeps the earlier scenario on an exact tie", () => {
    expect(bestScenarioIndex([{ maximum: 1, median: 0.5 }, { maximum: 1, median: 0.5 }])).toBe(0);
  });
  it("skips scenarios with no numbers", () => {
    expect(bestScenarioIndex([
      { maximum: null, median: null }, { maximum: 2, median: 1 }, { maximum: null, median: null, empty: true },
    ])).toBe(1);
  });
});

describe("pointInFocus", () => {
  const circle = { x: 100, y: 200, rx: 50, ry: 50, rotation: 0 };
  it("includes the edge of a circle", () => {
    expect(pointInFocus(100, 200, circle)).toBe(true);
    expect(pointInFocus(150, 200, circle)).toBe(true);
    expect(pointInFocus(150.001, 200, circle)).toBe(false);
  });
  it("rotates an ellipse counter-clockwise from east", () => {
    const ellipse = { x: 0, y: 0, rx: 100, ry: 10, rotation: 90 };
    expect(pointInFocus(0, 90, ellipse)).toBe(true);
    expect(pointInFocus(90, 0, ellipse)).toBe(false);
    const tilted = { x: 0, y: 0, rx: 100, ry: 10, rotation: 45 };
    expect(pointInFocus(60, 60, tilted)).toBe(true);
    expect(pointInFocus(60, -60, tilted)).toBe(false);
  });
});

describe("focus geometry", () => {
  const circle = { center: [-100, 31], shape: "circle", radius: 20000, rx: 30000, ry: 15000, rotation: 30 };
  it("returns nothing without a center or with a non-positive radius", () => {
    expect(focusRing(null, "xy")).toEqual([]);
    expect(focusRing({ ...circle, radius: 0 }, "xy")).toEqual([]);
    expect(focusMetres(null, "xy", null)).toBeNull();
    expect(focusMetres({ ...circle, radius: -1 }, "xy", null)).toBeNull();
  });
  it("builds a 72-point ring in metres for X–Y mode", () => {
    const ring = focusRing({ ...circle, center: [1000, 2000] }, "xy");
    expect(ring).toHaveLength(72);
    expect(ring[0][0]).toBeCloseTo(21000, 9);
    expect(ring[0][1]).toBeCloseTo(2000, 9);
    expect(ring[18][0]).toBeCloseTo(1000, 6);
    expect(ring[18][1]).toBeCloseTo(22000, 6);
  });
  it("converts metres to degrees at the center latitude in map mode", () => {
    const ring = focusRing(circle, "map");
    expect(ring[0][0]).toBeCloseTo(-100 + 20000 / mLon(31), 12);
    expect(ring[18][1]).toBeCloseTo(31 + 20000 / M_LAT, 12);
  });
  it("ignores the rotation of a circle and keeps it for an ellipse", () => {
    expect(focusMetres({ ...circle, center: [5, 6] }, "xy", null)).toEqual({ x: 5, y: 6, rx: 20000, ry: 20000, rotation: 0 });
    expect(focusMetres({ ...circle, center: [5, 6], shape: "ellipse" }, "xy", null))
      .toEqual({ x: 5, y: 6, rx: 30000, ry: 15000, rotation: 30 });
  });
  it("measures a map focus from the south-west corner of the design box", () => {
    const box = { west: -101, east: -99, south: 30, north: 32 };
    const spec = focusMetres(circle, "map", box);
    expect(spec).not.toBeNull();
    expect(spec!.x).toBeCloseTo(1 * mLon(31), 6);
    expect(spec!.y).toBeCloseTo(1 * M_LAT, 6);
  });
  it("keys a focus to one decimal", () => {
    expect(focusKey(null)).toBe("");
    expect(focusKey({ x: 1.04, y: 2, rx: 3, ry: 4, rotation: 5 })).toBe("1.0,2.0,3.0,4.0,5.0");
  });
});

describe("weight preview fields", () => {
  it("localWeight samples cell centres of a 90 × 90 grid", () => {
    const box = { xmin: 0, xmax: 90000, ymin: 0, ymax: 90000 };
    const field = localWeight(box, [{ x: 500, y: 500, sigma: 15000, amplitude: 3 }]);
    expect(field).toHaveLength(90);
    expect(field[0]).toHaveLength(90);
    expect(field[0][0]).toBe(3);
    const dx = 1000, dy = 2000;
    expect(field[2][1]).toBe(3 * Math.exp(-(dx * dx + dy * dy) / (2 * 15000 * 15000)));
  });
  it("localWeight adds the weights", () => {
    const box = { xmin: 0, xmax: 90000, ymin: 0, ymax: 90000 };
    const a = localWeight(box, [{ x: 500, y: 500, sigma: 10000, amplitude: 1 }]);
    const b = localWeight(box, [{ x: 40500, y: 500, sigma: 20000, amplitude: 2 }]);
    const both = localWeight(box, [
      { x: 500, y: 500, sigma: 10000, amplitude: 1 }, { x: 40500, y: 500, sigma: 20000, amplitude: 2 },
    ]);
    expect(both[7][11]).toBe(a[7][11] + b[7][11]);
  });
  it("is all zero with no weights", () => {
    const field = localWeight({ xmin: 0, xmax: 1, ymin: 0, ymax: 1 }, []);
    expect(field.every(row => row.every(v => v === 0))).toBe(true);
  });
  it("previewGeo uses metres from the south-west corner at the mid latitude", () => {
    const box = { west: -102, east: -100, south: 31, north: 33 };
    const w = { lon: -101, lat: 32, sigma: 50000, amplitude: 2 };
    const field = previewGeo(box, [w]);
    const mx = mLon(32);
    const lat = 31 + 0.5 / 90 * 2;
    const lon = -102 + 0.5 / 90 * 2;
    const dx = (lon - box.west) * mx - (w.lon - box.west) * mx;
    const dy = (lat - box.south) * M_LAT - (w.lat - box.south) * M_LAT;
    expect(field[0][0]).toBe(2 * Math.exp(-(dx * dx + dy * dy) / (2 * 50000 * 50000)));
    expect(field[44][44]).toBeGreaterThan(1.99);
  });
});

describe("colour ramps", () => {
  it("mwColor matches the fixed anchor colours and clamps", () => {
    expect(mwColor(0)).toEqual([30, 70, 250]);
    expect(mwColor(0.25)).toEqual([120, 155, 145]);
    expect(mwColor(0.5)).toEqual([210, 240, 40]);
    expect(mwColor(1)).toEqual([255, 0, 0]);
    expect(mwColor(-3)).toEqual(mwColor(0));
    expect(mwColor(7)).toEqual(mwColor(1));
  });
  it("hot runs black, red, yellow, white", () => {
    expect(hot(0)).toEqual([0, 0, 0]);
    expect(hot(0.36)).toEqual([255, 0, 0]);
    expect(hot(0.72)).toEqual([255, 255, 0]);
    expect(hot(1)).toEqual([255, 255, 255]);
    expect(hot(0.18)).toEqual([128, 0, 0]);
  });
});

describe("small helpers", () => {
  it("names fixed and proposed stations", () => {
    expect(stationName(0, 2)).toBe("F01");
    expect(stationName(1, 2)).toBe("F02");
    expect(stationName(2, 2)).toBe("S01");
    expect(stationName(11, 0)).toBe("S12");
  });
  it("formats the Median / Max ratio", () => {
    expect(ratioText(null)).toBe("—");
    expect(ratioText({ ratio: null })).toBe("—");
    expect(ratioText({ ratio: 0.6149 })).toBe("0.61");
  });
  it("clones scenarios one level deep", () => {
    const list = [{ median: 1, maximum: 2 }];
    const copy = cloneScenarios(list);
    expect(copy).toEqual(list);
    expect(copy[0]).not.toBe(list[0]);
    expect(cloneScenarios(null)).toEqual([]);
  });
  it("orders rectangle corners from the south-west, counter-clockwise", () => {
    expect(rectRing([5, 9], [1, 2])).toEqual([[1, 2], [5, 2], [5, 9], [1, 9]]);
  });
  it("tests a point against a longitude/latitude box, edges included", () => {
    const box = { west: -1, east: 1, south: -2, north: 2 };
    expect(insideGeo(1, 2, box)).toBe(true);
    expect(insideGeo(1.0001, 0, box)).toBe(false);
  });
  it("picks scale-bar lengths", () => {
    expect(niceKm(100)).toBe(20);
    expect(niceKm(45)).toBe(10);
    expect(niceKm(7)).toBe(1);
    expect(niceKm(9)).toBe(2);
    expect(planScaleBar(1000 / 6)).toEqual({ barKm: 20, barPx: 120, label: "20 km" });
    expect(planScaleBar(1).label).toBe("0.20 km");
  });
  it("thins axes with the 8000-cell stride rule", () => {
    const x = Array.from({ length: 200 }, (_, i) => i);
    const y = Array.from({ length: 100 }, (_, i) => i * 10);
    const axes = thinnedAxes(x, y, 100, 50);
    expect(axes.x.slice(0, 3)).toEqual([0, 2, 4]);
    expect(axes.x).toHaveLength(100);
    expect(axes.y).toHaveLength(50);
    expect(thinnedAxes([0, 1, 2], [0, 1], 3, 2)).toEqual({ x: [0, 1, 2], y: [0, 1] });
  });
  it("pads the outline box by 2 % with a floor", () => {
    expect(aoiBounds([[[0, 0], [10000, 0], [10000, 2000]]], "xy"))
      .toEqual({ xmin: 0, xmax: 10000, ymin: 0, ymax: 2000, padX: 200, padY: 100 });
    const geo = aoiBounds([[[-101, 31], [-100, 32]]], "map");
    expect(geo.padX).toBeCloseTo(0.02, 12);
    expect(aoiBounds([[[-101, 31], [-100.9, 31.1]]], "map").padX).toBe(0.01);
  });
  it("makes a file-name stem from the project name", () => {
    expect(projectSlug("")).toBe("array_design");
    expect(projectSlug("  Permian test #2  ")).toBe("Permian_test_2");
    expect(projectSlug("***")).toBe("array_design");
  });
});
