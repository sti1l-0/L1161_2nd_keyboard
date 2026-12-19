#!/usr/bin/env python3
"""迭代同步反汇编: 用已知锚点(6B ld2 / 4B cmp)引导 objdump 逐段同步,
解决线性扫描在数据岛处 desync 的问题。

用法: python pi32_sync_disasm.py <bin> <start_off> <end_off> <base_addr>
"""
import sys, os, struct, subprocess, tempfile

BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'release', 'pi32toolchain')


def is_ld2(b, i):
    return 0xc0 <= b[i] <= 0xcf and b[i + 1] == 0xff


def is_cmp4(b, i):
    return b[i] == 0x97 and b[i + 1] == 0xf3


def objdump_range(data, start, end, base):
    """assemble data[start:end] linked at base+start, return {addr: text}
    ld2 6字节长指令清零后喂给 objdump, 防止被误解码成 macc 运算"""
    chunk = bytearray(data[start:end])
    for i in range(len(chunk) - 5):
        if 0xc0 <= chunk[i] <= 0xcf and chunk[i + 1] == 0xff:
            for j in range(i, i + 6):
                chunk[j] = 0
    chunk = bytes(chunk)
    work = tempfile.mkdtemp(prefix='sync_')
    src = os.path.join(work, 's.s')
    obj = os.path.join(work, 's.o')
    elf = os.path.join(work, 's.elf')
    with open(src, 'w') as f:
        f.write('.section .text\n.global _start\n_start:\n')
        for b in chunk:
            f.write(f'    .byte 0x{b:02x}\n')
    env = dict(os.environ)
    r = subprocess.run([os.path.join(BIN, 'clang.exe'), '-target', 'pi32', '-c', src, '-o', obj],
                       env=env, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None, r.stderr
    r = subprocess.run([os.path.join(BIN, 'pi32-ld.exe'), '-Ttext=%#x' % (base + start), obj, '-o', elf],
                       env=env, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return None, r.stderr
    r = subprocess.run([os.path.join(BIN, 'llvm-objdump.exe'), '-d', elf],
                       env=env, capture_output=True, text=True, timeout=120)
    lines = []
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
                addr = int(parts[0].strip(), 16)
                lines.append((addr, parts[1].rstrip()))
            except ValueError:
                pass
    return lines, None


def sync_disasm(data, start, end, base, max_iter=200):
    """迭代: objdump 从 start 反汇编, 若其边界与锚点冲突, 从冲突点重启"""
    b = data
    out = {}   # file_off -> text
    cur = start
    it = 0
    while cur < end and it < max_iter:
        it += 1
        lines, err = objdump_range(b, cur, end, base)
        if lines is None:
            print('objdump fail:', err, file=sys.stderr)
            break
        # 找 objdump 边界与锚点规则的第一个冲突
        conflict = None
        prev_addr = None
        for addr, text in lines:
            off = addr - base
            if off >= end:
                break
            # 该地址若是一条指令开头, 检查是否落在某个 6B ld2 中间
            for i in range(max(cur, off - 5), off):
                if is_ld2(b, i) and i < off < i + 6:
                    conflict = i  # 指令不应跨越 ld2
                    break
            if conflict is not None:
                break
            if '<unknown' not in text:
                out[off] = text
            prev_addr = off
        if conflict is None:
            # 检查下一个未覆盖区域: objdump 覆盖到哪?
            covered = max(out) if out else cur
            if covered + 2 >= end:
                break
            cur = covered + 2
            continue
        # 从冲突锚点重新开始
        if conflict <= cur:
            cur += 2
            continue
        cur = conflict
    return out


if __name__ == '__main__':
    binf = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', 'extracted', 'decrypted', 'app.bin')
    start = int(sys.argv[2], 0)
    end = int(sys.argv[3], 0)
    base = int(sys.argv[4], 0) if len(sys.argv) > 4 else 0x1E00120
    data = open(binf, 'rb').read()
    res = sync_disasm(data, start, end, base)
    prev = None
    for off in sorted(res):
        gap = '' if prev is None or off - prev <= 2 else f'   ; === gap {prev:#x}->{off:#x} ==='
        if gap:
            print(gap)
        print(f'0x{base+off:08x} (f:{off:04x}):{res[off]}')
        prev = off
