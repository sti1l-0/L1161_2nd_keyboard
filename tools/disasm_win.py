#!/usr/bin/env python3
"""Windows 原生 PI32 智能反汇编 (无需 wine)"""
import subprocess, sys, os, struct, tempfile

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'release', 'pi32toolchain')
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'extracted', 'decrypted', 'app.bin')
WORK = tempfile.mkdtemp(prefix='pi32_')


def is_ptr(v):
    return (0x1e00000 <= v < 0x1e40000) or (0x00000000 <= v < 0x22000)


def is_load2(b):
    return len(b) == 2 and 0xc0 <= b[0] <= 0xcf and b[1] == 0xff


def smart_disasm(data, start, size, base_addr):
    chunk = bytearray(data[start:start+size])
    addr_map = {}
    i = 0
    while i < len(chunk) - 5:
        if is_load2(bytes(chunk[i:i+2])):
            v = struct.unpack('<I', bytes(chunk[i+2:i+6]))[0]
            if is_ptr(v):
                addr_map[i] = v
                chunk[i:i+6] = b'\x00\x00\x00\x00\x00\x00'
                i += 6
                continue
        i += 1
    i = 0
    while i < len(chunk) - 3:
        v = struct.unpack('<I', bytes(chunk[i:i+4]))[0]
        if is_ptr(v):
            addr_map[i] = v
            chunk[i:i+4] = b'\x00\x00\x00\x00'
            i += 4
            continue
        i += 1
    with open(os.path.join(WORK, 'sec.s'), 'w') as f:
        f.write('.section .text\n.global _start\n_start:\n')
        for b in chunk:
            f.write(f'    .byte 0x{b:02x}\n')
    env = dict(os.environ)
    r = subprocess.run([os.path.join(BIN, 'clang.exe'), '-target', 'pi32', '-c',
                        os.path.join(WORK, 'sec.s'), '-o', os.path.join(WORK, 'sec.o')],
                       env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return r.stderr
    r = subprocess.run([os.path.join(BIN, 'pi32-ld.exe'), '-Ttext=%#x' % base_addr,
                        os.path.join(WORK, 'sec.o'), '-o', os.path.join(WORK, 'sec.elf')],
                       env=env, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return r.stderr
    r = subprocess.run([os.path.join(BIN, 'llvm-objdump.exe'), '-d', os.path.join(WORK, 'sec.elf')],
                       env=env, capture_output=True, text=True, timeout=120)
    out = []
    in_text = False
    for ln in r.stdout.splitlines():
        if 'Disassembly of section' in ln:
            in_text = True
            continue
        if not in_text:
            continue
        if ln.strip().startswith('.text:') or ln.strip() == '' or '_start:' in ln:
            continue
        parts = ln.split(':', 1)
        try:
            addr = int(parts[0].strip(), 16)
        except ValueError:
            if ln.strip():
                out.append(ln.rstrip())
            continue
        rel = addr - base_addr
        if rel in addr_map:
            out.append(f'0x{addr:08x}:  [PTR {addr_map[rel]:08x}]')
        else:
            out.append(f'0x{addr:08x}:{parts[1]}')
    return '\n'.join(out)


if __name__ == '__main__':
    start = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x0
    size = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x80
    base = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x1e00120
    data = open(APP, 'rb').read()
    print(smart_disasm(data, start, size, base))
