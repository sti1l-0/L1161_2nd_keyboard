import subprocess, sys, os, tempfile

BIN = r"D:\User\Desktop\l1161\release\pi32toolchain"
APP = r"D:\User\Desktop\l1161\extracted\decrypted\app.bin"
BASE = 0x01E00120

def dis(start, end):
    data = open(APP, "rb").read()
    chunk = data[start:end]
    with tempfile.TemporaryDirectory() as tmp:
        s_file = os.path.join(tmp, "t.s")
        o_file = os.path.join(tmp, "t.o")
        with open(s_file, "w") as f:
            f.write(".section .text\n.global _start\n_start:\n")
            for b in chunk:
                f.write(f" .byte 0x{b:02x}\n")
        r1 = subprocess.run([os.path.join(BIN, "clang.exe"), "-target", "q32s", "-c", s_file, "-o", o_file], capture_output=True, text=True)
        if r1.returncode != 0:
            print("clang err:", r1.stderr); return
        r3 = subprocess.run([os.path.join(BIN, "llvm-objdump.exe"), "-d", o_file], capture_output=True, text=True)
        for ln in r3.stdout.splitlines():
            parts = ln.split(":", 1)
            if len(parts) == 2:
                try:
                    rel = int(parts[0].strip(), 16)
                    off = start + rel
                    va = BASE + off
                    print(f"0x{off:05X} (0x{va:08X}):{parts[1]}")
                    continue
                except ValueError:
                    pass

if __name__ == "__main__":
    dis(int(sys.argv[1], 16), int(sys.argv[2], 16))
