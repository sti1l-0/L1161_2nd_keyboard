D = r"D:\User\Desktop\l1161\extracted\decrypted"

data = open(D + r"\app_area.bin", "rb").read()
cfg = data[0x309C8:0x309C8+0x2D2]
print(f"cfg_tool.bin extracted: {len(cfg)} bytes")
for off in range(0, len(cfg), 16):
    row = cfg[off:off+16]
    hexs = " ".join(f"{b:02x}" for b in row)
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
    print(f"{off:04X}  {hexs}  |{asc}|")
