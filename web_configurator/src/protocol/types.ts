export type ConfigSection = 'kb' | 'cs' | 'mouse' | 'mt' | 'screen' | 'sleep';

export interface KbEntry {
  key: number;
  fn: number;
  /** 3 字节: [主键码, 次键码/修饰键, 固件内部保留字节] */
  kb: [number, number, number];
}

export interface CsEntry {
  key: number;
  cs: number;
}

export interface MouseEntry {
  key: number;
  but: number;
  w: number;
  x: number;
  y: number;
}

export interface MtEntry {
  key: number;
  mode: number;
  times: number;
  period: number;
  sidx: number;
  sidy: number;
  x: number;
  y: number;
}

export interface ScreenEntry {
  ios_ver: number;
  ios_x: number;
  ios_y: number;
  andr_x: number;
  andr_y: number;
}

export interface SleepEntry {
  discon: number;
  con: number;
}

export interface DeviceInfo {
  mode_name?: string;
  version?: number;
  [k: string]: unknown;
}

export interface DeviceConfig {
  info: DeviceInfo;
  kb: KbEntry[];
  cs: CsEntry[];
  mouse: MouseEntry[];
  mt: MtEntry[];
  screen: ScreenEntry[];
  sleep: SleepEntry[];
}
