import {
  UUID_AE40,
  UUID_AE41,
  UUID_AE42,
  UUID_BATTERY_LEVEL,
  UUID_BATTERY_SERVICE,
  UUID_DEVICE_INFO_SERVICE,
  UUID_PNP_ID,
} from '../protocol/keycodes';
import type { DeviceMeta, ITransport } from './types';

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

// 轻量 Web Bluetooth 类型声明（避免依赖外部 @types/web-bluetooth）
interface BtCharacteristic extends EventTarget {
  value?: DataView;
  writeValueWithoutResponse?(value: BufferSource): Promise<void>;
  writeValue?(value: BufferSource): Promise<void>;
  readValue(): Promise<DataView>;
  startNotifications(): Promise<BtCharacteristic>;
  stopNotifications(): Promise<BtCharacteristic>;
}

interface BtService {
  getCharacteristic(uuid: string): Promise<BtCharacteristic>;
}

interface BtServer {
  connected: boolean;
  connect(): Promise<BtServer>;
  disconnect(): void;
  getPrimaryService(uuid: string): Promise<BtService>;
}

interface BtDevice extends EventTarget {
  name?: string;
  gatt?: BtServer;
}

interface NavigatorWithBluetooth {
  bluetooth?: {
    requestDevice(options: unknown): Promise<BtDevice>;
  };
}

export function isWebBluetoothSupported(): boolean {
  return typeof navigator !== 'undefined' && 'bluetooth' in navigator;
}

export class WebBluetoothTransport implements ITransport {
  readonly kind = 'ble' as const;
  /** Web Bluetooth 无法直接读取协商后 MTU，保守按 23B (每片 16B) 避免超包丢帧 */
  readonly mtu = 23;

  private device: BtDevice | null = null;
  private server: BtServer | null = null;
  private rxChar: BtCharacteristic | null = null;
  private txChar: BtCharacteristic | null = null;
  private dataHandlers = new Set<(data: Uint8Array) => void>();
  private disconnectHandlers = new Set<() => void>();

  get name(): string {
    return this.device?.name || 'BLE 设备';
  }

  get connected(): boolean {
    return Boolean(this.server?.connected);
  }

  async connect(): Promise<void> {
    const nav = navigator as unknown as NavigatorWithBluetooth;
    if (!nav.bluetooth) {
      throw new Error('当前浏览器不支持 Web Bluetooth（iOS 请使用 Bluefy 或后续自签名 App）');
    }

    const device = await nav.bluetooth.requestDevice({
      acceptAllDevices: true,
      optionalServices: [UUID_AE40, UUID_BATTERY_SERVICE, UUID_DEVICE_INFO_SERVICE],
    });

    this.device = device;
    device.addEventListener('gattserverdisconnected', this.handleDisconnect);

    if (!device.gatt) {
      throw new Error('设备不支持 GATT');
    }
    const server = await device.gatt.connect();
    this.server = server;

    const service = await server.getPrimaryService(UUID_AE40);
    this.rxChar = await service.getCharacteristic(UUID_AE41);
    this.txChar = await service.getCharacteristic(UUID_AE42);

    await this.txChar.startNotifications();
    this.txChar.addEventListener('characteristicvaluechanged', this.handleNotify);
  }

  private handleNotify = (ev: Event) => {
    const target = ev.target as BtCharacteristic;
    if (!target.value) return;
    const bytes = new Uint8Array(
      target.value.buffer,
      target.value.byteOffset,
      target.value.byteLength,
    );
    const copy = new Uint8Array(bytes);
    for (const h of this.dataHandlers) h(copy);
  };

  private handleDisconnect = () => {
    for (const h of this.disconnectHandlers) h();
  };

  async disconnect(): Promise<void> {
    try {
      if (this.txChar) {
        this.txChar.removeEventListener('characteristicvaluechanged', this.handleNotify);
        await this.txChar.stopNotifications().catch(() => {});
      }
      if (this.device) {
        this.device.removeEventListener('gattserverdisconnected', this.handleDisconnect);
      }
      if (this.server?.connected) {
        this.server.disconnect();
      }
    } finally {
      this.server = null;
      this.rxChar = null;
      this.txChar = null;
    }
  }

  async sendFrames(frames: Uint8Array[]): Promise<void> {
    if (!this.rxChar) throw new Error('BLE 未连接');
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      if (this.rxChar.writeValueWithoutResponse) {
        await this.rxChar.writeValueWithoutResponse(f as BufferSource);
      } else if (this.rxChar.writeValue) {
        await this.rxChar.writeValue(f as BufferSource);
      } else {
        throw new Error('写特征不支持写入');
      }
      if (i < frames.length - 1) {
        await sleep(12);
      }
    }
  }

  onData(handler: (data: Uint8Array) => void): () => void {
    this.dataHandlers.add(handler);
    return () => this.dataHandlers.delete(handler);
  }

  onDisconnect(handler: () => void): () => void {
    this.disconnectHandlers.add(handler);
    return () => this.disconnectHandlers.delete(handler);
  }

  async readBattery(): Promise<number | null> {
    if (!this.server?.connected) return null;
    try {
      const svc = await this.server.getPrimaryService(UUID_BATTERY_SERVICE);
      const ch = await svc.getCharacteristic(UUID_BATTERY_LEVEL);
      const dv = await ch.readValue();
      return dv.byteLength > 0 ? dv.getUint8(0) : null;
    } catch {
      return null;
    }
  }

  async readDeviceMeta(): Promise<DeviceMeta> {
    const meta: DeviceMeta = { name: this.name };
    if (!this.server?.connected) return meta;
    try {
      const svc = await this.server.getPrimaryService(UUID_DEVICE_INFO_SERVICE);
      const ch = await svc.getCharacteristic(UUID_PNP_ID);
      const dv = await ch.readValue();
      if (dv.byteLength >= 7) {
        meta.pnpVid = dv.getUint16(1, true);
        meta.pnpPid = dv.getUint16(3, true);
      }
    } catch {
      // ignore if DIS not exposed
    }
    return meta;
  }
}
