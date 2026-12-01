import { describe, expect, it } from "vitest";
import { crc32, physChunk, pngBytesWithDpi, pngWithDpi } from "./png-export";

const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];

function chunk(type: string, data: number[]): number[] {
  const typeBytes = [...type].map(ch => ch.charCodeAt(0));
  const crc = crc32([...typeBytes, ...data]);
  const length = data.length;
  return [
    (length >>> 24) & 255, (length >>> 16) & 255, (length >>> 8) & 255, length & 255,
    ...typeBytes, ...data,
    (crc >>> 24) & 255, (crc >>> 16) & 255, (crc >>> 8) & 255, crc & 255,
  ];
}

/** A structurally valid PNG (chunk layout only; the image data is not real). */
function fakePng(): Uint8Array {
  return new Uint8Array([
    ...SIGNATURE,
    ...chunk("IHDR", [0, 0, 0, 1, 0, 0, 0, 1, 8, 6, 0, 0, 0]),
    ...chunk("sRGB", [0]),
    ...chunk("IDAT", [1, 2, 3, 4, 5]),
    ...chunk("IDAT", [6, 7]),
    ...chunk("IEND", []),
  ]);
}

function listChunks(png: Uint8Array): { type: string; offset: number; length: number }[] {
  const out = [];
  let offset = 8;
  while (offset + 12 <= png.length) {
    const length = new DataView(png.buffer, png.byteOffset + offset, 4).getUint32(0);
    const type = String.fromCharCode(...png.subarray(offset + 4, offset + 8));
    out.push({ type, offset, length });
    offset += 12 + length;
  }
  return out;
}

describe("crc32", () => {
  it("matches the standard check values", () => {
    expect(crc32(new TextEncoder().encode("123456789"))).toBe(0xcbf43926);
    expect(crc32(new TextEncoder().encode("IEND"))).toBe(0xae426082);
    expect(crc32([])).toBe(0);
  });
});

describe("physChunk", () => {
  it("writes 1200 dpi as 47244 pixels per metre", () => {
    const bytes = physChunk(1200);
    const view = new DataView(bytes.buffer);
    expect(bytes).toHaveLength(21);
    expect(view.getUint32(0)).toBe(9);
    expect(String.fromCharCode(...bytes.subarray(4, 8))).toBe("pHYs");
    expect(view.getUint32(8)).toBe(47244);
    expect(view.getUint32(12)).toBe(47244);
    expect(bytes[16]).toBe(1);
    expect(view.getUint32(17)).toBe(crc32(bytes.subarray(4, 17)));
  });
  it("rounds other resolutions", () => {
    expect(new DataView(physChunk(96).buffer).getUint32(8)).toBe(3780);
    expect(new DataView(physChunk(300).buffer).getUint32(8)).toBe(11811);
    expect(new DataView(physChunk(409).buffer).getUint32(8)).toBe(Math.round(409 / 0.0254));
  });
  it("is the known byte sequence for 72 dpi", () => {
    // 72 dpi = 2835 px/m: the pHYs chunk many image programs write.
    expect([...physChunk(72)]).toEqual([
      0, 0, 0, 9, 112, 72, 89, 115, 0, 0, 0x0b, 0x13, 0, 0, 0x0b, 0x13, 1, 0x00, 0x9a, 0x9c, 0x18,
    ]);
  });
});

describe("pngBytesWithDpi", () => {
  it("inserts one pHYs chunk just before the first IDAT and keeps every other byte", () => {
    const src = fakePng();
    const out = pngBytesWithDpi(src, 1200);
    expect(out).toHaveLength(src.length + 21);
    expect(listChunks(out).map(c => c.type)).toEqual(["IHDR", "sRGB", "pHYs", "IDAT", "IDAT", "IEND"]);
    const at = listChunks(src).find(c => c.type === "IDAT")!.offset;
    expect([...out.subarray(0, at)]).toEqual([...src.subarray(0, at)]);
    expect([...out.subarray(at, at + 21)]).toEqual([...physChunk(1200)]);
    expect([...out.subarray(at + 21)]).toEqual([...src.subarray(at)]);
  });
  it("works on a view that does not start at the beginning of its buffer", () => {
    const src = fakePng();
    const padded = new Uint8Array(src.length + 5);
    padded.set(src, 5);
    const out = pngBytesWithDpi(padded.subarray(5), 300);
    expect(listChunks(out).map(c => c.type)).toEqual(["IHDR", "sRGB", "pHYs", "IDAT", "IDAT", "IEND"]);
  });
  it("appends the chunk when there is no IDAT (original behaviour)", () => {
    const src = new Uint8Array([...SIGNATURE, ...chunk("IHDR", [0, 0, 0, 1, 0, 0, 0, 1, 8, 6, 0, 0, 0])]);
    const out = pngBytesWithDpi(src, 1200);
    expect([...out.subarray(src.length)]).toEqual([...physChunk(1200)]);
  });
});

describe("pngWithDpi", () => {
  it("returns an image/png blob with the chunk added", async () => {
    const src = fakePng();
    const blob = await pngWithDpi(new Blob([src as Uint8Array<ArrayBuffer>], { type: "image/png" }), 1200);
    expect(blob.type).toBe("image/png");
    const out = new Uint8Array(await blob.arrayBuffer());
    expect([...out]).toEqual([...pngBytesWithDpi(src, 1200)]);
  });
});
