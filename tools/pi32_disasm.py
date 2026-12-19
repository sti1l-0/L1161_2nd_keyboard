#!/usr/bin/env python3
"""PI32 精确反汇编工具: 把 app.bin 区域转成 .s 汇编, 用官方 clang+llvm-objdump 反汇编"""
import subprocess, sys, os, tempfile

WINEPREFIX = os.environ.get('WINEPREFIX', '/home/sti1l/wineprefix2')
WINEDLLPATH = os.environ.get('WINEDLLPATH', '/tmp/wine-11.16-amd64-wow64/lib/wine')
BIN = '/tmp/pi32tools/pi32/bin'
APP = '/home/sti1l/l1161/extracted/decrypted/app.bin'


def disasm(app_file, start, size, base_addr=0, out_file=None):
    """反汇编 app 二进制中 [start, start+size) 区域"""
    data = open(app_file, 'rb').read()
    chunk = data[start:start+size]
    with open('/tmp/_pi32_sec.s', 'w') as f:
        f.write('.section .text\n.global _start\n_start:\n')
        for b in chunk:
            f.write(f'    .byte 0x{b:02x}\n')
    env = dict(os.environ, WINEPREFIX=WINEPREFIX, WINEDLLPATH=WINEDLLPATH,
               PATH=f'/tmp/wine-11.16-amd64-wow64/bin:{BIN}:' + os.environ.get('PATH', ''))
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
    lines = r.stdout.splitlines()
    out = []
    in_text = False
    for ln in lines:
        if 'Disassembly of section' in ln:
            in_text = True
            continue
        if not in_text:
            continue
        if ln.strip().startswith('.text:') or ln.strip() == '':
            continue
        if '_start:' in ln:
            continue
        # 链接后地址已是绝对地址, 直接输出
        parts = ln.split(':', 1)
        if len(parts) == 2:
            try:
                addr = int(parts[0].strip(), 16)
                out.append(f'0x{addr:08x}:{parts[1]}')
                continue
            except ValueError:
                pass
        if ln.strip():
            out.append(ln.rstrip())
    text = '\n'.join(out)
    if out_file:
        open(out_file, 'w').write(text)
    return text


if __name__ == '__main__':
    start = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x0
    size = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x80
    base = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x1e00120
    print(disasm(APP, start, size, base))
