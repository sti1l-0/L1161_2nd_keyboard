#!/usr/bin/env python3
"""
L1161 (IINE-reader) 固件修改+重打包工具
=========================================
流程: 解密全部区域 → 应用修改 → 重新加密 → 更新目录 hash → 输出 .ufw
hash 结构: [CRC16-XMODEM(内容) 高16位][未知 低16位], 修改后高16位自动重算
"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cd03 import cd03_encode
from ufw_decrypt import UFWDecryptor, decrypt_blocks, BASE

MAGIC_TAIL = bytes.fromhex('139265367342')


def crc16_xmodem(b):
    c = 0
    for x in b:
        c ^= x << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xffff if c & 0x8000 else (c << 1) & 0xffff
    return c


def re_encrypt(buf, start_off, base=BASE):
    out = bytearray()
    off = start_off
    for i in range(0, len(buf), 0x20):
        chunk = buf[i:i+0x20]
        st = ((off >> 2) & 0xffff) ^ base
        out += cd03_encode(bytes(chunk), st)
        off += len(chunk)
    return bytes(out)


def rebuild(orig_path, out_path, patch_func, verbose=True):
    """patch_func(app_area, preOTA, endA) -> (new_app_area, new_preOTA, new_endA)
    返回修改后的解密内容; 本函数负责重加密+替换+更新hash"""
    d = UFWDecryptor(orig_path)
    data = bytearray(d.data)

    # 1. 解密
    app_area = bytearray(decrypt_blocks(bytes(data[0x2400:0x340ba]), 0))
    preOTA = bytearray(decrypt_blocks(bytes(data[0x34400:0x346c0]), 0x34400))
    endA = bytearray(decrypt_blocks(bytes(data[0x6a400:0x6ba00]), 0x6a400))

    # 2. 应用修改
    if patch_func:
        new_app, new_pre, new_end = patch_func(app_area, preOTA, endA)
        app_area, preOTA, endA = bytearray(new_app), bytearray(new_pre), bytearray(new_end)

    # 3. 更新 app_area 目录 hash:
    #    每个 32 字节目录条目: [lo: head_crc16(ent[2:32])][hi: data_crc16][addr][len][flags][name]
    def update_dir_hashes(area, label='Copy A'):
        # 3a. 先更新子条目 (app.bin / cfg_tool.bin 等)
        for idx in range(0x20, 0x100, 0x20):
            name = bytes(area[idx+16:idx+32]).split(b'\x00')[0]
            if not name:
                break
            addr = struct.unpack('<I', bytes(area[idx+4:idx+8]))[0]
            ln = struct.unpack('<I', bytes(area[idx+8:idx+12]))[0]
            old_lo, old_hi = struct.unpack('<HH', bytes(area[idx:idx+4]))
            if old_hi == 0xffff or addr >= len(area):
                continue
            start, end = addr, min(len(area), addr + ln)
            if end <= start:
                continue
            hi = crc16_xmodem(bytes(area[start:end]))
            area[idx+2:idx+4] = struct.pack('<H', hi)
            lo = crc16_xmodem(bytes(area[idx+2:idx+32]))
            area[idx:idx+2] = struct.pack('<H', lo)
            if verbose and (hi != old_hi or lo != old_lo):
                print(f'  [{label}] {name.decode():16s} hash {(old_hi<<16)|old_lo:08x} -> {(hi<<16)|lo:08x} (data={hi:04x}, head={lo:04x})')

        # 3b. 再更新 app_area_head (idx=0): hi = crc16(area[0x20:ln]), lo = crc16(area[2:32])
        head_name = bytes(area[16:32]).split(b'\x00')[0]
        if head_name == b'app_area_head':
            head_ln = struct.unpack('<I', bytes(area[8:12]))[0]
            old_lo, old_hi = struct.unpack('<HH', bytes(area[0:4]))
            hi = crc16_xmodem(bytes(area[0x20:min(len(area), head_ln)]))
            area[2:4] = struct.pack('<H', hi)
            lo = crc16_xmodem(bytes(area[2:32]))
            area[0:2] = struct.pack('<H', lo)
            if verbose and (hi != old_hi or lo != old_lo):
                print(f'  [{label}] {head_name.decode():16s} hash {(old_hi<<16)|old_lo:08x} -> {(hi<<16)|lo:08x} (data={hi:04x}, head={lo:04x})')

    update_dir_hashes(app_area, 'Copy A')

    # 4. 重加密并替换 app_area (保留 0x34400..EOF 100% 原厂不动，保护出厂 RF 校准/MAC/VM)
    data[0x2400:0x340ba] = re_encrypt(bytes(app_area), 0)

    # 5. 更新外层 UFW 校验链 (Entry 0 flash.bin CRC16 -> Entry List CRC16 -> Header CRC16)
    e0 = bytearray(cd03_encode(bytes(data[0x40:0x90]), 0xffff))
    old_flash_crc = struct.unpack('<I', bytes(e0[4:8]))[0]
    flash_crc = crc16_xmodem(bytes(data[0x400:0x400 + 212992]))
    e0[4:8] = struct.pack('<I', flash_crc)
    data[0x40:0x90] = cd03_encode(bytes(e0), 0xffff)
    if verbose and flash_crc != old_flash_crc:
        print(f'  [UFW] Entry 0 flash_crc {old_flash_crc:04x} -> {flash_crc:04x}')

    hdr = bytearray(cd03_encode(bytes(data[0x00:0x40]), 0xffff))
    numents = struct.unpack('<H', bytes(hdr[8:10]))[0]
    headersize = 0x40 + numents * 0x50
    old_list_crc = struct.unpack('<H', bytes(hdr[2:4]))[0]
    list_crc = crc16_xmodem(bytes(data[0x40:headersize]))
    hdr[2:4] = struct.pack('<H', list_crc)
    old_hdr_crc = struct.unpack('<H', bytes(hdr[0:2]))[0]
    hdr_crc = crc16_xmodem(bytes(hdr[2:0x40]))
    hdr[0:2] = struct.pack('<H', hdr_crc)
    data[0x00:0x40] = cd03_encode(bytes(hdr), 0xffff)
    if verbose and (list_crc != old_list_crc or hdr_crc != old_hdr_crc):
        print(f'  [UFW] Header list_crc={list_crc:04x}, hdr_crc={hdr_crc:04x}')

    # 6. 写文件
    open(out_path, 'wb').write(bytes(data))
    if verbose:
        print(f'已输出: {out_path} ({len(data)} 字节)')
    return bytes(data)


if __name__ == '__main__':
    src = sys.argv[1]
    dst = sys.argv[2]
    patch = None  # 由调用方注入
    if len(sys.argv) > 3:
        mod_file = sys.argv[3]  # 可选的修改描述: "区域,偏移,旧字节,新字节"
    rebuild(src, dst, patch)
