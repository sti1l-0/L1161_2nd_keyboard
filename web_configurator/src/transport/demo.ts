import { buildFrames, FrameAssembler } from '../protocol/frame';
import { Ext, pack, unpack } from '../protocol/msgpack';
import type { DeviceMeta, ITransport } from './types';

function createInitialState() {
  return {
    info: { cmd: 'ret_info', mode_name: 'mt_IINE', version: 768 },
    kb: [
      { key: 0, fn: 0, kb: new Ext(0, [0x06, 0x00, 0x01]) },
      { key: 1, fn: 0, kb: new Ext(0, [0x07, 0x00, 0x10]) },
      { key: 16, fn: 0, kb: new Ext(0, [0x52, 0x00, 0x11]) },
      { key: 17, fn: 0, kb: new Ext(0, [0x51, 0x00, 0x12]) },
      { key: 18, fn: 0, kb: new Ext(0, [0x50, 0x00, 0x13]) },
      { key: 19, fn: 0, kb: new Ext(0, [0x4f, 0x00, 0x00]) },
    ],
    cs: [
      { key: 0, cs: 0xcd },
      { key: 1, cs: 0xe2 },
      { key: 16, cs: 0xb6 },
      { key: 17, cs: 0xb5 },
      { key: 18, cs: 0xea },
      { key: 19, cs: 0xe9 },
    ],
    mouse: [
      { key: 0, but: 1, w: 0, x: 0, y: 0 },
      { key: 1, but: 2, w: 0, x: 0, y: 0 },
      { key: 16, but: 0, w: 0, x: 0, y: -2 },
      { key: 17, but: 0, w: 0, x: 0, y: 2 },
      { key: 18, but: 0, w: 0, x: -2, y: 0 },
      { key: 19, but: 0, w: 0, x: 2, y: 0 },
    ],
    mt: [
      { key: 16, mode: 3, times: 6, period: 0, sidx: 0, sidy: 50, x: 2000, y: 2000 },
      { key: 17, mode: 3, times: 6, period: 0, sidx: 0, sidy: -50, x: 2000, y: 2500 },
      { key: 18, mode: 3, times: 5, period: 0, sidx: 80, sidy: 0, x: 1500, y: 2200 },
      { key: 19, mode: 3, times: 5, period: 0, sidx: -80, sidy: -2, x: 2500, y: 2200 },
      { key: 0, mode: 0, times: 0, period: 0, sidx: 0, sidy: 0, x: 3702, y: 1912 },
      { key: 1, mode: 0, times: 0, period: 0, sidx: 0, sidy: 0, x: 350, y: 1936 },
    ],
    screen: [{ ios_ver: 3840, ios_x: 393, ios_y: 852, andr_x: 1200, andr_y: 0 }],
    sleep: [{ discon: 10, con: 15 }],
  };
}

/**
 * 离线模拟器：走真实 0xB4 帧 + MessagePack 编解码，方便无硬件时测试与预览。
 */
export class DemoTransport implements ITransport {
  readonly kind = 'demo' as const;
  readonly name = 'IINE_keyboard (模拟设备)';
  readonly mtu = 64;

  private _connected = false;
  private state = createInitialState();
  private asm = new FrameAssembler();
  private dataHandlers = new Set<(data: Uint8Array) => void>();

  get connected(): boolean {
    return this._connected;
  }

  async connect(): Promise<void> {
    this._connected = true;
  }

  async disconnect(): Promise<void> {
    this._connected = false;
  }

  onData(handler: (data: Uint8Array) => void): () => void {
    this.dataHandlers.add(handler);
    return () => this.dataHandlers.delete(handler);
  }

  async readBattery(): Promise<number | null> {
    return 86;
  }

  async readDeviceMeta(): Promise<DeviceMeta> {
    return { name: this.name };
  }

  async sendFrames(frames: Uint8Array[]): Promise<void> {
    for (const f of frames) {
      const payloads = this.asm.feed(f);
      for (const p of payloads) {
        const msg = unpack(p) as Record<string, unknown>;
        this.handleCommand(msg);
      }
    }
  }

  private emitReply(obj: Record<string, unknown>) {
    const payload = pack(obj);
    const frames = buildFrames(payload, this.mtu);
    setTimeout(() => {
      for (const f of frames) {
        for (const h of this.dataHandlers) h(f);
      }
    }, 30);
  }

  private handleCommand(msg: Record<string, unknown>) {
    const cmd = String(msg.cmd || '');
    if (cmd === 'get_info') {
      this.emitReply(this.state.info);
    } else if (cmd.startsWith('get_')) {
      const sec = cmd.slice(4) as keyof Omit<typeof this.state, 'info'>;
      if (sec in this.state) {
        this.emitReply({ cmd: `ret_${sec}`, map: this.state[sec] });
      }
    } else if (cmd === 'set_restore') {
      this.state = createInitialState();
    } else if (cmd.startsWith('set_')) {
      const sec = cmd.slice(4) as keyof Omit<typeof this.state, 'info'>;
      if (sec in this.state && Array.isArray(msg.map)) {
        (this.state as Record<string, unknown>)[sec] = msg.map;
      }
    }
  }
}
