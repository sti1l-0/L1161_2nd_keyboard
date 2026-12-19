import re

for path in [r"D:\User\Desktop\l1161\extracted\decrypted\app.bin",
             r"D:\User\Desktop\l1161\extracted\decrypted\cfg_tool.bin"]:
    data = open(path, "rb").read()
    print(f"== {path} ({len(data)} bytes) ==")
    # K sequence as bytes
    for pat, label in [
        (bytes([0x04, 0x0A, 0x12, 0x18, 0x1E, 0x24, 0x2A, 0x30]), "K u8 seq"),
        (bytes([0x30, 0x2A, 0x24, 0x1E, 0x18, 0x12, 0x0A, 0x04]), "K u8 seq desc"),
    ]:
        for m in re.finditer(re.escape(pat), data):
            print(f"  {label} @ 0x{m.start():X}")
    # K as u16 LE sequence
    u16 = b"".join(bytes([v, 0]) for v in [0x04, 0x0A, 0x12, 0x18, 0x1E, 0x24, 0x2A, 0x30])
    for m in re.finditer(re.escape(u16), data):
        print(f"  K u16le seq @ 0x{m.start():X}")
    u16d = b"".join(bytes([v, 0]) for v in [0x30, 0x2A, 0x24, 0x1E, 0x18, 0x12, 0x0A, 0x04])
    for m in re.finditer(re.escape(u16d), data):
        print(f"  K u16le seq desc @ 0x{m.start():X}")
    # individual K values as u16le in a tight window (any permutation): scan windows of 16 bytes
    kset = {0x04, 0x0A, 0x12, 0x18, 0x1E, 0x24, 0x2A, 0x30}
    hits = []
    for i in range(0, len(data) - 16, 2):
        w = data[i:i+16]
        vals = [w[j] | (w[j+1] << 8) for j in range(0, 16, 2)]
        if all(v in kset for v in vals) and len(set(vals)) >= 6:
            hits.append((i, vals))
    for i, vals in hits[:10]:
        print(f"  K u16le window @ 0x{i:X}: {[hex(v) for v in vals]}")
    # map pointer table: u32le values equal to map VM addresses
    maps = {0x01E225B0: "gamepad1", 0x01E2260F: "gamepad2", 0x01E2272A: "keyboard",
            0x01E2276F: "mouse", 0x01E227B1: "consumer", 0x01E227CA: "touchpad",
            0x01E2292C: "reader?", 0x01E22897: "vendor"}
    for va, name in maps.items():
        pat = va.to_bytes(4, "little")
        for m in re.finditer(re.escape(pat), data):
            print(f"  ptr {name} 0x{va:08X} @ 0x{m.start():X}")
    print()
