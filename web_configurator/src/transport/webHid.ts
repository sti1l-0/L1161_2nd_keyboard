import { USB_PID, USB_USAGE, USB_USAGE_PAGE, USB_VID } from '../protocol/keycodes';
import type { DeviceMeta, ITransport } from './types';

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

interface HidDeviceLike extends EventTarget {
  opened: boolean;
  productName: string;
  open(): Promise<void>;
  close(): Promise<void>;
  sendReport(reportId: number, data: BufferSource): Promise<void>;
}

interface HidInputReportEvent extends Event {
  data: DataView;
}

interface NavigatorWithHid {
  hid?: {
    requestDevice(options: {
      filters: Array<{
        vendorId?: number;
        productId?: number;
        usagePage?: number;
        usage?: number;
      }>;
    }): Promise<HidDeviceLike[]>;
  };
}

export function isWebHidSupported(): boolean {
  return typeof navigator !== 'undefined' && 'hid' in navigator;
}

export class WebHidTransport implements ITransport {
  readonly kind = 'usb' as const;
  readonly mtu = 64;

  private device: HidDeviceLike | null = null;
  private dataHandlers = new Set<(data: Uint8Array) => void>();
  private disconnectHandlers = new Set<() => void>();

  get name(): string {
    return this.device?.productName || 'USB Vendor HID';
  }

  get connected(): boolean {
    return Boolean(this.device?.opened);
  }

  async connect(): Promise<void> {
    const nav = navigator as unknown as NavigatorWithHid;
    if (!nav.hid) {
      throw new Error('当前浏览器不支持 WebHID（请在桌面 Chrome / Edge 下使用 USB 有线连接）');
    }

    const devices = await nav.hid.requestDevice({
      filters: [
        { vendorId: USB_VID, productId: USB_PID, usagePage: USB_USAGE_PAGE, usage: USB_USAGE },
        { vendorId: USB_VID, productId: USB_PID },
      ],
    });
    if (!devices.length) {
      throw new Error('未选择 USB 设备');
    }

    const dev = devices[0];
    if (!dev.opened) {
      await dev.open();
    }
    this.device = dev;
    dev.addEventListener('inputreport', this.handleInputReport);
  }

  private handleInputReport = (ev: Event) => {
    const e = ev as HidInputReportEvent;
    const bytes = new Uint8Array(e.data.buffer, e.data.byteOffset, e.data.byteLength);
    const copy = new Uint8Array(bytes);
    for (const h of this.dataHandlers) h(copy);
  };

  async disconnect(): Promise<void> {
    if (!this.device) return;
    try {
      this.device.removeEventListener('inputreport', this.handleInputReport);
      if (this.device.opened) {
        await this.device.close();
      }
    } finally {
      this.device = null;
      for (const h of this.disconnectHandlers) h();
    }
  }

  async sendFrames(frames: Uint8Array[]): Promise<void> {
    if (!this.device?.opened) throw new Error('USB 未连接');
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      // 64 字节报告，reportId=0
      const report = new Uint8Array(64);
      report.set(f.subarray(0, 64), 0);
      await this.device.sendReport(0, report);
      if (i < frames.length - 1) {
        await sleep(10);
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

  async readDeviceMeta(): Promise<DeviceMeta> {
    return { name: `${this.name} (USB 有线)` };
  }
}
