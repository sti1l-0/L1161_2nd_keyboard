#!/usr/bin/env python3
"""
L1161 固件补丁 v4 (完整闭环实证版): cs (IINE_control) → 独立第二套全功能键盘
=============================================================================
经官方 q32s llvm-objdump 完整反汇编验证的端到端链路:
  1. [0x0ABE2] 90 71 -> 50 74
     cs 档位 HID 报告描述符长度: 25B (Consumer) -> 69B (标准 Keyboard, Report ID 2)
  2. [0x0ABE8] b1 27 e2 01 -> 2a 27 e2 01
     cs 档位 HID 报告描述符指针: 0x01E227B1 (Consumer) -> 0x01E2272A (标准 Keyboard)
  3. [0x0E456] 2c f3 7b 10 -> 2c f3 7d 11
     主发送循环中 IINE_control (bit12=4096) 分支跳转目标:
       0x0E550 (Consumer 发送器, 只发 Report ID 5)
       -> 0x0E754 (完整 Keyboard 发送器, 调用 0x0C6F8 聚合 + 0x0C002 发 Report ID 2 -> GATT 0x002B)
     已核验 0x0E456 与 0x0E51C (IINE_keyboard) 入口寄存器 r0/r4/r9/r10/r14/sp 完全一致。
  4. [0x0C725] 51 -> 0e
     按键聚合函数 0x0C6F8 的 tbb [r2] 跳转表 (0x0C722..0x0C725):
       type==4 (Consumer) 从 0x0C7C4 路由至 0x0C73E (完整 Keyboard 聚合分支，支持修饰键 + 6键无冲！)
  5. [0x22A1C..0x22ADC] cs 默认键表 (保留 type=0x04，与原厂 set_cs/get_cs 100% 兼容)
     预填 6 个真实实体键 (A/B/上/下/左/右) 为键盘默认值，清零无用的 Key 20。

零侵入保证:
  - 完全不修改 set_cs / get_cs / set_restore 协议代码
  - 完全不影响 IINE_keyboard / IINE_mouse / IINE_phone (触摸) / Xbox 模式
  - 键码编码: cs = (hid_keycode << 8) | modifier_mask
    * 低 8 位 (entry[2]) = 修饰键 (0x01=LCtrl, 0x02=LShift, 0x04=LAlt, 0x08=LWin)
    * 高 8 位 (entry[3]) = HID 键盘码 (0x04=A, 0x28=Enter, 0x2C=Space, 0x4F~0x52=方向键等)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ufw_rebuild import rebuild, UFWDecryptor, decrypt_blocks

APP_AREA_OFF = 0x120

PATCHES = [
    (0x0ABE2, bytes.fromhex("9071"), bytes.fromhex("5074"),
     "cs HID 描述符长度: 25B -> 69B Keyboard"),
    (0x0ABE8, bytes.fromhex("b127e201"), bytes.fromhex("2a27e201"),
     "cs HID 描述符指针: Consumer -> Keyboard (0x1E2272A)"),
    (0x0E456, bytes.fromhex("2cf37b10"), bytes.fromhex("2cf37d11"),
     "IINE_control 发送分支: 0x0E550(Consumer) -> 0x0E754(Keyboard Report ID 2)"),
    (0x0C725, bytes.fromhex("51"), bytes.fromhex("0e"),
     "按键聚合 tbb[3] (type==4): 0x0C7C4(Consumer) -> 0x0C73E(Keyboard 含修饰键+6键无冲)"),
]

# cs 默认键表 (0x22A1C, 32 entries x 6 bytes, type=0x04 保证原厂 get_cs 完整返回 6 键)
CS_DEFAULT_KEYS = {
    0:  (0x00, 0x28),  # A     -> Enter
    1:  (0x00, 0x2C),  # B     -> Space
    16: (0x00, 0x52),  # Up    -> Up Arrow
    17: (0x00, 0x51),  # Down  -> Down Arrow
    18: (0x00, 0x50),  # Left  -> Left Arrow
    19: (0x00, 0x4F),  # Right -> Right Arrow
}


def build_cs_default_table():
    tbl = bytearray(32 * 6)
    for key_idx, (mod, keycode) in CS_DEFAULT_KEYS.items():
        off = key_idx * 6
        tbl[off:off+6] = bytes([0x04, 0x00, mod, keycode, 0x00, 0x00])
    return bytes(tbl)


def patch_app_bin(app_bin):
    buf = bytearray(app_bin)
    for off, old, new, note in PATCHES:
        actual = bytes(buf[off:off+len(old)])
        if actual != old:
            raise SystemExit(f"补丁点校验失败 @0x{off:X} ({note}): "
                             f"期望 {old.hex()} 实际 {actual.hex()}")
        buf[off:off+len(new)] = new
        print(f"  已补丁 app.bin 0x{off:05X}: {old.hex()} -> {new.hex()}  ({note})")
    cs_tbl = build_cs_default_table()
    buf[0x22A1C:0x22A1C + 0xC0] = cs_tbl
    print("  已补丁 app.bin 0x22A1C..0x22ADC: 预置 6 个实体键默认键盘映射 (type=0x04)")
    return bytes(buf)


def patch_func(app_area, preOTA, endA):
    app_bin = bytes(app_area[APP_AREA_OFF:APP_AREA_OFF + 0x308A8])
    if len(app_bin) != 0x308A8:
        raise SystemExit(f"app.bin 尺寸异常: {len(app_bin)}")
    app_area[APP_AREA_OFF:APP_AREA_OFF + 0x308A8] = patch_app_bin(app_bin)
    return app_area, preOTA, endA


def main():
    src = r"D:\User\Desktop\l1161\extracted\L1161_firmware\L1161_L1162_IINE-reader.ufw"
    dst = r"D:\User\Desktop\l1161\release\firmware\L1161_cs2keyboard.ufw"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    print("== 应用 cs->keyboard v4 (完整闭环版) 补丁并重打包 ==")
    rebuild(src, dst, patch_func)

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
        print(f"  [{status}] app.bin 0x{off:05X} = {got.hex()} ({note})")
    cs_ok = (app_bin[0x22A1C:0x22A1C + 0xC0] == build_cs_default_table())
    if not cs_ok:
        ok = False
    print(f"  [{'OK ' if cs_ok else 'FAIL'}] app.bin 0x22A1C 默认 6 键表匹配")
    print("验证" + ("通过 ✅" if ok else "失败 ❌"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
