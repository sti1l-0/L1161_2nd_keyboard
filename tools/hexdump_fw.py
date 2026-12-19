import sys

APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
data = open(APP, "rb").read()

def hexdump(start, end, label=""):
    print(f"--- {label} file 0x{start:X}-0x{end:X} ---")
    for off in range(start, end, 16):
        row = data[off:off+16]
        va = 0x1E00120 + off
        hexs = " ".join(f"{b:02x}" for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"{off:06X} {va:08X}  {hexs}  |{asc}|")

which = sys.argv[1] if len(sys.argv) > 1 else "all"

# Unknown HID report maps (candidate reader maps)
if which in ("maps", "all"):
    hexdump(0x22897, 0x228D7, "map_2897")
    hexdump(0x2292C, 0x2296C, "map_292C")
    hexdump(0x22609, 0x22650, "keyboard map (ref)")
    hexdump(0x226AA, 0x226F0, "touchpad map (ref)")

# Name function
if which in ("name", "all"):
    hexdump(0x7080, 0x7200, "name function")
