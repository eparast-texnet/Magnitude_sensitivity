import { describe, expect, it } from "vitest";
import { LAYER_COLORS, cleanLayer, drawnLayers, drawnSignature, nextColor, parseLayerFile, type MapLayer } from "./layer-file";

const fault: MapLayer = { id: "a1", label: "Faults", color: "#7a1f1f", on: true, lines: [[[-102, 31], [-101, 32]]], points: [] };
const wells: MapLayer = { id: "b2", label: "Wells", color: "#143d73", on: false, lines: [], points: [[-102, 31.5]] };

describe("map layers", () => {
  it("reads a saved file back", () => {
    const back = parseLayerFile(JSON.parse(JSON.stringify({ version: 1, layers: [fault, wells] })));
    expect(back).toEqual([fault, wells]);
  });

  it("rejects files that are not layer files", () => {
    expect(() => parseLayerFile({ layers: [] })).toThrow();
    expect(() => parseLayerFile({ version: 2, layers: [] })).toThrow();
    expect(() => parseLayerFile([1, 2])).toThrow();
  });

  it("drops bad entries and repairs colours and ids", () => {
    const layers = parseLayerFile({ version: 1, layers: [
      { label: "", points: [[1, 2]] },
      { label: "No geometry", lines: [[[1, 2]]] },
      { label: "x", color: "red;x:url(y)", id: "<b>", points: [[1, 2], ["a", 3]], lines: [[[0, 0], [1, NaN], [2, 2]]] },
      { label: "dup", id: "same", points: [[1, 2]] },
      { label: "dup2", id: "same", points: [[1, 2]] },
    ] });
    expect(layers.map(l => l.label)).toEqual(["x", "dup", "dup2"]);
    expect(layers[0].color).toBe(LAYER_COLORS[2]);
    expect(layers[0].id).toMatch(/^[a-z0-9]+$/);
    expect(layers[0].points).toEqual([[1, 2]]);
    expect(layers[0].lines).toEqual([[[0, 0], [2, 2]]]);
    expect(layers[1].id).not.toBe(layers[2].id);
    expect(layers[0].on).toBe(true);
  });

  it("sends only ticked layers and notices changes", () => {
    expect(drawnLayers([fault, wells])).toEqual([{ label: "Faults", color: "#7a1f1f", lines: fault.lines, points: [] }]);
    const before = drawnSignature([fault, wells]);
    expect(drawnSignature([fault, { ...wells }])).toBe(before);
    expect(drawnSignature([fault, { ...wells, on: true }])).not.toBe(before);
    expect(drawnSignature([{ ...fault, color: "#000000" }, wells])).not.toBe(before);
  });

  it("gives a new layer an unused colour", () => {
    expect(nextColor([])).toBe(LAYER_COLORS[0]);
    expect(nextColor([fault])).toBe(LAYER_COLORS[1]);
    expect(cleanLayer(null, 0)).toBeNull();
  });
});
