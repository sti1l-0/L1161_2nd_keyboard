import { buildFrames, FrameAssembler } from './frame';
import { Ext, I8, I16, pack, U8, U16, unpack } from './msgpack';
import type {
  ConfigSection,
  CsEntry,
  DeviceConfig,
  DeviceInfo,
  KbEntry,
  MouseEntry,
  MtEntry,
  ScreenEntry,
  SleepEntry,
} from './types';
import type { ITransport } from '../transport/types';

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

function encodeTypedEntries(section: ConfigSection, entries: unknown[]): Record<string, unknown>[] {
  switch (section) {
    case 'kb':
      return (entries as KbEntry[]).map((e) => ({
        key: U8(e.key),
        fn: U8(e.fn),
        kb: new Ext(0, [e.kb[0] & 0xff, e.kb[1] & 0xff, e.kb[2] & 0xff]),
      }));
    case 'cs':
      return (entries as CsEntry[]).map((e) => ({
        key: U16(e.key),
        cs: U16(e.cs),
      }));
    case 'mouse':
      return (entries as MouseEntry[]).map((e) => ({
        key: U8(e.key),
        but: U8(e.but),
        w: I16(e.w),
        x: I16(e.x),
        y: I16(e.y),
      }));
    case 'mt':
      return (entries as MtEntry[]).map((e) => ({
        key: U8(e.key),
        mode: U8(e.mode),
        times: U8(e.times),
        period: U8(e.period),
        sidx: I8(e.sidx),
        sidy: I8(e.sidy),
        x: U16(e.x),
        y: U16(e.y),
      }));
    case 'screen':
      return (entries as ScreenEntry[]).map((e) => ({
        ios_ver: U16(e.ios_ver),
        ios_x: I16(e.ios_x),
        ios_y: I16(e.ios_y),
        andr_x: I16(e.andr_x),
        andr_y: I16(e.andr_y),
      }));
    case 'sleep':
      return (entries as SleepEntry[]).map((e) => ({
        discon: U8(e.discon),
        con: U8(e.con),
      }));
  }
}

function extractList(resp: Record<string, unknown>): Record<string, unknown>[] {
  const m = resp.map;
  if (Array.isArray(m)) return m as Record<string, unknown>[];
  if (m && typeof m === 'object' && Array.isArray((m as Record<string, unknown>).map)) {
    return (m as Record<string, unknown>).map as Record<string, unknown>[];
  }
  return [];
}

function parseKbList(raw: Record<string, unknown>[]): KbEntry[] {
  return raw.map((r) => {
    const ext = r.kb;
    let bytes: [number, number, number] = [0, 0, 0];
    if (ext instanceof Ext && ext.data.length >= 3) {
      bytes = [ext.data[0], ext.data[1], ext.data[2]];
    } else if (Array.isArray(ext) && ext.length >= 3) {
      bytes = [Number(ext[0]) || 0, Number(ext[1]) || 0, Number(ext[2]) || 0];
    }
    return {
      key: Number(r.key) || 0,
      fn: Number(r.fn) || 0,
      kb: bytes,
    };
  });
}

export class L1161Client {
  readonly transport: ITransport;
  private asm = new FrameAssembler();
  private unsubData: (() => void) | null = null;
  private pendingResolve: ((payload: Uint8Array) => void) | null = null;

  constructor(transport: ITransport) {
    this.transport = transport;
    this.unsubData = transport.onData((data) => {
      const payloads = this.asm.feed(data);
      for (const p of payloads) {
        if (this.pendingResolve) {
          const resolve = this.pendingResolve;
          this.pendingResolve = null;
          resolve(p);
        }
      }
    });
  }

  dispose() {
    this.unsubData?.();
    this.unsubData = null;
    this.pendingResolve = null;
  }

  async request(
    cmd: string,
    params?: Record<string, unknown>,
    options: { timeoutMs?: number; expectResponse?: boolean } = {},
  ): Promise<Record<string, unknown> | null> {
    const { timeoutMs = 5000, expectResponse = true } = options;
    const msg: Record<string, unknown> = { cmd, ...(params || {}) };
    const payload = pack(msg);
    const frames = buildFrames(payload, this.transport.mtu);

    this.asm.reset();

    if (!expectResponse) {
      await this.transport.sendFrames(frames);
      await sleep(300);
      return null;
    }

    const waitPromise = new Promise<Uint8Array>((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pendingResolve) {
          this.pendingResolve = null;
          reject(new Error(`等待 ${cmd} 响应超时 (${timeoutMs}ms)`));
        }
      }, timeoutMs);

      this.pendingResolve = (p) => {
        clearTimeout(timer);
        resolve(p);
      };
    });

    await this.transport.sendFrames(frames);
    const rxPayload = await waitPromise;
    const decoded = unpack(rxPayload);
    if (!decoded || typeof decoded !== 'object' || Array.isArray(decoded)) {
      throw new Error('设备返回的 MsgPack 不是 map');
    }
    return decoded as Record<string, unknown>;
  }

  async getInfo(): Promise<DeviceInfo> {
    const resp = await this.request('get_info', { key: 'all' });
    return (resp || {}) as DeviceInfo;
  }

  async getSection(section: ConfigSection): Promise<unknown[]> {
    const resp = await this.request(`get_${section}`, { key: 'all' });
    const list = extractList(resp || {});
    if (section === 'kb') return parseKbList(list);
    return list;
  }

  async getAll(): Promise<DeviceConfig> {
    const info = await this.getInfo();
    const kb = (await this.getSection('kb')) as KbEntry[];
    const cs = (await this.getSection('cs')) as CsEntry[];
    const mouse = (await this.getSection('mouse')) as MouseEntry[];
    const mt = (await this.getSection('mt')) as MtEntry[];
    const screen = (await this.getSection('screen')) as ScreenEntry[];
    const sleepCfg = (await this.getSection('sleep')) as SleepEntry[];
    return { info, kb, cs, mouse, mt, screen, sleep: sleepCfg };
  }

  async setSection(section: ConfigSection, entries: unknown[]): Promise<void> {
    const typed = encodeTypedEntries(section, entries);
    await this.request(`set_${section}`, { map: typed }, { expectResponse: false });
  }

  async restoreFactory(): Promise<void> {
    await this.request('set_restore', undefined, { expectResponse: false });
  }
}
