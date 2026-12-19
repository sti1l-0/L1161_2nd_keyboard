/**
 * MessagePack 编解码器（与 pc_tool/l1161_tool.py 及官方 APK JoyMiManager.java 100% 对齐）
 * 关键点：set_* 命令必须使用定长整数编码 (U8/U16/I8/I16)，否则固件会静默丢弃。
 */

export class Ext {
  readonly type: number;
  readonly data: Uint8Array;

  constructor(type: number, data: Uint8Array | number[]) {
    this.type = type & 0xff;
    this.data = data instanceof Uint8Array ? data : new Uint8Array(data);
  }

  toHex(): string {
    return Array.from(this.data)
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }

  static fromHex(type: number, hex: string): Ext {
    const clean = hex.replace(/\s+/g, '');
    const bytes = new Uint8Array(clean.length / 2);
    for (let i = 0; i < bytes.length; i++) {
      bytes[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
    }
    return new Ext(type, bytes);
  }
}

export type ForceIntCode = 0xcc | 0xcd | 0xce | 0xd0 | 0xd1 | 0xd2;

export class ForceInt {
  readonly code: ForceIntCode;
  readonly value: number;

  constructor(code: ForceIntCode, value: number) {
    this.code = code;
    this.value = Math.trunc(value);
  }
}

export const U8 = (v: number) => new ForceInt(0xcc, v);
export const U16 = (v: number) => new ForceInt(0xcd, v);
export const U32 = (v: number) => new ForceInt(0xce, v);
export const I8 = (v: number) => new ForceInt(0xd0, v);
export const I16 = (v: number) => new ForceInt(0xd1, v);
export const I32 = (v: number) => new ForceInt(0xd2, v);

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder('utf-8');

function pushUintBE(out: number[], v: number, bytes: number) {
  for (let i = bytes - 1; i >= 0; i--) {
    out.push((v >>> (i * 8)) & 0xff);
  }
}

function packInt(out: number[], v: number, forceCode?: ForceIntCode) {
  if (forceCode !== undefined) {
    const n =
      forceCode === 0xcc || forceCode === 0xd0
        ? 1
        : forceCode === 0xcd || forceCode === 0xd1
          ? 2
          : 4;
    out.push(forceCode);
    pushUintBE(out, v, n);
    return;
  }
  if (v >= 0 && v <= 0x7f) {
    out.push(v);
  } else if (v >= 0x80 && v <= 0xff) {
    out.push(0xcc, v);
  } else if (v >= 0x100 && v <= 0xffff) {
    out.push(0xcd, (v >> 8) & 0xff, v & 0xff);
  } else if (v >= 0x10000 && v <= 0xffffffff) {
    out.push(0xce);
    pushUintBE(out, v, 4);
  } else if (v >= -32 && v < 0) {
    out.push(v & 0xff);
  } else if (v >= -128 && v < 0) {
    out.push(0xd0, v & 0xff);
  } else if (v >= -32768 && v < 0) {
    out.push(0xd1, (v >> 8) & 0xff, v & 0xff);
  } else {
    out.push(0xd2);
    pushUintBE(out, v, 4);
  }
}

function packInto(out: number[], obj: unknown) {
  if (obj === null || obj === undefined) {
    out.push(0xc0);
    return;
  }
  if (typeof obj === 'boolean') {
    out.push(obj ? 0xc3 : 0xc2);
    return;
  }
  if (obj instanceof ForceInt) {
    packInt(out, obj.value, obj.code);
    return;
  }
  if (typeof obj === 'number') {
    if (Number.isInteger(obj)) {
      packInt(out, obj);
    } else {
      out.push(0xcb);
      const buf = new ArrayBuffer(8);
      new DataView(buf).setFloat64(0, obj, false);
      out.push(...new Uint8Array(buf));
    }
    return;
  }
  if (obj instanceof Ext) {
    const n = obj.data.length;
    if (n === 1) out.push(0xd4, obj.type);
    else if (n === 2) out.push(0xd5, obj.type);
    else if (n === 4) out.push(0xd6, obj.type);
    else if (n === 8) out.push(0xd7, obj.type);
    else if (n === 16) out.push(0xd8, obj.type);
    else if (n <= 0xff) out.push(0xc7, n, obj.type);
    else {
      out.push(0xc8, (n >> 8) & 0xff, n & 0xff, obj.type);
    }
    for (let i = 0; i < n; i++) out.push(obj.data[i]);
    return;
  }
  if (typeof obj === 'string') {
    const b = textEncoder.encode(obj);
    const n = b.length;
    if (n < 32) out.push(0xa0 | n);
    else if (n <= 0xff) out.push(0xd9, n);
    else out.push(0xda, (n >> 8) & 0xff, n & 0xff);
    for (let i = 0; i < n; i++) out.push(b[i]);
    return;
  }
  if (obj instanceof Uint8Array) {
    const n = obj.length;
    if (n <= 0xff) out.push(0xc4, n);
    else out.push(0xc5, (n >> 8) & 0xff, n & 0xff);
    for (let i = 0; i < n; i++) out.push(obj[i]);
    return;
  }
  if (Array.isArray(obj)) {
    const n = obj.length;
    if (n < 16) out.push(0x90 | n);
    else out.push(0xdc, (n >> 8) & 0xff, n & 0xff);
    for (const item of obj) packInto(out, item);
    return;
  }
  if (typeof obj === 'object') {
    const entries = Object.entries(obj as Record<string, unknown>);
    const n = entries.length;
    if (n < 16) out.push(0x80 | n);
    else out.push(0xde, (n >> 8) & 0xff, n & 0xff);
    for (const [k, v] of entries) {
      packInto(out, k);
      packInto(out, v);
    }
    return;
  }
  throw new TypeError(`Cannot pack type: ${typeof obj}`);
}

export function pack(obj: unknown): Uint8Array {
  const out: number[] = [];
  packInto(out, obj);
  return new Uint8Array(out);
}

class Unpacker {
  private readonly buf: Uint8Array;
  private readonly view: DataView;
  private i = 0;

  constructor(buf: Uint8Array) {
    this.buf = buf;
    this.view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  }

  private take(n: number): Uint8Array {
    if (this.i + n > this.buf.length) {
      throw new Error(`msgpack truncated at ${this.i} (+${n})`);
    }
    const slice = this.buf.subarray(this.i, this.i + n);
    this.i += n;
    return slice;
  }

  private takeU8(): number {
    const v = this.buf[this.i];
    if (this.i >= this.buf.length) throw new Error(`msgpack truncated at ${this.i}`);
    this.i += 1;
    return v;
  }

  private takeU16(): number {
    if (this.i + 2 > this.buf.length) throw new Error(`msgpack truncated at ${this.i}`);
    const v = this.view.getUint16(this.i, false);
    this.i += 2;
    return v;
  }

  private takeU32(): number {
    if (this.i + 4 > this.buf.length) throw new Error(`msgpack truncated at ${this.i}`);
    const v = this.view.getUint32(this.i, false);
    this.i += 4;
    return v;
  }

  unpack(): unknown {
    const c = this.takeU8();
    if (c <= 0x7f) return c;
    if (c >= 0xe0) return c - 0x100;
    if (c >= 0x80 && c <= 0x8f) return this.readMap(c & 0x0f);
    if (c >= 0x90 && c <= 0x9f) return this.readArray(c & 0x0f);
    if (c >= 0xa0 && c <= 0xbf) return textDecoder.decode(this.take(c & 0x1f));
    if (c === 0xc0) return null;
    if (c === 0xc2) return false;
    if (c === 0xc3) return true;
    if (c === 0xc4) return new Uint8Array(this.take(this.takeU8()));
    if (c === 0xc5) return new Uint8Array(this.take(this.takeU16()));
    if (c === 0xc6) return new Uint8Array(this.take(this.takeU32()));
    if (c === 0xc7 || c === 0xc8 || c === 0xc9) {
      const n = c === 0xc7 ? this.takeU8() : c === 0xc8 ? this.takeU16() : this.takeU32();
      const t = this.takeU8();
      return new Ext(t, new Uint8Array(this.take(n)));
    }
    if (c === 0xca) {
      const v = this.view.getFloat32(this.i, false);
      this.i += 4;
      return v;
    }
    if (c === 0xcb) {
      const v = this.view.getFloat64(this.i, false);
      this.i += 8;
      return v;
    }
    if (c === 0xcc) return this.takeU8();
    if (c === 0xcd) return this.takeU16();
    if (c === 0xce) return this.takeU32();
    if (c === 0xcf) {
      const hi = this.takeU32();
      const lo = this.takeU32();
      return hi * 0x100000000 + lo;
    }
    if (c === 0xd0) {
      const v = this.takeU8();
      return v >= 0x80 ? v - 0x100 : v;
    }
    if (c === 0xd1) {
      const v = this.view.getInt16(this.i, false);
      this.i += 2;
      return v;
    }
    if (c === 0xd2) {
      const v = this.view.getInt32(this.i, false);
      this.i += 4;
      return v;
    }
    if (c === 0xd3) {
      const hi = this.view.getInt32(this.i, false);
      const lo = this.view.getUint32(this.i + 4, false);
      this.i += 8;
      return hi * 0x100000000 + lo;
    }
    if (c >= 0xd4 && c <= 0xd8) {
      const n = 1 << (c - 0xd4);
      const t = this.takeU8();
      return new Ext(t, new Uint8Array(this.take(n)));
    }
    if (c === 0xd9) return textDecoder.decode(this.take(this.takeU8()));
    if (c === 0xda) return textDecoder.decode(this.take(this.takeU16()));
    if (c === 0xdb) return textDecoder.decode(this.take(this.takeU32()));
    if (c === 0xdc) return this.readArray(this.takeU16());
    if (c === 0xdd) return this.readArray(this.takeU32());
    if (c === 0xde) return this.readMap(this.takeU16());
    if (c === 0xdf) return this.readMap(this.takeU32());
    throw new Error(`Unknown msgpack byte 0x${c.toString(16).padStart(2, '0')}`);
  }

  private readArray(n: number): unknown[] {
    const arr: unknown[] = [];
    for (let i = 0; i < n; i++) arr.push(this.unpack());
    return arr;
  }

  private readMap(n: number): Record<string, unknown> {
    const obj: Record<string, unknown> = {};
    for (let i = 0; i < n; i++) {
      const k = String(this.unpack());
      obj[k] = this.unpack();
    }
    return obj;
  }
}

export function unpack(buf: Uint8Array): unknown {
  return new Unpacker(buf).unpack();
}
