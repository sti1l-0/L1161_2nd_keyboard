#!/usr/bin/env python3
"""PI32 智能反汇编 v2: 识别 [cX ff][4B 地址] 加载单元 (6字节), NOP 替换保持对齐"""
import subprocess, sys, os, struct

WINEPREFIX = os.environ.get('WINEPREFIX', '/home/sti1l/wineprefix2')
WINEDLLPATH = os.environ.get('WINEDLLPATH', '/tmp/wine-11.16-amd64-wow64/lib/wine')
BIN = '/tmp/pi32tools/pi32/bin'
APP = '/home/sti1l/l1161/extracted/decrypted/app.bin'


def is_ptr(v):
    return (0x1e00000 <= v < 0x1e40000) or (0x00000000 <= v < 0x20000)


def is_load2(b):
    """检查 2 字节是否为加载指令 (cX ff 模式, X=0..f)"""
    return len(b) == 2 and b[0] in range(0xc0, 0xd0) and b[1] == 0xff


def smart_disasm(data, start, size, base_addr):
    chunk = bytearray(data[start:start+size])
    addr_map = {}
    # 第一遍: 识别 [cX ff][4B 地址]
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
    # 第二遍: 识别孤立 [4B 地址] (前无加载指令, 可能是数据池) — 只针对已识别的 cX ff 之后的残留
    i = 0
    while i < len(chunk) - 3:
        v = struct.unpack('<I', bytes(chunk[i:i+4]))[0]
        if is_ptr(v):
            addr_map[i] = v
            chunk[i:i+4] = b'\x00\x00\x00\x00'
            i += 4
            continue
        i += 1
    with open('/tmp/_pi32_sec.s', 'w') as f:
        f.write('.section .text\n.global _start\n_start:\n')
        for b in chunk:
            f.write(f'    .byte 0x{b:02x}\n')
    env = dict(os.environ, WINEPREFIX=WINEPREFIX, WINEDLLPATH=WINEDLLPATH,
               PATH=f'/tmp/wine-11.16-amd64-wow64/bin:{BIN}:')
    r = subprocess.run(['wine', f'{BIN}/clang.exe', '-target', 'pi32', '-c', '/tmp/_pi32_sec.s', '-o', '/tmp/_pi32_sec.o'],
                       env=env, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return r.stderr
    r = subprocess.run(['wine', f'{BIN}/pi32-ld.exe', '-Ttext=%#x' % base_addr, '/tmp/_pi32_sec.o', '-o', '/tmp/_pi32_sec.elf'],
                       env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return r.stderr
    r = subprocess.run(['wine', f'{BIN}/llvm-objdump.exe', '-d', '/tmp/_pi32_sec.elf'],
                       env=env, capture_output=True, text=True, timeout=60)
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
        # 只在单元起始处标注 (addr_map 键即为单元起始)
        if rel in addr_map:
            out.append(f'0x{addr:08x}:  [{addr_map[rel]:08x}]  ({len(chunk) and ""})')
        else:
            out.append(f'0x{addr:08x}:{parts[1]}')
    return '\n'.join(out)


if __name__ == '__main__':
    start = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x0
    size = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x80
    base = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x1e00120
    data = open(APP, 'rb').read()
    print(smart_disasm(data, start, size, base))
