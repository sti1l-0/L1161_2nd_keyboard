#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L1161 / IINE-reader 蓝牙翻页笔 PC 配置工具 v2 (JoyMi MsgPack 协议)
====================================================================
协议权威来源: 官方 APK 反编译 (apk_src/sources/top/iine/android/client/data/JoyMiManager.java)

帧格式 (v2, 与官方 App 一致):
    帧 = [0xB4][len][flags][0xCC][MessagePack map ...]
    - len   = 帧总长 (含 4 字节头, 设备校验)
    - flags = bit7 首帧标志 | 低 7 位剩余帧数 (倒计数, 单帧=0x81)
    - 0xCC  = MessagePack UINT8 前缀 (app 硬编码)
    - 负载  = MessagePack 编码的 map, 超长按 MTU-7 分片, 片间 sleep 10ms
响应: 同构帧从 AE42 通知 (或 USB vendor 读) 返回, flags 倒计数组包,
    MessagePack 解码后取 "cmd" 字段分发 (get_* → ret_*).

命令 (MessagePack map):
    get_info/get_kb/get_mouse/get_cs/get_mt/get_screen/...  参数 {"key":"all"}
    set_kb    {"map":[{"key":u8,"fn":u8,"kb":ext0([主键码,次键码,0])}, ...]}
    set_cs    {"map":[{"key":u16,"cs":u16}, ...]}
    set_mouse {"map":[{"key":u8,"but":u8,"w":i16,"x":i16,"y":i16}, ...]}
    set_mt    {"map":[{"key":u8,"mode":u8,"times":u8,"period":u8,
                      "sidx":i8,"sidy":i8,"x":u16,"y":u16}, ...]}
    set_screen{"map":[{"ios_ver":u16,"ios_x":i16,"ios_y":i16,"andr_x":i16,"andr_y":i16}]}
    set_restore {}

传输: USB vendor HID (VID 0x4353 PID 0x8009, usage_page 0xFF80, 64B 报告, 协议相同, 优先)
      BLE GATT 0xAE40 服务 (0xAE41 写 / 0xAE42 通知), BLEDevice 直连绕过扫描

用法:
    l1161 scan                          扫描 IINE 设备
    l1161 info                          USB 自动连接读设备信息
    l1161 <MAC> info                    BLE 连接读设备信息
    l1161 dump                          备份全部配置到 JSON
    l1161 keys                          显示当前映射
    l1161 battery                       读电量 (标准 BLE 0x180F/0x2A19, 需 BLE 通道)
    l1161 <MAC> map 0 kb:c 1 kb:d       改映射 (可一次多个键, 改前自动备份+回读)
    l1161 <MAC> restore                 恢复出厂
    l1161 <MAC> shell                   交互模式

注意: set_* 负载必须定长编码 (uint8/int8/uint16/int16), 变长整数会被设备静默丢弃
      (见 HANDOFF.md §1.5.1, 工具已通过 _SET_SCHEMA 处理)

依赖: bleak (BLE), hidapi (USB) — 由 uv/pyproject 管理
"""
import asyncio
import json
import math
import os
import queue
import re
import sys
import threading
import time
from datetime import datetime

# ----------------------------------------------------------------------------
# 日志
# ----------------------------------------------------------------------------
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "l1161_log.txt")
_log_lock = threading.Lock()


def log_tx(data: bytes, note: str = ""):
    _hexlog("TX", data, note)


def log_rx(data: bytes, note: str = ""):
    _hexlog("RX", data, note)


def _hexlog(tag, data, note):
    line = "%s %s %s %s" % (
        datetime.now().strftime("%H:%M:%S.%f")[:-3], tag, data.hex(" "),
        ("| " + note) if note else "")
    try:
        with _log_lock:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass


def hx(data: bytes) -> str:
    return data.hex(" ")


# ----------------------------------------------------------------------------
# MessagePack 编解码 (手工实现, 覆盖 app 用到的全部类型; ext 支持 fixext/ext8)
# ----------------------------------------------------------------------------
class Ext:
    """MessagePack extension type: type:int, data:bytes"""
    __slots__ = ("type", "data")

    def __init__(self, type_: int, data: bytes):
        self.type = type_
        self.data = bytes(data)

    def __repr__(self):
        return "Ext(type=%d, data=%s)" % (self.type, self.data.hex(" "))

    def __eq__(self, other):
        return isinstance(other, Ext) and self.type == other.type and self.data == other.data


# 强制编码类型 (对应 app 的 JoyMiMsgPackInt / 手工大端拼字节)
class _Force(int):
    code = None


class U8(_Force):      # uint8  (0xCC)
    code = 0xCC


class U16(_Force):     # uint16 大端 (0xCD)
    code = 0xCD


class U32(_Force):
    code = 0xCE


class I8(_Force):      # int8 (0xD0)
    code = 0xD0


class I16(_Force):     # int16 大端 (0xD1)
    code = 0xD1


class I32(_Force):
    code = 0xD2


def _pack_int(v: int, force_code=None) -> bytes:
    if force_code is not None:
        n = {0xCC: 1, 0xCD: 2, 0xCE: 4, 0xD0: 1, 0xD1: 2, 0xD2: 4}[force_code]
        return bytes([force_code]) + (v & ((1 << (8 * n)) - 1)).to_bytes(n, "big")
    if 0 <= v <= 0x7F:
        return bytes([v])
    if 0x80 <= v <= 0xFF:
        return bytes([0xCC, v])
    if 0x100 <= v <= 0xFFFF:
        return bytes([0xCD]) + v.to_bytes(2, "big")
    if 0x10000 <= v <= 0xFFFFFFFF:
        return bytes([0xCE]) + v.to_bytes(4, "big")
    if -32 <= v < 0:
        return bytes([v & 0xFF])
    if -128 <= v < 0:
        return bytes([0xD0]) + (v & 0xFF).to_bytes(1, "big")
    if -32768 <= v < 0:
        return bytes([0xD1]) + (v & 0xFFFF).to_bytes(2, "big")
    return bytes([0xD2]) + (v & 0xFFFFFFFF).to_bytes(4, "big")


def pack(obj) -> bytes:
    """MessagePack 编码。dict 用 fixmap/map16; str 用 fixstr/str8/str16;
    Ext → ext8 (0xC7, 与 msgpack-java packExtensionTypeHeader(0,3) 一致)"""
    if obj is None:
        return b"\xc0"
    if isinstance(obj, bool):
        return b"\xc3" if obj else b"\xc2"
    if isinstance(obj, _Force):
        return _pack_int(int(obj), obj.code)
    if isinstance(obj, int):
        return _pack_int(obj)
    if isinstance(obj, float):
        import struct
        return b"\xcb" + struct.pack(">d", obj)
    if isinstance(obj, Ext):
        n = len(obj.data)
        if n == 1:
            return bytes([0xD4, obj.type & 0xFF]) + obj.data
        if n == 2:
            return bytes([0xD5, obj.type & 0xFF]) + obj.data
        if n == 4:
            return bytes([0xD6, obj.type & 0xFF]) + obj.data
        if n == 8:
            return bytes([0xD7, obj.type & 0xFF]) + obj.data
        if n == 16:
            return bytes([0xD8, obj.type & 0xFF]) + obj.data
        if n <= 0xFF:
            return bytes([0xC7, n, obj.type & 0xFF]) + obj.data
        return bytes([0xC8]) + n.to_bytes(2, "big") + bytes([obj.type & 0xFF]) + obj.data
    if isinstance(obj, str):
        b = obj.encode("utf-8")
        n = len(b)
        if n < 32:
            return bytes([0xA0 | n]) + b
        if n <= 0xFF:
            return bytes([0xD9, n]) + b
        return bytes([0xDA]) + n.to_bytes(2, "big") + b
    if isinstance(obj, (bytes, bytearray)):
        b = bytes(obj)
        n = len(b)
        if n <= 0xFF:
            return bytes([0xC4, n]) + b
        return bytes([0xC5]) + n.to_bytes(2, "big") + b
    if isinstance(obj, (list, tuple)):
        n = len(obj)
        head = bytes([0x90 | n]) if n < 16 else bytes([0xDC]) + n.to_bytes(2, "big")
        return head + b"".join(pack(x) for x in obj)
    if isinstance(obj, dict):
        n = len(obj)
        head = bytes([0x80 | n]) if n < 16 else bytes([0xDE]) + n.to_bytes(2, "big")
        return head + b"".join(pack(k) + pack(v) for k, v in obj.items())
    raise TypeError("cannot pack %r" % type(obj))


class _Unpacker:
    def __init__(self, buf: bytes):
        self.buf = buf
        self.i = 0

    def _take(self, n: int) -> bytes:
        if self.i + n > len(self.buf):
            raise ValueError("msgpack truncated at %d (+%d)" % (self.i, n))
        b = self.buf[self.i:self.i + n]
        self.i += n
        return b

    def unpack(self):
        c = self._take(1)[0]
        if c <= 0x7F:
            return c
        if c >= 0xE0:
            return c - 0x100
        if 0x80 <= c <= 0x8F:
            return self._map(c & 0x0F)
        if 0x90 <= c <= 0x9F:
            return self._array(c & 0x0F)
        if 0xA0 <= c <= 0xBF:
            return self._take(c & 0x1F).decode("utf-8", "replace")
        if c == 0xC0:
            return None
        if c == 0xC2:
            return False
        if c == 0xC3:
            return True
        if c in (0xC4, 0xC5, 0xC6):
            n = int.from_bytes(self._take({0xC4: 1, 0xC5: 2, 0xC6: 4}[c]), "big")
            return self._take(n)
        if c in (0xC7, 0xC8, 0xC9):
            n = int.from_bytes(self._take({0xC7: 1, 0xC8: 2, 0xC9: 4}[c]), "big")
            t = self._take(1)[0]
            return Ext(t, self._take(n))
        if c == 0xCA:
            import struct
            return struct.unpack(">f", self._take(4))[0]
        if c == 0xCB:
            import struct
            return struct.unpack(">d", self._take(8))[0]
        if 0xCC <= c <= 0xCF:
            n = {0xCC: 1, 0xCD: 2, 0xCE: 4, 0xCF: 8}[c]
            return int.from_bytes(self._take(n), "big")
        if 0xD0 <= c <= 0xD3:
            n = {0xD0: 1, 0xD1: 2, 0xD2: 4, 0xD3: 8}[c]
            v = int.from_bytes(self._take(n), "big")
            bits = 8 * n
            return v - (1 << bits) if v & (1 << (bits - 1)) else v
        if 0xD4 <= c <= 0xD8:
            n = {0xD4: 1, 0xD5: 2, 0xD6: 4, 0xD7: 8, 0xD8: 16}[c]
            t = self._take(1)[0]
            return Ext(t, self._take(n))
        if c in (0xD9, 0xDA, 0xDB):
            n = int.from_bytes(self._take({0xD9: 1, 0xDA: 2, 0xDB: 4}[c]), "big")
            return self._take(n).decode("utf-8", "replace")
        if c in (0xDC, 0xDD):
            n = int.from_bytes(self._take({0xDC: 2, 0xDD: 4}[c]), "big")
            return self._array(n)
        if c in (0xDE, 0xDF):
            n = int.from_bytes(self._take({0xDE: 2, 0xDF: 4}[c]), "big")
            return self._map(n)
        raise ValueError("unknown msgpack byte 0x%02X" % c)

    def _array(self, n):
        return [self.unpack() for _ in range(n)]

    def _map(self, n):
        d = {}
        for _ in range(n):
            k = self.unpack()
            v = self.unpack()
            d[k if isinstance(k, (str, int, bool, Ext)) else str(k)] = v
        return d


def unpack(buf: bytes):
    u = _Unpacker(buf)
    return u.unpack()


# ----------------------------------------------------------------------------
# 帧层: 构建 (MTU-7 分片, flags 倒计数) / 组包
# ----------------------------------------------------------------------------
REQ_MAGIC = 0xB4


def build_frames(payload: bytes, mtu: int) -> list:
    """按官方 app sendPayloadInBackground 逻辑分片:
    maxData = MTU-7; flags = 剩余帧数(倒计数), 首帧 bit7 置位"""
    max_data = mtu - 7
    if max_data <= 0:
        raise ValueError("MTU too small: %d" % mtu)
    chunks = max(1, math.ceil(len(payload) / max_data))
    frames = []
    for i in range(chunks):
        chunk = payload[i * max_data:(i + 1) * max_data]
        flags = (chunks - i) & 0x7F
        if i == 0:
            flags |= 0x80
        frames.append(bytes([REQ_MAGIC, len(chunk) + 4, flags, 0xCC]) + bytes(chunk))
    return frames


class FrameAssembler:
    """按 flags 倒计数组包 (对应 app parseJoyMiFrame)。
    feed() 输入原始字节 (BLE 通知 / USB 报告, 可含前导填充),
    返回完整负载 list[bytes]; 不完整时内部缓存。"""

    def __init__(self):
        self.buf = b""
        self.expecting = 0

    def feed(self, data: bytes):
        out = []
        pos = 0
        while pos < len(data):
            found = self._extract_frame(data, pos)
            if found is None:
                break
            pos, frame = found
            payload = self._feed_frame(frame)
            if payload is not None:
                out.append(payload)
        return out

    @staticmethod
    def _extract_frame(data: bytes, start: int):
        """从 data[start:] 定位一个 [B4|B5][len] 帧, 返回 (下一位置, 帧)"""
        for i in range(start, len(data) - 3):
            if data[i] in (0xB4, 0xB5):
                declared = data[i + 1]
                if 4 <= declared <= 255 and i + declared <= len(data):
                    return (i + declared, bytes(data[i:i + declared]))
        return None

    def _feed_frame(self, frame: bytes):
        if len(frame) < 4:
            return None
        declared = frame[1]
        if declared != len(frame):
            log_rx(frame, "LEN mismatch declared=%d actual=%d, dropped" % (declared, len(frame)))
            return None
        flags = frame[2]
        ftype = frame[3]
        if ftype != 0xCC:
            log_rx(frame, "non-JoyMi frame type 0x%02X, ignored" % ftype)
            return None
        payload = frame[4:]
        if flags & 0x80:
            self.buf = b""
            self.expecting = flags & 0x7F
        self.buf += payload
        if (flags & 0x7F) == 1:
            out = self.buf
            self.buf = b""
            self.expecting = 0
            return out
        return None


# ----------------------------------------------------------------------------
# 传输层
# ----------------------------------------------------------------------------
USB_VID = 0x4353
USB_PID = 0x8009
USB_USAGE_PAGE = 0xFF80
USB_USAGE = 0x01

UUID_AE40 = "0000ae40-0000-1000-8000-00805f9b34fb"
UUID_AE41 = "0000ae41-0000-1000-8000-00805f9b34fb"  # 写 (主机→笔)
UUID_AE42 = "0000ae42-0000-1000-8000-00805f9b34fb"  # 通知 (笔→主机)

# 标准 BLE 电量服务 (app 里 BATTERY_SERVICE_UUID / BATTERY_LEVEL_CHAR_UUID)
UUID_BATTERY_SERVICE = "0000180f-0000-1000-8000-00805f9b34fb"
UUID_BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"

# GAP 特征 — 用于判定当前工作模式 (mode_name 不可靠, 见 HANDOFF)
UUID_DEVICE_NAME = "00002a00-0000-1000-8000-00805f9b34fb"
UUID_APPEARANCE = "00002a01-0000-1000-8000-00805f9b34fb"
# DIS PnP ID (0x2A50): 设备对外宣称的 VID/PID — 两个手柄模式唯一可靠的区分点
UUID_PNP_ID = "00002a50-0000-1000-8000-00805f9b34fb"

# PnP VID/PID → 手柄模式 (实机实测, 见 HANDOFF §模式对照表)
PNP_GAMEPAD_KIND = {
    (0x045E, 0x0B13): "xinput",   # 冒用微软 Xbox One 蓝牙手柄 ID → 系统走 XInput 驱动
    (0x4353, 0x9B09): "gamepad",  # 杰理自有 ID → DirectInput/通用手柄
}
PNP_ID_NAME = {
    (0x045E, 0x0B13): "Microsoft Xbox One Controller (045E:0B13)",
    (0x4353, 0x9B09): "杰理/JieLi 自有 (4353:9B09)",
}

# GAP Appearance 值 → 含义
APPEARANCE = {
    0x0000: "Unknown", 0x0040: "Generic Phone", 0x0080: "Generic Computer",
    0x03C0: "Generic HID", 0x03C1: "Keyboard", 0x03C2: "Mouse",
    0x03C3: "Joystick", 0x03C4: "Gamepad", 0x03C5: "Digitizer Tablet",
    0x03C6: "Card Reader", 0x03C7: "Digital Pen",
}

# HID Usage Page / Usage → 设备类别 (Usage Page 0x01 = Generic Desktop)
HID_USAGE_NAME = {
    (0x01, 0x01): "指针 Pointer", (0x01, 0x02): "鼠标 Mouse",
    (0x01, 0x04): "游戏杆 Joystick", (0x01, 0x05): "手柄 Gamepad",
    (0x01, 0x06): "键盘 Keyboard", (0x01, 0x09): "数位板 Tablet",
    (0x0C, 0x01): "消费者控制 Consumer Control",
    (0x0D, 0x01): "数字化仪 Digitizer", (0x0D, 0x02): "手写笔 Pen",
    (0x0D, 0x04): "触摸屏 Touch Screen", (0x0D, 0x05): "触摸板 Touch Pad",
}

# 广播名后缀/关键词 → 模式含义 (与固件 app.bin @0x211C6 的模式字符串池一致)
#
# ⚠️ 两个手柄模式必须分开, 别合并成 "xbox" (2026-09-19 订正):
#   固件只存了一份字符串 "Xbox Wireless Controller" (@0x211D2)。
#   另一个模式取它的 +5 偏移, 即跳过 "Xbox " → "Wireless Controller"。
#   所以固件里搜不到 "Wireless Controller" 的独立副本, 它本来就是同一字符串的别名。
#   按官方说明书: 两种手柄模式 = gamepad(DirectInput) 与 xinput。
MODE_MEANING = {
    "mouse": "标准 BLE 鼠标 — 5 按键 + X/Y 相对位移 + 滚轮([mouse] 节)",
    "keyboard": "标准 BLE 键盘 —  HID 按键码输出([kb] 节) + 媒体键([cs] 节)",
    "reader": "阅读器模式 IINE_reader — 配阅星瞳, 触控手势翻页([mt] 节)",
    "control": "数字化仪模式 — 触摸屏 + 手写笔绝对坐标([mt] 节)",
    "phone": "消费者控制模式 — 音量/播放/切歌等媒体键([cs] 节)",
    "xinput": "手柄模式·XInput — 广播名含 Xbox, 15 键/16 位摇杆/10 位扳机/带震动([xinput] 节)",
    "gamepad": "手柄模式·Gamepad(DirectInput) — 广播名\"Wireless Controller\", "
               "16 键/8 位轴/10 字节报告([dinput] 节)",
}

# 两份手柄描述符在 Windows HID 层的输入报告长度 (app.bin @0x22490 / @0x224EF)。
# 两个手柄模式的 HID usage_page/usage 完全相同 (0x01/0x05 Gamepad),
# **只有报告长度能区分**, 这是判定走哪份描述符唯一的硬指标。
GAMEPAD_REPORT_LEN = {
    10: "gamepad",   # app.bin @0x22490: X/Y/Z/Rz 8位 + Brake/Accel 8位 + Hat + 16键, 无输出报告
    16: "xinput",    # 实机: Xbox 模式经 Windows XInput 驱动映射后的输入报告长度
    17: "xinput",    # app.bin @0x224EF: X/Y + Rx/Ry 16位 + 扳机10位 + 15键, 有力反馈 ReportID3
}


def hid_devices_for_mac(mac: str):
    """从 Windows HID 层反查该 MAC 被系统注册成什么 HID 设备 (最权威的模式证据)。

    每个模式一个蓝牙 MAC, 但都共用同一套 HOGP VID/PID (024353/9B09), 所以必须
    用 MAC 后缀区分。返回 [(usage_desc, path)]。"""
    try:
        import hid
    except ImportError:
        return None
    key = mac.replace(":", "").upper()
    out = []
    for d in hid.enumerate():
        path = str(d.get("path") or "")
        if key not in path.upper():
            continue
        up, u = d.get("usage_page") or 0, d.get("usage") or 0
        out.append((HID_USAGE_NAME.get((up, u), "UsagePage 0x%04X Usage 0x%02X" % (up, u)),
                    d.get("product_string") or ""))
    return out


def hid_report_lengths_for_mac(mac: str):
    """读该 MAC 的 HID 输入报告长度 —— 两个手柄模式唯一可靠的区分指标。

    用 Windows HID API (HidD_GetPreparsedData + HidP_GetCaps)。
    坑: HIDP_CAPS 中间有 USHORT Reserved[17], 漏掉会让 HidP_GetCaps 写越界
    直接 0xC0000005 崩进程。
    返回 [输入报告字节数]。"""
    try:
        import hid
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return []

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ('Usage', ctypes.c_ushort), ('UsagePage', ctypes.c_ushort),
            ('InputReportByteLength', ctypes.c_ushort),
            ('OutputReportByteLength', ctypes.c_ushort),
            ('FeatureReportByteLength', ctypes.c_ushort),
            ('Reserved', ctypes.c_ushort * 17),
            ('NumberLinkCollectionNodes', ctypes.c_ushort),
            ('NumberInputButtonCaps', ctypes.c_ushort),
            ('NumberInputValueCaps', ctypes.c_ushort),
            ('NumberInputDataIndices', ctypes.c_ushort),
            ('NumberOutputButtonCaps', ctypes.c_ushort),
            ('NumberOutputValueCaps', ctypes.c_ushort),
            ('NumberOutputDataIndices', ctypes.c_ushort),
            ('NumberFeatureButtonCaps', ctypes.c_ushort),
            ('NumberFeatureValueCaps', ctypes.c_ushort),
            ('NumberFeatureDataIndices', ctypes.c_ushort),
        ]

    hidlib = ctypes.CDLL('hid')
    hidlib.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE,
                                             ctypes.POINTER(ctypes.c_void_p)]
    hidlib.HidD_GetPreparsedData.restype = ctypes.c_byte
    hidlib.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    hidlib.HidD_FreePreparsedData.restype = ctypes.c_byte
    hidlib.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    hidlib.HidP_GetCaps.restype = ctypes.c_ulong

    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
    invalid = ctypes.c_void_p(-1).value

    key = mac.replace(":", "").upper()
    lens = []
    for d in hid.enumerate():
        raw = d.get('path')
        path = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw)
        if key not in path.upper():
            continue
        h = k32.CreateFileW(path, 0x80000000 | 0x40000000, 3, None, 3, 0, None)
        if h == invalid:
            continue
        ppd = ctypes.c_void_p()
        try:
            if hidlib.HidD_GetPreparsedData(h, ctypes.byref(ppd)) and ppd.value:
                caps = HIDP_CAPS()
                hidlib.HidP_GetCaps(ppd, ctypes.byref(caps))
                lens.append((caps.InputReportByteLength, caps.OutputReportByteLength))
                hidlib.HidD_FreePreparsedData(ppd)
        except Exception:
            pass
        k32.CloseHandle(h)
    return lens


def _verdict(rep: dict):
    """综合证据给出结论"""
    name = (rep.get("name") or "")
    low = name.lower()
    hid_list = rep.get("hid") or []

    # 两个手柄模式长得一模一样(广播名除外, 但固件里只有一份 Xbox 串,
    # 另一个模式是它的子串) → 最可靠的是设备对外宣称的 PnP VID/PID:
    #   Xbox 模式冒用微软 045E:0B13 (系统自动装 XInput 驱动)
    #   Wireless Controller 模式用杰理自有 4353:9B09 (DirectInput 通用手柄)
    gamepad_kind = None
    rlen_info = ""
    try:
        ids = rep.get("pnp_ids")
        if ids:
            k = PNP_GAMEPAD_KIND.get(tuple(ids))
            if k:
                gamepad_kind = k
                rlen_info = "PnP %s" % rep["pnp"]
    except Exception:
        pass
    if not gamepad_kind:
        try:
            lens = hid_report_lengths_for_mac(rep.get("mac") or "")
            for inp, outp in lens:
                k = GAMEPAD_REPORT_LEN.get(inp)
                if k:
                    gamepad_kind = k
                    rlen_info = "输入报告 %d 字节" % inp
                    break
        except Exception:
            pass

    if "wireless controller" in low:
        # 固件只存了 "Xbox Wireless Controller" 一份串, 另一模式取其 +5 偏移
        suffix = "xinput" if "xbox" in low else "gamepad"
        if gamepad_kind and suffix != gamepad_kind:
            suffix = gamepad_kind  # 实机报告长度优先于名字推断
    elif "_" in name:
        suffix = name.rsplit("_", 1)[-1].lower()
    else:
        suffix = low

    meaning = MODE_MEANING.get(suffix, "广播名=%s" % (name or "?"))
    if hid_list:
        kinds = ", ".join(sorted({h[0] for h in hid_list}))
        extra = ("  [%s → %s]" % (rlen_info, gamepad_kind)) if rlen_info else ""
        return "已注册 HID 设备: %s%s  → %s" % (kinds, extra, meaning)
    return "广播名=%s / Appearance=%s → %s" % (
        name or "?", rep.get("appearance_name") or "?",
        meaning if suffix in MODE_MEANING else
        "(无 HID 节点 — 系统尚未完成枚举, 请按一下笔再查)")


class UsbTransport:
    """USB vendor HID (hidapi)。写: report_id 0 + 帧 + 补零到 65 字节;
    读: 64 字节输入报告。协议与 BLE 完全相同。"""

    def __init__(self):
        self.dev = None
        self.path = None

    @staticmethod
    def available():
        try:
            import hid
        except ImportError:
            return None
        cands = [d for d in hid.enumerate()
                 if d.get("usage_page") == USB_USAGE_PAGE and d.get("usage") == USB_USAGE]
        if not cands:
            cands = [d for d in hid.enumerate()
                     if d.get("vendor_id") == USB_VID and d.get("product_id") == USB_PID]
        return cands[0]["path"] if cands else None

    def connect(self) -> bool:
        path = self.available()
        if not path:
            return False
        import hid
        self.path = path
        self.dev = hid.device()
        self.dev.open_path(path)
        return True

    @staticmethod
    def mtu():
        return 64  # 输出报告 64B; build_frames 按 mtu-7=57 分片, 单帧留足余量

    def send_frames(self, frames):
        for i, f in enumerate(frames):
            report = (bytes([0]) + f)
            report = report + bytes(65 - len(report))
            log_tx(f, "USB frame %d/%d" % (i + 1, len(frames)))
            self.dev.write(list(report))
            if i < len(frames) - 1:
                time.sleep(0.01)

    def poll(self, assembler: FrameAssembler, timeout: float, out: queue.Queue):
        """阻塞读取直到 timeout; 完整负载放入 out (无则放 None)"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = bytes(self.dev.read(64, timeout_ms=100))
            if data:
                log_rx(data, "USB report")
                payloads = assembler.feed(data)
                if payloads:
                    out.put(payloads[0])
                    return
        out.put(None)

    def close(self):
        try:
            if self.dev:
                self.dev.close()
        except Exception:
            pass


_BLE_ASM = FrameAssembler()
_BLE_Q = queue.Queue()


class BleTransport:
    """BLE 0xAE40 通道 (bleak)。笔被系统占用/已连接时不广播, 扫描看不到;
    需按地址直连。地址类型实测为 public (键盘/触控模式切换后 MAC 会变,
    可用 resolve_ble_mac 从 Windows PnP 记录解析当前 MAC)。"""

    def __init__(self, address: str, address_type: str = None):
        self.address = address
        self.address_type = address_type  # 'public' | 'random' | None(先 random 后 public)
        self.loop = None
        self.thread = None
        self.client = None
        self.mtu = 247
        self.ready = threading.Event()
        self.error = None
        self._recv_asm = None
        self._recv_q = None

    def connect(self) -> bool:
        types = [self.address_type] if self.address_type else ["public", "random"]
        last_err = None
        for t in types:
            self._addr_type_try = t
            self.ready.clear()
            self.error = None
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
            self.ready.wait(35)
            if self.client and self.client.is_connected:
                self._addr_type_used = t
                return True
            last_err = self.error or ("失败 (%s)" % t)
        self.error = last_err
        return False

    def _run(self):
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._connect())
            self.ready.set()
            loop.run_forever()
        except Exception as e:  # noqa
            self.error = str(e)
            self.ready.set()
        # ⚠️ 不要在这里 close loop! 曾经 finally: loop.close() 导致
        #    连接成功后 loop 提前被关, 后续 send_frames 报 "Event loop is closed"。
        #    关闭统一交给 close()。

    async def _connect(self):
        from bleak import BleakClient, BLEDevice
        dev = BLEDevice(self.address, None, None)  # 直连构造, 绕过扫描
        winrt_opts = {}
        at = getattr(self, "_addr_type_try", None)
        if at:
            winrt_opts["address_type"] = at
        self.client = BleakClient(dev, winrt=winrt_opts)
        await self.client.connect(timeout=20.0)
        self.mtu = getattr(self.client, "mtu_size", 0) or 247

        def on_notify(_char, data: bytearray):
            log_rx(bytes(data), "BLE notify")
            if self._recv_asm is not None:
                for payload in self._recv_asm.feed(bytes(data)):
                    if self._recv_q is not None:
                        self._recv_q.put(payload)

        await self.client.start_notify(UUID_AE42, on_notify)

    def mtu_size(self):
        return self.mtu

    def send_frames(self, frames):
        fut = asyncio.run_coroutine_threadsafe(self._send(frames), self.loop)
        fut.result(30)

    async def _send(self, frames):
        for i, f in enumerate(frames):
            log_tx(f, "BLE write AE41 %d/%d" % (i + 1, len(frames)))
            await self.client.write_gatt_char(UUID_AE41, f, response=False)
            if i < len(frames) - 1:
                await asyncio.sleep(0.01)

    def start_recv(self, assembler: FrameAssembler, q: queue.Queue):
        self._recv_asm = assembler
        self._recv_q = q

    def poll(self, assembler, timeout, out):
        try:
            out.put(self._recv_q.get(timeout=timeout))
        except queue.Empty:
            out.put(None)

    def read_char(self, uuid: str) -> bytes:
        """读任意 GATT 特征 (如标准电量 0x2A19)"""
        fut = asyncio.run_coroutine_threadsafe(self._read_char(uuid), self.loop)
        return fut.result(20)

    async def _read_char(self, uuid: str) -> bytes:
        return bytes(await self.client.read_gatt_char(uuid))

    def close(self):
        loop, th = self.loop, self.thread
        self.loop = None
        try:
            if loop and self.client and self.client.is_connected:
                fut = asyncio.run_coroutine_threadsafe(self._disconnect(), loop)
                fut.result(10)
        except Exception:
            pass
        try:
            if loop and not loop.is_closed():
                loop.call_soon_threadsafe(loop.stop)
        except Exception:
            pass
        try:
            if th and th.is_alive():
                th.join(3)
        except Exception:
            pass
        try:
            if loop and not loop.is_closed():
                loop.close()
        except Exception:
            pass

    async def _disconnect(self):
        try:
            await self.client.disconnect()
        except Exception:
            pass


# ----------------------------------------------------------------------------
# 客户端: 命令层
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# set_* 负载 schema: (字段名, 定长类型) — 顺序与源码 manuallyEncodeSet*Payload 一致。
# None 表示原样写入 (如 kb 的 ext 载荷)。固件是固定偏移解析, 缺字段/换顺序都出错。
# ----------------------------------------------------------------------------
_SET_SCHEMA = {
    "kb":     (("key", U8), ("fn", U8), ("kb", None)),
    "cs":     (("key", U16), ("cs", U16)),
    "mouse":  (("key", U8), ("but", U8), ("w", I16), ("x", I16), ("y", I16)),
    "mt":     (("key", U8), ("mode", U8), ("times", U8), ("period", U8),
               ("sidx", I8), ("sidy", I8), ("x", U16), ("y", U16)),
    "sleep":  (("discon", U8), ("con", U8)),
    "xinput": (("key", U8), ("gp", U8), ("times", U16)),
    "dinput": (("key", U8), ("gp", U8), ("times", U16)),
}


def _typed_entries(section: str, entries):
    schema = _SET_SCHEMA.get(section)
    if not schema:
        return entries
    out = []
    for e in entries:
        d = {}
        for name, ty in schema:
            if name in e:
                d[name] = ty(int(e[name])) if ty is not None else e[name]
        for k, v in e.items():          # schema 未列出的字段原样保留在后
            if k not in d:
                d[k] = v
        out.append(d)
    return out


def get_response_cmd(cmd: str):
    return "ret_" + cmd[4:] if cmd.startswith("get_") else None


class L1161Client:
    SECTIONS = ["kb", "mouse", "cs", "mt", "screen", "sleep", "xinput", "dinput"]

    def __init__(self, transport):
        self.t = transport
        self.asm = FrameAssembler()
        self.q = queue.Queue()
        if hasattr(transport, "start_recv"):
            transport.start_recv(self.asm, self.q)

    # ---- 连接 ----
    RECIPE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".l1161_recipe.json")

    @classmethod
    def connect_auto(cls, ble_addr=None, prefer_usb=True, verbose=print):
        """解析顺序: 显式地址 → USB → BLE 扫描(广播) → PnP 记录(已连接不广播)"""
        # 1) 缓存的 MAC (上次成功直连)
        if not ble_addr and os.path.exists(cls.RECIPE_PATH):
            try:
                with open(cls.RECIPE_PATH, "r", encoding="utf-8") as f:
                    cached = json.load(f).get("ble_mac")
                if cached:
                    verbose("[缓存] 上次直连 %s" % cached)
                    try:
                        return cls(cls._connect_ble(cached, verbose))
                    except Exception:
                        verbose("[缓存] 失效, 重新解析...")
            except Exception:
                pass
        if prefer_usb:
            t = UsbTransport()
            if t.available() and t.connect():
                verbose("[USB] 已连接 vendor HID (VID %04X PID %04X)" % (USB_VID, USB_PID))
                return cls(t)
            verbose("[USB] 未找到 vendor HID 接口, 转向 BLE...")
        if not ble_addr:
            ble_addr = scan_first_iine(verbose)
        if not ble_addr:
            # 笔切模式后 MAC 会变, 逐个尝试 PnP 里的候选地址
            cands = resolve_ble_macs(PEN_NAME_HINTS, verbose)
            last = None
            for cand in cands:
                try:
                    t = cls._connect_ble(cand, verbose)
                except Exception as e:
                    verbose("  × %s 不可达 (%s)" % (cand, e))
                    last = e
                    continue
                cls._save_recipe(cand)
                return cls(t)
            raise RuntimeError(
                "BLE 连接失败: PnP 候选 %s 均不可达 (最后错误: %s)" % (cands or "无", last))
        t = cls._connect_ble(ble_addr, verbose)
        cls._save_recipe(ble_addr)
        return cls(t)

    @classmethod
    def _save_recipe(cls, mac):
        try:
            with open(cls.RECIPE_PATH, "w", encoding="utf-8") as f:
                json.dump({"ble_mac": mac}, f)
        except OSError:
            pass

    @classmethod
    def _connect_ble(cls, ble_addr, verbose):
        verbose("[BLE] 直连 %s ..." % ble_addr)
        t = BleTransport(ble_addr)
        if not t.connect():
            err = t.error or "超时"
            raise RuntimeError("BLE 连接失败: %s (确认设备已唤醒/未连手机)" % err)
        verbose("[BLE] 已连接 %s (MTU=%d, 地址类型=%s)" % (ble_addr, t.mtu_size(), t._addr_type_used))
        return t

    # ---- 请求 ----
    def request(self, cmd: str, params=None, timeout=5.0, expect_response=True):
        m = {"cmd": cmd}
        if params:
            m.update(params)
        payload = pack(m)
        frames = build_frames(payload, 64 if isinstance(self.t, UsbTransport) else self.t.mtu_size())
        self.q.queue.clear()
        self.t.send_frames(frames)
        if not expect_response:
            time.sleep(0.3)
            self.q.queue.clear()
            return None
        holder = queue.Queue()
        self.t.poll(self.asm, timeout, holder)
        payload = holder.get()
        if payload is None:
            raise TimeoutError("等待 %s 响应超时 (%ds)" % (get_response_cmd(cmd) or cmd, timeout))
        decoded = unpack(payload)
        log_rx(payload, "完整负载: %r" % (decoded,))
        if not isinstance(decoded, dict):
            raise ValueError("响应不是 map: %r" % (decoded,))
        return decoded

    # ---- 高层命令 ----
    def get_info(self):
        """设备信息。注意返回的 mode_name (如 "mt_IINE") 是固件/产品标识,
        **不代表当前运行模式** — 实测该字段返回 mt_IINE 时笔实际处于键盘模式,
        kb 节映射照常生效。当前模式只能靠实按确认。"""
        return self.request("get_info", {"key": "all"})

    def get(self, section: str):
        return self.request("get_" + section, {"key": "all"})

    def get_all(self):
        out = {}
        for sec in self.SECTIONS:
            try:
                out[sec] = self.get(sec)
            except Exception as e:
                out[sec] = {"error": str(e)}
        return out

    @staticmethod
    def _entries_of(resp):
        """从 ret_* 响应提取映射条目 list"""
        if resp is None:
            return []
        m = resp.get("map", resp)
        if isinstance(m, dict) and "map" in m:
            m = m["map"]
        return m if isinstance(m, list) else []

    def set_entries(self, section: str, entries: list):
        """写某一节。固件按固定偏移解析负载, 必须严格对齐 App 的手工编码:
        每个数值都是定长 (UINT8/INT8/UINT16/INT16), 字段顺序也不能变 —
        用变长 MsgPack 整数写会被静默丢弃 (实测 JW 定长才生效)。"""
        return self.request("set_" + section, {"map": _typed_entries(section, entries)},
                            timeout=2.0, expect_response=False)

    def restore(self):
        return self.request("set_restore", timeout=2.0, expect_response=False)

    def mode_report(self):
        """取证当前工作模式。

        三条独立证据交叉印证:
          1) GAP Device Name (0x2A00)   — 固件给模式起的广播名
          2) GAP Appearance  (0x2A01)   — 固件声明的外设类别
          3) Windows HID 层 usage       — 系统实际把它当什么设备用 (最权威)
        注意: ret_info 的 mode_name 恒为 mt_IINE, 与模式无关, 不能用于判定。
        """
        rep = {}
        if hasattr(self.t, "read_char"):
            try:
                rep["name"] = self.t.read_char(UUID_DEVICE_NAME).decode("utf-8", "replace")
            except Exception as e:
                rep["name"] = None
                rep["name_err"] = str(e)[:60]
            try:
                raw = self.t.read_char(UUID_APPEARANCE)
                v = int.from_bytes(raw, "little")
                rep["appearance"] = "0x%04X" % v
                rep["appearance_name"] = APPEARANCE.get(v, "(未定义)")
            except Exception as e:
                rep["appearance"] = None
            try:
                raw = self.t.read_char(UUID_PNP_ID)
                if raw and len(raw) >= 7:
                    vid = int.from_bytes(raw[1:3], "little")
                    pid = int.from_bytes(raw[3:5], "little")
                    rev = int.from_bytes(raw[5:7], "little")
                    rep["pnp"] = "VID=%04X PID=%04X REV=%04X" % (vid, pid, rev)
                    rep["pnp_ids"] = (vid, pid)
                    rep["pnp_name"] = PNP_ID_NAME.get((vid, pid), "")
            except Exception as e:
                rep["pnp_err"] = str(e)[:60]
        mac = getattr(self.t, "address", None)
        rep["mac"] = mac
        if mac:
            rep["hid"] = hid_devices_for_mac(mac)
        rep["verdict"] = _verdict(rep)
        return rep

    def battery(self):
        """读标准 BLE 电量服务 (0x180F/0x2A19) — 与官方 App 同源"""
        if not hasattr(self.t, "read_char"):
            raise RuntimeError("USB 通道不提供标准 BLE 电量服务, 请拔线后走 BLE 连接")
        raw = self.t.read_char(UUID_BATTERY_LEVEL)
        if not raw:
            raise RuntimeError("电量特征读取为空")
        level = raw[0]
        return {"level": level, "raw": raw.hex(" ")}

    def close(self):
        self.t.close()


# ----------------------------------------------------------------------------
# 扫描
# ----------------------------------------------------------------------------
def ble_scan(verbose=print, timeout=8.0):
    async def _scan():
        from bleak import BleakScanner
        return await BleakScanner.discover(timeout=timeout)
    verbose("[BLE] 扫描 %ds ..." % timeout)
    res = asyncio.run(_scan())
    out = []
    for d in res:
        name = (d.name or "(未知)")
        out.append((name, d.address))
        verbose("  %s  %s  RSSI=%s" % (d.address, name, getattr(d, "rssi", "?")))
    return out


def scan_first_iine(verbose=print):
    devs = ble_scan(verbose)
    for name, addr in devs:
        if "IINE" in name.upper():
            return addr
    return None  # 广播里没有 IINE (可能已连接不广播) → 交给 PnP 解析


# 设备在 Windows PnP 里登记的友好名。注意 Xbox/手柄模式叫 **"Wireless Controller"**
# (不含 "IINE") — 早期版本只按 "IINE" 过滤, 切到手柄模式就找不到了。
PEN_NAME_HINTS = ["IINE", "wireless controller", "xbox"]


def resolve_ble_macs(name_hint=("IINE", "wireless controller", "xbox"), verbose=print):
    """所有候选 MAC。注意: 笔**每个模式是一个独立的蓝牙地址** —
    切换模式 (IINE_reader/control/keyboard/phone/xbox...) 后旧 MAC 立刻失效,
    但 Windows PnP 里会同时保留历史模式的节点, 所以要把候选全部返回逐个尝试。

    name_hint 可以是字符串或字符串列表 (任一命中即算匹配, 大小写不敏感)。"""
    if isinstance(name_hint, str):
        name_hint = [name_hint]
    hints = [h.lower() for h in name_hint]
    import subprocess
    macs = []
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-PnpDevice -Class Bluetooth | ForEach-Object { \"{0}|{1}\" -f $_.FriendlyName, $_.InstanceId }"],
            capture_output=True, timeout=40)
        try:
            out = r.stdout.decode("utf-8")
        except UnicodeDecodeError:
            out = r.stdout.decode("gbk", "replace")
        for line in out.splitlines():
            if "|" not in line:
                continue
            name, iid = line.split("|", 1)
            low = name.lower()
            if not any(h in low for h in hints):
                continue
            m = re.search(r"BTHLE\\DEV_([0-9A-Fa-f]{12})\\", iid)
            if m:
                mac = ":".join(m.group(1)[i:i + 2] for i in range(0, 12, 2))
                if mac not in macs:
                    macs.append(mac)
                    verbose("[PnP] %s → %s" % (name.strip(), mac))
    except Exception as e:
        verbose("[PnP] 解析失败: %s" % e)
    return macs


def resolve_ble_mac(name_hint=PEN_NAME_HINTS, verbose=print):
    """保留旧接口: 返回第一个候选"""
    m = resolve_ble_macs(name_hint, verbose)
    return m[0] if m else None


# ----------------------------------------------------------------------------
# 键码表 / 动作解析
# ----------------------------------------------------------------------------
KB_KEYS = {
    0x04: "a", 0x05: "b", 0x06: "c", 0x07: "d", 0x08: "e", 0x09: "f", 0x0A: "g",
    0x0B: "h", 0x0C: "i", 0x0D: "j", 0x0E: "k", 0x0F: "l", 0x10: "m", 0x11: "n",
    0x12: "o", 0x13: "p", 0x14: "q", 0x15: "r", 0x16: "s", 0x17: "t", 0x18: "u",
    0x19: "v", 0x1A: "w", 0x1B: "x", 0x1C: "y", 0x1D: "z",
    0x1E: "1", 0x1F: "2", 0x20: "3", 0x21: "4", 0x22: "5", 0x23: "6", 0x24: "7",
    0x25: "8", 0x26: "9", 0x27: "0",
    0x28: "enter", 0x29: "esc", 0x2A: "backspace", 0x2B: "tab", 0x2C: "space",
    0x39: "caps", 0x4A: "home", 0x4B: "pageup", 0x4D: "end", 0x4E: "pagedown",
    # HID Keyboard/Keypad Usage ID (0x07 页) 标准值, 与实机回读交叉验证过:
    #   key16=0x52 up / key17=0x51 down / key18=0x50 left / key19=0x4F right
    #   (曾把 0x50/0x51 弄反, 导致 keys 显示的方向与实际相反)
    0x4F: "right", 0x50: "left", 0x51: "down", 0x52: "up",
    0xE0: "ctrl", 0xE1: "shift", 0xE2: "alt", 0xE3: "win",
}
KB_NAME2CODE = {v: k for k, v in KB_KEYS.items()}

CS_KEYS = {
    0xE9: "volup", 0xEA: "voldown", 0xB5: "next", 0xB6: "prev",
    0xCD: "play", 0xE2: "mute", 0x30: "power", 0x40: "menu",
}
CS_NAME2CODE = {v: k for k, v in CS_KEYS.items()}

# 手柄按键编码 —— 来自 APK `data/model/GamepadKey.kt` 的 rawValue, 用于
# [xinput] / [dinput] 节的 gp 字段。只在手柄模式 (Wireless Controller) 下生效。
# ⚠️ 这张是【固件实测】表，不是 APK 里 GamepadKey 那张。
# 2026-09-19 在 Xbox 模式用 XInputGetState 实按反推（见 HANDOFF §1.6.2c）：
#   固件 gp=0→A  gp=1→B  gp=14→R3  gp=16→DPAD_UP  gp=17→DPAD_DOWN
#                gp=18→DPAD_LEFT  gp=19→DPAD_RIGHT
# 而 APK 的 GamepadKey.kt 是 (1=A, 2=B, 14=Up, 12=R3, 13=Down, 16=Left…)，
# **与固件对不上** —— 拿 App 表解读 gp 会全错（把 14 当成 Up，实际是 R3）。
# 出厂默认值恰好是 gp == key (0,1,16,17,18,19)，即上/下/左/右 + A/B，布局自洽，
# 不是"未配置的默认值"。
# gp 编码 = 固件硬件键位编号 (HW_KEY_*_POS)
# 权威来源: APK JoyMiSDKAdapter.convertToGamepadKey(sdkKeyValue) 反向表,
#           与同文件 HW_KEY_{A,B,C,X,Y,Z,L1,R1,L2,R2,SELECT,START,HOME,L3,R3,
#           CAPTURE,UP,DOWN,LEFT,RIGHT,FN,M1..M6}_POS 常量逐项吻合。
# 已由 XInputGetState 实按验证 7 点全中: 0=A 1=B 2=空 3=X 4=Y 5=空 14=R3
# 2(C)/5(Z): 固件有位定义但 App convertToGamepadKey 返回 null (UI 不提供), 保留备用
# 20/21: 保留未用
GP_KEYS = {
    0: "A", 1: "B", 2: "C", 3: "X", 4: "Y", 5: "Z",
    6: "L1", 7: "R1", 8: "L2", 9: "R2",
    10: "Minus", 11: "Plus", 12: "Home",
    13: "L3", 14: "R3", 15: "CAP",
    16: "Up", 17: "Down", 18: "Left", 19: "Right",
    22: "Fn",
    23: "M1", 24: "M2", 25: "M3", 26: "M4", 27: "M5", 28: "M6",
}
# 常见别名 (Xbox 叫法 / 键盘方向名), 只用于 map 输入, 不影响回读显示
GP_ALIASES = {
    "lb": 6, "rb": 7, "lt": 8, "rt": 9,
    "back": 10, "select": 10, "start": 11,
    "guide": 12, "capture": 15,
    "dpad_up": 16, "dpad_down": 17, "dpad_left": 18, "dpad_right": 19,
}
# App 侧 GamepadKey.rawValue（仅供对照，不要用它解析设备读回的 gp）
GP_KEYS_APP = {
    1: "A", 2: "B", 3: "X", 4: "Y",
    5: "L1", 6: "R1", 7: "L2", 8: "R2",
    9: "Select", 10: "Start", 11: "L3", 12: "R3",
    13: "Down", 14: "Up", 15: "Right", 16: "Left",
    17: "Home", 18: "L3D", 19: "R3D",
    20: "L4", 21: "R4", 22: "L5", 23: "R5",
    92: "Sensor", 93: "Minus", 94: "Plus", 95: "CAP", 96: "Turbo",
    97: "ML", 98: "MR", 99: "Mode", 100: "Fn",
    101: "SL", 102: "SR",
    103: "M1", 104: "M2", 105: "M3", 106: "M4", 107: "M5", 108: "M6",
}
GP_NAME2CODE = {v.lower(): k for k, v in GP_KEYS.items()}
GP_NAME2CODE.update(GP_ALIASES)


def parse_kb_action(spec: str):
    """kb:enter / kb:0x28 / kb:enter,shift → (主键码, 次键码)"""
    parts = spec.split(",")
    codes = []
    for p in parts:
        p = p.strip().lower()
        if p in KB_NAME2CODE:
            codes.append(KB_NAME2CODE[p])
        elif p.startswith("0x"):
            codes.append(int(p, 16))
        else:
            raise ValueError("未知键名: %s (可用: %s 或 0xNN)" % (p, ",".join(sorted(KB_NAME2CODE))))
    if not codes or len(codes) > 2:
        raise ValueError("kb 需要 1-2 个键: kb:enter,shift")
    return (codes + [0])[:2]


def parse_action(action: str):
    """动作 → (section, entry字段dict)"""
    if ":" not in action:
        raise ValueError("动作格式: kb:enter | cs:next | mouse:click | mouse:x=12,y=0 | mt:left")
    kind, spec = action.split(":", 1)
    kind = kind.strip().lower()
    spec = spec.strip()
    if kind == "kb":
        c1, c2 = parse_kb_action(spec)
        return "kb", {"fn": 0, "kb": Ext(0, bytes([c1, c2, 0]))}
    if kind == "cs":
        v = CS_NAME2CODE.get(spec.lower())
        if v is None:
            v = int(spec, 16 if spec.lower().startswith("0x") else 10)
        return "cs", {"cs": v}
    if kind == "mouse":
        e = {"but": 0, "w": 0, "x": 0, "y": 0}
        if spec in ("click", "left"):
            e["but"] = 0x01
        elif spec == "right":
            e["but"] = 0x02
        else:
            for kv in spec.split(","):
                k, v = kv.split("=")
                e[k.strip()] = int(v.strip(), 0)
        return "mouse", e
    if kind == "mt":
        e = {"mode": 1, "times": 1, "period": 10, "sidx": 0, "sidy": 0, "x": 0, "y": 0}
        if spec in ("left", "right"):
            e["sidx"] = -1 if spec == "left" else 1
        elif spec in ("up", "down"):
            e["sidy"] = -1 if spec == "up" else 1
        else:
            for kv in spec.split(","):
                k, v = kv.split("=")
                e[k.strip()] = int(v.strip(), 0)
        return "mt", e
    if kind in ("xinput", "dinput"):
        # xinput:up / xinput:14 / xinput:up,times=5  → {"gp": 14, "times": 5}
        e = {"gp": 0, "times": 0}
        for kv in spec.split(","):
            kv = kv.strip()
            if "=" in kv:
                k, v = kv.split("=", 1)
                e[k.strip()] = int(v.strip(), 0)
            else:
                code = GP_NAME2CODE.get(kv.lower())
                if code is None:
                    code = int(kv, 0)
                e["gp"] = code
        return kind, e
    raise ValueError("未知动作类型: %s" % kind)


def decode_kb_entry(e):
    kb = e.get("kb")
    if isinstance(kb, Ext) and len(kb.data) >= 2:
        names = [KB_KEYS.get(kb.data[0], "0x%02X" % kb.data[0])]
        if kb.data[1]:
            names.append(KB_KEYS.get(kb.data[1], "0x%02X" % kb.data[1]))
        return "+".join(names)
    return repr(kb)


def decode_cs_entry(e):
    v = e.get("cs", 0)
    return "%s (0x%02X)" % (CS_KEYS.get(v, "?"), v)


def decode_mouse_entry(e):
    return "but=%s x=%s y=%s w=%s" % (e.get("but"), e.get("x"), e.get("y"), e.get("w"))


def decode_mt_entry(e):
    return "mode=%s times=%s period=%s sid=(%s,%s) x=%s y=%s" % (
        e.get("mode"), e.get("times"), e.get("period"), e.get("sidx"), e.get("sidy"),
        e.get("x"), e.get("y"))


def decode_gp_entry(e):
    """[xinput]/[dinput] 条目。gp = GamepadKey rawValue, times = 连发/宏次数。"""
    v = e.get("gp", 0)
    name = GP_KEYS.get(v, "?")
    return "gp=%d(%s) times=%s" % (v, name, e.get("times"))


def decode_sleep(resp):
    m = resp.get("map", resp) if isinstance(resp, dict) else {}
    if isinstance(m, dict) and "map" in m:
        m = m["map"]
    items = m if isinstance(m, list) else [m]
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        d, c = it.get("discon"), it.get("con")
        warn = ""
        if d == 0 or c == 0:
            warn = "  ⚠️ 含 0 值, 固件会开机即休眠! 立即改回 ≥1"
        out.append("断开后 %s 分钟 / 连接空闲 %s 分钟 (范围 1-255)%s" % (d, c, warn))
    return "; ".join(out)


def decode_screen(resp):
    m = resp.get("map", resp) if isinstance(resp, dict) else {}
    if isinstance(m, dict) and "map" in m:
        m = m["map"]
    items = m if isinstance(m, list) else [m]
    return "; ".join(
        "ios(%s,%s) andr(%s,%s) ver=%s" % (
            it.get("ios_x"), it.get("ios_y"), it.get("andr_x"), it.get("andr_y"), it.get("ios_ver"))
        for it in items if isinstance(it, dict))


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def cli_dump(c: L1161Client, out_path=None):
    data = {"_meta": {"time": datetime.now().isoformat()}, "info": c.get_info()}
    for sec in c.SECTIONS:
        try:
            data[sec] = c.get(sec)
        except Exception as e:
            data[sec] = {"error": str(e)}
    out_path = out_path or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "l1161_dump_%s.json" % datetime.now().strftime("%Y%m%d_%H%M%S"))

    def _default(o):
        if isinstance(o, Ext):
            return {"_ext": [o.type, o.data.hex()]}
        if isinstance(o, bytes):
            return o.hex()
        return str(o)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=_default)
    print("已备份 → %s" % out_path)
    return out_path


def cli_mode(c: L1161Client):
    r = c.mode_report()
    info = c.get_info()
    print("MAC            : %s" % (r.get("mac") or "?"))
    print("广播名 (0x2A00): %r" % r.get("name"))
    print("Appearance     : %s  %s" % (r.get("appearance") or "?",
                                       r.get("appearance_name") or "?"))
    if r.get("pnp"):
        print("PnP ID (0x2A50): %s  %s" % (r["pnp"], r.get("pnp_name") or ""))
    hid_list = r.get("hid")
    if hid_list is None:
        print("Windows HID 层 : (hidapi 不可用)")
    elif not hid_list:
        print("Windows HID 层 : (未找到对应 MAC 的 HID 节点 — 按一下笔让系统完成枚举)")
    else:
        print("Windows HID 层 :")
        for desc, prod in hid_list:
            print("     %-28s product=%r" % (desc, prod))
    try:
        b = c.battery()
        print("电量           : %d%%" % b["level"])
    except Exception as e:
        print("电量           : (%s)" % str(e)[:50])
    print("ret_info       : mode_name=%r version=0x%04X  ← mode_name 恒为 mt_IINE, 与模式无关"
          % (info.get("mode_name"), int(info.get("version") or 0)))
    print("")
    print("结论: %s" % r["verdict"])


def cli_keys(c: L1161Client):
    for sec, dec in (("kb", decode_kb_entry), ("cs", decode_cs_entry),
                     ("mouse", decode_mouse_entry), ("mt", decode_mt_entry),
                     ("xinput", decode_gp_entry), ("dinput", decode_gp_entry)):
        try:
            entries = c._entries_of(c.get(sec))
        except Exception as e:
            print("[%s] 读取失败: %s" % (sec, e))
            continue
        print("[%s] %d 项" % (sec, len(entries)))
        for e in entries:
            if isinstance(e, dict):
                print("  key=%-4s → %s" % (e.get("key"), dec(e)))
    try:
        print("[sleep] %s" % decode_sleep(c.get("sleep")))
    except Exception as e:
        print("[sleep] 读取失败: %s" % e)
    try:
        print("[screen] %s" % decode_screen(c.get("screen")))
    except Exception as e:
        print("[screen] 读取失败: %s" % e)


_KV_BASE = {
    "kb": lambda k: {"key": k, "fn": 0, "kb": Ext(0, bytes([0, 0, 0]))},
    "cs": lambda k: {"key": k, "cs": 0},
    "mouse": lambda k: {"key": k, "but": 0, "w": 0, "x": 0, "y": 0},
    "mt": lambda k: {"key": k, "mode": 1, "times": 1, "period": 10,
                     "sidx": 0, "sidy": 0, "x": 0, "y": 0},
    "xinput": lambda k: {"key": k, "gp": k, "times": 0},
    "dinput": lambda k: {"key": k, "gp": k, "times": 0},
}


def cli_map_multi(c: L1161Client, specs, backup=True):
    """specs = [(key_no, action_str), ...]。按 section 分组, 每组一次 set_*
    (整节回写); 写前备份, 写后回读验证。"""
    if backup:
        cli_dump(c)
    by_sec = {}
    for key_no, action in specs:
        section, fields = parse_action(action)
        by_sec.setdefault(section, []).append((key_no, fields))

    results = {}
    for section, items in by_sec.items():
        cur = c._entries_of(c.get(section))
        for key_no, fields in items:
            entry = None
            for e in cur:
                if isinstance(e, dict) and e.get("key") == key_no:
                    entry = e
                    break
            if entry is None:
                entry = _KV_BASE[section](key_no)
                cur.append(entry)
            entry.update(fields)
            print("[map] %s: key=%d → %s" % (section, key_no, fields))
        c.set_entries(section, cur)
        try:
            new = c._entries_of(c.get(section))
            results[section] = new
            for key_no, _ in items:
                for e in new:
                    if isinstance(e, dict) and e.get("key") == key_no:
                        print("[map] 回读 %s key=%d: %r" % (section, key_no, e))
                        break
        except Exception as e:
            print("[map] 回读失败(可忽略): %s" % e)
    return results


def cli_map(c: L1161Client, key_no: int, action: str, backup=True):
    return cli_map_multi(c, [(key_no, action)], backup=backup)


def _parse_map_specs(args):
    """`map 0 kb:c 1 kb:d [--nobackup]` → (specs, backup)"""
    args = list(args)
    backup = True
    if "--nobackup" in args:
        args.remove("--nobackup")
        backup = False
    if len(args) % 2:
        raise ValueError("map 参数需成对: <键号> <动作> [<键号> <动作> ...]")
    specs = []
    for i in range(0, len(args), 2):
        specs.append((int(args[i], 0), args[i + 1]))
    return specs, backup


def cmd_shell(c: L1161Client):
    print("交互模式, help 查看命令, quit 退出")
    while True:
        try:
            line = input("l1161> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        parts = line.split()
        cmd = parts[0].lower()
        try:
            if cmd in ("quit", "exit", "q"):
                break
            elif cmd == "info":
                print(json.dumps(c.get_info(), ensure_ascii=False, default=str, indent=2))
            elif cmd == "get":
                sec = parts[1] if len(parts) > 1 else "all"
                data = c.get_all() if sec == "all" else c.get(sec)
                print(json.dumps(data, ensure_ascii=False, default=str, indent=2))
            elif cmd in ("keys", "battery", "bat"):
                if cmd == "keys":
                    cli_keys(c)
                else:
                    print(json.dumps(c.battery(), ensure_ascii=False, indent=2))
            elif cmd == "dump":
                cli_dump(c, parts[1] if len(parts) > 1 else None)
            elif cmd == "map" and len(parts) >= 3:
                specs = _parse_map_specs(parts[1:])
                cli_map_multi(c, specs)
            elif cmd == "restore":
                c.restore()
                print("已发送 set_restore (恢复出厂)")
            elif cmd == "set" and len(parts) >= 3:
                sec = parts[1]
                kvs = dict(p.split("=", 1) for p in parts[2:])
                if sec == "screen":
                    entry = {k: int(v, 0) for k, v in kvs.items()}
                    c.request("set_screen", {"map": [entry]}, timeout=2.0, expect_response=False)
                else:
                    raise ValueError("shell set 暂只支持 screen, 其它请用 map")
            elif cmd == "raw":
                data = bytes.fromhex("".join(parts[1:]))
                log_tx(data, "raw")
                c.t.send_frames([data])
                holder = queue.Queue()
                c.t.poll(c.asm, 3.0, holder)
                p = holder.get()
                print("响应:", p.hex(" ") if p else "(无)")
            elif cmd == "mode":
                cli_mode(c)
            elif cmd == "help":
                print("info | mode | battery | get <sec|all> | keys | dump [f] | restore |")
                print("map <key> <action> [<key> <action> ...] [--nobackup] |")
                print("set screen k=v,... | raw <hex> | quit")
            else:
                print("未知命令, help 查看")
        except Exception as e:
            print("错误: %s" % e)
    c.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "scan":
        ble_scan()
        return 0

    addr = None
    if re.match(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$", argv[0]):
        addr = argv[0]
        argv = argv[1:]
        c = L1161Client.connect_auto(ble_addr=addr, prefer_usb=False)
    else:
        c = L1161Client.connect_auto()

    action = argv[0] if argv else "shell"
    try:
        if action == "info":
            print(json.dumps(c.get_info(), ensure_ascii=False, default=str, indent=2))
        elif action == "dump":
            cli_dump(c, argv[1] if len(argv) > 1 else None)
        elif action in ("battery", "bat"):
            b = c.battery()
            print("电量: %d%%   (原始特征值: %s)" % (b["level"], b["raw"]))
        elif action == "mode":
            cli_mode(c)
        elif action == "keys":
            cli_keys(c)
        elif action == "map" and len(argv) >= 3:
            specs, backup = _parse_map_specs(argv[1:])
            cli_map_multi(c, specs, backup=backup)
        elif action == "restore":
            cli_dump(c)
            c.restore()
            print("已发送 set_restore (恢复出厂)")
        elif action == "get":
            sec = argv[1] if len(argv) > 1 else "all"
            data = c.get_all() if sec == "all" else c.get(sec)
            print(json.dumps(data, ensure_ascii=False, default=str, indent=2))
        elif action == "shell":
            cmd_shell(c)
            return 0
        else:
            print("未知命令: %s" % action)
            return 1
    finally:
        try:
            c.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
