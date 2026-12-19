import { describe, expect, it } from 'vitest';
import { L1161Client } from '../client';
import { buildFrames, FrameAssembler } from '../frame';
import { Ext, I8, I16, pack, U8, U16, unpack } from '../msgpack';
import { DemoTransport } from '../../transport/demo';

describe('MsgPack fixed-width codec', () => {
  it('encodes U8/U16/I8/I16 with fixed-width prefixes required by firmware', () => {
    expect(Array.from(pack(U8(0)))).toEqual([0xcc, 0x00]);
    expect(Array.from(pack(U16(1)))).toEqual([0xcd, 0x00, 0x01]);
    expect(Array.from(pack(I8(-2)))).toEqual([0xd0, 0xfe]);
    expect(Array.from(pack(I16(-2)))).toEqual([0xd1, 0xff, 0xfe]);
  });

  it('encodes Ext(0, 3 bytes) as 0xC7 03 00 ...', () => {
    const encoded = pack(new Ext(0, [0x4e, 0x00, 0x01]));
    expect(Array.from(encoded)).toEqual([0xc7, 0x03, 0x00, 0x4e, 0x00, 0x01]);
    const decoded = unpack(encoded) as Ext;
    expect(decoded).toBeInstanceOf(Ext);
    expect(decoded.type).toBe(0);
    expect(Array.from(decoded.data)).toEqual([0x4e, 0x00, 0x01]);
  });
});

describe('Frame builder & assembler', () => {
  it('splits and reassembles multi-frame payloads at MTU=23', () => {
    const payload = pack({ cmd: 'get_info', key: 'all', extra: '0123456789abcdef0123456789' });
    const frames = buildFrames(payload, 23);
    expect(frames.length).toBeGreaterThan(1);
    expect(frames[0][0]).toBe(0xb4);
    expect(frames[0][2] & 0x80).toBe(0x80);
    expect(frames[frames.length - 1][2] & 0x7f).toBe(1);

    const asm = new FrameAssembler();
    let result: Uint8Array | null = null;
    for (const f of frames) {
      const out = asm.feed(f);
      if (out.length) result = out[0];
    }
    expect(result).not.toBeNull();
    expect(unpack(result!)).toEqual({
      cmd: 'get_info',
      key: 'all',
      extra: '0123456789abcdef0123456789',
    });
  });
});

describe('L1161Client + DemoTransport', () => {
  it('reads all sections and writes kb with readback verification', async () => {
    const transport = new DemoTransport();
    await transport.connect();
    const client = new L1161Client(transport);

    const all = await client.getAll();
    expect(all.kb.length).toBeGreaterThan(0);
    expect(all.screen.length).toBe(1);

    const updatedKb = all.kb.map((item) =>
      item.key === 0 ? { ...item, kb: [0x4e, 0x00, item.kb[2]] as [number, number, number] } : item,
    );
    await client.setSection('kb', updatedKb);

    const readBack = (await client.getSection('kb')) as typeof all.kb;
    const key0 = readBack.find((k) => k.key === 0);
    expect(key0?.kb[0]).toBe(0x4e);
    expect(key0?.kb[2]).toBe(all.kb.find((k) => k.key === 0)?.kb[2]);

    client.dispose();
    await transport.disconnect();
  });
});
