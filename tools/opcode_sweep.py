#!/usr/bin/env python3
"""Sweep the entire 16-bit opcode space of pi32v2 via clang assembler + objdump.
Each candidate iword is emitted 4-byte aligned (followed by a nop) so the
disassembler never desyncs. Output: table iword -> mnemonic.
"""
import subprocess, os, tempfile, re, sys

TOOL = r'D:\User\Desktop\l1161\release\pi32toolchain'
OUT = r'D:\User\Desktop\l1161\extracted\isa_test\opcode_sweep.txt'

def main():
    lo = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x0000
    hi = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x10000
    with tempfile.TemporaryDirectory() as td:
        s = os.path.join(td, 'sw.s')
        o = os.path.join(td, 'sw.o')
        n = 0
        with open(s, 'w') as f:
            f.write('.section .text,"ax"\n')
            for w in range(lo, hi):
                f.write('.byte 0x%02x, 0x%02x, 0x00, 0x00\n' % (w & 0xff, w >> 8))
                n += 1
        r = subprocess.run([os.path.join(TOOL, 'clang.exe'), '-target',
                            'pi32v2-unknown-unknown', '-c', s, '-o', o],
                           cwd=td, capture_output=True, text=True)
        if r.returncode != 0:
            print('ASM FAIL:', r.stderr[:300]); return
        d = subprocess.run([os.path.join(TOOL, 'llvm-objdump.exe'), '-d', o],
                           cwd=td, capture_output=True, text=True).stdout
        # parse: "       0:\t20 00 \t<rts>" style; each slot is 4 bytes apart
        table = {}
        cur = None
        for ln in d.splitlines():
            m = re.match(r'\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )+)\s*\t(.*)$', ln)
            if not m:
                continue
            addr = int(m.group(1), 16)
            bs = m.group(2).split()
            txt = m.group(3).strip()
            if addr % 4 == 0:
                cur = addr // 4  # slot index
                w = lo + cur
                table[w] = (bs[0] + bs[1] if len(bs) >= 2 else '??', txt)
            else:
                # continuation of a multi-word instruction: append
                if cur is not None and addr % 4 == 2:
                    w = lo + cur
                    b, t = table[w]
                    table[w] = (b + bs[0] + bs[1], t.strip() + ' | ' + txt.strip() if txt.strip() not in ('}', '{') else t)
        with open(OUT, 'w') as f:
            for w in sorted(table):
                b, t = table[w]
                if t in ('nop', 'csync', 'clrmacc'):
                    continue  # zero words
                f.write('0x%04x  %s  %s\n' % (w, b, t))
        print('wrote', OUT, len(table), 'slots')

if __name__ == '__main__':
    main()
