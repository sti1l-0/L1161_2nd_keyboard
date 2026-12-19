/**
 * L1161 按键码表、物理键位标签与工作模式常量
 */

export const USB_VID = 0x4353;
export const USB_PID = 0x8009;
export const USB_USAGE_PAGE = 0xff80;
export const USB_USAGE = 0x01;

export const UUID_AE40 = '0000ae40-0000-1000-8000-00805f9b34fb';
export const UUID_AE41 = '0000ae41-0000-1000-8000-00805f9b34fb';
export const UUID_AE42 = '0000ae42-0000-1000-8000-00805f9b34fb';

export const UUID_BATTERY_SERVICE = '0000180f-0000-1000-8000-00805f9b34fb';
export const UUID_BATTERY_LEVEL = '00002a19-0000-1000-8000-00805f9b34fb';

export const UUID_DEVICE_INFO_SERVICE = '0000180a-0000-1000-8000-00805f9b34fb';
export const UUID_PNP_ID = '00002a50-0000-1000-8000-00805f9b34fb';

export const PHYSICAL_KEY_LABELS: Record<number, string> = {
  0: '按键 0 (A / 主键1)',
  1: '按键 1 (B / 主键2)',
  16: '方向上 (Up / Key 16)',
  17: '方向下 (Down / Key 17)',
  18: '方向左 (Left / Key 18)',
  19: '方向右 (Right / Key 19)',
  20: '扩展键 (Key 20)',
};

export function getPhysicalKeyLabel(key: number): string {
  return PHYSICAL_KEY_LABELS[key] ?? `物理键 #${key}`;
}

export const KB_KEYS: Record<number, string> = {
  0x00: '无 (None)',
  0x04: 'A', 0x05: 'B', 0x06: 'C', 0x07: 'D', 0x08: 'E', 0x09: 'F', 0x0a: 'G',
  0x0b: 'H', 0x0c: 'I', 0x0d: 'J', 0x0e: 'K', 0x0f: 'L', 0x10: 'M', 0x11: 'N',
  0x12: 'O', 0x13: 'P', 0x14: 'Q', 0x15: 'R', 0x16: 'S', 0x17: 'T', 0x18: 'U',
  0x19: 'V', 0x1a: 'W', 0x1b: 'X', 0x1c: 'Y', 0x1d: 'Z',
  0x1e: '1', 0x1f: '2', 0x20: '3', 0x21: '4', 0x22: '5', 0x23: '6', 0x24: '7',
  0x25: '8', 0x26: '9', 0x27: '0',
  0x28: 'Enter (回车)',
  0x29: 'Esc',
  0x2a: 'Backspace (退格)',
  0x2b: 'Tab',
  0x2c: 'Space (空格)',
  0x39: 'CapsLock',
  0x4a: 'Home',
  0x4b: 'PageUp (上一页)',
  0x4d: 'End',
  0x4e: 'PageDown (下一页)',
  0x4f: 'Right (右方向)',
  0x50: 'Left (左方向)',
  0x51: 'Down (下方向)',
  0x52: 'Up (上方向)',
  0xe0: 'Left Ctrl',
  0xe1: 'Left Shift',
  0xe2: 'Left Alt',
  0xe3: 'Left Win / Cmd',
};

export const CS_KEYS: Record<number, string> = {
  0x00: '无 (None)',
  0xe9: '音量+ (Vol Up)',
  0xea: '音量- (Vol Down)',
  0xb5: '下一曲 / 下一页 (Next)',
  0xb6: '上一曲 / 上一页 (Prev)',
  0xcd: '播放/暂停 (Play/Pause)',
  0xe2: '静音 (Mute)',
  0x30: '电源 (Power)',
  0x40: '菜单 (Menu)',
};

export const MOUSE_BUTTONS: Record<number, string> = {
  0: '无按键 (仅移动/滚轮)',
  1: '左键 (Left Click)',
  2: '右键 (Right Click)',
  4: '中键 (Middle Click)',
};

export const MT_MODES: Record<number, string> = {
  0: '点击 (Tap)',
  1: '连点 (Multi-Tap)',
  2: '按住 (Hold)',
  3: '滑动 (Swipe)',
};

export function inferModeFromName(name: string, pnpVid?: number, pnpPid?: number): string {
  const low = (name || '').toLowerCase();
  if (pnpVid === 0x045e && pnpPid === 0x0b13) return '手柄模式 · XInput (Xbox)';
  if (pnpVid === 0x4353 && pnpPid === 0x9b09) return '手柄模式 · DirectInput (Gamepad)';
  if (low.includes('xbox')) return '手柄模式 · XInput (Xbox)';
  if (low.includes('wireless controller')) return '手柄模式 · DirectInput (Gamepad)';
  if (low.includes('keyboard')) return '键盘模式 (IINE_keyboard → kb/cs 节)';
  if (low.includes('mouse')) return '鼠标模式 (IINE_mouse → mouse 节)';
  if (low.includes('phone')) return '媒体键模式 (IINE_phone → cs 节)';
  if (low.includes('control')) return '触控模式 (IINE_control → mt 节)';
  if (low.includes('reader')) return '阅读器模式 (IINE_reader → mt 节)';
  return name || '未知模式';
}
