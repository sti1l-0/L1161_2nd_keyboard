#!/usr/bin/env python3
"""
IINE-reader (L1161) BLE 配置工具 — 不依赖官方 App
=====================================================
逆向自固件 (AC632N, q32s) 的命令帧协议:

GATT 供应商服务 (两套, 均为 write-without-response + notify):
  0xAE00 服务: 特征 0xAE01 (写) + 0xAE02 (通知)
  0xAE40 服务: 特征 0xAE41 (写) + 0xAE42 (通知)

帧格式:
  [0] 0xB4 (请求) / 0xB5 (响应)  — bit0 为标志位
  [1] 长度
  [2] flags (bit7=续帧, 低7位=1)
  [3] 类型/序号
  [4..] 文本负载 ("get_info", "set_mouse ...", ...)
  [末] 校验 (8位和 或 CRC16-XMODEM, 视模式而定)

文本命令 (已从固件确认):
  get_info | get_kb | get_mouse | get_cs | get_mt | get_xinput | get_dinput |
  get_sleep | get_screen | set_kb | set_mouse | set_cs | set_mt | set_xinput |
  set_dinput | set_sleep | set_screen | set_restore | cmd | getkey | remap_key
  参数: map fn but mode times period sidx sidy discon
        ios_ver ios_x ios_y andr_x andr_y mode_name version clock uart

依赖: pip install bleak
"""
import asyncio
import sys
import struct

# --------------------------------------------------------------------------
# 帧构建
# --------------------------------------------------------------------------
FRAME_MAGIC = 0xB4   # 请求
RESP_MAGIC = 0xB5    # 响应


def build_frame(payload: bytes, ftype: int = 0x12, seq: int = 0,
                checksum: str = 'none') -> bytes:
    """构建命令帧 (RX 不校验和, checksum 仅为兼容性选项)。
    帧: [0]=0xB4 [1]=4+payload_len [2]=0x01(单帧)/0x81(续帧) [3]=type [4..]=payload
    """
    hdr = bytes([FRAME_MAGIC, 0x00, 0x01, ftype])  # [magic][len][flags][type]
    body = hdr + payload
    if checksum == 'sum8':
        body += bytes([sum(body) & 0xff])
    elif checksum == 'crc16':
        body += struct.pack('<H', crc16_xmodem(body))
    out = bytearray(body)
    out[1] = len(body)
    return bytes(out)


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc


def parse_response(frame: bytes) -> dict:
    """解析 0xB5 响应帧"""
    if not frame:
        return {}
    if frame[0] in (0xB4, 0xB5):
        return {
            'magic': hex(frame[0]),
            'len': frame[1],
            'flags': hex(frame[2]),
            'type': frame[3],
            'payload': bytes(frame[4:frame[1]] if len(frame) > frame[1] else frame[4:]),
        }
    return {'raw': frame}


# --------------------------------------------------------------------------
# BLE 客户端
# --------------------------------------------------------------------------
VENDOR_SERVICES = ('ae00', 'ae40')   # 两套供应商服务
VENDOR_CHARS = {
    'ae00': ('ae01', 'ae02'),   # (写, 通知)
    'ae40': ('ae41', 'ae42'),
}


class IINEBleClient:
    def __init__(self, device):
        from bleak import BleakClient
        self.client = BleakClient(device)
        self.tx_char = None      # 写入特征 (GATTCharacteristic)
        self.rx_char = None      # 通知特征
        self.responses = []
        self._notify_future = None

    async def connect(self, service='ae00'):
        await self.client.connect()
        svcs = await self.client.get_services()
        found = None
        for s in svcs.services:
            su = s.uuid.replace('-', '')
            if su.endswith(service):
                found = s
                break
        if found is None:
            # 打印发现的供应商服务
            print('未找到 0x%s 服务, 发现的供应商服务: ' % service)
            for s in svcs.services:
                su = s.uuid.replace('-', '')
                if su[-4:].isalnum() and su[-4:].lower() not in ('1800','1801','180a','180f','1812'):
                    print('  ', s.uuid)
            return False
        write_uuid, notify_uuid = VENDOR_CHARS[service]
        for c in found.characteristics:
            cu = c.uuid.replace('-', '')
            if cu.endswith(write_uuid):
                self.tx_char = c
            if cu.endswith(notify_uuid):
                self.rx_char = c
        if not (self.tx_char and self.rx_char):
            print(f'服务 0x{service} 特征不完整 (tx={self.tx_char}, rx={self.rx_char})')
            return False
        print(f'已连接: 服务 0x{service}, 写={self.tx_char.uuid}, 通知={self.rx_char.uuid}')
        return True

    async def _on_notify(self, _char, data: bytearray):
        print(f'  [收] {bytes(data).hex(" ")}')
        parsed = parse_response(bytes(data))
        if parsed.get('payload'):
            try:
                text = parsed['payload'].decode('latin1')
            except Exception:
                text = repr(parsed['payload'])
            print(f'  [收] 文本: {text!r}')
            self.responses.append(text)
        if self._notify_future and not self._notify_future.done():
            self._notify_future.set_result(bytes(data))

    async def send(self, payload: str, checksum='none', wait=2.0, ftype=0):
        frame = build_frame(payload.encode('latin1'), ftype=ftype, checksum=checksum)
        print(f'  [发] {frame.hex(" ")}  ← {payload!r}')
        self._notify_future = asyncio.get_event_loop().create_future()
        await self.client.start_notify(self.rx_char, self._on_notify)
        await self.client.write_gatt_char(self.tx_char, frame, response=False)
        try:
            resp = await asyncio.wait_for(self._notify_future, wait)
        except asyncio.TimeoutError:
            resp = None
        try:
            await self.client.stop_notify(self.rx_char)
        except Exception:
            pass
        return resp

    async def close(self):
        await self.client.disconnect()


# --------------------------------------------------------------------------
# 命令封装
# --------------------------------------------------------------------------
async def main(addr: str, checksum='none', service='ae00'):
    print(f'连接 {addr} ...')
    dev = IINEBleClient(addr)
    if not await dev.connect(service):
        await dev.close()
        return
    cmds = [
        'get_info',
        'get_mouse',
        'get_kb',
        'get_cs',
        'get_screen',
    ]
    for c in cmds:
        print(f'>> {c}')
        await dev.send(c, checksum=checksum)
        await asyncio.sleep(0.4)
    await dev.close()


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('用法: python3 iine_ble_tool.py <BLE地址或名称> [checksum:none|sum8|crc16] [service:ae00|ae40]')
        print('示例: python3 iine_ble_tool.py XX:XX:XX:XX:XX:XX none ae00')
        sys.exit(1)
    addr = sys.argv[1]
    ck = sys.argv[2] if len(sys.argv) > 2 else 'none'
    svc = sys.argv[3] if len(sys.argv) > 3 else 'ae00'
    asyncio.run(main(addr, ck, svc))
