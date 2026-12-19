#!/usr/bin/env python3
"""PI32 线性解码 + 长指令中和 + objdump 单遍反汇编。
长指令形态 (经验规则):
  c0-cf ff XX XX XX XX  ld2 (6B, 32位立即数/地址)
  c0-cf ee-fe XX XX     4B 运算/call 类
  97 f3 XX ff|fe        4B cmp 立即数
  fd/c0.. macc 系列     4B (fd 开头)
中和后剩余流为纯 2 字节指令, objdump 不会 desync。
"""
import sys, os, struct, subprocess, tempfile

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'release', 'pi32toolchain')


def walk(data, start, end):
    """返回 [(off, len, kind)]"""
    out = []
    i = start
    while i < end:
        b0 = data[i]
        b1 = data[i + 1] if i + 1 < len(data) else 0
        if 0xc0 <= b0 <= 0xcf and b1 == 0xff:
            out.append((i, 6, 'ld2'))
            i += 6
        elif 0xc0 <= b0 <= 0xcf and 0xe0 <= b1 <= 0xfe:
            out.append((i, 4, 'l4'))
            i += 4
        elif b0 == 0x97 and b1 == 0xf3:
            out.append((i, 4, 'cmp4'))
            i += 4
        elif b0 in (0xfd,):
            out.append((i, 4, 'macc'))
            i += 4
        else:
            out.append((i, 2, 'op'))
            i += 2
    return out


def run(data, start, end, base):
    ins = walk(data, start, end)
    chunk = bytearray(data[start:end])
    for off, ln, kind in ins:
        if kind != 'op':
            for j in range(off - start, off - start + ln):
                chunk[j] = 0
    work = tempfile.mkdtemp(prefix='lin_')
    src, obj, elf = (os.path.join(work, x) for x in ('s.s', 's.o', 's.elf'))
    with open(src, 'w') as f:
        f.write('.section .text\n.global _start\n_start:\n')
        for b in chunk:
            f.write(f'    .byte 0x{b:02x}\n')
    env = dict(os.environ)
    r = subprocess.run([os.path.join(BIN, 'clang.exe'), '-target', 'pi32', '-c', src, '-o', obj],
                       env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        return
    r = subprocess.run([os.path.join(BIN, 'pi32-ld.exe'), '-Ttext=%#x' % (base + start), obj, '-o', elf],
                       env=env, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        return
    r = subprocess.run([os.path.join(BIN, 'llvm-objdump.exe'), '-d', elf],
                       env=env, capture_output=True, text=True, timeout=120)
    # 输出: 用自己的边界标注长指令
    by_off = {}
    in_text = False
    for ln in r.stdout.splitlines():
        if 'Disassembly of section' in ln:
            in_text = True
            continue
        if not in_text:
            continue
        parts = ln.split(':', 1)
        if len(parts) == 2:
            try:
                by_off[int(parts[0].strip(), 16) - base] = parts[1].rstrip()
            except ValueError:
                pass
    for off, ln, kind in ins:
        addr = base + off
        if kind == 'ld2':
            v = struct.unpack('<I', data[off + 2:off + 6])[0]
            print(f'0x{addr:08x} (f:{off:04x}):  ld2 r?, =0x{v:08x}')
        elif kind == 'cmp4':
            imm = struct.unpack('<h', data[off + 2:off + 4])[0]
            print(f'0x{addr:08x} (f:{off:04x}):  cmp r?, #({imm})')
        elif kind == 'l4' or kind == 'macc':
            print(f'0x{addr:08x} (f:{off:04x}):  <{kind} {data[off:off+ln].hex()}>')
        else:
            t = by_off.get(off, '(?)')
            print(f'0x{addr:08x} (f:{off:04x}): {t}')


if __name__ == '__main__':
    binf = sys.argv[1]
    start, end = int(sys.argv[2], 0), int(sys.argv[3], 0)
    base = int(sys.argv[4], 0) if len(sys.argv) > 4 else 0x1E00120
    run(open(binf, 'rb').read(), start, end, base)
