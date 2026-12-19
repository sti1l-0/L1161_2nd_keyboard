export type TransportKind = 'usb' | 'ble' | 'demo';

export interface DeviceMeta {
  name: string;
  pnpVid?: number;
  pnpPid?: number;
}

/**
 * 统一传输层接口：
 * - WebHidTransport (桌面 USB)
 * - WebBluetoothTransport (桌面 / Android / iOS Bluefy)
 * - 未来 CapacitorBleTransport (iOS 自签名原生 App CoreBluetooth)
 * - DemoTransport (离线模拟)
 */
export interface ITransport {
  readonly kind: TransportKind;
  readonly name: string;
  readonly mtu: number;
  readonly connected: boolean;

  connect(): Promise<void>;
  disconnect(): Promise<void>;
  sendFrames(frames: Uint8Array[]): Promise<void>;
  onData(handler: (data: Uint8Array) => void): () => void;
  onDisconnect?(handler: () => void): () => void;
  readBattery?(): Promise<number | null>;
  readDeviceMeta?(): Promise<DeviceMeta>;
}
