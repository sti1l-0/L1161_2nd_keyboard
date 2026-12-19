APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
data = open(APP, "rb").read()

def ctx(off, before=16, after=24, label=""):
    lo = max(0, off - before)
    hi = min(len(data), off + after)
    row = data[lo:hi]
    hexs = " ".join(f"{b:02x}" for b in row)
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
    print(f"0x{off:06X} (VM 0x{off+0x1E00120:08X}) {label}")
    print(f"   [{lo:06X}] {hexs}")
    print(f"   {' '*9}{'   '*(off-lo)}^^ here")
    print(f"   |{asc}|")
    print()

print("=== FE3F extra sites ===")
for off, note in [(0x23F2C, "?"), (0x240D6, "?"), (0x2452C, "?"), (0x25026, "?")]:
    ctx(off, 16, 24, note)

print("=== FE40 extra sites ===")
for off, note in [(0xB584, "?"), (0xC8D2, "?"), (0xC8DA, "?"), (0xEFC8, "?"),
                  (0xF54E, "?"), (0xF560, "?"), (0x14D57, "?"), (0x229CA, "?"), (0x251E4, "?")]:
    ctx(off, 16, 24, note)

print("=== 0x03C5 second site ===")
ctx(0x27C1D, 16, 24)
print("=== 0x03C2 sites ===")
ctx(0x6605, 16, 24)
ctx(0xC201, 16, 24)
