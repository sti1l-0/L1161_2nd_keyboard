#!/usr/bin/env python3
"""Disassemble firmware regions with the local pi32v2 toolchain.
Usage: python fw_dis.py <start_hex> <end_hex> [--target pi32|pi32v2]
Self-syncs from the given file offset (must be an instruction boundary).
"""
import subprocess, os, tempfile, sys

TOOL = r'D:\User\Desktop\l1161\release\pi32toolchain'
FW = r'D:\User\Desktop\l1161\extracted\decrypted\app.bin'

def dis(start, end, target='pi32v2-unknown-unknown'):
    d = open(FW, 'rb').read()
    seg = d[start:end]
    with tempfile.TemporaryDirectory() as td:
        s = os.path.join(td, 'v.s')
        o = os.path.join(td, 'v.o')
        lines = ['.section .text,"ax"', '_start:']
        for i in range(0, len(seg), 4):
            lines.append('.byte ' + ', '.join('0x%02x' % x for x in seg[i:i+4]))
        with open(s, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        r = subprocess.run([os.path.join(TOOL, 'clang.exe'), '-target', target,
                            '-c', s, '-o', o], cwd=td, capture_output=True, text=True)
        if r.returncode != 0:
            return 'ASM-ERROR:\n' + r.stderr[:600]
        out = subprocess.run([os.path.join(TOOL, 'llvm-objdump.exe'), '-d', o],
                             cwd=td, capture_output=True, text=True).stdout
        res = []
        for ln in out.splitlines():
            ls = ln.rstrip()
            if not ls or 'file format' in ls:
                continue
            if ls.strip() in ('Disassembly of section .text:', '_start:'):
                continue
            res.append(ls)
        return '\n'.join(res)

if __name__ == '__main__':
    start = int(sys.argv[1], 16)
    end = int(sys.argv[2], 16)
    tgt = 'pi32-unknown-unknown'
    if '--target' in sys.argv:
        tgt = sys.argv[sys.argv.index('--target') + 1]
    elif 'v1' in sys.argv:
        tgt = 'pi32-unknown-unknown'
    print(dis(start, end, tgt))
