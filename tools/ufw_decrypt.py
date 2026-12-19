#!/usr/bin/env python3
"""
L1161 (IINE-reader) Jieli UFW 完整解密器
==========================================
逆向自 firmware_upgrade_utility 1.4.40:
  - cd03 流密码 (jl_crypto::cd03_crc_encode @0x439c60)
  - JL_PACKAGE_FORMAT_COMMON::decrypt: 0x20 字节块, 每块状态 = (offset>>2) ^ base
    其中 offset 对 app 区域从 0 计, 对 config 区域用文件绝对偏移
  - 状态 base = byteArrayDataToKey(尾部 32B 密钥块) = 0x190D
  - 文件头/配置区为连续 cd03(state=0xffff)
"""
import sys, os, struct

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cd03 import cd03_decode, cd03_encode, byteArrayDataToKey

MAGIC_TAIL = bytes.fromhex('139265367342')
BASE = 0x190d


def decrypt_blocks(buf, start_off, base=BASE):
    """按 0x20 字节块解码: state = ((start_off + i*0x20) >> 2) ^ base"""
    out = bytearray()
    off = start_off
    for i in range(0, len(buf), 0x20):
        chunk = buf[i:i+0x20]
        st = ((off >> 2) & 0xffff) ^ base
        out += cd03_encode(bytes(chunk), st)
        off += len(chunk)
    return bytes(out)


def decrypt_blocks_cont(buf, start_off, base=BASE):
    """连续解码变体 (offset 不随块重置为块内偏移, 而是连续递增)"""
    out = bytearray()
    off = start_off
    for i in range(0, len(buf), 0x20):
        chunk = buf[i:i+0x20]
        st = ((off >> 2) & 0xffff) ^ base
        out += cd03_encode(bytes(chunk), st)
        off += len(chunk)
    return bytes(out)


class UFWDecryptor:
    def __init__(self, path):
        self.data = open(path, 'rb').read()
        self.key_block, self.crc, self.state = self.parse_tail()

    def parse_tail(self):
        d = self.data
        i = d.rfind(MAGIC_TAIL)
        kb = d[i-34:i-2]
        crc = struct.unpack('<H', d[i-2:i])[0]
        return kb, crc, byteArrayDataToKey(kb)

    def decrypt_all(self):
        out = {}
        # 1. 文件头 + 配置区: 连续 cd03(0xffff)
        out['header'] = cd03_decode(self.data[0:0x40], 0xffff)
        # 2. Copy A app 区域: 0x20 块, offset 从 0
        out['app_area'] = decrypt_blocks(self.data[0x2400:0x340ba], 0)
        # 3. preOTA 配置: 0x20 块, offset = 文件偏移
        out['preOTA_cfg'] = decrypt_blocks(self.data[0x34400:0x346c0], 0x34400)
        # 4. endA: 0x20 块, offset = 文件偏移
        out['endA'] = decrypt_blocks(self.data[0x6a400:0x6ba00], 0x6a400)
        # 5. Copy B = Copy A 的副本
        out['copyB'] = decrypt_blocks(self.data[0x6ba60:0x9d7f0], 0)
        return out

    def save(self, outdir):
        os.makedirs(outdir, exist_ok=True)
        res = self.decrypt_all()
        for name, buf in res.items():
            p = os.path.join(outdir, f'{name}.bin')
            open(p, 'wb').write(buf)
            print(f'{p}: {len(buf)} bytes')
        # 提取 app.bin (从 app_area 的 offset 0x120 开始)
        app = res['app_area']
        # 目录: app.bin @ addr 0x120, len 0x308a8
        open(os.path.join(outdir, 'app.bin'), 'wb').write(app[0x120:0x120+0x308a8])
        print(f'{outdir}/app.bin: app 代码 (flash 0x1e00120)')
        return res


if __name__ == '__main__':
    fw = sys.argv[1] if len(sys.argv) > 1 else 'extracted/L1161_firmware/L1161_L1162_IINE-reader.ufw'
    outdir = sys.argv[2] if len(sys.argv) > 2 else 'extracted/decrypted'
    d = UFWDecryptor(fw)
    print(f'key_block = {d.key_block.hex()}')
    print(f'crc16     = {d.crc:#06x}  state = {d.state:#06x}')
    d.save(outdir)
