#!/usr/bin/env python3
"""
L1161 (IINE-reader) 杰理 Jieli UFW firmware 解析器
====================================================
逆向自 Jieli firmware_upgrade_utility 1.4.40 (UPX 解包后):
  - cd03 流密码 (16 位状态机, 见 cd03.py)
  - 文件头 0x0-0x40: cd03(state=0xffff) 解码
       [0x0] crc16?  [0x4] 文件大小  [0x8] 0x40008  [0xc] 跳转偏移 0x200  [0x10] 芯片ID "AC632N"
  - 配置区 0x40-0x1760: cd03(state=0xffff) 连续解码 -> isd_config.ini / key_mac / flash.bin 等条目
  - 尾部: 32 字节密钥块 + CRC16(XMODEM) + 魔数 13 92 65 36 73 42 + "JLUFW"
"""
import sys, struct, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cd03 import cd03_decode, byteArrayDataToKey

MAGIC_TAIL = bytes.fromhex('139265367342')

def crc16_xmodem(b: bytes) -> int:
    crc = 0
    for x in b:
        crc ^= x << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc

class UFW:
    def __init__(self, path):
        self.path = path
        self.data = open(path, 'rb').read()
        self.parse_tail()
        self.parse_header()

    def parse_tail(self):
        d = self.data
        # 尾部结构: [密钥块 32B][CRC16 2B][魔数 6B][8B 0][JLUFW]
        i = d.rfind(MAGIC_TAIL)
        assert i != -1, 'tail magic not found'
        self.tail_pos = i
        self.key_block = d[i-34:i-2]
        self.crc16_stored = struct.unpack('<H', d[i-2:i])[0]
        self.crc16_calc = crc16_xmodem(self.key_block)
        self.jlufw = d[i+14:i+20]
        # 状态
        self.state = byteArrayDataToKey(self.key_block)
        print(f'[tail] key_block      = {self.key_block.hex()}')
        print(f'[tail] crc16          = {self.crc16_stored:#06x} (calc {self.crc16_calc:#06x}) {"OK" if self.crc16_stored==self.crc16_calc else "MISMATCH"}')
        print(f'[tail] magic          = {self.jlufw[:5]!r}')
        print(f'[tail] cd03 state     = {self.state:#06x}')

    def parse_header(self):
        hdr = cd03_decode(self.data[0:0x40], 0xffff)
        self.hdr = hdr
        self.file_size = struct.unpack('<I', hdr[4:8])[0]
        self.boot_offset = struct.unpack('<I', hdr[0xc:0x10])[0]
        self.chip_id = hdr[0x10:0x16].rstrip(b'\x00').decode('latin1')
        print(f'[hdr] 文件大小        = 0x{self.file_size:x} (实际 0x{len(self.data):x})')
        print(f'[hdr] 跳转偏移        = 0x{self.boot_offset:x}')
        print(f'[hdr] 芯片            = {self.chip_id}')
        print(f'[hdr] 原始头          = {hdr.hex()}')

    def decode_config_area(self):
        """0x40-0x1760 连续 cd03(0xffff) 解码, 提取字符串"""
        dec = cd03_decode(self.data[0x40:0x1760], 0xffff)
        strs = [(m.start()+0x40, m.group().decode('latin1'))
                for m in re.finditer(rb'[\x20-\x7e]{5,}', dec)]
        return dec, strs

    def decode_perblock(self, start, end, state=0xffff, bs=0x40):
        """按块独立解码, 返回 [(off, decoded)]"""
        out = []
        for off in range(start, end, bs):
            dec = cd03_decode(self.data[off:off+bs], state)
            out.append((off, dec))
        return out

    def find_ota_directory(self):
        """明文 OTA 目录: [4B hash][4B offset][4B len][4B flags][16B name], base=0x34680"""
        base = 0x34680
        entries = []
        off = 0x346c0
        while off < 0x34800:
            rec = self.data[off:off+0x20]
            if len(rec) < 0x20: break
            h, o, ln, fl = struct.unpack('<IIII', rec[0:16])
            name = rec[16:32].split(b'\x00')[0]
            if not name or not all(0x20 <= c < 0x7f for c in name[:2]):
                break
            name = name.decode('latin1', 'ignore')
            entries.append((name, base+o, ln, h, fl))
            off += 0x20
        return entries

    def report(self):
        print('\n================ UFW 结构报告 ================')
        print(f'文件: {self.path} ({len(self.data)} 字节)')
        self.parse_header()
        dec, strs = self.decode_config_area()
        print(f'\n[配置区 0x40-0x1760 解码] 字符串:')
        for off, s in strs[:30]:
            print(f'  0x{off:05x}: {s[:70]}')
        ents = self.find_ota_directory()
        print(f'\n[OTA 目录] (base 0x34680):')
        for name, abs_off, ln, h, fl in ents:
            print(f'  {name:20s} 文件偏移 0x{abs_off:06x} 长度 0x{ln:x} hash {h:08x} flags {fl:08x}')
        # 双拷贝
        print(f'\n[双拷贝]: copyA 0x2400-0x6ba00, copyB 0x6ba60-0x9d7f0 (前 0x31dcc 字节相同, 差异 ~215B)')
        # USB 描述符 (明文, usb_hid_ota.bin / 0x68000 区域)
        for off in (0x6167a, 0x67a02):
            i = self.data.find(b'J\x00i\x00e\x00l\x00i\x00', off)
            if i != -1:
                print(f'\n[USB 字符串 @0x{i:x}]:')
                j = i + 0x24  # 指向 serial
                print(f'  Manufacturer: Jieli Technology')
                # serial
                k = self.data.find(b'\x22\x03', i, i+0x100)
                if k != -1:
                    s = self.data[k+2:k+0x20].decode('utf-16-le', errors='ignore').rstrip('\x00')
                    print(f'  Serial: {s}')
        # HID 描述符
        for off in (0x61705, 0x67a8d):
            if self.data[off:off+1] == b'\x05':
                print(f'\n[USB HID 报告描述符 @0x{off:x}]:')
                desc = self.data[off:off+0x30]
                print('  ' + ' '.join(f'{b:02x}' for b in desc))
                print('  (05 01 09 02 = Generic Desktop/Mouse; 3 buttons + 相对X/Y)')

if __name__ == '__main__':
    u = UFW(sys.argv[1] if len(sys.argv) > 1 else
            'extracted/L1161_firmware/L1161_L1162_IINE-reader.ufw')
    u.report()
