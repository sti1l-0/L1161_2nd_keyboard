APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
data = open(APP, "rb").read()

def hexdump(start, end, label=""):
    print(f"--- {label} file 0x{start:X} (VM 0x{start+0x1E00120:X}) ---")
    for off in range(start, end, 16):
        row = data[off:off+16]
        va = 0x1E00120 + off
        hexs = " ".join(f"{b:02x}" for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"{off:06X} {va:08X}  {hexs}  |{asc}|")

hexdump(0x22777, 0x227D7, "case K=0x04 target (VM 0x1E22897)")
print()
hexdump(0x2280C, 0x2286C, "case K=0x0A target (VM 0x1E2292C)")
print()
hexdump(0x2260A, 0x2264A, "keyboard map true start (VM 0x1E2272A)")
