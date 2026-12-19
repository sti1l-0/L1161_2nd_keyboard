import struct, sys

D = r"D:\User\Desktop\l1161\extracted\decrypted"

for name in ["hid_reports.bin", "key_table.bin", "consumer_table.bin", "app_area.bin", "copyB.bin", "endA.bin", "preOTA_cfg.bin"]:
    data = open(D + "\\" + name, "rb").read()
    print(f"== {name}: {len(data)} bytes ==")
    n = min(len(data), 128)
    for off in range(0, n, 16):
        row = data[off:off+16]
        hexs = " ".join(f"{b:02x}" for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"  {off:06X}  {hexs}  |{asc}|")
    if len(data) > 128:
        print(f"  ... ({len(data)-128} more bytes)")
    print()
