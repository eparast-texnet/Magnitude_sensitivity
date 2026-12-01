// High-dpi PNG export: writes the pHYs chunk (pixels per metre) that tells
// other programs the print resolution of a canvas PNG.

export function crc32(bytes: ArrayLike<number>): number {
  let crc = ~0;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i];
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return ~crc >>> 0;
}

/** The 21-byte pHYs chunk (length, type, 9 data bytes, CRC) for `dpi`. */
export function physChunk(dpi: number): Uint8Array {
  const ppm = Math.round(dpi / 0.0254);
  const data = new Uint8Array(9);
  const dataView = new DataView(data.buffer);
  dataView.setUint32(0, ppm);
  dataView.setUint32(4, ppm);
  data[8] = 1;
  const type = [112, 72, 89, 115];
  const crcInput = new Uint8Array(13);
  crcInput.set(type, 0);
  crcInput.set(data, 4);
  const chunk = new Uint8Array(21);
  const chunkView = new DataView(chunk.buffer);
  chunkView.setUint32(0, 9);
  chunk.set(type, 4);
  chunk.set(data, 8);
  chunkView.setUint32(17, crc32(crcInput));
  return chunk;
}

/** PNG bytes with a pHYs chunk for `dpi` inserted just before the first IDAT chunk. */
export function pngBytesWithDpi(src: Uint8Array, dpi: number): Uint8Array {
  const chunk = physChunk(dpi);
  let offset = 8;
  while (offset + 12 <= src.length) {
    const length = new DataView(src.buffer, src.byteOffset + offset, 4).getUint32(0);
    const kind = String.fromCharCode(src[offset + 4], src[offset + 5], src[offset + 6], src[offset + 7]);
    if (kind === "IDAT") break;
    offset += 12 + length;
  }
  const out = new Uint8Array(src.length + chunk.length);
  out.set(src.subarray(0, offset), 0);
  out.set(chunk, offset);
  out.set(src.subarray(offset), offset + chunk.length);
  return out;
}

export async function pngWithDpi(blob: Blob, dpi: number): Promise<Blob> {
  const src = new Uint8Array(await blob.arrayBuffer());
  const out = pngBytesWithDpi(src, dpi);
  return new Blob([out as Uint8Array<ArrayBuffer>], { type: "image/png" });
}

export function saveBlob(blob: Blob, filename: string): void {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1500);
}

/** Save text as a file download. */
export function downloadText(filename: string, text: string, mime: string): void {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: mime }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
