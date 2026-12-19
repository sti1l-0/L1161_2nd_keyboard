import { Capacitor } from '@capacitor/core';
import { BleClient } from '@capacitor-community/bluetooth-le';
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

export function isCapacitorNative(): boolean {
  return Capacitor.isNativePlatform();
}

/**
 * 原生 BLE 传输层（iOS CoreBluetooth / Android BluetoothGatt）：
 * 优先调用 getConnectedDevices([UUID_AE40]) 直接获取系统已连接的翻页笔，
 * 无需在系统设置中断开蓝牙；若未连接则弹出原生设备选择器扫描连接。
 */
export class CapacitorBleTransport implements ITransport {
  readonly kind = 'ble' as const;
  readonly mtu = 23;

  private deviceId: string | null = null;
  private deviceName = 'L1161 BLE';
  private _connected = false;
  private dataHandlers = new Set<(data: Uint8Array) => void>();
  private disconnectHandlers = new Set<() => void>();

  get name(): string {
    return this.deviceName;
  }

  get connected(): boolean {
    return this._connected;
  }

  async connect(): Promise<void> {
    await BleClient.initialize({ androidNeverForLocation: true });

    // 1. 优先尝试直接拿系统已连接的设备（无需断开系统蓝牙！）
    let device: { deviceId: string; name?: string } | null = null;
    try {
      const connected = await BleClient.getConnectedDevices([UUID_AE40]);
      if (connected.length > 0) {
        device = connected[0];
      }
    } catch {
      // ignore and fall back to requestDevice
    }

    // 2. 如果系统里还没连上，弹出原生扫描选择框
    if (!device) {
      device = await BleClient.requestDevice({
        optionalServices: [UUID_AE40, UUID_BATTERY_SERVICE, UUID_DEVICE_INFO_SERVICE],
      });
    }

    this.deviceId = device.deviceId;
    this.deviceName = device.name || device.deviceId;

    await BleClient.connect(this.deviceId, () => {
      this._connected = false;
      for (const h of this.disconnectHandlers) h();
    });
    this._connected = true;

    await BleClient.startNotifications(this.deviceId, UUID_AE40, UUID_AE42, (value) => {
      const bytes = new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
      const copy = new Uint8Array(bytes);
      for (const h of this.dataHandlers) h(copy);
    });
  }

  async disconnect(): Promise<void> {
    if (!this.deviceId) return;
    const id = this.deviceId;
    this.deviceId = null;
    this._connected = false;
    try {
      await BleClient.stopNotifications(id, UUID_AE40, UUID_AE42).catch(() => {});
      await BleClient.disconnect(id).catch(() => {});
    } catch {
      // ignore
    }
  }

  async sendFrames(frames: Uint8Array[]): Promise<void> {
    if (!this.deviceId || !this._connected) throw new Error('BLE 未连接');
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      const dv = new DataView(f.buffer, f.byteOffset, f.byteLength);
      await BleClient.writeWithoutResponse(this.deviceId, UUID_AE40, UUID_AE41, dv);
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
    if (!this.deviceId || !this._connected) return null;
    try {
      const dv = await BleClient.read(this.deviceId, UUID_BATTERY_SERVICE, UUID_BATTERY_LEVEL);
      return dv.byteLength > 0 ? dv.getUint8(0) : null;
    } catch {
      return null;
    }
  }

  async readDeviceMeta(): Promise<DeviceMeta> {
    const meta: DeviceMeta = { name: this.deviceName };
    if (!this.deviceId || !this._connected) return meta;
    try {
      const dv = await BleClient.read(this.deviceId, UUID_DEVICE_INFO_SERVICE, UUID_PNP_ID);
      if (dv.byteLength >= 7) {
        meta.pnpVid = dv.getUint16(1, true);
        meta.pnpPid = dv.getUint16(3, true);
      }
    } catch {
      // ignore
    }
    return meta;
  }
}
