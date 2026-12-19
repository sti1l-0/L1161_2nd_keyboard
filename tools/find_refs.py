import re

APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
data = open(APP, "rb").read()
BASE = 0x1E00120  # file -> VM

pats = {
    'IINE_reader str VA (0x01E212E6)': b"\xe6\x12\xe2\x01",
    'IINE_keyboard str VA (0x01E2130B)': b"\x0b\x13\xe2\x01",
    'reader map VA (0x01E2292C)': b"\x2c\x29\xe2\x01",
    'keyboard map VA (0x01E2272A)': b"\x2a\x27\xe2\x01",
    'appearance 0x03C5 (c5 03)': b"\xc5\x03",
    'appearance 0x03C2 (c2 03)': b"\xc2\x03",
    'UUID FE3F (3f fe)': b"\x3f\xfe",
    'UUID FE40 (40 fe)': b"\x40\xfe",
    'UUID FE1A (1a fe)': b"\x1a\xfe",
    '"IINE_reader" literal': b"IINE_reader",
    '"IINE_keyboard" literal': b"IINE_keyboard",
}
for label, pat in pats.items():
    hits = [m.start() for m in re.finditer(re.escape(pat), data)]
    vms = ", ".join(f"file 0x{h:X}/VM 0x{h+BASE:08X}" for h in hits) if hits else "(none)"
    print(f"{label}: {len(hits)} hit(s) -> {vms}")
