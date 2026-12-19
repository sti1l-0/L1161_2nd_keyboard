/**
 * JoyMi v2 帧层：构建（MTU-7 分片，flags 倒计数）与组包
 * 帧 = [0xB4][len][flags][0xCC][MessagePack 数据块...]
 */

export const REQ_MAGIC = 0xb4;

export function buildFrames(payload: Uint8Array, mtu: number): Uint8Array[] {
  const maxData = mtu - 7;
  if (maxData <= 0) {
    throw new Error(`MTU too small: ${mtu}`);
  }
  const chunks = Math.max(1, Math.ceil(payload.length / maxData));
  const frames: Uint8Array[] = [];
  for (let i = 0; i < chunks; i++) {
    const chunk = payload.subarray(i * maxData, (i + 1) * maxData);
    let flags = (chunks - i) & 0x7f;
    if (i === 0) flags |= 0x80;
    const frame = new Uint8Array(chunk.length + 4);
    frame[0] = REQ_MAGIC;
    frame[1] = chunk.length + 4;
    frame[2] = flags;
    frame[3] = 0xcc;
    frame.set(chunk, 4);
    frames.push(frame);
  }
  return frames;
}

export class FrameAssembler {
  private chunks: Uint8Array[] = [];

  reset() {
    this.chunks = [];
  }

  feed(data: Uint8Array): Uint8Array[] {
    const out: Uint8Array[] = [];
    let pos = 0;
    while (pos < data.length) {
      const found = FrameAssembler.extractFrame(data, pos);
      if (!found) break;
      const [nextPos, frame] = found;
      pos = nextPos;
      const payload = this.feedFrame(frame);
      if (payload) out.push(payload);
    }
    return out;
  }

  private static extractFrame(data: Uint8Array, start: number): [number, Uint8Array] | null {
    for (let i = start; i <= data.length - 4; i++) {
      if (data[i] === 0xb4 || data[i] === 0xb5) {
        const declared = data[i + 1];
        if (declared >= 4 && declared <= 255 && i + declared <= data.length) {
          return [i + declared, data.subarray(i, i + declared)];
        }
      }
    }
    return null;
  }

  private feedFrame(frame: Uint8Array): Uint8Array | null {
    if (frame.length < 4) return null;
    const declared = frame[1];
    if (declared !== frame.length) return null;
    const flags = frame[2];
    const ftype = frame[3];
    if (ftype !== 0xcc) return null;

    const payload = frame.subarray(4);
    if (flags & 0x80) {
      this.chunks = [];
    }
    this.chunks.push(new Uint8Array(payload));

    if ((flags & 0x7f) === 1) {
      const total = this.chunks.reduce((acc, c) => acc + c.length, 0);
      const merged = new Uint8Array(total);
      let offset = 0;
      for (const c of this.chunks) {
        merged.set(c, offset);
        offset += c.length;
      }
      this.chunks = [];
      return merged;
    }
    return null;
  }
}
