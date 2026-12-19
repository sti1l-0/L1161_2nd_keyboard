#!/usr/bin/env python3
"""
L1161 固件补丁: reader 槽位 → keyboard 行为
==========================================
补丁 1 (名字): app.bin 0x7130  ldimm32 imm 0x01E212E6("IINE_reader") -> 0x01E2130B("IINE_keyboard")
补丁 2 (HID 映射): app.bin 0xABF8  ldimm32 imm 0x01E2292C(reader 复合映射) -> 0x01E2272A(键盘映射)
两处均为 6 字节 ldimm32 ([0xC0|rd, 0xFF, imm32le]) 的立即数部分, 等长替换, 指令长度不变。
app.bin 在 app_area 内偏移 0x120。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ufw_rebuild import rebuild, UFWDecryptor, decrypt_blocks

APP_AREA_OFF = 0x120  # app.bin 在 app_area 内的偏移

PATCHES = [
    # (app.bin 偏移, 旧字节, 新字节, 说明)
    (0x7130, bytes.fromhex("e612e201"), bytes.fromhex("0b13e201"),
     "名字: IINE_reader -> IINE_keyboard"),
    (0xABF8, bytes.fromhex("2c29e201"), bytes.fromhex("2a27e201"),
     "HID映射: reader复合(0x1E2292C) -> 键盘(0x1E2272A)"),
]


def patch_app_bin(app_bin):
    buf = bytearray(app_bin)
    for off, old, new, note in PATCHES:
        actual = bytes(buf[off:off+len(old)])
        if actual != old:
            raise SystemExit(f"补丁点校验失败 @0x{off:X} ({note}): "
                             f"期望 {old.hex()} 实际 {actual.hex()}")
        buf[off:off+len(new)] = new
        print(f"  已补丁 app.bin 0x{off:X}: {old.hex()} -> {new.hex()}  ({note})")
    return bytes(buf)


def patch_func(app_area, preOTA, endA):
    app_bin = bytes(app_area[APP_AREA_OFF:APP_AREA_OFF + 0x308A8])
    if len(app_bin) != 0x308A8:
        raise SystemExit(f"app.bin 尺寸异常: {len(app_bin)}")
    patched = patch_app_bin(app_bin)
    app_area[APP_AREA_OFF:APP_AREA_OFF + 0x308A8] = patched
    return app_area, preOTA, endA


def main():
    src = r"D:\User\Desktop\l1161\extracted\L1161_firmware\L1161_L1162_IINE-reader.ufw"
    dst = r"D:\User\Desktop\l1161\release\firmware\L1161_reader2keyboard.ufw"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    print("== 应用补丁并重打包 ==")
    rebuild(src, dst, patch_func)

    # 验证: 解密输出文件, 确认补丁字节已落位
    print("== 回读验证 ==")
    d = UFWDecryptor(dst)
    app_area = decrypt_blocks(bytes(d.data[0x2400:0x340ba]), 0)
    app_bin = bytes(app_area[APP_AREA_OFF:APP_AREA_OFF + 0x308A8])
    ok = True
    for off, old, new, note in PATCHES:
        got = app_bin[off:off+len(new)]
        status = "OK " if got == new else "FAIL"
        if got != new:
            ok = False
        print(f"  [{status}] app.bin 0x{off:X} = {got.hex()} ({note})")
    print("验证" + ("通过 ✅" if ok else "失败 ❌"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
