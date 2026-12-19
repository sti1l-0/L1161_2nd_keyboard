import struct

APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
data = open(APP, "rb").read()
BASE = 0x01E00120

# Find all 4-byte calls (w0 & 0xFFC0 == 0xF380) targeting 0x040EC (VMA 0x01E0420C)
target_off = 0x040EC
for off in range(0, len(data)-4, 2):
    w0, w1 = struct.unpack_from("<HH", data, off)
    if (w0 & 0xFFC0) == 0xF380:
        imm6 = w0 & 0x3F
        if imm6 & 0x20: imm6 -= 0x40
        rel = ((imm6 << 16) | w1) << 1
        if off + 4 + rel == target_off:
            print(f"call 0x040EC @ off=0x{off:05X}")
    # also 2-byte call (0x1400..0x17FF)? In q32s, 2-byte call is 0x1000..0x17FF
    if (w0 & 0xFC00) == 0x1400:
        imm10 = w0 & 0x3FF
        if imm10 & 0x200: imm10 -= 0x400
        if off + 2 + (imm10 << 1) == target_off:
            print(f"call16 0x040EC @ off=0x{off:05X}")
